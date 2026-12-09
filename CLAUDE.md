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
  config/targets.yaml        # product URLs, competitor labels, search terms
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
  - Two Originote links are variants of one listing and share the same sold/review numbers.
- 2026-12-03 — Earlier spike rounds. **Neither Shopee nor TikTok Shop passed.**
  - Rule: price + sold + rating found on ≥8 of 10 pages, ≤2 blocked.
  - Shopee (10 pages): 0/10 for every field. 4 login walls ("Masuk Diperlukan"), 3 pages closed by the
    site mid-load, 1 other load error, 1 page loaded but price/sold/rating were hidden, 1 empty page.
  - TikTok Shop (3 pages; only 3 public links findable): 3/3 "Security Check" slider CAPTCHA, 0 fields.
  - Round 2 (headless, normal Chrome user-agent, "Bahasa Indonesia" clicked, scroll, screenshots):
    Shopee 10/10 redirected to `shopee.co.id/verify/traffic/error?is_logged_in=false&type=4` (bot-traffic
    login wall); TikTok 3/3 slider CAPTCHA. Language choice was not the cause. Stopped here: the only ways
    past are logging in or evading anti-bot checks, both forbidden by the scraping rules.
  - Brands used: Somethinc, Avoskin, Azarine, The Originote, Npure (links in `spike/urls.txt`).
  - Result: both rejected; Tokopedia tested instead (above).
- Env: venv at `%USERPROFILE%\venvs\bcc`, currently Python 3.9 (only version installed). Install Python 3.11
  before Milestone 1.
