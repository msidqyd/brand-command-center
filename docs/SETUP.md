# Setup and running

How to install, configure and run Brand Command Center on a Windows PC. Back to the [README](../README.md).

## Run locally (Windows PowerShell)
    & "$env:USERPROFILE\venvs\bcc\Scripts\Activate.ps1"
    pip install -r requirements.txt
    playwright install chromium
    copy config\targets.example.yaml config\targets.local.yaml   # then put real brands + public URLs in it
    copy .env.example .env                                         # then fill in the values
    python -m pytest -q                        # tests use saved pages only (no targets.local.yaml needed)
    python -m scraper.products --limit 2       # opens a browser window; do not click in it
    python -m loader.bq_load --dry-run         # checks files without BigQuery

`config/targets.local.yaml` holds the real competitor brands and product URLs. It is git-ignored;
the scraper stops with a clear message if it is missing.

First-time BigQuery backfill of 90 days of own sales:

    python scripts/gen_own_sales.py --backfill 90
    python -m loader.bq_load --all-local

Whole daily run by hand, one command (the same Dagster job Task Scheduler runs):

    python run.py                                  # scrape -> validate -> repair -> load -> dbt -> alerts
    python run.py --no-scrape --date 2026-12-12    # re-run a saved day without visiting Tokopedia

Or exactly what Task Scheduler runs:

    powershell -ExecutionPolicy Bypass -File scripts\run_daily_local.ps1

## What runs every day (home PC, Task Scheduler, 01:00 WIB)
`scripts/run_daily_local.ps1` runs the Dagster job `daily_run` (see [BUILD_LOG.md](BUILD_LOG.md#milestone-2-dbt--dagster)): the
Python steps in this table, then dbt. `python scripts/run_daily.py` still does the Python steps
alone (no dbt) as a fallback. The steps can also be run one by one:

| Step | Command | Writes (`data/bronze/<date>/…` then BigQuery `bronze.…`) |
|---|---|---|
| Product pages | `python -m scraper.products` | `raw_product_snapshots` (cleaned page HTML + parsed fields) |
| Search ranking | `python -m scraper.search_rank` | `raw_search_results` (one row per result card) |
| Reviews | `python -m scraper.reviews` | `raw_reviews` (read from the saved product pages, no extra requests) |
| Own sales | `python scripts/gen_own_sales.py` | `raw_own_sales` (synthetic DemoSkin orders) |
| Run summary | (part of `run_daily.py`) | `pipeline_runs`: one row per run, pages attempted / OK / refused / error, duration, machine |
| Load | `python -m loader.bq_load` | replaces today's partition of each table (safe to re-run) |

GitHub Actions (`.github/workflows/daily.yml`) runs only the tests, on every push. They use saved
pages in `tests/fixtures/` and never touch live sites. It also runs `dbt parse`.

Targets (products, competitor labels A–E, search terms) live in `config/targets.local.yaml` (git-ignored; copy `config/targets.example.yaml`).
Tokopedia refuses headless browsers, so the scrapers open a normal browser window.
No logins, cookies, CAPTCHA solving or anything that hides automation.

## Gmail setup (once)
1. Turn on 2-Step Verification: https://myaccount.google.com/security
2. Create an app password: https://myaccount.google.com/apppasswords
3. Put both into `.env`: `GMAIL_ADDRESS=...` and `GMAIL_APP_PASSWORD=...`
4. Test, then send whatever is waiting:

       & "$env:USERPROFILE\venvs\bcc\Scripts\python.exe" -m alerts.telegram --test
       & "$env:USERPROFILE\venvs\bcc\Scripts\python.exe" -m alerts.telegram

The module is called `alerts.telegram` for historical reasons; it sends by Gmail when Gmail is set.

## Telegram setup (instead of Gmail)
1. In Telegram, open **@BotFather**, send `/newbot`, choose a name and a username ending in `bot`.
2. Copy the token it gives you into `.env`: `TELEGRAM_BOT_TOKEN=...` (it is a password).
3. Open your new bot in Telegram and send it any message, for example `hi`.
4. In PowerShell, in the repo folder:

       & "$env:USERPROFILE\venvs\bcc\Scripts\python.exe" -m alerts.telegram --get-chat-id

5. Put the number into `.env`: `TELEGRAM_CHAT_ID=...`
6. Test, then send whatever is waiting:

       & "$env:USERPROFILE\venvs\bcc\Scripts\python.exe" -m alerts.telegram --test
       & "$env:USERPROFILE\venvs\bcc\Scripts\python.exe" -m alerts.telegram

## Gemini key (once)
1. Open https://aistudio.google.com/apikey with your Google account and click **Create API key**.
   Choose a project **without billing**, so it stays on the free tier.
2. Put it into `.env`: `GEMINI_API_KEY=...`
3. Try it:

       & "$env:USERPROFILE\venvs\bcc\Scripts\python.exe" -m ai.review_themes

## Weekly schedule (once)
    powershell -ExecutionPolicy Bypass -File scripts\register_weekly_task.ps1

Preview without sending anything: add `--dry-run` to `alerts.telegram`, `alerts.weekly_summary`
or `ai.review_themes`.
