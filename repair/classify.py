"""Why did a page fail? Decide this BEFORE any repair, because only one cause may go to the AI.

    blocked         HTTP 403/429, CAPTCHA / verification, login wall, empty page, page that did not
                    load at all. -> stop: alert, NO AI call, no retry tricks (CLAUDE.md scraping rules).
    layout_changed  The page loaded, but a selector found nothing or found a wrong-looking value.
                    -> repair (the AI proposes new selectors).
    suspect_value   Selectors all worked, only the price moved more than ±50%. Usually a real flash
                    sale, so it is loaded and mentioned in the email, not "repaired". If it happens on
                    at least half the pages at once, it is treated as layout_changed instead.
    ok              Nothing wrong.
"""
from __future__ import annotations

from typing import Any, Optional

from quality.validate import LAYOUT_KINDS, PRICE_JUMP, Issue
from scraper.common import looks_blocked
from scraper.html_tree import parse_html

BLOCKED, LAYOUT_CHANGED, SUSPECT_VALUE, OK = "blocked", "layout_changed", "suspect_value", "ok"
MIN_VISIBLE_TEXT = 200                       # fewer visible characters = an empty page
# Specific phrases only: every Tokopedia page has a "Masuk" (log in) button in its header.
LOGIN_HINTS = ("masuk diperlukan", "silakan masuk", "login required", "please log in", "harus masuk")


def page_problem(row: dict[str, Any]) -> Optional[str]:
    """Reason a saved page counts as blocked, or None if it is a real product page."""
    http = row.get("http_status")
    if row.get("status") == "BLOCKED":
        return f"refused by the site ({row.get('error') or 'blocked'})"
    if http in (403, 429):
        return f"HTTP {http}"
    html = row.get("html") or ""
    if not html:
        return f"empty page ({row.get('status')}: {row.get('error') or 'no html'})"
    text = parse_html(html).text()
    url = row.get("final_url") or row.get("url") or ""
    if looks_blocked(url, text):
        return "CAPTCHA or verification page"
    low = text[:5000].lower()
    if "/login" in url.lower() or any(h in low for h in LOGIN_HINTS):
        return "login page"
    if len(text) < MIN_VISIBLE_TEXT:
        return f"empty page ({len(text)} visible characters)"
    return None


def classify_page(row: dict[str, Any], issues: list[Issue], systematic_jump: bool = False) -> tuple[str, str]:
    """(category, reason) for one saved product page and its validation issues."""
    problem = page_problem(row)
    if problem:
        return BLOCKED, problem
    layout = [i for i in issues if i.kind in LAYOUT_KINDS]
    if layout:
        return LAYOUT_CHANGED, "; ".join(f"{i.field} {i.kind}" for i in layout)
    jumps = [i for i in issues if i.kind == PRICE_JUMP]
    if jumps:
        return (LAYOUT_CHANGED if systematic_jump else SUSPECT_VALUE), jumps[0].detail
    return OK, ""


def classify_day(rows: list[dict[str, Any]],
                 checked: dict[str, tuple[dict[str, Any], list[Issue]]]) -> dict[str, tuple[str, str]]:
    """product_key -> (category, reason) for every saved page of the day."""
    loaded = [k for k in checked]
    jumping = [k for k in loaded if any(i.kind == PRICE_JUMP for i in checked[k][1])]
    systematic = len(loaded) >= 2 and len(jumping) * 2 >= len(loaded)
    return {row["product_key"]: classify_page(row, checked.get(row["product_key"], ({}, []))[1], systematic)
            for row in rows}
