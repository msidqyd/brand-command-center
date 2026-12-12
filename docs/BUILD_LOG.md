# Build log

Portfolio data-engineering demo: tracks 5 Indonesian skincare competitors on Tokopedia, adds a
fictional brand's own sales ("DemoSkin"), loads everything to BigQuery daily. Plan: `CLAUDE.md`.

Milestone-by-milestone notes on how the system was built and why. Dated decisions are in
[CLAUDE.md](../CLAUDE.md) ("Decisions and status"). Setup steps are in [SETUP.md](SETUP.md).
Back to the [README](../README.md).

## Why scraping runs locally
Tokopedia refuses traffic from data-centre addresses. On a GitHub Actions runner (Microsoft Azure
address range), the 10 product pages loaded, but search pages were cut off with
`net::ERR_HTTP2_PROTOCOL_ERROR` from the second search onwards (3 of 5 terms refused on the first run,
2026-12-09). From a home internet connection the same pages load normally.
The site is clearly saying "not from here", and this pipeline respects that instead of evading it
(no proxies, no stealth plugins, no fingerprint changes). So the scrape runs once a day on the home PC,
which is also how a small brand team would realistically run it. Every run is recorded in
`bronze.pipeline_runs`, so the dashboard can show when data was last refreshed.

## Milestone 2: dbt + Dagster
```
local/raw_*  (JSONL files on this PC)  ->  bronze/raw_*  (BigQuery, loaded by Python)
   -> silver/*  (dbt: cleaned, one row per thing)  ->  mart/*  (dbt: what dashboards read)
```
- **Dagster** (`orchestration/`, open source, runs on this PC only) runs the whole chain as one
  job and shows each step, its logs and the lineage graph in a web UI. No Dagster daemon or
  schedule: Windows Task Scheduler starts the job at 01:00 WIB, because the laptop sleeps.
  - `orchestration/ingest.py`: scrape, reviews, own sales, run summary, bronze load. These call
    the same functions as `scripts/run_daily.py` and `loader/bq_load.py`.
  - `orchestration/dbt.py`: every dbt model becomes an asset (`silver/...`, `mart/...`); dbt tests
    become checks on those assets. A separate step, `checks/source_freshness`, runs
    `dbt source freshness` only after today's bronze tables (incl. `pipeline_runs`) are loaded,
    so it never measures yesterday's run.
  - `orchestration/definitions.py`: puts it together; job `daily_run` runs in one process.
- **dbt** (`dbt/`) builds `silver` and `mart` as plain tables, rebuilt in full every day (no
  MERGE/DELETE, so it works in the free BigQuery sandbox).

| Dataset.table | One row per | Notes |
|---|---|---|
| silver.products | competitor product | real brand/product names: internal only |
| silver.product_daily | product × day | pages that parsed OK |
| silver.search_rank_daily | day × search term × competitor | best first-page position, ads excluded |
| silver.reviews | review | de-duplicated by `review_id`, first time seen kept |
| silver.own_sales | DemoSkin order line | synthetic; `units_sold` = completed orders |
| mart.price_watch | product × day | change vs previous scrape, `promo_flag`, `new_promo_flag` |
| mart.sales_momentum | product × day | `est_units_1d`, `est_units_7d`, `est_units_per_day` |
| mart.brand_share_est | day × brand (A–E + DemoSkin) | `est_unit_share_pct`, `est_search_share_pct` |
| mart.alerts | alert | written by Python (Milestone 3), not by dbt |
| mart.review_themes | review theme × competitor × run | written by Python (Milestone 3) |

Mart tables show only `Competitor A–E`, `product_id` (a hash) and `product_alias`
("Competitor B · P2"). The dbt test `assert_mart_has_no_brand_names` fails the run if a real brand
name appears anywhere in a mart row.

dbt tests: unique/not-null keys, prices > 0, platform = `tokopedia`, labels A–E, stars 1–5.
Freshness: **error** if no product page parsed OK in 26 h (warning after 25 h).
**Warning** (does not stop the run) if a product's `sold_total` goes down.

