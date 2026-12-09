# Brand Command Center

Portfolio data-engineering demo: tracks 5 Indonesian skincare competitors on Tokopedia, adds a
fictional brand's own sales ("DemoSkin"), loads everything to BigQuery daily. Plan: `CLAUDE.md`.

## Milestone 1: what runs every day (`.github/workflows/daily.yml`, 01:00 WIB)
| Step | Command | Writes (`data/bronze/<date>/…` then BigQuery `bronze.…`) |
|---|---|---|
| Product pages | `python -m scraper.products` | `raw_product_snapshots` (cleaned page HTML + parsed fields) |
| Search ranking | `python -m scraper.search_rank` | `raw_search_results` (one row per result card) |
| Reviews | `python -m scraper.reviews` | `raw_reviews` (read from the saved product pages, no extra requests) |
| Own sales | `python scripts/gen_own_sales.py` | `raw_own_sales` (synthetic DemoSkin orders) |
| Load | `python -m loader.bq_load` | replaces today's partition of each table (safe to re-run) |

Targets (products, competitor labels A–E, search terms) live in `config/targets.yaml`.
Tokopedia refuses headless browsers, so scrapers open a normal browser window; on GitHub's Linux
servers it runs inside a virtual screen (`xvfb-run`). No logins, CAPTCHA solving or anti-bot tricks.

## Estimated metrics (`est_*`)
- `est_review_date` (raw_reviews): Tokopedia shows review dates as "5 bulan lalu" (5 months ago).
  Estimate = scrape_date minus the amount, with month = 30 days and year = 365 days.
  "Lebih dari 1 tahun lalu" (more than a year ago) gives the 1-year date, so it is a latest-possible date.

## Run locally (Windows PowerShell)
    & "$env:USERPROFILE\venvs\bcc\Scripts\Activate.ps1"
    pip install -r requirements.txt
    playwright install chromium
    python -m pytest -q                        # tests use saved pages only
    python -m scraper.products --limit 2       # opens a browser window; do not click in it
    python -m loader.bq_load --dry-run         # checks files without BigQuery

First-time BigQuery backfill of 90 days of own sales:

    python scripts/gen_own_sales.py --backfill 90
    python -m loader.bq_load --all-local

Fallback if GitHub Actions cannot load Tokopedia: `scripts/run_daily_local.ps1` with Task Scheduler.
