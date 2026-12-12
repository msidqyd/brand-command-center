"""Monday 08:00 WIB: a 5-bullet summary of the past week, sent by Gmail or Telegram.

    python -m alerts.weekly_summary             # send (at most once per calendar week)
    python -m alerts.weekly_summary --dry-run   # print only

Built from the mart tables with plain rules: no AI call, so own-sales numbers go nowhere except
your own inbox or chat. The review bullet uses the themes ai/review_themes.py already made.
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from dotenv import load_dotenv

from alerts import rules, telegram
from alerts.common import ApiError, mentions_brand, read_history, write_history
from scraper import common
from scraper.common import setup_logging, utc_now

log = logging.getLogger("weekly_summary")

PRICES_SQL = """
select cast(scrape_date as string) as scrape_date, product_alias, price, promo_flag, discount_pct
from `{p}.mart.price_watch`
where scrape_date >= (select date_sub(max(scrape_date), interval 7 day) from `{p}.mart.price_watch`)"""
SHARE_SQL = """
select brand_label, is_own_brand, est_units_7d, est_unit_share_pct, est_search_share_pct
from `{p}.mart.brand_share_est`
where scrape_date = (select max(scrape_date) from `{p}.mart.brand_share_est`)"""


def price_bullet(rows: list[dict]) -> str:
    """First vs last price of each product inside the week."""
    changes = []
    for alias in sorted({r["product_alias"] for r in rows}):
        days = sorted((r for r in rows if r["product_alias"] == alias), key=lambda r: r["scrape_date"])
        first, last = days[0]["price"], days[-1]["price"]
        if first != last:
            changes.append(((last - first) / first * 100, alias, first, last))
    if not changes:
        return "Prices: no competitor product changed price."

    def text(c: tuple) -> str:
        return f"{c[1]} {c[0]:+.1f}% ({rules.rupiah(c[2])} → {rules.rupiah(c[3])})"

    low, high = min(changes), max(changes)
    parts = [f"biggest drop {text(low)}"] if low[0] < 0 else []
    parts += [f"biggest rise {text(high)}"] if high[0] > 0 else []
    return f"Prices: {len(changes)} product(s) changed; " + "; ".join(parts) + "."


def promo_bullet(rows: list[dict]) -> str:
    if not rows:
        return "Promos: no price data."
    latest = max(r["scrape_date"] for r in rows)
    today = [r for r in rows if r["scrape_date"] == latest]
    promos = [r for r in today if r["promo_flag"]]
    if not promos:
        return f"Promos: none of {len(today)} products shows a discount."
    deepest = max(promos, key=lambda r: r["discount_pct"] or 0)
    depth = f" at -{deepest['discount_pct']}%" if deepest["discount_pct"] else ""
    return (f"Promos: {len(promos)} of {len(today)} products discounted; deepest "
            f"{deepest['product_alias']}{depth}.")


def sales_bullet(share: list[dict]) -> str:
    ranked = [r for r in share if not r["is_own_brand"] and r["est_unit_share_pct"] is not None]
    own = next((r for r in share if r["is_own_brand"]), None)
    if own is None or own["est_units_7d"] is None:
        own_text = "DemoSkin: no sales data"
    else:
        own_text = f"DemoSkin sold {own['est_units_7d']} units in 7 days"
    if not ranked:
        return f"Sales: {own_text}; competitor estimates need 7 days of history."
    if not any(r["est_units_7d"] for r in ranked):       # rounded counters often do not move
        return f"Sales: {own_text}; no competitor sold counter moved, so no share estimate."
    top = max(ranked, key=lambda r: r["est_unit_share_pct"])
    if own is not None and own["est_unit_share_pct"] is not None:
        own_text += f" ({own['est_unit_share_pct']}% share)"
    return (f"Sales (est.): {top['brand_label']} leads competitors with "
            f"{top['est_unit_share_pct']}% of units; {own_text}.")


def search_bullet(share: list[dict]) -> str:
    ranked = sorted((r for r in share if r["est_search_share_pct"]),
                    key=lambda r: -r["est_search_share_pct"])[:2]
    if not ranked:
        return "Search: no ranking data."
    return "Search (est. share of page 1): " + ", ".join(
        f"{r['brand_label']} {r['est_search_share_pct']}%" for r in ranked) + "."


def review_bullet(themes: list[dict]) -> str:
    """Most-mentioned complaint among each competitor's newest set of themes."""
    newest: dict[str, str] = {}
    for t in themes:
        newest[t["competitor_label"]] = max(newest.get(t["competitor_label"], ""), t["generated_date"])
    complaints = [t for t in themes if t["sentiment"] == "complaint"
                  and t["generated_date"] == newest[t["competitor_label"]]]
    if not complaints:
        return "Reviews: no complaint themes yet."
    top = max(complaints, key=lambda t: t["mentions"])
    return (f"Reviews: top complaint is \"{top['theme']}\" ({top['competitor_label']}, "
            f"{top['mentions']} mentions).")


def build_summary(prices: list[dict], share: list[dict], themes: list[dict]) -> str:
    bullets = [price_bullet(prices), promo_bullet(prices), sales_bullet(share),
               search_bullet(share), review_bullet(themes)]
    latest = max((r["scrape_date"] for r in prices), default="n/a")
    days = len({r["scrape_date"] for r in prices})
    title = f"Weekly summary (data to {latest}, {days} scrape day(s))"
    return "\n".join([title, *(f"• {b}" for b in bullets)])


def run_weekly(warehouse: Any, sender: Optional[telegram.Sender], now: Optional[datetime] = None,
               dry_run: bool = False) -> tuple[str, bool]:
    """Returns (message, ok). Sent at most once per ISO week (Jakarta time)."""
    now = now or utc_now()
    year, week, _ = now.astimezone(common.WIB).isocalendar()
    text = build_summary(warehouse.query(PRICES_SQL), warehouse.query(SHARE_SQL),
                         read_history("ai", "review_themes"))
    if mentions_brand(text):
        log.error("summary not sent: it names a real brand")
        return text, False
    if dry_run:
        return text, True
    history = read_history("alerts", "alerts")
    entry = rules.alert("weekly_summary", f"{year}-W{week:02d}", text, now)
    if any(a["alert_id"] == entry["alert_id"] and a["sent_at"] for a in history):
        log.info("this week's summary was already sent")
        return text, True
    if sender is None:
        log.error("no Gmail or Telegram settings in .env: summary not sent")
        return text, False
    sender(text[:telegram.MAX_MESSAGE])
    entry["sent_at"] = utc_now().isoformat()
    history = [a for a in history if a["alert_id"] != entry["alert_id"]] + [entry]
    write_history("alerts", "alerts", history)
    warehouse.replace_table("mart.alerts", history, telegram.SCHEMA)
    log.info("weekly summary sent")
    return text, True


def main(argv: Optional[list[str]] = None) -> int:
    setup_logging()
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true")
    opts = ap.parse_args(argv)
    try:
        text, ok = run_weekly(telegram.open_warehouse(), telegram.default_sender(), dry_run=opts.dry_run)
    except ApiError as exc:
        log.error("%s", exc)
        return 1
    if opts.dry_run:
        sys.stdout.write(text + "\n")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