Commands (PowerShell, from the repo folder, venv active):

    powershell -ExecutionPolicy Bypass -File scripts\dagster_ui.ps1     # UI: http://127.0.0.1:3000
    powershell -ExecutionPolicy Bypass -File scripts\run_daily_local.ps1 # the full daily run
    cd dbt; dbt build --profiles-dir .                                   # dbt alone (needs .env values set)

In the UI: "Assets" shows the lineage graph; "Runs" shows every daily run (Task Scheduler runs
included, because both use the same `DAGSTER_HOME` = `%USERPROFILE%\dagster_homecc`).
To re-build an earlier day: Launchpad -> resources -> `run_date.scrape_date: "2026-12-09"`, and
select only the bronze + dbt assets (the scrape assets always scrape *now*).

## Milestone 3: alerts, weekly summary, review themes

| Alert (daily, after dbt) | Rule |
|---|---|
| Price drop | 10% or more below the previous scrape of that product |
| New promo | a crossed-out price today, none at the previous scrape |
| Rank move | a brand moves 5 or more places on a search term (off page 1 counts as one after the last result) |
| Pipeline | no good page for 26 h, under 80% of target pages scraped, or the daily job failed |

Setup (Gmail, Telegram, Gemini, weekly task): [SETUP.md](SETUP.md).

New alerts are packed into one email (or Telegram message). Each alert has an id made from what happened
and when, so it is sent only once. A failed send is retried for 3 days.

**Where the history lives.** `data/alerts/alerts.jsonl` and `data/ai/review_themes.jsonl` on this
PC are the master copies. After each run the whole table is replaced in BigQuery (a free load
job), so dbt rebuilds and sandbox expiry lose nothing. Do not delete `data/`.

**Privacy.** Review themes send Gemini only public review text and stars (`silver.reviews`),
with brand names and contact details removed. Own-sales data never goes to a free AI tier.
Messages and `mart` use only `Competitor A-E`.

**Limit.** A PC that is switched off cannot send an alert. The stale-data alert arrives with the
next run.

## Milestone 4: validation and selector auto-repair
Where the parsers look on a page is configuration, not code: `config/selectors.yaml` (CSS
selectors per field, plus the text patterns used as a fallback). In `daily_run` a step
`quality/product_snapshots` sits between the scrape and the BigQuery load:

1. **Validate** (`quality/validate.py`): name, price, sold and rating present; price between
   Rp 1.000 and Rp 5.000.000; price within ±50% of the last known price. A selector that found
   nothing while the text fallback did is also flagged: the data is fine, the selector is not.
2. **Classify** (`repair/classify.py`): *blocked* (HTTP 403/429, CAPTCHA, login wall, empty page)
   → email, no AI, no retry. *Layout changed* → repair. A single price jump over 50% with healthy
   selectors is usually a real flash sale: it is loaded and mentioned, not "repaired".
3. **Repair** (`repair/repair.py`): first a cached fix for this page layout (fingerprint = the
   page's `data-testid`/`id` names + the broken fields), else the AI chain (`repair/ai_client.py`:
   Gemini → Groq → OpenRouter `:free` → Mistral → GitHub Models → Ollama; providers without a key
   are skipped). The AI gets the trimmed product section of 2–3 failing pages (no scripts, styles,
   reviews or images) and answers JSON `{field: selector}`. At most 2 attempts per run.
4. **Accept only if** every failing page then validates, no healthy page gets worse, and the 5
   known-good pages in `repair/known_good.json` still give exactly their hand-checked values.
5. An accepted fix is used for today's load, written to `config/selectors.pending.yaml` and sent
   by email. Nothing changes `selectors.yaml` until you run:

        python -m repair.approve --show     # what is waiting
        python -m repair.approve            # promote it (old file backed up in data/repair/backups)
        python -m repair.approve --reject   # drop it

Re-check a saved day by hand: `python -m quality.validate --date 2026-12-12` (report only) or
`python -m repair.repair --date 2026-12-12 --no-ai`. Every AI call is logged in
`data/repair/ai_calls.jsonl` (provider, model, tokens, seconds, result); each day's decision in
`data/repair/reports/<date>.json`. Only public Tokopedia HTML is ever sent to an AI provider.
