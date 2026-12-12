"""Where do our 5 competitors appear in Tokopedia search results for each tracked term?

For each search term (config/targets.local.yaml, max 10) we load the first results page once,
scroll once so more cards render, and record every product card in order: position,
title, shop, price, rating, sold, plus which competitor (if any) it belongs to.

Why the parser reads text instead of CSS classes: the result cards' class names are
scrambled strings (e.g. "gG1uA844gIiB2+C3QWiaKA==") that change with each site release.
The order of the text pieces inside a card is stable:
    [discount %] title  price  [original price]  [badges…]  rating  "N terjual"  shop  city
The results area, the card selector and the text patterns live in config/selectors.yaml (search).

Run:  python -m scraper.search_rank   (writes data/bronze/<date>/raw_search_results.jsonl)
"""
from __future__ import annotations

import argparse
import logging
import re
import sys
from datetime import date
from typing import Any, Optional
from urllib.parse import quote_plus, urlsplit

from scraper.common import (PLATFORM, BlockedError, BrowserSession, bronze_path, load_targets,
                            setup_logging, today_wib, utc_now, write_jsonl)
from scraper.css import first_match, select
from scraper.html_tree import Node, parse_html
from scraper.numbers import parse_count, parse_percent, parse_price, parse_rating
from scraper.selectors import load_selectors

log = logging.getLogger(__name__)
PARSER_VERSION = "search-v1"
SEARCH_URL = "https://www.tokopedia.com/search?st=product&q={q}"
SEARCH_SCROLL_PX = 3000          # one longer scroll so ~30-60 cards render



def _patterns(cfg: dict[str, Any]) -> dict[str, re.Pattern]:
    return {k: re.compile(v, re.I) for k, v in cfg["search"]["text_patterns"].items()}


def _leaf_texts(node: Node) -> list[str]:
    """The card's text pieces in page order, e.g. ['74%', 'Scora …', 'Rp12.275', …]."""
    out: list[str] = []

    def walk(n: Node) -> None:
        for child in n.children:
            if isinstance(child, str):
                t = " ".join(child.split())
                if t:
                    out.append(t)
            else:
                walk(child)

    walk(node)
    return out


def parse_card(card: Node, selectors: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    pat = _patterns(selectors or load_selectors())
    _PCT_RE, _PRICE_RE, _RATING_RE, _SOLD_RE = pat["percent"], pat["price"], pat["rating"], pat["sold"]
    texts = _leaf_texts(card)
    href = card.attrs.get("href", "")
    prices = [parse_price(t) for t in texts if _PRICE_RE.match(t)]
    title = next((t for t in texts if not _PCT_RE.match(t) and not _PRICE_RE.match(t)), None)
    sold_i = next((i for i, t in enumerate(texts) if _SOLD_RE.search(t)), None)
    rating = next((parse_rating(t) for t in texts if _RATING_RE.match(t)), None)
    # Shop name and city are the two text pieces right after "N terjual" (or the last two).
    tail = texts[sold_i + 1:] if sold_i is not None else texts[-2:]
    path = urlsplit(href).path.strip("/").split("/")
    return {
        "title": title,
        "product_url": href.split("?")[0],
        "shop_slug": path[0] if path and path[0] else None,
        "shop_name": tail[0] if len(tail) >= 1 else None,
        "shop_city": tail[1] if len(tail) >= 2 else None,
        "price": prices[0] if prices else None,
        "original_price": prices[1] if len(prices) > 1 and prices[1] > prices[0] else None,
        "discount_pct": next((parse_percent(t) for t in texts if _PCT_RE.match(t)), None),
        "rating": rating,
        "sold_text": texts[sold_i].replace("terjual", "").strip() if sold_i is not None else None,
        "sold_total": parse_count(texts[sold_i]) if sold_i is not None else None,
        # Promoted listings: Tokopedia marks them "Ad" and routes the link via its ads domain.
        "is_ad": any(t.lower() in ("ad", "iklan") for t in texts) or "ta.tokopedia" in href,
    }


def parse_search(html: str, selectors: Optional[dict[str, Any]] = None) -> list[dict[str, Any]]:
    """All product cards on a results page, in display order (position starts at 1)."""
    cfg = selectors or load_selectors()
    root = parse_html(html)
    area, _ = first_match(root, cfg["search"]["results_area"])
    cards = select(area or root, cfg["search"]["card"])
    results = [parse_card(c, cfg) for c in cards]
    results = [r for r in results if r["title"] and r["price"]]
    for pos, r in enumerate(results, start=1):
        r["position"] = pos
    return results


def match_competitor(result: dict[str, Any], competitors: list[dict[str, Any]]) -> Optional[dict[str, Any]]:
    """Which tracked brand is this card? Looks for a brand keyword in the title, shop name or shop slug."""
    hay = " ".join(str(result.get(k) or "") for k in ("title", "shop_name", "shop_slug")).lower()
    for comp in competitors:
        if any(kw in hay for kw in comp["brand_keywords"]):
            return comp
    return None


def search_rows(term: str, html: str, cfg: dict[str, Any], scrape_date: date,
                status: str = "ok", error: str = "") -> list[dict[str, Any]]:
    base = {"scrape_date": scrape_date.isoformat(), "scraped_at": utc_now().isoformat(),
            "platform": PLATFORM, "search_term": term, "status": status, "error": error,
            "parser_version": PARSER_VERSION}
    results = parse_search(html) if status == "ok" else []
    if not results:  # keep one row so a failed / empty search is visible in bronze
        return [{**base, "status": status if status != "ok" else "NO_RESULTS", "position": None,
                 "result_count": 0, "html": html}]
    rows = []
    for r in results:
        comp = match_competitor(r, cfg["competitors"])
        rows.append({**base, **r, "result_count": len(results),
                     "brand": comp["brand"] if comp else None,
                     "competitor_label": comp["label"] if comp else None,
                     # the raw page is stored once per term (on position 1) to keep bronze small
                     "html": html if r["position"] == 1 else None})
    return rows


def scrape_search(cfg: dict[str, Any], scrape_date: date, session: BrowserSession) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for term in cfg["search_terms"]:
        log.info("search %r", term)
        try:
            res = session.fetch(SEARCH_URL.format(q=quote_plus(term)), scroll_px=SEARCH_SCROLL_PX)
        except BlockedError as exc:
            log.error("BLOCKED, stopping search scraping (no workarounds): %s", exc)
            rows += search_rows(term, "", cfg, scrape_date, status="BLOCKED", error=str(exc))
            break
        term_rows = search_rows(term, res.html, cfg, scrape_date, status=res.status, error=res.error)
        hits = [r["position"] for r in term_rows if r.get("competitor_label")]
        log.info("  -> %s, %d results, competitor positions %s", term_rows[0]["status"],
                 term_rows[0]["result_count"], hits)
        rows += term_rows
    return rows


def main(argv: Optional[list[str]] = None) -> int:
    setup_logging()
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    cfg = load_targets()
    scrape_date = today_wib()
    with BrowserSession() as session:
        rows = scrape_search(cfg, scrape_date, session)
    write_jsonl(rows, bronze_path("raw_search_results", scrape_date))
    ok_terms = {r["search_term"] for r in rows if r["status"] == "ok"}
    log.info("search: %d/%d terms ok, %d rows", len(ok_terms), len(cfg["search_terms"]), len(rows))
    return 0 if ok_terms else 1


if __name__ == "__main__":
    sys.exit(main())
