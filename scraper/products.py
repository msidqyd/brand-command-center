"""Daily product snapshots: price, original price, sold count, rating, rating/review counts, stock.

How fields are found (Tokopedia has no JSON-LD structured data):
1. First choice: elements Tokopedia labels with a `data-testid`, e.g.
   data-testid="lblPDPDetailProductPrice" -> "Rp83.000".
2. Fallback: the labelled-text patterns proven in the Milestone 0 spike
   ("harga sebelum diskon Rp…", "Terjual 10 rb+", "bintang 4.9", "(835 rating)").
`parse_method` records which one was used, so a layout change shows up in the data.

Run:  python -m scraper.products            (writes data/bronze/<date>/raw_product_snapshots.jsonl)
"""
from __future__ import annotations

import argparse
import logging
import re
import sys
from datetime import date
from typing import Any, Optional

from scraper.common import (PLATFORM, BlockedError, BrowserSession, PageResult, bronze_path, load_targets,
                            setup_logging, today_wib, utc_now, write_jsonl)
from scraper.html_tree import Node, parse_html
from scraper.numbers import parse_count, parse_percent, parse_price, parse_rating

log = logging.getLogger(__name__)
PARSER_VERSION = "products-v1"

# Spike fallbacks (see spike/test_platform.py)
_ORIG_LABEL_RE = re.compile(r"sebelum diskon\s*(Rp\s?[\d.]{4,})", re.I)
_SOLD_LABEL_RE = re.compile(r"terjual\s+([\d.,]+\s*(?:rb|jt)?\+?)", re.I)
_RATING_LABEL_RE = re.compile(r"bintang\s+([0-5](?:[.,]\d)?)\b|\b([0-5][.,]\d)\s*/\s*5", re.I)
_RATING_COUNT_RE = re.compile(r"\(([\d.,]+\s*(?:rb|jt)?)\s*rating\)", re.I)
# Review summary block: "45079 rating • 3929 ulasan" (exact numbers, better than "(45rb rating)")
_SUMMARY_RE = re.compile(r"([\d.]+)\s*rating\s*\W*\s*([\d.]+)\s*ulasan", re.I)


def _first(*values: Optional[Any]) -> Optional[Any]:
    return next((v for v in values if v is not None), None)


def parse_product(html: str) -> dict[str, Any]:
    """Read product fields from one saved product page. Missing fields are None."""
    root = parse_html(html)
    text = root.text()
    by_label = _from_testids(root)
    by_text = _from_text(text)
    out = {k: _first(by_label.get(k), by_text.get(k)) for k in {**by_text, **by_label}}
    exact = out.pop("rating_count_exact", None)
    if exact is not None:  # exact count from the review summary beats the rounded "(45rb rating)"
        out["rating_count"] = exact
    if out.get("price") and out.get("original_price") and out.get("discount_pct") is None:
        out["discount_pct"] = round(100 * (1 - out["price"] / out["original_price"]))
    out["in_stock"] = None if out.get("stock") is None else out["stock"] > 0
    used_label = by_label.get("price") is not None
    out["parse_method"] = "testid" if used_label else ("text" if by_text.get("price") else "none")
    return out


def _from_testids(root: Node) -> dict[str, Any]:
    t = root.testid_text
    stock_node = root.by_testid("stock-label")
    stock_text = None
    if stock_node is not None:
        bold = stock_node.find(lambda n: n.tag == "b")
        stock_text = bold.text() if bold else stock_node.text()
    sold_text = t("lblPDPDetailProductSoldCounter")
    return {
        "product_name": t("lblPDPDetailProductName"),
        "price": parse_price(t("lblPDPDetailProductPrice")),
        "original_price": parse_price(t("lblPDPDetailOriginalPrice")),
        "discount_pct": parse_percent(t("lblPDPDetailDiscountPercentage")),
        "sold_text": sold_text.replace("Terjual", "").strip() if sold_text else None,
        "sold_total": parse_count(sold_text),
        "rating": parse_rating(t("lblPDPDetailProductRatingNumber")),
        "rating_count": parse_count(t("lblPDPDetailProductRatingCounter")),
        "stock": parse_count(stock_text),
        "shop_name": t("llbPDPFooterShopName"),
    }


