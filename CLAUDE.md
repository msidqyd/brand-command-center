# Brand Command Center — project brief for Claude Code

## What this is
A portfolio demo for Eki (Data Engineer, GMT+7). It tracks 5 competitor skincare brands on one Indonesian
marketplace (Shopee or TikTok Shop, decided by the spike test), merges that with a fictional brand's own
sales export ("DemoSkin", generated data), and delivers a daily-refreshing Looker Studio dashboard plus
Telegram alerts. Total running cost must stay at Rp 0 (free tiers only).

## How to work with me
- Build ONE milestone per session. Stop when the milestone's "done when" is met and summarise what changed.
- After writing code, explain the important parts in plain language so I can maintain it myself.
- Add tests for every parser and transformation. Use saved HTML/JSON fixtures, never live sites, in tests.
- Never commit secrets. Use `.env` (git-ignored) and keep `.env.example` up to date.
- Ask before adding a new dependency or a paid service.

## Scraping rules (non-negotiable)
- Public product and search pages only. No logins, no CAPTCHA solving, no bypassing anti-bot protections.
- One run per day, random 5–15 s delays between requests, max 3 retries with backoff, realistic headers.
- Scope cap: ≤150 product pages and ≤10 search terms per run.
- Store raw responses in bronze so parsers can be fixed and re-run without re-scraping.
- Do NOT store reviewer usernames, profile links or any personal data. Review text + stars + date only.
- In public outputs, competitors are shown as "Competitor A–E".

## Stack
- Python 3.11, Playwright, pandas, google-cloud-bigquery, pyyaml, python-dotenv, pytest
- BigQuery datasets: `bronze`, `silver`, `mart`
- dbt Core (BigQuery adapter) for silver + mart, with schema tests and source freshness
- GitHub Actions for the daily schedule (01:00 WIB = 18:00 UTC); fallback = local cron
- Telegram Bot API for alerts; Gemini API free tier for weekly review summaries
- Looker Studio reads only `mart` tables

## Repo layout
```
brand-command-center/
  CLAUDE.md
  README.md
  .env.example
  config/targets.example.yaml # labels A–E + placeholder URLs; real copy: targets.local.yaml (git-ignored)
  spike/test_platform.py
  scraper/products.py
  scraper/search_rank.py
  scraper/reviews.py
  loader/bq_load.py          # idempotent per scrape_date
  scripts/gen_own_sales.py   # 90 days of DemoSkin seller-center-style orders
  dbt/                       # models/silver, models/mart, tests
  alerts/telegram.py
  alerts/weekly_summary.py
  ai/review_themes.py
  config/selectors.yaml
  config/selectors.pending.yaml
  quality/validate.py
  repair/classify.py
  repair/ai_client.py        # provider fallback chain
  repair/repair.py
  run.py                     # one command: scrape → validate → repair → load → dbt → alerts
  tests/fixtures/
  .github/workflows/daily.yml
```

## Data model
bronze: raw_product_snapshots, raw_search_results, raw_reviews, raw_own_sales
silver: products, product_daily (price, original_price, discount_pct, sold_total, rating, review_count,
        in_stock), search_rank_daily, reviews, own_sales
mart:   price_watch (day-over-day price change, promo_flag), sales_momentum (est_units = weekly change in
        sold_total), brand_share_est, review_themes, alerts (type, message, created_at, sent_at)
Tests: unique/not_null keys, price > 0, accepted platform values, freshness error if no scrape in 26 h,
warning if sold_total decreases.

## Alerts
Daily after dbt: competitor price drop ≥10%, new promo price, brand moves ≥5 places on a search term,
pipeline problem (no fresh data in 26 h or <80% of pages scraped). Weekly: Monday 08:00 WIB summary, 5 bullets.

## Milestones
0. Spike: read price, original price, sold count, rating, review count from 10 URLs on each platform;
   report which fields were found. Done when: platform chosen.
1. Scrapers + loader + own-sales generator + daily workflow. Done when: 3 daily runs in a row land in bronze.
2. dbt silver + mart + tests, added to the workflow. Done when: `dbt build` passes and marts refresh daily.
3. Telegram alerts, weekly summary, AI review themes, README with architecture diagram.
   Done when: a real price-change alert arrives in Telegram.
4. Auto-repair, all in one command `python run.py`: scrape → validate → repair if needed → load → dbt → alerts.
   Done when: a deliberately broken selector is repaired on the next run, data loads, and an approval
   message arrives in Telegram.

## Auto-repair rules (milestone 4)
- All selectors live in `config/selectors.yaml`. The AI may only propose changes to selectors, never code.
- Validate after parsing: required fields present, price in a believable range, within ±50% of yesterday.
- Classify failures first. Blocked (HTTP 403/429, CAPTCHA, empty or login page) → stop, alert, NO AI call,
  no retry tricks. Layout changed → repair.
- Repair input: HTML trimmed to the product section (no script/style tags), 2–3 failing examples, current
  selectors. Output: JSON only, e.g. {"price": "...", "sold": "...", "rating": "..."}.
