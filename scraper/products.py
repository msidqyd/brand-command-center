"""Daily product snapshots: price, original price, sold count, rating, rating/review counts, stock.

How fields are found (Tokopedia has no JSON-LD structured data):
1. First choice: the CSS selectors in config/selectors.yaml (today: elements Tokopedia labels with a
   `data-testid`, e.g. data-testid="lblPDPDetailProductPrice" -> "Rp83.000").
2. Fallback: the labelled-text patterns proven in the Milestone 0 spike, also in selectors.yaml
   ("harga sebelum diskon Rp…", "Terjual 10 rb+", "bintang 4.9", "(835 rating)").
`parse_method` records which one found the price ("testid" = a CSS selector, "text" = fallback), and
`field_methods` (not stored in bronze) says the same per field, so quality/validate.py can see a
selector that stopped working even when the fallback still found a value.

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
from scraper.css import first_match
from scraper.html_tree import Node, parse_html
from scraper.numbers import parse_count, parse_percent, parse_price, parse_rating
from scraper.selectors import load_selectors

log = logging.getLogger(__name__)
PARSER_VERSION = "products-v2"
PRICE_FLOOR, PRICE_CEILING = 1_000, 50_000_000     # text fallback ignores amounts outside this

_PARSERS = {"text": lambda t: t or None, "price": parse_price, "count": parse_count,
            "rating": parse_rating, "percent": parse_percent}


def _first(*values: Optional[Any]) -> Optional[Any]:
    return next((v for v in values if v is not None), None)


def parse_product(html: str, selectors: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Read product fields from one saved product page. Missing fields are None.

    `selectors` defaults to config/selectors.yaml; the repair step passes a candidate fix here.
    """
    cfg = selectors or load_selectors()
    root = parse_html(html)
    by_css, raw = _from_css(root, cfg["product"]["fields"])
    by_text = _from_text(root.text(), cfg["product"]["text_patterns"])
    keys = list(dict.fromkeys([*by_css, *by_text]))
    out = {k: _first(by_css.get(k), by_text.get(k)) for k in keys}
    methods = {k: "css" if by_css.get(k) is not None else ("text" if by_text.get(k) is not None else None)
               for k in cfg["product"]["fields"]}
    exact = out.pop("rating_count_exact", None)
    if exact is not None:  # exact count from the review summary beats the rounded "(45rb rating)"
        out["rating_count"] = exact
    sold_raw = raw.get("sold_total")
    out["sold_text"] = sold_raw.replace("Terjual", "").strip() if sold_raw else by_text.get("sold_text")
    if out.get("price") and out.get("original_price") and out.get("discount_pct") is None:
        out["discount_pct"] = round(100 * (1 - out["price"] / out["original_price"]))
    out["in_stock"] = None if out.get("stock") is None else out["stock"] > 0
    out["parse_method"] = {"css": "testid", "text": "text"}.get(methods.get("price"), "none")
    out["field_methods"] = methods
    return out


def _from_css(root: Node, fields: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    """Each field from the first CSS selector that finds an element. Also returns the raw texts."""
    values: dict[str, Any] = {}
    raw: dict[str, str] = {}
    for name, spec in fields.items():
        node, _ = first_match(root, spec["css"])
        if node is None:
            values[name] = None
            continue
        raw[name] = node.text()
        values[name] = _PARSERS[spec["parse"]](raw[name])
    return values, raw


def _from_text(text: str, patterns: dict[str, str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    prices = [parse_price(m) for m in re.findall(patterns["price"], text)]
    prices = [p for p in prices if p and PRICE_FLOOR <= p <= PRICE_CEILING]
    if m := re.search(patterns["original_price"], text, re.I):
        out["original_price"] = parse_price(m.group(1))
        prices = [p for p in prices if p != out["original_price"]]
    if prices:
        out["price"] = prices[0]
    if m := re.search(patterns["sold_total"], text, re.I):
        out["sold_text"] = m.group(1).strip()
        out["sold_total"] = parse_count(m.group(1))
    if m := re.search(patterns["rating"], text, re.I):
        out["rating"] = parse_rating(m.group(1) or m.group(2))
    if m := re.search(patterns["rating_count"], text, re.I):
        out["rating_count"] = parse_count(m.group(1))
    if m := re.search(patterns["review_summary"], text, re.I):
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
