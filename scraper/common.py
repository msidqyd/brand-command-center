"""Shared pieces for every scraper: dates, polite browser session, block detection, output files.

Scraping rules from CLAUDE.md live here so every scraper follows them the same way:
- a normal, visible (headed) Chromium window with realistic headers; on a Linux server it runs
  inside a virtual screen (`xvfb-run`). No stealth plugins, no fingerprint tricks.
- random 5-15 s pause between page loads
- at most 3 attempts per page, waiting longer after each failure (backoff)
- if a page shows a login wall or CAPTCHA we mark it BLOCKED and the run stops: no workarounds.
"""
from __future__ import annotations

import json
import logging
import os
import random
import re
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

import yaml

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data" / "bronze"           # local copy of what gets loaded to BigQuery (git-ignored)
# Real brands and URLs live in a git-ignored local file; the repo only has the example (labels A–E).
TARGETS_FILE = ROOT / "config" / "targets.local.yaml"
TARGETS_EXAMPLE = ROOT / "config" / "targets.example.yaml"
TARGETS_ENV = "BCC_TARGETS_FILE"              # optional override (the tests point it at a test copy)
PLATFORM = "tokopedia"
WIB = timezone(timedelta(hours=7))            # Asia/Jakarta, no daylight saving

USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/148.0.0.0 Safari/537.36")
MAX_ATTEMPTS = 3
DELAY_RANGE = (5.0, 15.0)

BLOCK_HINTS = ("captcha", "security check", "verifikasi", "verify you", "verify to continue",
               "unusual traffic", "akses ditolak", "access denied")


class BlockedError(RuntimeError):
    """The site showed a login wall / CAPTCHA / refusal. The run must stop (no retry tricks)."""


# ---------------------------------------------------------------- dates
def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def today_wib() -> date:
    """The scrape_date of a run = the calendar day in Jakarta when it runs (01:00 WIB)."""
    return utc_now().astimezone(WIB).date()


# ---------------------------------------------------------------- config
def targets_path() -> Path:
    """Which targets file to read: $BCC_TARGETS_FILE if set, else config/targets.local.yaml."""
    return Path(os.environ.get(TARGETS_ENV) or TARGETS_FILE)


def load_targets(path: Optional[Path] = None) -> dict[str, Any]:
    path = path or targets_path()
    if not path.exists():
        raise FileNotFoundError(
            f"{path} not found. Copy {TARGETS_EXAMPLE.relative_to(ROOT)} to "
            f"config/targets.local.yaml and put the real brands and product URLs in it "
            f"(that file is git-ignored).")
    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    products = cfg.get("products", [])
    terms = cfg.get("search_terms", [])
    if len(products) > 150 or len(terms) > 10:
        raise ValueError("Scope cap exceeded: max 150 product pages and 10 search terms per run")
    return cfg


# ---------------------------------------------------------------- html clean-up
_SCRIPT_STYLE_RE = re.compile(r"<(script|style|noscript)\b.*?</\1\s*>", re.S | re.I)
_SVG_RE = re.compile(r"<svg\b.*?</svg\s*>", re.S | re.I)
_IMG_RE = re.compile(r"<img\b[^>]*>", re.I)
_REVIEWER_NAME_RE = re.compile(r'(<span class="name">)[^<]*(</span>)', re.I)


def sanitize_html(html: str) -> str:
    """Make a page safe and small enough to keep in bronze.

    Removes scripts, styles, icons and images (parsers do not need them, and review photos
    are personal), and blanks reviewer names (CLAUDE.md: no usernames). Product text stays.
    """
    html = _SCRIPT_STYLE_RE.sub("", html)
    html = _SVG_RE.sub("<svg></svg>", html)
    html = _IMG_RE.sub("", html)
    return _REVIEWER_NAME_RE.sub(r"\1\2", html)


def looks_blocked(url: str, visible_text: str) -> bool:
    """True if the page is a CAPTCHA / verification / refusal page instead of real content."""
    low = (url + " " + visible_text[:3000]).lower()
    return any(h in low for h in BLOCK_HINTS) or "/verify" in url.lower()


