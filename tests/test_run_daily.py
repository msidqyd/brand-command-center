from datetime import date, datetime, timezone

from loader import bq_load
from scraper import common
from scripts import run_daily

D = date(2026, 12, 9)
T0 = datetime(2026, 12, 9, 18, 0, tzinfo=timezone.utc)
T1 = datetime(2026, 12, 9, 18, 9, 30, tzinfo=timezone.utc)


def _write(tmp_path, table, rows):
    common.write_jsonl(rows, tmp_path / D.isoformat() / f"{table}.jsonl")


def test_summary_counts_pages(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "DATA_DIR", tmp_path)
    _write(tmp_path, "raw_product_snapshots", [{"status": "ok"}] * 9 + [{"status": "NO_PRICE"}])
    # search rows: one row per result card, so a term appears many times
    _write(tmp_path, "raw_search_results",
           [{"search_term": "a", "status": "ok"}] * 30 + [{"search_term": "b", "status": "ERROR"}]
           + [{"search_term": "c", "status": "BLOCKED"}])
    _write(tmp_path, "raw_reviews", [{}] * 42)
    s = run_daily.summarize_run(D, "r1", T0, T1, failed_steps=[])
    assert (s["pages_attempted"], s["pages_ok"], s["pages_refused"], s["pages_error"]) == (13, 10, 1, 2)
    assert (s["products_ok"], s["search_terms_attempted"], s["search_terms_ok"]) == (9, 3, 1)
    assert s["review_rows"] == 42 and s["own_sales_rows"] == 0
    assert s["duration_s"] == 570.0 and s["machine"] == "local" and s["status"] == "partial"
    bq_load.check_rows("pipeline_runs", [s], D)          # matches the BigQuery schema


def test_summary_status(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "DATA_DIR", tmp_path)
    _write(tmp_path, "raw_product_snapshots", [{"status": "ok"}])
    assert run_daily.summarize_run(D, "r", T0, T1, [])["status"] == "ok"
    assert run_daily.summarize_run(D, "r", T0, T1, ["reviews"])["status"] == "partial"
    _write(tmp_path, "raw_product_snapshots", [{"status": "ERROR"}])
    assert run_daily.summarize_run(D, "r", T0, T1, [])["status"] == "failed"
