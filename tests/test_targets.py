import pytest

from scraper.common import ROOT, TARGETS_EXAMPLE, TARGETS_FILE, load_targets

LABELS = [f"Competitor {x}" for x in "ABCDE"]


def _check(cfg, n_products=None):
    brands = {c["brand"] for c in cfg["competitors"]}
    assert [c["label"] for c in cfg["competitors"]] == LABELS
    keys = [p["product_key"] for p in cfg["products"]]
    assert len(keys) == len(set(keys))
    if n_products is not None:
        assert len(keys) == n_products
    assert all(p["brand"] in brands for p in cfg["products"])
    assert all(p["url"].startswith("https://www.tokopedia.com/") for p in cfg["products"])
    assert len(cfg["products"]) <= 150 and len(cfg["search_terms"]) <= 10


def test_example_targets_are_consistent_and_have_no_real_brands():
    cfg = load_targets(TARGETS_EXAMPLE)
    _check(cfg)
    assert all(c["brand"].startswith("Brand ") for c in cfg["competitors"])
    assert all("example-shop" in p["url"] for p in cfg["products"])


def test_test_copy_is_consistent():
    _check(load_targets())                     # conftest points this at tests/fixtures/targets.test.yaml


@pytest.mark.skipif(not TARGETS_FILE.exists(), reason="real targets file only exists on the home PC")
def test_local_targets_are_consistent():
    _check(load_targets(TARGETS_FILE), n_products=10)


def test_missing_targets_file_says_how_to_fix(tmp_path):
    with pytest.raises(FileNotFoundError, match="targets.example.yaml"):
        load_targets(tmp_path / "targets.local.yaml")


def test_real_targets_file_is_git_ignored():
    ignored = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "config/targets.local.yaml" in ignored and "spike/urls.txt" in ignored
