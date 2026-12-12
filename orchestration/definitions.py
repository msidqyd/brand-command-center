"""Everything Dagster needs to know: assets, resources and the one daily job.

    dagster dev -m orchestration.definitions                          # web UI at http://127.0.0.1:3000
    dagster job execute -m orchestration.definitions -j daily_run     # what Task Scheduler runs
    python run.py                                                     # the same job, one command

The job runs in ONE process (in_process_executor): the scrape steps share one browser window,
and nothing runs in parallel against Tokopedia or BigQuery. There is no Dagster schedule or
daemon: Windows Task Scheduler starts the job at 01:00 WIB (scripts/run_daily_local.ps1),
because a sleeping laptop cannot keep a daemon running.
"""
from __future__ import annotations

from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")   # GCP_PROJECT_ID etc., before dbt starts

from dagster import AssetSelection, Definitions, define_asset_job, in_process_executor  # noqa: E402
from dagster_dbt import DbtCliResource  # noqa: E402

from orchestration.alerts import alerts_table  # noqa: E402
from orchestration.dbt import dbt_models, dbt_project, source_freshness  # noqa: E402
from orchestration.ingest import (RunDate, bronze_assets, local_assets, scrape_complete,  # noqa: E402
                                  warehouse_from_env)
from orchestration.quality import product_quality  # noqa: E402

daily_run = define_asset_job(
    "daily_run",
    selection=AssetSelection.all(),
    executor_def=in_process_executor,
    description="Scrape -> local files -> validate + selector repair -> BigQuery bronze -> dbt silver + "
                "mart (build, tests) -> alerts (mart.alerts); dbt source freshness once bronze is loaded.",
)

defs = Definitions(
    assets=[*local_assets, product_quality, *bronze_assets, dbt_models, source_freshness, alerts_table],
    asset_checks=[scrape_complete],
    jobs=[daily_run],
    resources={
        "run_date": RunDate(),
        "warehouse": warehouse_from_env(),
        "dbt": DbtCliResource(project_dir=dbt_project),
    },
)
