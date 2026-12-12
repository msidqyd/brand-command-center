"""run.py and the quality asset inside daily_run (no browser, no BigQuery, no AI)."""
from datetime import date

import pytest

pytest.importorskip("dagster")
pytest.importorskip("dagster_dbt")

from dagster import AssetKey, materialize  # noqa: E402

import run  # noqa: E402
from orchestration import ingest, quality  # noqa: E402
from repair import repair  # noqa: E402

D = date(2026, 12, 12)


def test_quality_step_sits_between_scrape_and_load():
    from orchestration.definitions import defs
    graph = defs.resolve_asset_graph()
    load_parents = graph.get(AssetKey(["bronze", "raw_product_snapshots"])).parent_keys
    assert quality.QUALITY_KEY in load_parents
    assert graph.get(quality.QUALITY_KEY).parent_keys == {AssetKey(["local", "raw_product_snapshots"])}
    from dagster._core.execution.api import create_execution_plan
    order = [s.key for s in create_execution_plan(defs.resolve_job_def("daily_run"))
             .get_steps_to_execute_in_topo_order()]
    assert order.index("quality__product_snapshots") < order.index("bronze__raw_product_snapshots")


def test_quality_step_never_fails_the_run(monkeypatch):
    def crash(*a, **kw):
        raise RuntimeError("bug in repair")

    monkeypatch.setattr(repair, "run_quality", crash)
    result = materialize([quality.product_quality], resources={"run_date": ingest.RunDate(scrape_date=D.isoformat())})
    assert result.success
    meta = result.asset_materializations_for_node("quality__product_snapshots")[0].metadata
    assert meta["status"].value == "error"


def test_no_scrape_selection_leaves_out_local_assets():
    from orchestration.definitions import defs
    keys = list(defs.resolve_asset_graph().get_all_asset_keys())
    picked = run.selection(keys, no_scrape=True)
    assert all(k.path[0] != "local" for k in picked)
    assert quality.QUALITY_KEY in picked and AssetKey(["mart", "alerts"]) in picked
    assert run.selection(keys, no_scrape=False) is None


def test_run_config_and_date_needs_no_scrape():
    assert run.run_config(D) == {"resources": {"run_date": {"config": {"scrape_date": "2026-12-12"}}}}
    assert run.run_config(None)["resources"]["run_date"]["config"]["scrape_date"] == ""
    with pytest.raises(SystemExit):
        run.main(["--date", "2026-12-12"])
