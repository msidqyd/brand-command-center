"""The Dagster job, without a browser or BigQuery: scraping and loading are replaced by fakes.
Skipped when Dagster is not installed."""
from datetime import date

import pytest

pytest.importorskip("dagster")
pytest.importorskip("dagster_dbt")

from dagster import AssetKey, materialize  # noqa: E402

from loader import bq_load  # noqa: E402
from orchestration import ingest, run_status  # noqa: E402
from scraper import common  # noqa: E402
from scripts import run_daily  # noqa: E402
from tests.test_bq_load import FakeLoader  # noqa: E402

D = date(2026, 12, 9)


class FakeWarehouse(ingest.BronzeWarehouse):
    def loader(self):
        return _FAKE


_FAKE = FakeLoader()


def _fake_scrape(cfg, scrape_date, failed, search_fails=False):
    rows = [{"scrape_date": scrape_date.isoformat(), "status": "ok", "product_key": "p1",
             "competitor_label": "Competitor A", "html": ""}]
    common.write_jsonl(rows, common.bronze_path("raw_product_snapshots", scrape_date))
    if search_fails:
        failed.append("search")
        common.write_jsonl([], common.bronze_path("raw_search_results", scrape_date))
    else:
        common.write_jsonl([{"scrape_date": scrape_date.isoformat(), "search_term": "t", "status": "ok"}],
                           common.bronze_path("raw_search_results", scrape_date))


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "DATA_DIR", tmp_path)
    monkeypatch.setattr(bq_load, "DATA_DIR", tmp_path)
    _FAKE.partitions.clear()
    return tmp_path


def _run(selection_assets):
    return materialize(
        selection_assets,
        resources={"run_date": ingest.RunDate(scrape_date=D.isoformat()),
                   "warehouse": FakeWarehouse(project_id="test")},
    )


def test_local_and_bronze_assets_end_to_end(sandbox, monkeypatch):
    monkeypatch.setattr(run_daily, "scrape_pages", _fake_scrape)
    result = _run([*ingest.local_assets, *ingest.bronze_assets, ingest.scrape_complete])
    assert result.success
    summary = common.read_jsonl(common.bronze_path("pipeline_runs", D))[0]
    assert summary["status"] == "ok" and summary["pages_attempted"] == 2
    loaded = {t for t, _ in _FAKE.partitions}
    assert {"raw_product_snapshots", "raw_search_results", "raw_own_sales", "pipeline_runs"} <= loaded
    checks = result.get_asset_check_evaluations()
    assert checks and all(c.passed for c in checks)
    assert run_status.main([D.isoformat()]) == 0


def test_failed_step_is_recorded_not_raised(sandbox, monkeypatch):
    monkeypatch.setattr(run_daily, "scrape_pages",
                        lambda cfg, d, failed: _fake_scrape(cfg, d, failed, search_fails=True))
    result = _run([*ingest.local_assets, ingest.scrape_complete])
    assert result.success                                   # the run goes on
    summary = common.read_jsonl(common.bronze_path("pipeline_runs", D))[0]
    assert summary["status"] == "partial" and summary["failed_steps"] == "search"
    assert not result.get_asset_check_evaluations()[0].passed
    assert run_status.main([D.isoformat()]) == 1


def test_run_status_missing(sandbox):
    assert run_status.run_status(D) == "missing"


def test_definitions_lineage():
    """bronze load assets feed the dbt models: scrape -> bronze -> silver -> mart in one graph."""
    from orchestration.definitions import defs
    graph = defs.resolve_asset_graph()
    keys = {k.to_user_string() for k in graph.get_all_asset_keys()}
    assert {"local/raw_product_snapshots", "bronze/raw_product_snapshots",
            "silver/product_daily", "mart/price_watch", "mart/brand_share_est", "mart/alerts"} <= keys
    parents = {k.to_user_string() for k in graph.get(AssetKey(["silver", "product_daily"])).parent_keys}
    assert parents == {"bronze/raw_product_snapshots"}
    assert AssetKey(["silver", "product_daily"]) in graph.get(AssetKey(["mart", "price_watch"])).parent_keys
    assert defs.resolve_job_def("daily_run") is not None


def test_freshness_waits_for_todays_bronze_load():
    """dbt source freshness must run after today's pipeline_runs row is in BigQuery.
    (12 Dec 2026: it ran before that load, measured the 10 Dec run and failed a healthy run.)"""
    from orchestration.definitions import defs
    graph = defs.resolve_asset_graph()
    parents = {k.to_user_string() for k in graph.get(AssetKey(["checks", "source_freshness"])).parent_keys}
    assert {"bronze/pipeline_runs", "bronze/raw_product_snapshots"} <= parents
    from dagster._core.execution.api import create_execution_plan
    plan = create_execution_plan(defs.resolve_job_def("daily_run"))
    order = [s.key for s in plan.get_steps_to_execute_in_topo_order()]
    assert order.index("bronze__pipeline_runs") < order.index("checks__source_freshness")