- Provider chain in `repair/ai_client.py` (OpenAI-compatible where possible), move on after 429/timeout:
  Gemini API free key (Flash/Flash-Lite) → Groq → OpenRouter `:free` → Mistral → GitHub Models → Ollama local.
  One account and one key per provider. Keys come from `.env`.
- Never send client-owned data (their sales exports) to free tiers; public marketplace HTML only.
- Accept a fix only if it passes on the failing pages AND 5 known-good fixtures. Max 2 attempts per run.
- Use an accepted fix for today's run, write it to `config/selectors.pending.yaml`, send the change to
  Telegram for approval. Only a human promotes it to `selectors.yaml`.
- Cache fixes by page-layout fingerprint to avoid repeat AI calls. Log every AI call (provider, tokens, result).

## Conventions
- Timestamps stored in UTC; display in Asia/Jakarta.
- Every estimated metric is named `est_*` and documented in the README.
- Small functions, type hints, logging (no print) in pipeline code.

## Decisions and status
- 2026-12-12 — **Portfolio polish (branch `portfolio-polish`, no new features).**
  - Real brands and URLs moved to git-ignored `config/targets.local.yaml` (+ `spike/urls.txt` untracked);
    tracked `config/targets.example.yaml` uses Competitor A–E. Tests use `tests/fixtures/targets.test.yaml`
    (invented brand "Glowra") via `BCC_TARGETS_FILE`. dbt gets the real `brand_keywords` at run time
    (`dbt build --vars`, `orchestration/dbt.py`); `dbt_project.yml` has placeholders.
  - Still contain real names (needed to run, user decides): `tests/fixtures/*.html`, the bronze JSONL
    fixture, `repair/known_good.json`, `tests/test_search_rank.py`, one key in `tests/test_repair.py`.
    Git history (repo is public) still has the names; not rewritten.
  - README is client-facing; setup → `docs/SETUP.md`, milestone notes → `docs/BUILD_LOG.md`,
    `docs/dashboard_design.md` in English. 168 tests pass; `run.py --no-scrape --date 2026-12-12` ok (dbt 57/57).
