"""Work out today's alerts, send the new ones (Gmail or Telegram), publish mart.alerts.

    python -m alerts.telegram                 # the daily step (also run by Dagster)
    python -m alerts.telegram --dry-run       # print what would be sent; sends and saves nothing
    python -m alerts.telegram --get-chat-id   # first-time setup: find your TELEGRAM_CHAT_ID
    python -m alerts.telegram --test          # send a test message

Needs in .env: GMAIL_ADDRESS + GMAIL_APP_PASSWORD (docs/SETUP.md "Gmail setup"), or
TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID. Gmail wins if both are set.
Without them, alerts are still saved and are sent on the first run after you add them
(only those from the last 3 days, so setup never floods you with old news).
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Optional

from dotenv import load_dotenv

from alerts import rules
from alerts.common import ApiError, Warehouse, mentions_brand, post_json, read_history, write_history
from alerts.mail import email_sender
from scraper import common
from scraper.common import bronze_path, load_targets, read_jsonl, setup_logging, utc_now

log = logging.getLogger("alerts")
RETRY_DAYS = 3                 # unsent alerts older than this are not sent any more
MAX_MESSAGE = 4000             # Telegram's limit is 4096 characters
TITLE = "Brand Command Center"
SCHEMA = [("alert_id", "STRING"), ("alert_type", "STRING"), ("severity", "STRING"),
          ("competitor_label", "STRING"), ("product_id", "STRING"), ("message", "STRING"),
          ("created_at", "TIMESTAMP"), ("sent_at", "TIMESTAMP")]

PRICE_SQL = """
select cast(scrape_date as string) as scrape_date, cast(prev_scrape_date as string) as prev_scrape_date,
       competitor_label, product_id, product_alias, price, prev_price, original_price,
       price_change_pct, new_promo_flag
from `{p}.mart.price_watch`
where scrape_date = (select max(scrape_date) from `{p}.mart.price_watch`)
order by product_alias"""
RANK_SQL = """
select cast(scrape_date as string) as scrape_date, search_term, competitor_label,
       best_position, results_on_page
