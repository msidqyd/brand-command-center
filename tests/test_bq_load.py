from datetime import date

import pytest

from loader import bq_load
from scraper.common import write_jsonl


def test_check_rows_rejects_unknown_column_and_wrong_date():
    d = date(2026, 12, 3)
    with pytest.raises(ValueError, match="unknown columns"):
        bq_load.check_rows("raw_reviews", [{"scrape_date": "2026-12-03", "username": "x"}], d)
    with pytest.raises(ValueError, match="scrape_date"):
        bq_load.check_rows("raw_reviews", [{"scrape_date": "2026-12-02"}], d)


class FakeLoader:
    """Stands in for BigQuery: remembers partitions the way WRITE_TRUNCATE would."""
    def __init__(self):
        self.partitions = {}

    def ensure_table(self, table):
        pass

    def replace_partition(self, table, path, day):
        rows = path.read_text(encoding="utf-8").splitlines()
        self.partitions[(table, day)] = rows          # replace, never append
        return len(rows)


def test_loading_same_day_twice_is_idempotent(tmp_path, monkeypatch):
    monkeypatch.setattr(bq_load, "DATA_DIR", tmp_path)
    d = date(2026, 12, 3)
    rows = [{"scrape_date": d.isoformat(), "product_key": "p", "review_id": str(i)} for i in range(3)]
    write_jsonl(rows, tmp_path / d.isoformat() / "raw_reviews.jsonl")
    fake = FakeLoader()
    assert bq_load.load_day(d, fake) == {"raw_reviews": 3}
    assert bq_load.load_day(d, fake) == {"raw_reviews": 3}
    assert len(fake.partitions[("raw_reviews", d)]) == 3


def test_dry_run_skips_missing_files(tmp_path, monkeypatch):
    monkeypatch.setattr(bq_load, "DATA_DIR", tmp_path)
    assert bq_load.load_day(date(2026, 12, 3), None) == {}
