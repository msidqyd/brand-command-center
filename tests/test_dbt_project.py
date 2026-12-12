"""Checks on the dbt project files that need no BigQuery connection."""
import re
from pathlib import Path

import yaml

from scraper.common import load_targets

DBT = Path(__file__).resolve().parent.parent / "dbt"


def _dbt_vars():
    return yaml.safe_load((DBT / "dbt_project.yml").read_text(encoding="utf-8"))["vars"]


def test_dbt_build_gets_brand_keywords_from_targets():
    # the "no brand names in mart" test gets the real words at run time, not from the repo
    from orchestration.dbt import dbt_vars
    cfg = load_targets()
    expected = sorted(k for c in cfg["competitors"] for k in c["brand_keywords"])
    assert dbt_vars()["brand_keywords"] == expected


def test_dbt_project_has_placeholder_keywords_only():
    words = _dbt_vars()["brand_keywords"]
    assert len(words) == 5 and all(w.startswith("brand-") for w in words)


def test_competitor_labels_match_targets():
    cfg = load_targets()
    assert _dbt_vars()["competitor_labels"] == [c["label"] for c in cfg["competitors"]]


def test_sources_match_bronze_tables():
    from loader.bq_load import SCHEMAS
    src = yaml.safe_load((DBT / "models" / "sources.yml").read_text(encoding="utf-8"))["sources"][0]
    assert src["schema"] == "bronze"
    assert sorted(t["name"] for t in src["tables"]) == sorted(SCHEMAS)


def test_mart_sql_never_selects_brand_columns():
    # mart models may only expose labels/aliases; brand, product_name, product_key, url stay in silver
    # (product_key may appear in a JOIN ... USING, which does not output it twice under a new name)
    banned = re.compile(r"(brand|product_name|product_key|shop_name|url)")
    for sql in (DBT / "models" / "mart").glob("*.sql"):
        for ln in sql.read_text(encoding="utf-8").lower().splitlines():
            code = ln.split("--")[0]
            if "join" in code:
                continue
            assert not banned.search(code), f"{sql.name}: {ln.strip()}"
