from datetime import date

from scraper.search_rank import match_competitor, parse_search, search_rows

# search_sunscreen.html is a real saved results page, so matching it needs the real brand words of
# the three competitors that appear on it (labels as in the git-ignored targets.local.yaml).
COMPETITORS = [{"label": "Competitor C", "brand": "Brand C", "brand_keywords": ["azarine"]},
               {"label": "Competitor D", "brand": "Brand D", "brand_keywords": ["originote"]},
               {"label": "Competitor E", "brand": "Brand E", "brand_keywords": ["npure"]}]
TARGETS = {"competitors": COMPETITORS, "products": [], "search_terms": ["sunscreen"]}


def test_parse_search_cards(fixture_html):
    results = parse_search(fixture_html("search_sunscreen.html"))
    assert len(results) == 30
    assert [r["position"] for r in results] == list(range(1, 31))
    first = results[0]
    assert first["title"] == "Scora Bright Me Up Sunscreen SPF40 30ml"
    assert (first["price"], first["original_price"], first["discount_pct"]) == (12275, 47900, 74)
    assert (first["rating"], first["sold_total"]) == (5.0, 500)
    assert first["shop_name"] == "Watsons Indonesia Official Store" and first["shop_city"] == "Kab. Tangerang"
    assert first["shop_slug"] == "watsons-indonesia-official-store"
    assert "?" not in first["product_url"]
    assert all(r["price"] and r["price"] > 0 for r in results)


def test_competitor_positions(fixture_html):
    rows = search_rows("sunscreen", fixture_html("search_sunscreen.html"), TARGETS, date(2026, 12, 3))
    hits = [(r["position"], r["competitor_label"]) for r in rows if r["competitor_label"]]
    assert hits == [(4, "Competitor C"), (17, "Competitor D"), (30, "Competitor C")]
    assert sum(r["html"] is not None for r in rows) == 1       # raw page stored once


def test_failed_search_keeps_one_row():
    rows = search_rows("serum", "", TARGETS, date(2026, 12, 3), status="ERROR", error="timeout")
    assert len(rows) == 1 and rows[0]["status"] == "ERROR" and rows[0]["result_count"] == 0


def test_match_competitor_keywords():
    comps = COMPETITORS
    assert match_competitor({"title": "NPURE Sunscreen Cica"}, comps)["label"] == "Competitor E"
    assert match_competitor({"title": "Scora Sunscreen", "shop_name": "SCORA"}, comps) is None
