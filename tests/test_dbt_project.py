"""Checks on the dbt project files that need no BigQuery connection."""
import re
from pathlib import Path

import yaml

from scraper.common import load_targets

DBT = Path(__file__).resolve().parent.parent / "dbt"


def _dbt_vars():
    return yaml.safe_load((DBT / "dbt_project.yml").read_text(encoding="utf-8"))["vars"]


def test_brand_keywords_match_targets():
    # the "no brand names in mart" test uses this list; it must cover every tracked brand
    cfg = load_targets()
    expected = sorted(k for c in cfg["competitors"] for k in c["brand_keywords"])
    assert sorted(_dbt_vars()["brand_keywords"]) == expected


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
