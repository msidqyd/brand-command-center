"""dbt models as Dagster assets (dagster-dbt).

Every dbt model becomes an asset named after its layer, e.g. silver/products, mart/price_watch.
dbt's sources (bronze/raw_...) have the same keys as the Python load assets in ingest.py, so the
graph connects: bronze/raw_product_snapshots -> silver/product_daily -> mart/price_watch.
dbt tests show up as asset checks on the models they test.
"""

import json
import os
import sys
from pathlib import Path
from typing import Any, Mapping, Optional

from dagster import AssetExecutionContext, AssetKey, MaterializeResult, asset
from dagster_dbt import DagsterDbtTranslator, DbtCliResource, DbtProject, dbt_assets

from scraper.common import load_targets

DBT_DIR = Path(__file__).resolve().parent.parent / "dbt"
# dbt.exe sits next to python.exe in the venv. Task Scheduler does not "activate" the venv,
# so put that folder on PATH ourselves, or Dagster cannot find dbt.
_SCRIPTS = str(Path(sys.executable).parent)
if _SCRIPTS not in os.environ.get("PATH", "").split(os.pathsep):
    os.environ["PATH"] = _SCRIPTS + os.pathsep + os.environ.get("PATH", "")
LAYERS = ("silver", "mart")

dbt_project = DbtProject(project_dir=DBT_DIR, profiles_dir=DBT_DIR)
# dbt needs a manifest (dbt's map of all models) before Dagster can list the assets.
# `dagster dev` rebuilds it automatically; the scheduled run sets BCC_DBT_PARSE=1 so model
# edits are always picked up; and if it is missing (fresh clone, CI) we build it here.
if os.environ.get("BCC_DBT_PARSE") == "1" or not dbt_project.manifest_path.exists():
    dbt_project.preparer.prepare(dbt_project)
else:
    dbt_project.prepare_if_dev()


def dbt_vars() -> dict[str, list[str]]:
    """Real brand words for the dbt test assert_mart_has_no_brand_names.

    They come from the git-ignored config/targets.local.yaml at run time, so the repo only holds
    placeholders (dbt_project.yml) and the test still checks the real names in BigQuery.
    """
    return {"brand_keywords": sorted(k for c in load_targets()["competitors"] for k in c["brand_keywords"])}


def layer_of(props: Mapping[str, Any]) -> Optional[str]:
    """'silver' or 'mart' from the model's folder (models/silver/..., models/mart/...)."""
    fqn = props.get("fqn") or []
    return fqn[1] if len(fqn) > 2 and fqn[1] in LAYERS else None


class LayeredTranslator(DagsterDbtTranslator):
    """Names dbt models <layer>/<model> and groups them by layer in the UI."""

    def get_asset_key(self, dbt_resource_props: Mapping[str, Any]) -> AssetKey:
        layer = layer_of(dbt_resource_props)
        if dbt_resource_props["resource_type"] == "model" and layer:
            return AssetKey([layer, dbt_resource_props["name"]])
        return super().get_asset_key(dbt_resource_props)   # sources -> bronze/<table>

    def get_group_name(self, dbt_resource_props: Mapping[str, Any]) -> Optional[str]:
        return layer_of(dbt_resource_props) or super().get_group_name(dbt_resource_props)


@dbt_assets(manifest=dbt_project.manifest_path, project=dbt_project,
            dagster_dbt_translator=LayeredTranslator())
def dbt_models(context: AssetExecutionContext, dbt: DbtCliResource):
    """`dbt build` = build every model and run its tests, in dependency order."""
    yield from dbt.cli(["build", "--vars", json.dumps(dbt_vars())], context=context).stream()


# The bronze tables `dbt source freshness` checks. It must run AFTER today's rows are loaded,
# or it measures yesterday's run. bronze/pipeline_runs is not read by any dbt model, so
# dbt_models does not wait for it; this separate step waits for it explicitly.
FRESHNESS_SOURCES = ("pipeline_runs", "raw_product_snapshots")


@asset(key=AssetKey(["checks", "source_freshness"]), group_name="checks", compute_kind="dbt",
       deps=[AssetKey(["bronze", t]) for t in FRESHNESS_SOURCES],
       description="`dbt source freshness` after today's bronze load: fails the run if no run "
                   "finished, or no product page parsed OK, in the last 26 h.")
def source_freshness(context: AssetExecutionContext, dbt: DbtCliResource) -> MaterializeResult:
    dbt.cli(["source", "freshness"], manifest=dbt_project.manifest_path).wait()
    return MaterializeResult(metadata={"sources": ", ".join(f"bronze.{t}" for t in FRESHNESS_SOURCES)})
