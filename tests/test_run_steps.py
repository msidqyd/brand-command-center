"""The step functions shared by run_daily.py and the Dagster job, plus the per-table loader."""
from datetime import date

from loader import bq_load
from scraper import common
from scripts import run_daily
from tests.test_bq_load import FakeLoader

D = date(2026, 12, 9)


def test_write_own_sales_and_reviews(tmp_path, monkeypatch, fixture_html):
    monkeypatch.setattr(common, "DATA_DIR", tmp_path)
    assert run_daily.write_own_sales(D) > 0
    snap = {"status": "ok", "product_key": "p1", "competitor_label": "Competitor A",
            "html": fixture_html("product_01.html")}
    common.write_jsonl([snap, {**snap, "status": "ERROR"}], common.bronze_path("raw_product_snapshots", D))
    n = run_daily.write_reviews(D)
    rows = common.read_jsonl(common.bronze_path("raw_reviews", D))
    assert n == len(rows) and all(r["product_key"] == "p1" for r in rows)


def test_write_summary_writes_one_row(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "DATA_DIR", tmp_path)
    common.write_jsonl([{"status": "ok"}], common.bronze_path("raw_product_snapshots", D))
    started = common.utc_now()
    s = run_daily.write_summary(D, run_daily.new_run_id(started, "abcdef123"), started, ["search"])
    assert s["status"] == "partial" and s["failed_steps"] == "search" and s["run_id"].endswith("-abcdef")
    assert common.read_jsonl(common.bronze_path("pipeline_runs", D)) == [s]


def test_load_table(tmp_path, monkeypatch):
    monkeypatch.setattr(bq_load, "DATA_DIR", tmp_path)
    fake = FakeLoader()
    assert bq_load.load_table("raw_reviews", D, fake) is None                 # no file yet
    common.write_jsonl([], tmp_path / D.isoformat() / "raw_reviews.jsonl")
    assert bq_load.load_table("raw_reviews", D, fake) is None                 # empty file
    common.write_jsonl([{"scrape_date": D.isoformat(), "review_id": "r"}] * 2,
                       tmp_path / D.isoformat() / "raw_reviews.jsonl")
    assert bq_load.load_table("raw_reviews", D, None) == 2                    # dry run
    assert bq_load.load_table("raw_reviews", D, fake) == 2
    assert fake.partitions[("raw_reviews", D)]
