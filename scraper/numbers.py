"""Turn the number formats Tokopedia prints into plain Python numbers.

Examples seen on real pages (Milestone 0 spike):
    "Rp83.000"   -> 83000      dots are thousands separators in Indonesian
    "2.647"      -> 2647
    "96,9rb"     -> 96900      comma is the decimal mark, "rb" (ribu) = thousand
    "10 rb+"     -> 10000      "+" means "at least", so we keep the lower bound
    "1,2jt"      -> 1200000    "jt" (juta) = million
    "4.9"        -> 4.9        ratings use a dot as decimal mark (see parse_rating)
"""
from __future__ import annotations

import re
from typing import Optional

_MULTIPLIERS = {"rb": 1_000, "ribu": 1_000, "k": 1_000, "jt": 1_000_000, "juta": 1_000_000}
_COUNT_RE = re.compile(r"(\d[\d.,]*)\s*(rb|ribu|jt|juta|k)?\s*\+?", re.I)


def parse_count(text: Optional[str]) -> Optional[int]:
    """Parse a sold/rating/review/stock count. Returns None if no number is found.

    The tricky part is that "." and "," both appear. Rule used here:
    - with a unit (rb/jt):  "96,9rb" and "96.9rb" both mean 96.9 thousand
    - without a unit:       "2.647" and "2,647" are thousands separators -> 2647
    """
    if not text:
        return None
    m = _COUNT_RE.search(text.replace("\xa0", " "))
    if not m:
        return None
    digits, unit = m.group(1), (m.group(2) or "").lower()
    if unit:
        value = float(digits.replace(".", ",").replace(",", ".", 1).replace(",", ""))
        return int(round(value * _MULTIPLIERS[unit]))
    return int(digits.replace(".", "").replace(",", ""))


def parse_price(text: Optional[str]) -> Optional[int]:
    """"Rp83.000" -> 83000. Rupiah has no cents on Tokopedia, so all separators are dropped."""
    if not text:
        return None
    m = re.search(r"Rp\s?([\d.,]+)", text) or re.search(r"(\d[\d.,]*)", text)
    if not m:
        return None
    digits = re.sub(r"[.,]", "", m.group(1))
    return int(digits) if digits else None


def parse_rating(text: Optional[str]) -> Optional[float]:
    """"4.9", "4,9", "bintang 5", "5.0 / 5.0" -> 4.9 / 4.9 / 5.0 / 5.0 (first number, 0-5 only)."""
    if not text:
        return None
    m = re.search(r"\b([0-5](?:[.,]\d)?)\b", text)
    if not m:
        return None
    return float(m.group(1).replace(",", "."))


def parse_percent(text: Optional[str]) -> Optional[int]:
    """"52%" -> 52."""
    if not text:
        return None
    m = re.search(r"(\d{1,3})\s*%", text)
    return int(m.group(1)) if m else None