from `{p}.silver.search_rank_daily`
where scrape_date >= (select date_sub(max(scrape_date), interval 7 day) from `{p}.silver.search_rank_daily`)"""
FRESH_SQL = "select max(scraped_at) as last_ok from `{p}.silver.product_daily`"

Sender = Callable[[str], None]


def telegram_sender() -> Optional[Sender]:
    """A function that sends one message, or None if Telegram is not configured."""
    token, chat_id = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        return None

    def send(text: str) -> None:
        post_json(f"https://api.telegram.org/bot{token}/sendMessage",
                  {"chat_id": chat_id, "text": text, "disable_web_page_preview": True})
    return send


def default_sender() -> Optional[Sender]:
    """Gmail if configured, else Telegram, else None."""
    return email_sender() or telegram_sender()


# ---------------------------------------------------------------- inputs
def local_last_ok() -> Optional[datetime]:
    """Newest good product page in the local files (used when BigQuery cannot be read)."""
    if not common.DATA_DIR.exists():
        return None
    for folder in sorted(common.DATA_DIR.iterdir(), reverse=True):
        times = [r["scraped_at"] for r in read_jsonl(folder / "raw_product_snapshots.jsonl")
                 if r.get("status") == "ok" and r.get("scraped_at")]
        if times:
            return datetime.fromisoformat(max(times))
    return None


def collect(warehouse: Any, now: datetime, today: date, job_failed: bool) -> tuple[list[dict], bool]:
    """All alerts that are true right now. Second value: False if BigQuery could not be read."""
    found: list[dict] = []
    bigquery_ok = True
    try:
        last_ok = warehouse.query(FRESH_SQL)[0]["last_ok"]
        found += rules.price_alerts(warehouse.query(PRICE_SQL), now)
        found += rules.rank_alerts(warehouse.query(RANK_SQL), now)
    except Exception:
        log.exception("could not read BigQuery; only pipeline alerts are checked")
        bigquery_ok = False
        last_ok = local_last_ok()
    cfg = load_targets()
    runs = read_jsonl(bronze_path("pipeline_runs", today))
    found += rules.pipeline_alerts(now, today, last_ok, runs[-1] if runs else None,
                                   len(cfg["products"]) + len(cfg["search_terms"]), job_failed)
    return found, bigquery_ok


# ---------------------------------------------------------------- send
def chunks(alerts: list[dict], title: str = TITLE) -> list[tuple[str, list[dict]]]:
    """Pack alerts into as few messages as fit: [(text, alerts in that text)]."""
    out: list[tuple[str, list[dict]]] = []
    text, group = title, []
    for a in alerts:
        line = a["message"][:MAX_MESSAGE - len(title) - 1]
        if group and len(text) + len(line) + 1 > MAX_MESSAGE:
            out.append((text, group))
            text, group = title, []
        text += "\n" + line
        group.append(a)
    if group:
        out.append((text, group))
    return out


def pending(history: list[dict], now: datetime) -> list[dict]:
    cutoff = now - timedelta(days=RETRY_DAYS)
    return [a for a in history if a["sent_at"] is None and a["alert_type"] != "weekly_summary"
            and datetime.fromisoformat(a["created_at"]) >= cutoff]


def merge_new(history: list[dict], found: list[dict]) -> list[dict]:
    """Add alerts whose id is new. Messages naming a real brand are refused (public output rule)."""
    known = {a["alert_id"] for a in history}
    new = []
    for a in found:
        if a["alert_id"] in known:
            continue
        if mentions_brand(a["message"]):
            log.error("alert dropped: message names a real brand (type %s)", a["alert_type"])
            continue
        known.add(a["alert_id"])
        new.append(a)
    return history + new


def run_alerts(warehouse: Any, sender: Optional[Sender], now: Optional[datetime] = None,
               job_failed: bool = False, dry_run: bool = False) -> dict[str, Any]:
    now = now or utc_now()
    today = now.astimezone(common.WIB).date()
    found, bigquery_ok = collect(warehouse, now, today, job_failed)
    before = read_history("alerts", "alerts")
    history = merge_new(before, found)
    result = {"found": len(found), "new": len(history) - len(before), "sent": 0,
              "ok": bigquery_ok, "messages": []}

    if dry_run:
        result["messages"] = [text for text, _ in chunks(pending(history, now))]
        return result

    write_history("alerts", "alerts", history)
    todo = pending(history, now)
    if todo and sender is None:
        log.warning("%d alert(s) waiting: no Gmail or Telegram settings in .env", len(todo))
    elif todo:
        for text, group in chunks(todo):
            try:
                sender(text)
            except ApiError as exc:
                log.error("send failed, will retry next run: %s", exc)
                result["ok"] = False
                break
            for a in group:
                a["sent_at"] = utc_now().isoformat()
            write_history("alerts", "alerts", history)       # saved after EVERY message
            result["sent"] += len(group)
    try:
        warehouse.replace_table("mart.alerts", history, SCHEMA)
    except Exception:
        log.exception("could not publish mart.alerts")
        result["ok"] = False
    log.info("alerts: %d true now, %d new, %d sent", result["found"], result["new"], result["sent"])
    return result


class NoWarehouse:
    """Stands in when BigQuery cannot even be opened, so pipeline alerts still go out."""

    def __init__(self, error: Exception) -> None:
        self.error = error

    def query(self, sql: str) -> list[dict]:
        raise self.error

    def replace_table(self, *args: Any) -> None:
        raise self.error


def open_warehouse() -> Any:
    try:
        return Warehouse()
    except Exception as exc:
        return NoWarehouse(exc)


def print_chat_ids() -> int:
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        log.error("put TELEGRAM_BOT_TOKEN in .env first")
        return 2
    updates = post_json(f"https://api.telegram.org/bot{token}/getUpdates", {}).get("result", [])
    chats = {u["message"]["chat"]["id"]: u["message"]["chat"].get("type") for u in updates if "message" in u}
    if not chats:
        log.error("no messages found: open your bot in Telegram, send it any message, run this again")
        return 1
    for chat_id, kind in chats.items():
        sys.stdout.write(f"TELEGRAM_CHAT_ID={chat_id}   ({kind} chat)\n")
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    setup_logging()
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")        # emoji on a Windows console
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--test", action="store_true")
    ap.add_argument("--get-chat-id", action="store_true")
    ap.add_argument("--job-exit-code", type=int, default=0, help="exit code of the Dagster job")
    opts = ap.parse_args(argv)
    try:
        if opts.get_chat_id:
            return print_chat_ids()
        if opts.test:
            sender = default_sender()
            if sender is None:
                log.error("set GMAIL_ADDRESS and GMAIL_APP_PASSWORD in .env first")
                return 2
            sender(f"{TITLE}: test message ✅")
            log.info("test message sent")
            return 0
        result = run_alerts(open_warehouse(), default_sender(),
                            job_failed=opts.job_exit_code != 0, dry_run=opts.dry_run)
    except ApiError as exc:
        log.error("%s", exc)
        return 1
    if opts.dry_run:
        sys.stdout.write("\n\n".join(result["messages"]) or "no alerts to send")
        sys.stdout.write("\n")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