- 2026-12-12 — **Milestone 4 built: selectors in `config/selectors.yaml`, `quality/validate.py`,
  `repair/` (classify, ai_client, repair, approve), `run.py`. User confirmed the approval email
  arrived (12 Dec): Milestone 4 done. User approved the fix 14:42 WIB (`python -m repair.approve`);
  163 tests pass. Committed and merged to main 12 Dec (PR #1).**
  - Selectors are CSS (own small engine `scraper/css.py`, standard library) plus the spike's text
    patterns as fallback. A CSS miss rescued by the fallback counts as "layout changed" → repair.
  - `run.py` runs the SAME Dagster job `daily_run` in-process (no second pipeline); validate + repair
    is the asset `quality/product_snapshots` between `local/` and `bronze/raw_product_snapshots`, so
    the scheduled `.ps1` path got it too without being replaced. It never fails the run.
  - Blocked page anywhere → email, no AI, no repair that day. A single ±50% price jump with healthy
    selectors = "suspect value": loaded and mentioned, not repaired (12 Dec Competitor C +52% is real).
  - Known-good pages: `repair/known_good.json` (fixtures product_01/03/05/07/09). Accepted fixes put
    the new selector first and keep the old one as fallback. State/logs in `data/repair/`.
  - Demo, 12 Dec, saved pages only (`python run.py --no-scrape --date 2026-12-12`): price selector
    broken on purpose → Gemini (1 call, 29.6k tokens) fixed it → checks passed → day re-loaded (identical
    values) → `dbt build` 57/57 → approval email arrived (Gmail, 14:29 WIB). After approval, price
    keeps the demo's broken `lblPDPProductPriceNew` as a harmless 2nd fallback (may be deleted).
- 2026-12-12 — No data for 2026-12-11: the laptop was shut down (not asleep) from 10 Dec 22:54 to
  12 Dec 03:46, and Task Scheduler cannot wake a shut-down PC. Use Sleep overnight, on AC power.
  The catch-up run at 03:50 loaded everything but was marked failed: `dbt source freshness` ran
  inside `dbt_models`, before `bronze/pipeline_runs` was loaded (no dbt model reads it), so it
  measured the 10 Dec run. Fixed: freshness is now its own asset `checks/source_freshness` that
  depends on the bronze loads (test `test_freshness_waits_for_todays_bronze_load`).
  Data Studio report: English, 2 pages, owner credentials, link shared publicly by the user.
- 2026-12-10 — **Milestone 3 built: `alerts/`, `ai/review_themes.py`, weekly script, README diagram.**
  - `mart.alerts` and `mart.review_themes` are written by Python, not dbt. Master history is local
    (`data/alerts`, `data/ai`); the whole BigQuery table is replaced by a load job each run.
  - Dagster asset `mart/alerts` is the last step of `daily_run`; `run_daily_local.ps1` runs it again after
    the job so a failed job is still reported. Weekly: `scripts/register_weekly_task.ps1` (not yet run).
  - Telegram and Gemini called with the standard library (no new dependency). Gemini model
    `gemini-3.5-flash-lite`. `dbt build` and 104 tests passed.
  - 2026-12-10: user chose **Gmail** instead of Telegram (Telegram asked for payment at sign-up).
    `alerts/mail.py` (SMTP, standard library); Telegram stays as an unused alternative. Done when the
    price-drop alert arrives by email. Milestone 4 approval messages go the same way.
  - 2026-12-10: first real send by Gmail (10 alerts, incl. a -16.7% price drop) and first Gemini run
    (5 calls, 0 failed) worked. **User confirmed the email arrived: Milestone 3 done.**
    Weekly task "BrandCommandCenter Weekly" registered (first run 2026-12-14 08:00).
- 2026-12-09 — **Milestone 2 built: dbt Core (`dbt/`) + Dagster open source (`orchestration/`).**
  - Dagster job `daily_run`: scrape (one shared headed browser) → local JSONL → bronze load → `dbt build`
    → `dbt source freshness`. Runs in one process. No Dagster+ / cloud, no Dagster daemon or schedule.
  - Trigger: Windows Task Scheduler task "BrandCommandCenter Daily", 01:00 WIB, runs
    `scripts/run_daily_local.ps1` (`dagster job execute`). Wakes the PC only on AC power; runs late if missed.
    `DAGSTER_HOME` = `%USERPROFILE%\dagster_home\bcc` (outside OneDrive); UI: `scripts/dagster_ui.ps1`.
  - All dbt models are full-rebuild tables (no MERGE/DELETE) for the BigQuery sandbox. Mart = labels A–E,
    `product_id` hash and `product_alias` only; dbt test `assert_mart_has_no_brand_names` enforces it.
  - First `dbt build` in BigQuery passed: 9 tables, 49 tests. `scripts/run_daily.py` kept as a no-dbt fallback.
  - Done when: one scheduled run of `daily_run` scrapes, loads and builds (first one: 2026-12-10 01:00).
- 2026-12-09 — Milestone 1: scraping runs on the home PC (Tokopedia refuses GitHub's data-centre IPs);
  GitHub Actions runs tests + `dbt parse` only. BigQuery project `citric-bee-460614-c9`, location US, sandbox.
- 2026-12-03 — **Platform chosen: Tokopedia. Milestone 0 done.**
  - Tokopedia (10 pages, visible browser): price 10/10, original price 10/10, sold 10/10, rating 10/10,
    review count 10/10, blocked 0/10. No login needed; values checked against the page screenshots.
  - Tokopedia replaces "Shopee or TikTok Shop" everywhere above (it hosts TikTok Shop Indonesia since 2024).
  - Headless Chromium is refused by Tokopedia (`net::ERR_HTTP2_PROTOCOL_ERROR` on 10/10 pages). Milestone 1
    must run a normal headed browser; on GitHub Actions (Linux, no screen) that means a virtual display
    (`xvfb-run`). Verify this works in CI early in Milestone 1; fallback = local daily run.
  - No JSON-LD on Tokopedia pages: fields come from labelled text ("harga sebelum diskon", "Terjual",
    "bintang", "/ 5", "(N rating)"). Sold/review counts use "10 rb+", "96,9rb", "2.647" formats and need
    a number parser in Milestone 1.
  - Two Competitor D links are variants of one listing and share the same sold/review numbers.
- 2026-12-03 — Earlier spike rounds. **Neither Shopee nor TikTok Shop passed.**
  - Rule: price + sold + rating found on ≥8 of 10 pages, ≤2 blocked.
  - Shopee (10 pages): 0/10 for every field. 4 login walls ("Masuk Diperlukan"), 3 pages closed by the
    site mid-load, 1 other load error, 1 page loaded but price/sold/rating were hidden, 1 empty page.
  - TikTok Shop (3 pages; only 3 public links findable): 3/3 "Security Check" slider CAPTCHA, 0 fields.
  - Round 2 (headless, normal Chrome user-agent, "Bahasa Indonesia" clicked, scroll, screenshots):
    Shopee 10/10 redirected to `shopee.co.id/verify/traffic/error?is_logged_in=false&type=4` (bot-traffic
    login wall); TikTok 3/3 slider CAPTCHA. Language choice was not the cause. Stopped here: the only ways
    past are logging in or evading anti-bot checks, both forbidden by the scraping rules.
  - Brands used: 5 Indonesian skincare brands, shown as Competitor A–E (real names and links only in the git-ignored `config/targets.local.yaml` and `spike/urls.txt`).
  - Result: both rejected; Tokopedia tested instead (above).
- Env: venv at `%USERPROFILE%\venvs\bcc`, Python 3.11 (installed with `uv`, 2026-12-09). The old Python 3.9
  venv is kept as `%USERPROFILE%\venvs\bcc-py39`. Dagster 1.13, dbt-core 1.12, dbt-bigquery 1.12.
