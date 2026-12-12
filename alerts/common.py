"""Shared pieces for alerts and review themes: HTTP, BigQuery, local history, brand-name guard.

Why history lives in local files: BigQuery is the free sandbox (no DML, tables expire after
60 days) and dbt rebuilds its tables from scratch. So Python keeps the full history in
data/<folder>/<name>.jsonl on this PC and republishes the WHOLE table to `mart` with a free
load job. Losing the BigQuery table therefore never causes an alert to be sent twice.
"""
from __future__ import annotations

import json
import logging
import os
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Optional

from scraper import common
from scraper.common import load_targets, read_jsonl, write_jsonl

log = logging.getLogger(__name__)


class ApiError(RuntimeError):
    """An HTTP API call failed. The message never contains the URL or any key."""


def post_json(url: str, body: dict[str, Any], headers: Optional[dict[str, str]] = None,
              timeout: float = 60) -> dict[str, Any]:
    """POST JSON, return JSON. Standard library only. Errors are re-raised WITHOUT the URL,
    because the Telegram URL contains the bot token."""
    request = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST",
                                     headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        raise ApiError(f"HTTP {exc.code}: {detail}") from None
    except (urllib.error.URLError, TimeoutError, ConnectionError, ValueError) as exc:
        raise ApiError(f"{type(exc).__name__}: {getattr(exc, 'reason', 'bad response')}") from None


# ---------------------------------------------------------------- brand-name guard
def brand_keywords() -> list[str]:
    return [k for c in load_targets()["competitors"] for k in c["brand_keywords"]]


def mentions_brand(text: str) -> bool:
    low = text.lower()
    return any(k in low for k in brand_keywords())


def scrub_brands(text: str) -> str:
    return re.sub("|".join(map(re.escape, brand_keywords())), "brand", text, flags=re.I)


# ---------------------------------------------------------------- local history
def history_path(folder: str, name: str) -> Path:
    return common.DATA_DIR.parent / folder / f"{name}.jsonl"


def read_history(folder: str, name: str) -> list[dict[str, Any]]:
    return read_jsonl(history_path(folder, name))


def write_history(folder: str, name: str, rows: list[dict[str, Any]]) -> None:
    """Write to a temporary file first, so a crash cannot leave a half-written history."""
    path = history_path(folder, name)
    tmp = path.with_suffix(".tmp")
    write_jsonl(rows, tmp)
    tmp.replace(path)


# ---------------------------------------------------------------- BigQuery
class Warehouse:
    """Read dbt tables and republish Python-owned `mart` tables. SELECT + load jobs only."""

    def __init__(self, project: Optional[str] = None, location: Optional[str] = None) -> None:
        from google.cloud import bigquery  # imported here so tests need no credentials

        self.bq = bigquery
        self.project = project or os.environ["GCP_PROJECT_ID"]
        self.location = location or os.environ.get("BQ_LOCATION", "US")
        self.client = bigquery.Client(project=self.project, location=self.location)

    def query(self, sql: str) -> list[dict[str, Any]]:
        """`{p}` in the SQL is replaced with the project id."""
        job = self.client.query(sql.replace("{p}", self.project))
        return [dict(row) for row in job.result()]

    def replace_table(self, table: str, rows: list[dict[str, Any]], schema: list[tuple[str, str]]) -> None:
        """Replace all of `table` (e.g. "mart.alerts") with `rows`."""
        target = f"{self.project}.{table}"
        fields = [self.bq.SchemaField(c, t) for c, t in schema]
        if not rows:
            self.client.create_table(self.bq.Table(target, schema=fields), exists_ok=True)
            return
        config = self.bq.LoadJobConfig(schema=fields,
                                       write_disposition=self.bq.WriteDisposition.WRITE_TRUNCATE)
        self.client.load_table_from_json(rows, target, job_config=config).result()
