import csv
import re

import pytest

from scraper.common import PageResult, sanitize_html
from scraper.numbers import parse_count
from scraper.products import parse_product, snapshot_row
from tests.conftest import FIXTURES

EXPECTED = list(csv.DictReader((FIXTURES / "expected_products.csv").open(encoding="utf-8")))


@pytest.mark.parametrize("exp", EXPECTED, ids=[e["fixture"] for e in EXPECTED])
def test_fields_match_spike_report(exp, fixture_html):
    """Values checked by hand against page screenshots in Milestone 0."""
    got = parse_product(fixture_html(exp["fixture"]))
    assert got["parse_method"] == "testid"
    assert got["price"] == int(exp["price"])
    assert got["original_price"] == int(exp["original_price"])
    assert got["sold_total"] == parse_count(exp["sold_text"])
    assert got["rating"] == float(exp["rating"])
    # the page shows a rounded count ("45rb"); we read the exact one ("45079 rating") when present
    approx = parse_count(exp["rating_count_text"])
    assert abs(got["rating_count"] - approx) <= 0.01 * approx
    assert got["review_count"] is not None and got["review_count"] <= got["rating_count"]
    assert got["in_stock"] is True
    assert 0 < got["discount_pct"] < 100
    assert got["product_name"] and got["shop_name"]


def test_exact_counts_from_review_summary(fixture_html):
    got = parse_product(fixture_html("product_05.html"))   # "45079 rating • 3929 ulasan"
    assert (got["rating_count"], got["review_count"]) == (45079, 3929)


def test_text_fallback_when_labels_disappear(fixture_html):
    """If Tokopedia renames its data-testid labels, the spike's text patterns still work."""
    html = re.sub(r'data-testid="[^"]*"', "", fixture_html("product_03.html"))
    got = parse_product(html)
    assert got["parse_method"] == "text"
    assert (got["price"], got["original_price"], got["sold_total"], got["rating"]) == (83000, 171500, 10000, 4.9)


def test_unrelated_page_gives_no_price():
    assert parse_product("<html><body><p>Halaman tidak ditemukan</p></body></html>")["price"] is None


def test_snapshot_row_marks_missing_price():
    target = {"product_key": "k", "brand": "B", "url": "https://x"}
    res = PageResult("https://x", "https://x", "ok", 200, "<p>kosong</p>")
    from datetime import date
    row = snapshot_row(target, "Competitor A", date(2026, 12, 3), res)
    assert row["status"] == "NO_PRICE" and row["competitor_label"] == "Competitor A"


def test_sanitize_removes_scripts_images_and_names():
    html = ('<script>var a=1</script><style>p{}</style><img src="x.jpg"><svg><path d=""/></svg>'
            '<span class="name">R***i</span><p>Rp10.000</p>')
    out = sanitize_html(html)
    assert "script" not in out and "x.jpg" not in out and "R***i" not in out and "Rp10.000" in out
