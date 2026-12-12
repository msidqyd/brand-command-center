"""Exit code for Task Scheduler after the Dagster job: 0 only if today's run summary says "ok".

    python -m orchestration.run_status [YYYY-MM-DD]

The Dagster run itself succeeds even when a few pages failed (so bronze and dbt still update
with what was collected). This turns a partial or failed scrape into "Last Run Result" = 1.
"""
from __future__ import annotations

import sys
from datetime import date
from typing import Optional

from scraper.common import bronze_path, read_jsonl, today_wib


def run_status(day: date) -> str:
    rows = read_jsonl(bronze_path("pipeline_runs", day))
    return rows[-1]["status"] if rows else "missing"


def main(argv: Optional[list[str]] = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    day = date.fromisoformat(argv[0]) if argv else today_wib()
    status = run_status(day)
    print(f"pipeline_runs {day}: {status}")
    return 0 if status == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
