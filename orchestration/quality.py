"""Milestone 4 step inside daily_run: validate today's product pages, repair selectors if needed.

    local/raw_product_snapshots -> quality/product_snapshots -> bronze/raw_product_snapshots

It runs after the scrape and before the BigQuery load, so a repaired day is what gets loaded.
It never fails the run: if the step itself crashes, the error is logged and the pages are loaded
exactly as scraped (the behaviour before Milestone 4).
"""
# No "from __future__ import annotations" here: Dagster reads the type hints at runtime.

from dagster import AssetExecutionContext, AssetKey, MaterializeResult, asset

from alerts.telegram import default_sender
from orchestration.ingest import RunDate, local_key
from repair import repair

QUALITY_KEY = AssetKey(["quality", "product_snapshots"])


@asset(key=QUALITY_KEY, group_name="quality", compute_kind="python",
       deps=[local_key("raw_product_snapshots")],
       description="Validate today's product pages; blocked -> email, no AI; layout changed -> AI "
                   "selector repair (checked, cached, emailed for approval). Rewrites the day's JSONL.")
def product_quality(context: AssetExecutionContext, run_date: RunDate) -> MaterializeResult:
    day = run_date.day()
    try:
        report = repair.run_quality(day, sender=default_sender())
    except Exception as exc:          # keep the old behaviour: load what was scraped
        context.log.exception("quality step crashed; loading pages as scraped")
        return MaterializeResult(metadata={"scrape_date": day.isoformat(), "status": "error",
                                           "error": f"{type(exc).__name__}: {exc}"[:300]})
    classes = list((report.get("pages_by_class") or {}).values())
    return MaterializeResult(metadata={
        "scrape_date": day.isoformat(), "status": report["status"],
        "pages": report["pages"], "layout_changed": classes.count("layout_changed"),
        "blocked": classes.count("blocked"), "suspect_values": len(report.get("suspect_values") or []),
        "ai_attempts": len([a for a in report.get("attempts", []) if a.get("source") != "cache"]),
        "fix_source": report.get("source") or "none",
    })
