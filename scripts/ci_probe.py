"""Feasibility probe: can a normal (headed) Chromium window load ONE Tokopedia product page here?

Run on GitHub Actions inside a virtual screen:   xvfb-run -a python scripts/ci_probe.py
Run locally (a window opens):                    python scripts/ci_probe.py

Optional:  --search "sunscreen"  also loads one search page and saves it (used to make a test fixture).
Saves sanitized HTML + a screenshot under data/probe/ and exits 0 on success, 1 on failure.
No stealth or evasion: same browser settings as the real scrapers (scraper/common.py).
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from urllib.parse import quote_plus

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scraper.common import ROOT, BlockedError, BrowserSession, load_targets, setup_logging  # noqa: E402
from scraper.products import parse_product  # noqa: E402

log = logging.getLogger("ci_probe")
OUT = ROOT / "data" / "probe"


def main() -> int:
    setup_logging()
    ap = argparse.ArgumentParser()
    ap.add_argument("--index", type=int, default=0, help="which product in config/targets.local.yaml")
    ap.add_argument("--search", help="also load this search term's results page")
    opts = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    url = load_targets()["products"][opts.index]["url"]
    ok = True
    try:
        with BrowserSession() as session:
            res = session.fetch(url)
            log.info("product page: status=%s http=%s attempts=%s error=%s",
                     res.status, res.http_status, res.attempts, res.error)
            if res.status == "ok":
                (OUT / "product.html").write_text(res.html, encoding="utf-8")
                session._page.screenshot(path=str(OUT / "product.png"))
                fields = parse_product(res.html)
                log.info("parsed fields: %s", fields)
                ok = fields.get("price") is not None
            else:
                ok = False
            if opts.search:
                sres = session.fetch(f"https://www.tokopedia.com/search?st=product&q={quote_plus(opts.search)}")
                log.info("search page: status=%s http=%s error=%s", sres.status, sres.http_status, sres.error)
                if sres.status == "ok":
                    (OUT / "search.html").write_text(sres.html, encoding="utf-8")
                    session._page.screenshot(path=str(OUT / "search.png"))
    except BlockedError as exc:
        log.error("BLOCKED: %s", exc)
        ok = False
    log.info("RESULT: %s", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
