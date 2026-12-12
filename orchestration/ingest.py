"""Dagster assets for the Python half of the daily run: scrape -> local files -> bronze tables.

Asset graph (what the Dagster UI shows):

    local/raw_product_snapshots --+                     (one shared browser window for both)
    local/raw_search_results -----+--> local/raw_reviews
    local/raw_own_sales
    all four ----------------------> local/pipeline_runs
    local/<table> -----------------> bronze/<table>  -->  dbt silver models  -->  dbt mart models
    local/raw_product_snapshots --> quality/product_snapshots --> bronze/raw_product_snapshots
                                    (validate + selector repair, Milestone 4: orchestration/quality.py)

"local/..." = a JSONL file in data/bronze/<date>/ on this PC; "bronze/..." = the BigQuery table.
The bronze keys match the dbt source names (source 'bronze', table 'raw_...'), which is how
Dagster links the Python assets to the dbt models in one lineage graph.

The work itself is NOT rewritten here: every asset calls the same functions as
scripts/run_daily.py and loader/bq_load.py.

Failure handling copies run_daily.py: a failing scrape step is logged and recorded, the other
steps still run, and the day's pipeline_runs row says what failed. Each local asset returns the
list of steps that failed; local/pipeline_runs collects them into the run summary.
"""
# No "from __future__ import annotations" here: Dagster reads the type hints at runtime.

import os
from datetime import date, datetime, timezone
from typing import Optional

from dagster import (AssetCheckResult, AssetCheckSeverity, AssetExecutionContext, AssetIn,
                     AssetKey, AssetOut, ConfigurableResource, MaterializeResult, Output, asset,
                     asset_check, multi_asset)

from loader import bq_load
from scraper.common import bronze_path, load_targets, read_jsonl, today_wib, utc_now
from scripts import run_daily

TABLES = list(bq_load.SCHEMAS)          # raw_product_snapshots, ..., pipeline_runs


def local_key(table: str) -> AssetKey:
    return AssetKey(["local", table])


def bronze_key(table: str) -> AssetKey:
    return AssetKey(["bronze", table])


# ---------------------------------------------------------------- resources
class RunDate(ConfigurableResource):
    """Which scrape_date to process. Empty (the default) = today in Jakarta, which is what the
    01:00 WIB run wants. Set it in the Launchpad to re-load or re-build an earlier day; the
    scrape assets always scrape *now*, so only re-run the bronze and dbt assets for old days."""
    scrape_date: str = ""

    def day(self) -> date:
        return date.fromisoformat(self.scrape_date) if self.scrape_date else today_wib()


class BronzeWarehouse(ConfigurableResource):
    """Where bronze tables are loaded. Values come from .env (GCP_PROJECT_ID, BQ_LOCATION)."""
    project_id: str
    location: str = "US"

    def loader(self) -> bq_load.BigQueryLoader:
        loader = bq_load.BigQueryLoader(self.project_id, self.location)
        loader.ensure_dataset()
        return loader


def _rows(table: str, day: date) -> int:
    return len(read_jsonl(bronze_path(table, day)))


# ---------------------------------------------------------------- scrape (local files)
@multi_asset(
    outs={
        "raw_product_snapshots": AssetOut(key=local_key("raw_product_snapshots"), group_name="local",
                                          description="Product pages scraped today (JSONL on this PC)."),
        "raw_search_results": AssetOut(key=local_key("raw_search_results"), group_name="local",
                                       description="First page of each search term (JSONL on this PC)."),
    },
    compute_kind="playwright",
)
def scraped_pages(context: AssetExecutionContext, run_date: RunDate):
    """Opens ONE visible browser window and scrapes product pages, then search pages.
    Same code and rules as run_daily.py (5-15 s pauses, stop on refusal, no workarounds)."""
    day = run_date.day()
    failed: list[str] = []
    run_daily.scrape_pages(load_targets(), day, failed)
    products = read_jsonl(bronze_path("raw_product_snapshots", day))
    search = read_jsonl(bronze_path("raw_search_results", day))
    context.log.info("scrape %s: %d product rows, %d search rows, failed steps: %s",
                     day, len(products), len(search), failed or "none")
    yield Output([s for s in failed if s in ("browser", "products")], output_name="raw_product_snapshots",
                 metadata={"scrape_date": day.isoformat(), "rows": len(products),
                           "pages_ok": sum(p["status"] == "ok" for p in products)})
    yield Output([s for s in failed if s == "search"], output_name="raw_search_results",
                 metadata={"scrape_date": day.isoformat(), "rows": len(search),
                           "terms_ok": len({r["search_term"] for r in search if r["status"] == "ok"})})


def _run_step(name: str, fn, *args) -> list[str]:
    """Run one step the run_daily way: an error is logged and returned, not raised."""
    failed: list[str] = []
    run_daily._step(name, failed, fn, *args)
    return failed


