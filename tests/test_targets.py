from scraper.common import load_targets


def test_targets_config_is_consistent():
    cfg = load_targets()
    brands = {c["brand"] for c in cfg["competitors"]}
    labels = [c["label"] for c in cfg["competitors"]]
    assert labels == [f"Competitor {x}" for x in "ABCDE"]
    keys = [p["product_key"] for p in cfg["products"]]
    assert len(keys) == len(set(keys)) == 10
    assert all(p["brand"] in brands for p in cfg["products"])
    assert all(p["url"].startswith("https://www.tokopedia.com/") for p in cfg["products"])
    assert len(cfg["products"]) <= 150 and len(cfg["search_terms"]) <= 10