# ---------------------------------------------------------------- browser
@dataclass
class PageResult:
    url: str
    final_url: str
    status: str                 # ok | BLOCKED | ERROR
    http_status: Optional[int]
    html: str                   # sanitized html ("" when not ok)
    error: str = ""
    attempts: int = 1


class BrowserSession:
    """One visible Chromium window reused for the whole run.

    Use as:  with BrowserSession() as s:  result = s.fetch(url)
    """

    def __init__(self, headless: bool = False, scroll_px: int = 1500, settle_ms: int = 6000) -> None:
        self.headless = headless
        self.scroll_px = scroll_px
        self.settle_ms = settle_ms
        self._pw = self._browser = self._page = None
        self._last_fetch = 0.0

    def __enter__(self) -> "BrowserSession":
        from playwright.sync_api import sync_playwright  # imported here so tests need no browser

        self._pw = sync_playwright().start()
        self._open()
        return self

    def __exit__(self, *exc: object) -> None:
        try:
            if self._browser and self._browser.is_connected():
                self._browser.close()
        finally:
            if self._pw:
                self._pw.stop()

    def _open(self) -> None:
        self._browser = self._pw.chromium.launch(headless=self.headless)
        ctx = self._browser.new_context(locale="id-ID", timezone_id="Asia/Jakarta",
                                        user_agent=USER_AGENT, viewport={"width": 1366, "height": 850})
        self._page = ctx.new_page()

    def _polite_pause(self) -> None:
        """Random 5-15 s gap between page loads (skipped before the very first one)."""
        if self._last_fetch:
            wait = random.uniform(*DELAY_RANGE) - (time.monotonic() - self._last_fetch)
            if wait > 0:
                time.sleep(wait)
        self._last_fetch = time.monotonic()

    def fetch(self, url: str, scroll_px: Optional[int] = None) -> PageResult:
        """Load one public page, scroll like a reader, return sanitized HTML.

        Network errors are retried (max 3 attempts, 20 s then 40 s backoff).
        A blocked page is NOT retried: BlockedError is raised so the caller stops the run.
        """
        last_error = ""
        for attempt in range(1, MAX_ATTEMPTS + 1):
            self._polite_pause()
            try:
                if self._browser is None or not self._browser.is_connected() or self._page.is_closed():
                    self._open()
                resp = self._page.goto(url, wait_until="domcontentloaded", timeout=45_000)
                self._page.wait_for_timeout(self.settle_ms)     # client-side rendering
                self._page.mouse.wheel(0, scroll_px or self.scroll_px)       # reviews / results render lower down
                self._page.wait_for_timeout(2_000)
                http_status = resp.status if resp else None
                text = self._page.inner_text("body") if self._page.locator("body").count() else ""
                if http_status in (403, 429) or looks_blocked(self._page.url, text):
                    raise BlockedError(f"{url} -> HTTP {http_status}, final url {self._page.url}")
                return PageResult(url, self._page.url, "ok", http_status,
                                  sanitize_html(self._page.content()), attempts=attempt)
            except BlockedError:
                raise
            except Exception as exc:  # timeouts, ERR_HTTP2_PROTOCOL_ERROR, closed window...
                last_error = f"{type(exc).__name__}: {str(exc).strip().splitlines()[0][:200] if str(exc).strip() else ''}"
                log.warning("attempt %d/%d failed for %s: %s", attempt, MAX_ATTEMPTS, url, last_error)
                if attempt < MAX_ATTEMPTS:
                    time.sleep(20 * attempt)
        return PageResult(url, "", "ERROR", None, "", error=last_error, attempts=MAX_ATTEMPTS)


# ---------------------------------------------------------------- output
def bronze_path(table: str, scrape_date: date) -> Path:
    return DATA_DIR / scrape_date.isoformat() / f"{table}.jsonl"


def write_jsonl(rows: Iterable[dict[str, Any]], path: Path) -> int:
    """Write one JSON object per line (the format BigQuery load jobs read). Returns row count."""
    path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
            n += 1
    return n


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def setup_logging() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
