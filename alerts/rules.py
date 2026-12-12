"""When to alert. Pure functions: rows in, alerts out (no network, easy to test).

Each alert has a fixed `alert_id` built from WHAT happened (type + thing + date). Running the
same day again produces the same id, and an id already in the history is never sent again.
"""
from __future__ import annotations

import hashlib
from datetime import date, datetime, timedelta
from typing import Any, Optional

PRICE_DROP_PCT = 10.0          # alert when price falls this much or more vs the previous scrape
RANK_MOVE_PLACES = 5           # alert when a brand moves this many places or more on a search term
STALE_HOURS = 26               # alert when the newest good product page is older than this
MIN_PAGE_COVERAGE = 0.80       # alert when fewer than this share of target pages were scraped


def alert(alert_type: str, key: str, message: str, now: datetime, severity: str = "info",
          competitor_label: Optional[str] = None, product_id: Optional[str] = None) -> dict[str, Any]:
    return {
        "alert_id": hashlib.sha1(f"{alert_type}|{key}".encode("utf-8")).hexdigest()[:16],
        "alert_type": alert_type,
        "severity": severity,
        "competitor_label": competitor_label,
        "product_id": product_id,
        "message": message,
        "created_at": now.isoformat(),
        "sent_at": None,
    }


def rupiah(value: float) -> str:
    return "Rp " + f"{int(value):,}".replace(",", ".")


def price_alerts(rows: list[dict[str, Any]], now: datetime) -> list[dict[str, Any]]:
    """`rows` = mart.price_watch of the newest scrape date."""
    out = []
    for r in rows:
        who = {"competitor_label": r["competitor_label"], "product_id": r["product_id"]}
        key = f"{r['product_id']}|{r['scrape_date']}"
        change = r.get("price_change_pct")
        if change is not None and change <= -PRICE_DROP_PCT:
            out.append(alert("price_drop", key,
                             f"💸 {r['product_alias']}: price {rupiah(r['prev_price'])} → "
                             f"{rupiah(r['price'])} ({change:.1f}%) since {r['prev_scrape_date']}",
                             now, "warn", **who))
        if r.get("new_promo_flag"):
            out.append(alert("new_promo", key,
                             f"🏷️ {r['product_alias']}: new promo {rupiah(r['price'])} "
                             f"(before discount {rupiah(r['original_price'])})", now, **who))
    return out


def rank_alerts(rows: list[dict[str, Any]], now: datetime) -> list[dict[str, Any]]:
    """`rows` = recent silver.search_rank_daily. Newest scrape vs the previous scrape of each term.

    A brand missing from the first page counts as "one place after the last result", so
    dropping from #3 to off the page is a big move. A term with no rows (not scraped) is skipped.
    """
    if not rows:
        return []
    latest = max(r["scrape_date"] for r in rows)
    out = []
    for term in sorted({r["search_term"] for r in rows}):
        of_term = [r for r in rows if r["search_term"] == term]
        earlier = [r["scrape_date"] for r in of_term if r["scrape_date"] < latest]
        today = {r["competitor_label"]: r for r in of_term if r["scrape_date"] == latest}
        if not today or not earlier:
            continue
        prev_date = max(earlier)
        before = {r["competitor_label"]: r for r in of_term if r["scrape_date"] == prev_date}
        off_today = max(r["results_on_page"] for r in today.values()) + 1
        off_before = max(r["results_on_page"] for r in before.values()) + 1
        for label in sorted(set(today) | set(before)):
            old = before[label]["best_position"] if label in before else None
            new = today[label]["best_position"] if label in today else None
            moved = (old or off_before) - (new or off_today)       # positive = moved up
            if abs(moved) < RANK_MOVE_PLACES:
                continue
            old_text = f"#{old}" if old else "off page 1"
            new_text = f"#{new}" if new else "off page 1"
            arrow = "⬆️" if moved > 0 else "⬇️"
            out.append(alert("rank_move", f"{term}|{label}|{latest}",
                             f"{arrow} {label} on \"{term}\": {old_text} → {new_text}",
                             now, competitor_label=label))
    return out


def pipeline_alerts(now: datetime, today: date, last_ok_scrape: Optional[datetime],
                    run: Optional[dict[str, Any]], expected_pages: int,
                    job_failed: bool = False) -> list[dict[str, Any]]:
    """Stale data, too few pages today, or the daily job itself failed. One alert per problem per day
    (a stale outage: one alert until fresh data arrives)."""
    out = []
    if last_ok_scrape is None or now - last_ok_scrape > timedelta(hours=STALE_HOURS):
        since = "never" if last_ok_scrape is None else f"{last_ok_scrape:%Y-%m-%d %H:%M} UTC"
        out.append(alert("pipeline", f"stale|{since}",
                         f"🚨 No fresh data for more than {STALE_HOURS} h (last good page: {since})",
                         now, "error"))
    if run is not None and expected_pages:
        ok = run["pages_ok"]
        if ok / expected_pages < MIN_PAGE_COVERAGE:
            out.append(alert("pipeline", f"coverage|{today}",
                             f"🚨 Only {ok} of {expected_pages} pages scraped on {today} "
                             f"({run.get('pages_refused', 0)} refused)", now, "error"))
    if job_failed:
        out.append(alert("pipeline", f"job|{today}",
                         f"🚨 The daily job failed on {today}. See data/logs on the PC.", now, "error"))
    return out
