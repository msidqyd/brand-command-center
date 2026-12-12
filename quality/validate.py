"""Check parsed product pages before they are loaded: are the values believable?

Three rules (CLAUDE.md, milestone 4):
1. Required fields are present (selectors.yaml product.required: name, price, sold, rating).
2. The price is in a believable range for skincare: Rp 1.000 - Rp 5.000.000.
3. The price is within ±50% of the last known price of the same product (yesterday, or the most
   recent earlier day with data, up to 7 days back: a day can be missing, e.g. 11 Dec 2026).

One more signal: a CSS selector that found nothing while the text fallback DID find the value
("fallback"). The data is still fine, but the selector is broken, so the repair step should fix it.

    python -m quality.validate --date 2026-12-12      # report on a saved day, changes nothing
"""
from __future__ import annotations

import argparse
import logging
import sys
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from typing import Any, Optional

from scraper.common import bronze_path, read_jsonl, setup_logging, today_wib
from scraper.products import parse_product
from scraper.selectors import load_selectors

log = logging.getLogger("validate")
PRICE_MIN, PRICE_MAX = 1_000, 5_000_000
MAX_CHANGE = 0.5                 # ±50% of the last known price
LOOKBACK_DAYS = 7

# Issue kinds. The first three mean "the parser read the page wrong" -> layout changed.
MISSING, FALLBACK, OUT_OF_RANGE, PRICE_JUMP = "missing", "fallback", "out_of_range", "price_jump"
LAYOUT_KINDS = (MISSING, FALLBACK, OUT_OF_RANGE)


@dataclass(frozen=True)
class Issue:
    product_key: str
    field: str
    kind: str
    detail: str

    def as_dict(self) -> dict[str, str]:
        return asdict(self)


def validate_parsed(product_key: str, parsed: dict[str, Any], required: list[str],
                    previous_price: Optional[int]) -> list[Issue]:
    """All issues of one parsed page (empty list = the page is fine)."""
    issues: list[Issue] = []
    methods = parsed.get("field_methods", {})
    for name in required:
        if parsed.get(name) is None:
            issues.append(Issue(product_key, name, MISSING, "not found by selector or text fallback"))
    for name, method in methods.items():
        if method == "text":
            issues.append(Issue(product_key, name, FALLBACK, "CSS selector found nothing; text fallback used"))
    price = parsed.get("price")
    if price is not None and not PRICE_MIN <= price <= PRICE_MAX:
        issues.append(Issue(product_key, "price", OUT_OF_RANGE, f"Rp{price:,} outside Rp{PRICE_MIN:,}-{PRICE_MAX:,}"))
    elif price is not None and previous_price:
        change = price / previous_price - 1
        if abs(change) > MAX_CHANGE:
            issues.append(Issue(product_key, "price", PRICE_JUMP,
                                f"{change:+.0%} vs last known Rp{previous_price:,}"))
    return issues


def previous_prices(day: date, lookback: int = LOOKBACK_DAYS) -> dict[str, int]:
    """product_key -> the most recent price before `day` (skips days with no file)."""
    found: dict[str, int] = {}
    for back in range(1, lookback + 1):
        for row in read_jsonl(bronze_path("raw_product_snapshots", day - timedelta(days=back))):
            if row.get("status") == "ok" and row.get("price") and row["product_key"] not in found:
                found[row["product_key"]] = row["price"]
    return found


def check_rows(rows: list[dict[str, Any]], day: date, selectors: Optional[dict[str, Any]] = None,
               prev: Optional[dict[str, int]] = None) -> dict[str, tuple[dict[str, Any], list[Issue]]]:
    """Re-parse every saved page that loaded (status ok / NO_PRICE) and validate it.
    Returns product_key -> (parsed fields, issues). Pages that did not load are left out."""
    cfg = selectors or load_selectors()
    prev = previous_prices(day) if prev is None else prev
    required = cfg["product"]["required"]
    out: dict[str, tuple[dict[str, Any], list[Issue]]] = {}
    for row in rows:
        if row.get("status") not in ("ok", "NO_PRICE") or not row.get("html"):
            continue
        parsed = parse_product(row["html"], cfg)
        out[row["product_key"]] = (parsed, validate_parsed(row["product_key"], parsed, required,
                                                            prev.get(row["product_key"])))
    return out


def main(argv: Optional[list[str]] = None) -> int:
    setup_logging()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--date", type=date.fromisoformat, default=None, help="scrape date (default today WIB)")
    day = ap.parse_args(argv).date or today_wib()
    results = check_rows(read_jsonl(bronze_path("raw_product_snapshots", day)), day)
    for key, (_, issues) in results.items():
        log.info("%-40s %s", key, "; ".join(f"{i.field} {i.kind}: {i.detail}" for i in issues) or "ok")
    bad = sum(bool(issues) for _, issues in results.values())
    log.info("%s: %d page(s) checked, %d with issues", day, len(results), bad)
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
