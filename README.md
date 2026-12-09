# Brand Command Center

Portfolio data-engineering demo: tracks 5 Indonesian skincare competitors on Tokopedia, adds a
fictional brand's own sales ("DemoSkin"), loads everything to BigQuery daily. Plan: `CLAUDE.md`.

## Milestone 1: what runs every day (home PC, Task Scheduler, 01:00 WIB)
`scripts/run_daily_local.ps1` runs `python scripts/run_daily.py`, which does all steps below with one
browser window and writes a log to `data/logs/`. The steps can also be run one by one:

| Step | Command | Writes (`data/bronze/<date>/…` then BigQuery `bronze.…`) |
|---|---|---|
| Product pages | `python -m scraper.products` | `raw_product_snapshots` (cleaned page HTML + parsed fields) |
| Search ranking | `python -m scraper.search_rank` | `raw_search_results` (one row per result card) |
| Reviews | `python -m scraper.reviews` | `raw_reviews` (read from the saved product pages, no extra requests) |
| Own sales | `python scripts/gen_own_sales.py` | `raw_own_sales` (synthetic DemoSkin orders) |
| Run summary | (part of `run_daily.py`) | `pipeline_runs`: one row per run, pages attempted / OK / refused / error, duration, machine |
| Load | `python -m loader.bq_load` | replaces today's partition of each table (safe to re-run) |

GitHub Actions (`.github/workflows/daily.yml`) runs only the tests, on every push. They use saved
pages in `tests/fixtures/` and never touch live sites. Later milestones add dbt and alerts there.

Targets (products, competitor labels A–E, search terms) live in `config/targets.yaml`.
Tokopedia refuses headless browsers, so the scrapers open a normal browser window.
No logins, cookies, CAPTCHA solving or anything that hides automation.

## Why scraping runs locally
Tokopedia refuses traffic from data-centre addresses. On a GitHub Actions runner (Microsoft Azure
address range), the 10 product pages loaded, but search pages were cut off with
`net::ERR_HTTP2_PROTOCOL_ERROR` from the second search onwards (3 of 5 terms refused on the first run,
2026-12-09). From a home internet connection the same pages load normally.
The site is clearly saying "not from here", and this pipeline respects that instead of evading it
(no proxies, no stealth plugins, no fingerprint changes). So the scrape runs once a day on the home PC,
which is also how a small brand team would realistically run it. Every run is recorded in
`bronze.pipeline_runs`, so the dashboard can show when data was last refreshed.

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

Whole daily run by hand (same as Task Scheduler):

    powershell -ExecutionPolicy Bypass -File scriptsun_daily_local.ps1