@asset(key=local_key("raw_reviews"), group_name="local", deps=[local_key("raw_product_snapshots")],
       compute_kind="python", description="Reviews parsed from today's saved product pages.")
def raw_reviews_file(context: AssetExecutionContext, run_date: RunDate) -> Output[list[str]]:
    day = run_date.day()
    failed = _run_step("reviews", run_daily.write_reviews, day)
    return Output(failed, metadata={"scrape_date": day.isoformat(), "rows": _rows("raw_reviews", day)})


@asset(key=local_key("raw_own_sales"), group_name="local", compute_kind="python",
       description="Synthetic DemoSkin orders for the day (scripts/gen_own_sales.py).")
def raw_own_sales_file(context: AssetExecutionContext, run_date: RunDate) -> Output[list[str]]:
    day = run_date.day()
    failed = _run_step("own_sales", run_daily.write_own_sales, day)
    return Output(failed, metadata={"scrape_date": day.isoformat(), "rows": _rows("raw_own_sales", day)})


def _run_started_at(context: AssetExecutionContext) -> datetime:
    stats = context.instance.get_run_stats(context.run.run_id)
    if stats and stats.start_time:
        return datetime.fromtimestamp(stats.start_time, tz=timezone.utc)
    return utc_now()


@asset(
    key=local_key("pipeline_runs"), group_name="local", compute_kind="python",
    ins={
        "products": AssetIn(key=local_key("raw_product_snapshots")),
        "search": AssetIn(key=local_key("raw_search_results")),
        "reviews": AssetIn(key=local_key("raw_reviews")),
        "own_sales": AssetIn(key=local_key("raw_own_sales")),
    },
    description="One summary row for this run: pages attempted / ok / refused / error.",
)
def pipeline_runs_file(context: AssetExecutionContext, run_date: RunDate, products: list[str],
                       search: list[str], reviews: list[str], own_sales: list[str]) -> MaterializeResult:
    day = run_date.day()
    started = _run_started_at(context)
    run_id = run_daily.new_run_id(started, suffix=context.run.run_id.replace("-", ""))
    summary = run_daily.write_summary(day, run_id, started, products + search + reviews + own_sales)
    return MaterializeResult(metadata={
        "scrape_date": day.isoformat(), "status": summary["status"],
        "pages": f"{summary['pages_ok']}/{summary['pages_attempted']} ok, "
                 f"{summary['pages_refused']} refused, {summary['pages_error']} error",
        "failed_steps": summary["failed_steps"] or "none",
    })


@asset_check(asset=local_key("pipeline_runs"), description="Every page scraped OK and every step worked.")
def scrape_complete(run_date: RunDate) -> AssetCheckResult:
    """Shown in the UI next to pipeline_runs. Partial run = warning, nothing scraped = error.
    It does not stop the run: bronze and dbt still update with whatever was collected."""
    rows = read_jsonl(bronze_path("pipeline_runs", run_date.day()))
    status = rows[-1]["status"] if rows else "missing"
    return AssetCheckResult(
        passed=status == "ok",
        severity=AssetCheckSeverity.WARN if status == "partial" else AssetCheckSeverity.ERROR,
        metadata={"status": status, "failed_steps": (rows[-1].get("failed_steps") if rows else None) or "none"},
    )


# ---------------------------------------------------------------- load (BigQuery bronze)
# Product pages are validated (and repaired if a selector broke) before they are loaded:
# orchestration/quality.py. The key is spelled out here to avoid a circular import.
LOAD_AFTER = {"raw_product_snapshots": [AssetKey(["quality", "product_snapshots"])]}


def _bronze_asset(table: str):
    @asset(key=bronze_key(table), deps=[local_key(table), *LOAD_AFTER.get(table, [])], group_name="bronze",
           compute_kind="bigquery",
           description=f"BigQuery bronze.{table}: today's partition replaced with the local file "
                       f"(WRITE_TRUNCATE on {table}$YYYYMMDD, safe to re-run).")
    def _load(context: AssetExecutionContext, run_date: RunDate, warehouse: BronzeWarehouse) -> MaterializeResult:
        day = run_date.day()
        n: Optional[int] = bq_load.load_table(table, day, warehouse.loader())
        if n is None:
            context.log.warning("%s: nothing to load for %s, BigQuery partition left as it was", table, day)
        return MaterializeResult(metadata={"scrape_date": day.isoformat(), "rows_loaded": n or 0,
                                           "partition": f"{table}${day:%Y%m%d}"})
    return _load


bronze_assets = [_bronze_asset(t) for t in TABLES]
local_assets = [scraped_pages, raw_reviews_file, raw_own_sales_file, pipeline_runs_file]


def warehouse_from_env() -> BronzeWarehouse:
    return BronzeWarehouse(project_id=os.environ.get("GCP_PROJECT_ID", ""),
                           location=os.environ.get("BQ_LOCATION", "US"))
