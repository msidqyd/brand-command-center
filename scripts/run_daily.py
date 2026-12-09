"""The whole daily run in one command: scrape -> reviews -> own sales -> run summary -> load.

    python scripts/run_daily.py              # what Task Scheduler runs at 01:00 WIB
    python scripts/run_daily.py --no-load    # everything except BigQuery (for testing)

Why this runs on the home PC and not on GitHub: see README "Why scraping runs locally".

One browser window is opened and shared by the product and search scrapers. Each step is
isolated: if one fails, the others still run and the failure is recorded. At the end one row
is written to bronze.pipeline_runs (pages attempted / OK / refused / error, duration, machine),
then every bronze file of the day is loaded (each load replaces that day, so re-running is safe).
Exit code 0 = every step worked, 1 = something failed (Task Scheduler shows it as "Last Run Result").
"""
from __future__ import annotations

import argparse
import logging
import sys
import time
import uuid
from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from loader import bq_load  # noqa: E402
from scraper.common import (BrowserSession, bronze_path, load_targets, read_jsonl,  # noqa: E402
                            setup_logging, today_wib, utc_now, write_jsonl)
from scraper.products import scrape_products  # noqa: E402
from scraper.reviews import review_rows  # noqa: E402
from scraper.search_rank import scrape_search  # noqa: E402
from scripts.gen_own_sales import orders_for_day  # noqa: E402

log = logging.getLogger("run_daily")
MACHINE = "local"


def summarize_run(scrape_date: date, run_id: str, started: datetime, finished: datetime,
                  failed_steps: list[str]) -> dict[str, Any]:
    """Count what happened today from the bronze files. One page = one product or one search term."""
    products = read_jsonl(bronze_path("raw_product_snapshots", scrape_date))
    search = read_jsonl(bronze_path("raw_search_results", scrape_date))
    terms: dict[str, str] = {}
    for row in search:                       # one status per search term
        terms.setdefault(row["search_term"], row["status"])
    statuses = [p["status"] for p in products] + list(terms.values())
    ok = sum(s == "ok" for s in statuses)
    refused = sum(s == "BLOCKED" for s in statuses)
    status = "ok" if not failed_steps and ok == len(statuses) and statuses else "partial"
    if not ok:
        status = "failed"
    return {
        "scrape_date": scrape_date.isoformat(),
        "run_id": run_id,
        "run_started_at": started.isoformat(),
        "run_finished_at": finished.isoformat(),
        "duration_s": round((finished - started).total_seconds(), 1),
        "machine": MACHINE,
        "pages_attempted": len(statuses),
        "pages_ok": ok,
        "pages_refused": refused,
        "pages_error": len(statuses) - ok - refused,   # load errors, and pages with no price/results
        "products_attempted": len(products),
        "products_ok": sum(p["status"] == "ok" for p in products),
        "search_terms_attempted": len(terms),
        "search_terms_ok": sum(s == "ok" for s in terms.values()),
        "review_rows": len(read_jsonl(bronze_path("raw_reviews", scrape_date))),
        "own_sales_rows": len(read_jsonl(bronze_path("raw_own_sales", scrape_date))),
        "status": status,
        "failed_steps": ",".join(failed_steps) or None,
    }


def _step(name: str, failed: list[str], fn, *args) -> Any:
    """Run one step; log and remember a failure instead of stopping the whole run."""
    log.info("=== %s", name)
    try:
        return fn(*args)
    except Exception:
        log.exception("step %s failed", name)
        failed.append(name)
        return None


def run(scrape_date: date, load: bool = True) -> int:
    started, t0 = utc_now(), time.monotonic()
    run_id = f"{started:%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:6]}"
    cfg = load_targets()
    failed: list[str] = []

    def scrape() -> None:
        with BrowserSession() as session:
            prod = _step("products", failed, scrape_products, cfg, scrape_date, session)
            write_jsonl(prod or [], bronze_path("raw_product_snapshots", scrape_date))
            srch = _step("search", failed, scrape_search, cfg, scrape_date, session)
            write_jsonl(srch or [], bronze_path("raw_search_results", scrape_date))

    _step("browser", failed, scrape)

    def reviews() -> None:
        snaps = [s for s in read_jsonl(bronze_path("raw_product_snapshots", scrape_date)) if s["status"] == "ok"]
        write_jsonl([r for s in snaps for r in review_rows(s, scrape_date)], bronze_path("raw_reviews", scrape_date))

    _step("reviews", failed, reviews)
    _step("own_sales", failed, lambda: write_jsonl(orders_for_day(scrape_date), bronze_path("raw_own_sales", scrape_date)))

    summary = summarize_run(scrape_date, run_id, started, utc_now(), failed)
    write_jsonl([summary], bronze_path("pipeline_runs", scrape_date))
    log.info("run summary: %s", {k: v for k, v in summary.items() if k not in ("run_started_at", "run_finished_at")})

    if load:
        if _step("load", failed, bq_load.main, ["--date", scrape_date.isoformat()]) not in (0, None):
            failed.append("load")
    log.info("finished in %.0f s; failed steps: %s", time.monotonic() - t0, failed or "none")
    return 0 if not failed and summary["status"] == "ok" else 1


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no-load", action="store_true", help="skip the BigQuery load")
    ap.add_argument("--log-file", help="also write the log to this file (UTF-8)")
    opts = ap.parse_args(argv)
    setup_logging()
    if opts.log_file:
        handler = logging.FileHandler(opts.log_file, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        logging.getLogger().addHandler(handler)
    return run(today_wib(), load=not opts.no_load)


if __name__ == "__main__":
    sys.exit(main())
