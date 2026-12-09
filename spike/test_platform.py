"""Milestone 0 spike: can we reliably read price, original price, sold count, rating and
review count from ~10 public product pages per platform?

Rules: public pages only, no login, no CAPTCHA solving, no bypassing protections.
If a page asks for login/verification, it is recorded as BLOCKED and we move on.

Usage:  python spike/test_platform.py [--headless] [--platform shopee|tiktok|tokopedia] [--limit N]
Output: spike/output/run_<time>/<platform>_<n>.html + .png (raw page + screenshot),
        report.csv and a summary table. Each run gets its own folder so runs can be compared.
"""
from __future__ import annotations

import argparse
import csv
from datetime import datetime
import json
import random
import re
import sys
import time
from pathlib import Path

from playwright.sync_api import TimeoutError as PWTimeout
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output"  # replaced in main() by a per-run subfolder
# A normal desktop Chrome user-agent ("realistic headers" in CLAUDE.md). Without it, headless
# Chromium announces itself as "HeadlessChrome".
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/148.0.0.0 Safari/537.36")
URLS = ROOT / "urls.txt"
FIELDS = ["price", "original_price", "sold", "rating", "review_count"]

BLOCK_HINTS = ("captcha", "verifikasi", "verify you", "verify to continue", "security check",
               "login", "log in", "masuk untuk", "belum masuk", "unusual traffic")
PRICE_RE = re.compile(r"Rp\s?([\d.]{4,})")
SOLD_RE = re.compile(r"([\d.,]+\s*(?:rb|RB|jt|k|K)?\+?)\s*(?:terjual|Terjual|sold)", re.I)
RATING_RE = re.compile(r"\b([0-5][.,]\d)\b")
REVIEWS_RE = re.compile(r"([\d.,]+\s*(?:rb|RB|k|K)?\+?)\s*(?:penilaian|ulasan|reviews?|ratings?)", re.I)
# Labelled patterns: the number sits next to a label the shop prints. Tried first, because a bare
# "first Rp on the page" guess often lands on the crossed-out price or another product's price.
ORIG_LABEL_RE = re.compile(r"sebelum diskon\s*Rp\s?([\d.]{4,})", re.I)   # "harga sebelum diskon Rp142.000"
SOLD_LABEL_RE = re.compile(r"terjual\s+([\d.,]+\s*(?:rb|jt)?\+?)", re.I)  # "Terjual 70+"
RATING_LABEL_RE = re.compile(r"\b([0-5][.,]\d)\s*/\s*5|bintang\s+([0-5](?:[.,]\d)?)\b", re.I)  # "5.0 / 5.0", "bintang 5"


def load_urls() -> list[tuple[str, str]]:
    rows = []
    for line in URLS.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        platform, url = [p.strip() for p in line.split(",", 1)]
        rows.append((platform, url))
    return rows


def from_json_ld(page) -> dict:
    found: dict = {}
    for node in page.locator('script[type="application/ld+json"]').all():
        try:
            data = json.loads(node.inner_text())
        except Exception:
            continue
        items = data if isinstance(data, list) else [data]
        for item in items:
            if not isinstance(item, dict) or item.get("@type") not in ("Product", ["Product"]):
                continue
            offers = item.get("offers") or {}
            if isinstance(offers, list):
                offers = offers[0] if offers else {}
            if offers.get("price") or offers.get("lowPrice"):
                found["price"] = offers.get("price") or offers.get("lowPrice")
            agg = item.get("aggregateRating") or {}
            if agg.get("ratingValue"):
                found["rating"] = agg["ratingValue"]
            if agg.get("reviewCount") or agg.get("ratingCount"):
                found["review_count"] = agg.get("reviewCount") or agg.get("ratingCount")
    return found


def from_text(text: str) -> dict:
    found: dict = {}
    prices = []
    for m in PRICE_RE.finditer(text):
        try:
            prices.append(int(m.group(1).replace(".", "")))
        except ValueError:
            pass
    prices = [p for p in prices if 1000 <= p <= 50_000_000]
    original = None
    if m := ORIG_LABEL_RE.search(text):
        original = int(m.group(1).replace(".", ""))
        found["original_price"] = original
        prices = [p for p in prices if p != original]  # the selling price is the other number
    if prices:
        found["price"] = prices[0]
        if original is None:
            bigger = [p for p in prices[1:6] if p > prices[0]]
            if bigger:
                found["original_price"] = bigger[0]
    if m := SOLD_LABEL_RE.search(text) or SOLD_RE.search(text):
        found["sold"] = m.group(1).strip()
    if m := RATING_LABEL_RE.search(text):
        found["rating"] = m.group(1) or m.group(2)
    elif m := RATING_RE.search(text):
        found["rating"] = m.group(1)
    if m := REVIEWS_RE.search(text):
        found["review_count"] = m.group(1).strip()
    return found


