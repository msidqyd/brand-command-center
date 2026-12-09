"""Reviews shown on each product page: stars, text, variant and date. Nothing about the reviewer.

No extra page loads: Tokopedia already shows up to 10 reviews ("Ulasan Pilihan") on the product
page, and that page is saved in bronze by scraper/products.py. This module reads those saved pages.
That keeps request volume low and means reviews can be re-parsed any time from bronze.

Dates on the page are relative ("5 bulan lalu" = 5 months ago), so we keep the raw text and add
an estimate, `est_review_date`, computed from the scrape date (estimated metrics are named est_*).

Run:  python -m scraper.reviews     (after scraper.products; writes raw_reviews.jsonl)
"""
from __future__ import annotations

import argparse
import hashlib
import logging
import re
import sys
from datetime import date, timedelta
from typing import Any, Optional

from scraper.common import PLATFORM, bronze_path, read_jsonl, setup_logging, today_wib, utc_now, write_jsonl
from scraper.html_tree import parse_html
from scraper.numbers import parse_rating

log = logging.getLogger(__name__)
PARSER_VERSION = "reviews-v1"

_UNIT_DAYS = {"detik": 0, "menit": 0, "jam": 0, "hari": 1, "minggu": 7, "bulan": 30, "tahun": 365}
_REL_RE = re.compile(r"(lebih dari\s+)?(\d+)\s*(detik|menit|jam|hari|minggu|bulan|tahun)\s+lalu", re.I)


def est_review_date(relative: Optional[str], scrape_date: date) -> Optional[date]:
    """"5 bulan lalu" scraped on 2026-12-03 -> about 2026-07-06 (months counted as 30 days).

    "Lebih dari 1 tahun lalu" (more than 1 year ago) gives the 1-year date: a lower bound.
    "Hari ini" / "kemarin" (today / yesterday) are handled too. Unknown text -> None.
    """
    if not relative:
        return None
    low = relative.lower().strip()
    if low.startswith("hari ini"):
        return scrape_date
    if low.startswith("kemarin"):
        return scrape_date - timedelta(days=1)
    m = _REL_RE.search(low)
    if not m:
        return None
    return scrape_date - timedelta(days=int(m.group(2)) * _UNIT_DAYS[m.group(3)])


def parse_reviews(html: str) -> list[dict[str, Any]]:
    """Every review card in the review feed -> {stars, review_text, variant, date_text}.

    Each card is an <article> inside <section id="review-feed">. Stars come from the
    star icon's label ("bintang 5"). The reviewer name is deliberately never read.
    """
    root = parse_html(html)
    feed = root.find(lambda n: n.tag == "section" and n.attrs.get("id") == "review-feed")
    if feed is None:
        return []
    out = []
    for card in feed.find_all(lambda n: n.tag == "article"):
        star = card.by_testid("icnStarRating")
        text = card.testid_text("lblItemUlasan")
        variant = card.testid_text("lblVarian")
        date_node = star.parent.find(lambda n: n.tag == "p") if star is not None and star.parent else None
        stars = parse_rating(star.attrs.get("aria-label")) if star is not None else None
        out.append({
            "stars": int(stars) if stars else None,
            "review_text": text,
            "variant": variant.replace("Varian:", "").strip() if variant else None,
            "date_text": date_node.text() if date_node else None,
        })
    return out


def review_id(product_key: str, review: dict[str, Any]) -> str:
    """Stable id for de-duplication across days: the same review gets the same id every day.

    Built from product + stars + variant + text (not the relative date, which changes daily).
    """
    raw = "|".join(str(review.get(k) or "") for k in ("stars", "variant", "review_text"))
    return hashlib.sha1(f"{product_key}|{raw}".encode("utf-8")).hexdigest()[:16]


def review_rows(snapshot: dict[str, Any], scrape_date: date) -> list[dict[str, Any]]:
    rows = []
    for position, review in enumerate(parse_reviews(snapshot.get("html") or ""), start=1):
        est = est_review_date(review["date_text"], scrape_date)
        rows.append({
            "scrape_date": scrape_date.isoformat(),
            "parsed_at": utc_now().isoformat(),
            "platform": PLATFORM,
            "product_key": snapshot["product_key"],
            "competitor_label": snapshot["competitor_label"],
            "review_id": review_id(snapshot["product_key"], review),
            "position": position,
            "stars": review["stars"],
            "review_text": review["review_text"],
            "variant": review["variant"],
            "date_text": review["date_text"],
            "est_review_date": est.isoformat() if est else None,
            "parser_version": PARSER_VERSION,
        })
    return rows


def main(argv: Optional[list[str]] = None) -> int:
    setup_logging()
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--date", help="scrape_date to (re)parse, YYYY-MM-DD (default: today WIB)")
    opts = ap.parse_args(argv)
    scrape_date = date.fromisoformat(opts.date) if opts.date else today_wib()
    snapshots = [s for s in read_jsonl(bronze_path("raw_product_snapshots", scrape_date)) if s["status"] == "ok"]
    rows = [r for s in snapshots for r in review_rows(s, scrape_date)]
    write_jsonl(rows, bronze_path("raw_reviews", scrape_date))
    log.info("reviews: %d rows from %d product pages", len(rows), len(snapshots))
    return 0


if __name__ == "__main__":
    sys.exit(main())