def _from_text(text: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    prices = [parse_price(m) for m in re.findall(r"Rp\s?[\d.]{4,}", text)]
    prices = [p for p in prices if p and 1_000 <= p <= 50_000_000]
    if m := _ORIG_LABEL_RE.search(text):
        out["original_price"] = parse_price(m.group(1))
        prices = [p for p in prices if p != out["original_price"]]
    if prices:
        out["price"] = prices[0]
    if m := _SOLD_LABEL_RE.search(text):
        out["sold_text"] = m.group(1).strip()
        out["sold_total"] = parse_count(m.group(1))
    if m := _RATING_LABEL_RE.search(text):
        out["rating"] = parse_rating(m.group(1) or m.group(2))
    if m := _RATING_COUNT_RE.search(text):
        out["rating_count"] = parse_count(m.group(1))
    if m := _SUMMARY_RE.search(text):
        out["rating_count_exact"] = parse_count(m.group(1))
        out["review_count"] = parse_count(m.group(2))
    return out


def snapshot_row(target: dict[str, Any], label: str, scrape_date: date, result: Any) -> dict[str, Any]:
    """One bronze row: the raw (sanitized) page plus the fields parsed from it today."""
    fields = parse_product(result.html) if result.status == "ok" else {}
    status = result.status
    if status == "ok" and fields.get("price") is None:
        status = "NO_PRICE"
    return {
        "scrape_date": scrape_date.isoformat(),
        "scraped_at": utc_now().isoformat(),
        "platform": PLATFORM,
        "product_key": target["product_key"],
        "brand": target["brand"],
        "competitor_label": label,
        "url": target["url"],
        "final_url": result.final_url,
        "status": status,
        "http_status": result.http_status,
        "attempts": result.attempts,
        "error": result.error,
        "parser_version": PARSER_VERSION,
        "parse_method": fields.get("parse_method"),
        "product_name": fields.get("product_name"),
        "shop_name": fields.get("shop_name"),
        "price": fields.get("price"),
        "original_price": fields.get("original_price"),
        "discount_pct": fields.get("discount_pct"),
        "sold_text": fields.get("sold_text"),
        "sold_total": fields.get("sold_total"),
        "rating": fields.get("rating"),
        "rating_count": fields.get("rating_count"),
        "review_count": fields.get("review_count"),
        "stock": fields.get("stock"),
        "in_stock": fields.get("in_stock"),
        "html": result.html,
    }


def scrape_products(cfg: dict[str, Any], scrape_date: date, session: BrowserSession) -> list[dict[str, Any]]:
    labels = {c["brand"]: c["label"] for c in cfg["competitors"]}
    rows: list[dict[str, Any]] = []
    for target in cfg["products"]:
        log.info("product %s", target["product_key"])
        try:
            result = session.fetch(target["url"])
        except BlockedError as exc:
            log.error("BLOCKED, stopping the run (no workarounds): %s", exc)
            rows.append(snapshot_row(target, labels[target["brand"]], scrape_date,
                                     PageResult(target["url"], "", "BLOCKED", None, "", error=str(exc))))
            break
        row = snapshot_row(target, labels[target["brand"]], scrape_date, result)
        log.info("  -> %s price=%s sold=%s rating=%s", row["status"], row["price"], row["sold_total"], row["rating"])
        rows.append(row)
    return rows


def main(argv: Optional[list[str]] = None) -> int:
    setup_logging()
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--limit", type=int, default=0, help="only the first N products (testing)")
    opts = ap.parse_args(argv)
    cfg = load_targets()
    if opts.limit:
        cfg["products"] = cfg["products"][: opts.limit]
    scrape_date = today_wib()
    with BrowserSession() as session:
        rows = scrape_products(cfg, scrape_date, session)
    n = write_jsonl(rows, bronze_path("raw_product_snapshots", scrape_date))
    ok = sum(r["status"] == "ok" for r in rows)
    log.info("products: %d/%d ok (%d planned), written to bronze", ok, n, len(cfg["products"]))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
