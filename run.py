"""One command for the whole day: scrape -> validate -> repair -> load -> dbt -> alerts.

    python run.py                                  # the full daily run (opens a browser, ~6 minutes)
    python run.py --no-scrape --date 2026-12-12    # re-use that day's saved pages: no Tokopedia visit

How it fits with Dagster: run.py does not have its own copy of the pipeline. It runs the same Dagster
job `daily_run` that Task Scheduler runs (scripts/run_daily_local.ps1), in this process, and the run
shows up in the Dagster UI like any other. Milestone 4's validate + repair step is an asset inside
that job (orchestration/quality.py), so both ways of starting the day do exactly the same work.
After the job, like the .ps1, it checks today's run summary and, if the job failed, runs the alerts
step once more so a failure is still emailed.

--no-scrape leaves out the "local/..." assets (scrape, reviews, own sales, run summary) and uses the
files already in data/bronze/<date>/. Use it to re-run a day after fixing a selector by hand, or to
test the repair without breaking the one-scrape-per-day rule.

Exit code: 0 = job succeeded and the day's run summary says "ok"; 1 = anything else.
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import date
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
log = logging.getLogger("run")


def prepare_env() -> None:
    """The same settings scripts/dagster_env.ps1 + run_daily_local.ps1 set."""
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    home = Path(os.environ.setdefault("DAGSTER_HOME", str(Path.home() / "dagster_home" / "bcc")))
    home.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("BCC_DBT_PARSE", "1")       # re-read dbt models so edits are picked up
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")


def selection(all_keys: list[Any], no_scrape: bool) -> Optional[list[Any]]:
    """Asset keys to run: everything, or everything except the local/... (scrape) assets."""
    if not no_scrape:
        return None
    return [k for k in all_keys if k.path[0] != "local"]


def run_config(day: Optional[date]) -> dict[str, Any]:
    return {"resources": {"run_date": {"config": {"scrape_date": day.isoformat() if day else ""}}}}


def run(day: Optional[date], no_scrape: bool) -> int:
    from dagster import DagsterInstance

    from alerts import telegram
    from orchestration import run_status
    from orchestration.definitions import defs
    from scraper.common import today_wib

    job = defs.resolve_job_def("daily_run")
    keys = list(defs.resolve_asset_graph().get_all_asset_keys())
    picked = selection(keys, no_scrape)
    log.info("daily_run for %s: %s", day or "today", "saved pages only (no scrape)" if no_scrape else "full run")
    result = job.execute_in_process(instance=DagsterInstance.get(), run_config=run_config(day),
                                    asset_selection=picked, raise_on_error=False)
    log.info("Dagster run %s: %s", result.run_id, "success" if result.success else "FAILED")
    status = run_status.run_status(day or today_wib())
    log.info("pipeline_runs %s: %s", day or today_wib(), status)
    if not result.success:              # its alerts step may not have run: run it once more
        telegram.main(["--job-exit-code", "1"])
    return 0 if result.success and status == "ok" else 1


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no-scrape", action="store_true", help="use the saved pages of --date, do not scrape")
    ap.add_argument("--date", type=date.fromisoformat, help="scrape date to re-run (needs --no-scrape)")
    opts = ap.parse_args(argv)
    if opts.date and not opts.no_scrape:
        ap.error("--date only works with --no-scrape (a scrape always collects today's pages)")
    prepare_env()
    from scraper.common import setup_logging, utc_now

    setup_logging()
    log_dir = ROOT / "data" / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(log_dir / f"run_{utc_now():%Y%m%d_%H%M%S}Z.log", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.getLogger().addHandler(handler)
    return run(opts.date, opts.no_scrape)


if __name__ == "__main__":
    sys.exit(main())
