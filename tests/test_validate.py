import json
from datetime import date

import pytest

from quality import validate
from quality.validate import FALLBACK, MISSING, OUT_OF_RANGE, PRICE_JUMP, check_rows, previous_prices
from scraper import common, selectors as sel
from scraper.products import parse_product
from tests.conftest import FIXTURES

DAY = date(2026, 12, 12)
REQUIRED = ["product_name", "price", "sold_total", "rating"]


def bronze_rows():
    return [json.loads(line) for line in (FIXTURES / "bronze_2026-12-12_products.jsonl").open(encoding="utf-8")]


def broken(field="price", css='[data-testid="lblPDPPriceRenamed"]'):
    return sel.with_product_css(sel.load_selectors(), {field: [css]})


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "DATA_DIR", tmp_path)
    return tmp_path


def kinds(issues):
    return {(i.field, i.kind) for i in issues}


def test_saved_bronze_pages_are_valid(sandbox):
    results = check_rows(bronze_rows(), DAY, prev={})
    assert len(results) == 3 and all(not issues for _, issues in results.values())


def test_broken_selector_shows_as_fallback_but_value_is_kept():
    parsed = parse_product(bronze_rows()[0]["html"], broken())
    assert parsed["price"] == 83000 and parsed["field_methods"]["price"] == "text"
    assert parsed["parse_method"] == "text"
    assert kinds(validate.validate_parsed("k", parsed, REQUIRED, None)) == {("price", FALLBACK)}


def test_missing_required_field():
    parsed = parse_product(bronze_rows()[0]["html"], broken("product_name"))
    assert ("product_name", MISSING) in kinds(validate.validate_parsed("k", parsed, REQUIRED, None))


def test_price_out_of_range_and_jump():
    base = {"product_name": "x", "sold_total": 1, "rating": 4.9, "field_methods": {}}
    assert kinds(validate.validate_parsed("k", {**base, "price": 500}, REQUIRED, None)) == {("price", OUT_OF_RANGE)}
    assert kinds(validate.validate_parsed("k", {**base, "price": 9_000_000}, REQUIRED, None)) == {("price", OUT_OF_RANGE)}
    assert kinds(validate.validate_parsed("k", {**base, "price": 160_000}, REQUIRED, 100_000)) == {("price", PRICE_JUMP)}
    assert kinds(validate.validate_parsed("k", {**base, "price": 49_000}, REQUIRED, 100_000)) == {("price", PRICE_JUMP)}
    assert not validate.validate_parsed("k", {**base, "price": 150_000}, REQUIRED, 100_000)   # exactly +50%


def test_previous_prices_skip_a_missing_day(sandbox):
    """11 Dec 2026 had no run: 12 Dec compares with 10 Dec."""
    common.write_jsonl([{"product_key": "a", "status": "ok", "price": 100},
                        {"product_key": "b", "status": "BLOCKED", "price": None}],
                       common.bronze_path("raw_product_snapshots", date(2026, 12, 10)))
    common.write_jsonl([{"product_key": "a", "status": "ok", "price": 90}],
                       common.bronze_path("raw_product_snapshots", date(2026, 12, 9)))
    assert previous_prices(DAY) == {"a": 100}


def test_pages_that_did_not_load_are_not_checked(sandbox):
    rows = bronze_rows()[:1] + [{"product_key": "x", "status": "BLOCKED", "html": ""}]
    assert list(check_rows(rows, DAY, prev={})) == [rows[0]["product_key"]]