def pick_language(page) -> bool:
    """Shopee shows a 'Pilih bahasa Anda' (choose language) popup to new visitors.
    Clicking 'Bahasa Indonesia' is what any normal visitor does. Returns True if clicked."""
    button = page.get_by_text("Bahasa Indonesia", exact=True)
    try:
        if button.count() and button.first.is_visible():
            button.first.click(timeout=5_000)
            page.wait_for_timeout(4_000)  # page re-renders after the choice
            return True
    except Exception:
        pass
    return False


def probe(page, platform: str, idx: int, url: str) -> dict:
    row = {"platform": platform, "url": url, "status": "ok", **{f: "" for f in FIELDS},
           "final_url": "", "title": "", "lang_clicked": ""}
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=45_000)
        page.wait_for_timeout(6_000)  # let client-side rendering finish
        row["lang_clicked"] = "yes" if pick_language(page) else ""
        page.mouse.wheel(0, 1500)  # scroll a bit, like a reader; sold/rating often render lower down
        page.wait_for_timeout(2_000)
        row["final_url"], row["title"] = page.url, page.title()[:80]
        page.screenshot(path=str(OUT / f"{platform}_{idx:02d}.png"))
    except PWTimeout:
        row["status"] = "TIMEOUT"
        return row
    except Exception as exc:  # e.g. the page or browser window closed mid-load
        first_line = str(exc).strip().splitlines()[0][:120] if str(exc).strip() else ""
        row["status"] = f"ERROR: {type(exc).__name__}: {first_line}"
        return row
    html = page.content()
    (OUT / f"{platform}_{idx:02d}.html").write_text(html, encoding="utf-8")
    text = page.inner_text("body") if page.locator("body").count() else ""
    low = (page.url + " " + text[:3000]).lower()
    if any(h in low for h in BLOCK_HINTS) and not from_text(text).get("price"):
        row["status"] = "BLOCKED"  # we stop here; no workarounds
        return row
    data = {**from_text(text), **from_json_ld(page)}  # structured data wins over text guesses
    for f in FIELDS:
        row[f] = data.get(f, "")
    if not row["price"]:
        row["status"] = "NO_PRICE"
    return row


def main() -> int:
    global OUT
    args = argparse.ArgumentParser()
    args.add_argument("--headless", action="store_true", help="run without a visible window")
    args.add_argument("--platform", choices=["shopee", "tiktok", "tokopedia"], help="only test this platform")
    args.add_argument("--limit", type=int, default=0, help="max pages per platform (0 = all)")
    opts = args.parse_args()

    OUT = ROOT / "output" / f"run_{datetime.now():%Y%m%d_%H%M}"
    OUT.mkdir(parents=True, exist_ok=True)
    pairs = [(pl, u) for pl, u in load_urls() if not opts.platform or pl == opts.platform]
    if opts.limit:  # keep only the first N links of each platform
        kept, seen = [], {}
        for pl, u in pairs:
            seen[pl] = seen.get(pl, 0) + 1
            if seen[pl] <= opts.limit:
                kept.append((pl, u))
        pairs = kept
    if not pairs:
        print("spike/urls.txt is empty. Add lines like:  shopee,https://shopee.co.id/...")
        return 1
    print(f"Saving pages to {OUT}")
    rows = []
    with sync_playwright() as p:
        browser = page = None
        counters: dict[str, int] = {}
        for platform, url in pairs:
            if browser is None or not browser.is_connected() or page.is_closed():
                # first page, or the previous window was closed/crashed: start a fresh one
                browser = p.chromium.launch(headless=opts.headless)
                ctx = browser.new_context(locale="id-ID", timezone_id="Asia/Jakarta", user_agent=USER_AGENT,
                                          viewport={"width": 1366, "height": 850})
                page = ctx.new_page()
                page.on("close", lambda _: print("    (page was closed)"))
            counters[platform] = counters.get(platform, 0) + 1
            print(f"[{platform} #{counters[platform]}] {url[:90]}")
            row = probe(page, platform, counters[platform], url)
            print(f"    -> {row['status']} | lang clicked: {row['lang_clicked'] or 'no'} | {row['title']}")
            rows.append(row)
            time.sleep(random.uniform(5, 15))
        if browser.is_connected():
            browser.close()

    with (OUT / "report.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["platform", "url", "status", *FIELDS, "final_url", "title", "lang_clicked"])
        w.writeheader()
        w.writerows(rows)

    print("\n=== SUMMARY (pages where each field was found) ===")
    for platform in sorted({r["platform"] for r in rows}):
        sub = [r for r in rows if r["platform"] == platform]
        blocked = sum(r["status"] in ("BLOCKED", "TIMEOUT") for r in sub)
        errors = sum(r["status"].startswith("ERROR") for r in sub)
        parts = ", ".join(f"{f} {sum(bool(r[f]) for r in sub)}/{len(sub)}" for f in FIELDS)
        print(f"{platform}: {parts} | blocked/timeout {blocked}/{len(sub)} | errors {errors}/{len(sub)}")
    print(f"\nFull results: {OUT / 'report.csv'}  (raw HTML saved next to it)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
