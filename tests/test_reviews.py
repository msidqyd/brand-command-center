from datetime import date

import pytest

from scraper.reviews import est_review_date, parse_reviews, review_id, review_rows

D = date(2026, 12, 3)


@pytest.mark.parametrize("name, count", [("product_01.html", 1), ("product_02.html", 2),
                                         ("product_03.html", 10), ("product_05.html", 0),
                                         ("product_06.html", 9)])
def test_review_counts(name, count, fixture_html):
    assert len(parse_reviews(fixture_html(name))) == count


def test_review_fields(fixture_html):
    first = parse_reviews(fixture_html("product_03.html"))[0]
    assert first["stars"] == 5
    assert first["variant"] == "VITAMIN C"
    assert first["date_text"] == "5 bulan lalu"
    assert first["review_text"].startswith("packagingnya rapih")
    assert set(first) == {"stars", "review_text", "variant", "date_text"}   # no reviewer data


def test_all_stars_in_range(fixture_html):
    for name in ("product_03.html", "product_04.html", "product_07.html"):
        assert all(1 <= r["stars"] <= 5 for r in parse_reviews(fixture_html(name)))


@pytest.mark.parametrize("text, expected", [
    ("5 bulan lalu", date(2026, 7, 6)), ("Lebih dari 1 tahun lalu", date(2025, 12, 3)),
    ("3 hari lalu", date(2026, 11, 30)), ("2 minggu lalu", date(2026, 11, 19)),
    ("10 jam lalu", D), ("Hari ini", D), ("Kemarin", date(2026, 12, 2)), ("???", None), (None, None),
])
def test_est_review_date(text, expected):
    assert est_review_date(text, D) == expected


def test_review_id_is_stable_across_days():
    r = {"stars": 5, "variant": "A", "review_text": "bagus", "date_text": "1 hari lalu"}
    later = {**r, "date_text": "2 hari lalu"}
    assert review_id("p", r) == review_id("p", later) != review_id("q", r)


def test_review_rows(fixture_html):
    snap = {"product_key": "competitor-b-product-1", "competitor_label": "Competitor B",
            "html": fixture_html("product_03.html")}
    rows = review_rows(snap, D)
    assert len(rows) == 10 and [r["position"] for r in rows] == list(range(1, 11))
    assert len({r["review_id"] for r in rows}) == 10
