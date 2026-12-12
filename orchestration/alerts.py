"""The last step of daily_run: alerts (Gmail or Telegram), published as mart.alerts."""
# No "from __future__ import annotations" here: Dagster reads the type hints at runtime.

from dagster import AssetExecutionContext, AssetKey, MaterializeResult, asset

from alerts import telegram


@asset(
    key=AssetKey(["mart", "alerts"]), group_name="mart", compute_kind="python",
    deps=[AssetKey(["mart", "price_watch"]), AssetKey(["silver", "search_rank_daily"]),
          AssetKey(["silver", "product_daily"]), AssetKey(["local", "pipeline_runs"])],
    description="New alerts are sent once; the full history is republished to mart.alerts.",
)
def alerts_table(context: AssetExecutionContext) -> MaterializeResult:
    result = telegram.run_alerts(telegram.open_warehouse(), telegram.default_sender())
    if not result["ok"]:
        raise RuntimeError("alerts step failed (see the log); unsent alerts are retried next run")
    context.log.info("alerts: %s new, %s sent", result["new"], result["sent"])
    return MaterializeResult(metadata={k: result[k] for k in ("found", "new", "sent")})
