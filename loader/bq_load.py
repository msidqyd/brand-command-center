"""Load the day's bronze files (data/bronze/<date>/*.jsonl) into BigQuery dataset `bronze`.

Idempotent per scrape_date: every table is partitioned by `scrape_date`, and each load
REPLACES exactly one day's partition (load job with WRITE_TRUNCATE on `table$YYYYMMDD`).
Running the loader twice for the same day leaves one copy of that day, never two, and other
days are untouched. This uses free load jobs only, no DML (DELETE/MERGE), so it also works in
the BigQuery sandbox (no billing account).

Usage:
  python -m loader.bq_load                      # today (WIB)
  python -m loader.bq_load --date 2026-12-03
  python -m loader.bq_load --all-local          # every date folder under data/bronze (backfill)
  python -m loader.bq_load --dry-run            # check files against schemas, no BigQuery calls

Needs in .env (or GitHub secrets):  GCP_PROJECT_ID, BQ_LOCATION (optional),
GOOGLE_APPLICATION_CREDENTIALS = path to the service-account key file.
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import date
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

from scraper.common import DATA_DIR, read_jsonl, setup_logging, today_wib

log = logging.getLogger(__name__)
DATASET = "bronze"

# (column, BigQuery type). All columns NULLABLE: bronze keeps whatever the scraper saw.
SCHEMAS: dict[str, list[tuple[str, str]]] = {
    "raw_product_snapshots": [
        ("scrape_date", "DATE"), ("scraped_at", "TIMESTAMP"), ("platform", "STRING"),
        ("product_key", "STRING"), ("brand", "STRING"), ("competitor_label", "STRING"),
        ("url", "STRING"), ("final_url", "STRING"), ("status", "STRING"), ("http_status", "INT64"),
        ("attempts", "INT64"), ("error", "STRING"), ("parser_version", "STRING"),
        ("parse_method", "STRING"), ("product_name", "STRING"), ("shop_name", "STRING"),
        ("price", "INT64"), ("original_price", "INT64"), ("discount_pct", "INT64"),
        ("sold_text", "STRING"), ("sold_total", "INT64"), ("rating", "FLOAT64"),
        ("rating_count", "INT64"), ("review_count", "INT64"), ("stock", "INT64"),
        ("in_stock", "BOOL"), ("html", "STRING"),
    ],
    "raw_search_results": [
        ("scrape_date", "DATE"), ("scraped_at", "TIMESTAMP"), ("platform", "STRING"),
        ("search_term", "STRING"), ("status", "STRING"), ("error", "STRING"),
        ("parser_version", "STRING"), ("position", "INT64"), ("result_count", "INT64"),
        ("title", "STRING"), ("product_url", "STRING"), ("shop_slug", "STRING"),
        ("shop_name", "STRING"), ("shop_city", "STRING"), ("price", "INT64"),
        ("original_price", "INT64"), ("discount_pct", "INT64"), ("rating", "FLOAT64"),
        ("sold_text", "STRING"), ("sold_total", "INT64"), ("is_ad", "BOOL"),
        ("brand", "STRING"), ("competitor_label", "STRING"), ("html", "STRING"),
    ],
    "raw_reviews": [
        ("scrape_date", "DATE"), ("parsed_at", "TIMESTAMP"), ("platform", "STRING"),
        ("product_key", "STRING"), ("competitor_label", "STRING"), ("review_id", "STRING"),
        ("position", "INT64"), ("stars", "INT64"), ("review_text", "STRING"),
        ("variant", "STRING"), ("date_text", "STRING"), ("est_review_date", "DATE"),
        ("parser_version", "STRING"),
    ],
    "raw_own_sales": [
        ("scrape_date", "DATE"), ("order_id", "STRING"), ("order_line", "INT64"),
        ("order_created_at", "TIMESTAMP"), ("order_status", "STRING"), ("sku", "STRING"),
        ("product_name", "STRING"), ("quantity", "INT64"), ("unit_list_price", "INT64"),
        ("discount_pct", "INT64"), ("unit_paid_price", "INT64"), ("line_total", "INT64"),
        ("shipping_fee", "INT64"), ("payment_method", "STRING"), ("courier", "STRING"),
        ("shipping_province", "STRING"), ("brand", "STRING"), ("is_synthetic", "BOOL"),
    ],
    # One row per daily run (written by scripts/run_daily.py). Used later for freshness checks.
    "pipeline_runs": [
        ("scrape_date", "DATE"), ("run_id", "STRING"), ("run_started_at", "TIMESTAMP"),
        ("run_finished_at", "TIMESTAMP"), ("duration_s", "FLOAT64"), ("machine", "STRING"),
        ("pages_attempted", "INT64"), ("pages_ok", "INT64"), ("pages_refused", "INT64"),
        ("pages_error", "INT64"), ("products_attempted", "INT64"), ("products_ok", "INT64"),
        ("search_terms_attempted", "INT64"), ("search_terms_ok", "INT64"),
        ("review_rows", "INT64"), ("own_sales_rows", "INT64"), ("status", "STRING"),
        ("failed_steps", "STRING"),
    ],
}


def check_rows(table: str, rows: list[dict], day: date) -> None:
    """Fail early, before touching BigQuery, if a file does not match its table."""
    allowed = {c for c, _ in SCHEMAS[table]}
    for i, row in enumerate(rows):
        extra = set(row) - allowed
        if extra:
            raise ValueError(f"{table} row {i}: unknown columns {sorted(extra)}")
        if row.get("scrape_date") != day.isoformat():
            raise ValueError(f"{table} row {i}: scrape_date {row.get('scrape_date')} != folder date {day}")


def local_files(day: date) -> dict[str, Path]:
    """The bronze files that exist for this day. A missing file means 'not produced', not 'empty'."""
    folder = DATA_DIR / day.isoformat()
    return {t: folder / f"{t}.jsonl" for t in SCHEMAS if (folder / f"{t}.jsonl").exists()}


class BigQueryLoader:
    def __init__(self, project: str, location: str) -> None:
        from google.cloud import bigquery  # imported here so --dry-run and tests need no credentials

        self.bq = bigquery
        self.client = bigquery.Client(project=project, location=location)
        self.project, self.location = project, location

    def ensure_dataset(self) -> None:
        ds = self.bq.Dataset(f"{self.project}.{DATASET}")
        ds.location = self.location
        self.client.create_dataset(ds, exists_ok=True)

    def ensure_table(self, table: str) -> None:
        schema = [self.bq.SchemaField(c, t) for c, t in SCHEMAS[table]]
        tbl = self.bq.Table(f"{self.project}.{DATASET}.{table}", schema=schema)
        tbl.time_partitioning = self.bq.TimePartitioning(type_=self.bq.TimePartitioningType.DAY,
                                                         field="scrape_date")
        self.client.create_table(tbl, exists_ok=True)

    def replace_partition(self, table: str, path: Path, day: date) -> int:
        """Replace the whole `day` partition of `table` with the rows in `path`."""
        target = f"{self.project}.{DATASET}.{table}${day:%Y%m%d}"
        job_config = self.bq.LoadJobConfig(
            source_format=self.bq.SourceFormat.NEWLINE_DELIMITED_JSON,
            schema=[self.bq.SchemaField(c, t) for c, t in SCHEMAS[table]],
            write_disposition=self.bq.WriteDisposition.WRITE_TRUNCATE,
        )
        with path.open("rb") as fh:
            job = self.client.load_table_from_file(fh, target, job_config=job_config)
        job.result()  # waits; raises on error
        return job.output_rows or 0


def load_table(table: str, day: date, loader: Optional[BigQueryLoader]) -> Optional[int]:
    """Check and load one bronze file. Returns rows loaded, or None if there was nothing to load
    (file missing or empty: the BigQuery partition is then left unchanged). loader=None = dry run."""
    path = DATA_DIR / day.isoformat() / f"{table}.jsonl"
    if not path.exists():
        log.warning("%s %s: no local file, partition left unchanged", day, table)
        return None
    rows = read_jsonl(path)
    check_rows(table, rows, day)
    if not rows:
        log.warning("%s %s: file is empty, partition left unchanged", day, table)
        return None
    if loader is None:
        log.info("[dry run] %s %s: %d rows OK", day, table, len(rows))
        return len(rows)
    loader.ensure_table(table)
    n = loader.replace_partition(table, path, day)
    log.info("%s %s: partition replaced with %d rows", day, table, n)
    return n


def load_day(day: date, loader: Optional[BigQueryLoader]) -> dict[str, int]:
    """Check and load every bronze file of one day. loader=None means dry run."""
    loaded: dict[str, int] = {}
    for table in local_files(day):
        n = load_table(table, day, loader)
        if n is not None:
            loaded[table] = n
    return loaded


def main(argv: Optional[list[str]] = None) -> int:
    setup_logging()
    load_dotenv()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--date", help="YYYY-MM-DD (default: today WIB)")
    ap.add_argument("--all-local", action="store_true", help="load every date folder in data/bronze")
    ap.add_argument("--dry-run", action="store_true", help="validate files only")
    opts = ap.parse_args(argv)

    if opts.all_local:
        days = sorted(date.fromisoformat(p.name) for p in DATA_DIR.iterdir() if p.is_dir())
    else:
        days = [date.fromisoformat(opts.date) if opts.date else today_wib()]

    loader = None
    if not opts.dry_run:
        project = os.environ.get("GCP_PROJECT_ID")
        if not project:
            log.error("GCP_PROJECT_ID is not set (see .env.example)")
            return 2
        loader = BigQueryLoader(project, os.environ.get("BQ_LOCATION", "US"))
        loader.ensure_dataset()

    total = 0
    for day in days:
        total += sum(load_day(day, loader).values())
    if total == 0:
        log.error("nothing loaded for %s", ", ".join(map(str, days)))
        return 1
    log.info("done: %d rows across %d day(s)", total, len(days))
    return 0


if __name__ == "__main__":
    sys.exit(main())
