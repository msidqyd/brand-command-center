# Brand Command Center

A small skincare brand cannot watch its competitors' prices, promos and search rankings on
Tokopedia every day by hand, so this system does it automatically and says when to act.

**Live dashboard:** [Looker Studio report](https://datastudio.google.com/reporting/f04ba61e-151f-4c94-8bbd-523d50bda33d) (public, view only)

## What it does
- Reads 10 public competitor product pages and 5 search-result pages on Tokopedia once a day.
- Merges them with the brand's own sales and loads everything into BigQuery (bronze → silver → mart).
- Builds daily metrics with dbt: price changes, promos, estimated sales momentum and brand share.
- Emails alerts for price drops of 10% or more, new promos, big ranking moves and pipeline problems,
  plus a weekly summary with AI-generated review themes.
- Checks every scrape; if Tokopedia changes its page layout, an AI proposes a selector fix that is
  tested and then waits for a human to approve it.

## Screenshots
![Dashboard summary page](docs/img/dashboard-summary.png)

![Dashboard price and promo page](docs/img/dashboard-price.png)

Daily alert email:

![Daily alert email](docs/img/alert-email.png)

Selector-repair approval email:

![Selector-repair approval email](docs/img/repair-approval-email.png)

## Architecture
```mermaid
flowchart LR
    subgraph PC["Home PC (Windows Task Scheduler)"]
        direction TB
        S["Scrapers<br/>(visible browser)"] --> F["Local JSONL<br/>data/bronze"]
        F <--> Q["Validate +<br/>selector repair"]
        G["DemoSkin sales<br/>generator"] --> F
        H["Alert and theme history<br/>data/alerts, data/ai"]
    end
    T["Tokopedia<br/>public pages"] --> S
    subgraph BQ["BigQuery sandbox (free)"]
        direction TB
        B["bronze"] -->|dbt| SI["silver"]
        SI -->|dbt| M["mart"]
    end
    F -->|"load jobs<br/>(daily 01:00 WIB)"| B
    M --> A["alerts<br/>(daily)"]
    SI --> A
    M --> W["weekly summary<br/>(Mon 08:00 WIB)"]
    SI -->|"public review text only"| R["review themes<br/>(weekly)"]
    R <--> GM["Gemini API<br/>free tier"]
    R -->|mart.review_themes| M
    A --> H
    A -->|mart.alerts| M
    R --> H
    A --> TG["Gmail or Telegram"]
    Q <-->|"public page HTML only"| AI["AI chain<br/>(Gemini first)"]
    Q -->|"fix for approval"| TG
    W --> TG
    M --> L["Looker Studio"]
```
Dagster runs the daily chain (scrape, validate + repair, load, dbt, alerts) as one job, `daily_run`. The weekly
script runs the review themes and then the summary.

## Key facts
- **Per run:** 10 product pages and 5 search terms (scope cap: 150 pages, 10 terms), with random
  5–15 s pauses between requests.
- **Tests:** 168 automated tests pass, using saved pages only (they never visit the live site).
- **dbt:** 8 models (5 silver, 3 mart); `dbt build` passes 57 of 57 models and tests, including
  a test that fails the run if a real brand name reaches a mart table.
- **Self-repair demo (12 Dec 2026, saved pages):** the price selector was broken on purpose. The
  AI (Gemini, 1 call) proposed a fix, the fix passed the checks on the failing pages and on 5
  hand-checked pages, the day was re-loaded, `dbt build` passed 57/57 and an approval email
  arrived. The fix went live only after it was approved by hand (`python -m repair.approve`).

## Honest limits
- **Public pages only.** No logins, no CAPTCHA solving, no bypassing anti-bot protection. A refused page is
  never worked around: it is recorded and reported by email. Tokopedia refuses data-centre
  addresses, so scraping runs on a home PC; GitHub Actions only runs the tests.
- **Estimated metrics.** Sales and share figures come from Tokopedia's rounded public "sold"
  counter, so every such metric is named `est_*` and is a trend signal, not real sales.
- **One marketplace** (Tokopedia) and 5 competitors, shown as Competitor A–E.
- **DemoSkin is fictional.** The brand's "own sales" are generated data, not a real seller's export.
- A PC that is switched off does not run; the next run reports the missing data.

<details>
<summary>Estimated metrics (<code>est_*</code>) in detail</summary>

## Estimated metrics (`est_*`)
- `est_review_date` (raw_reviews): Tokopedia shows review dates as "5 bulan lalu" (5 months ago).
  Estimate = scrape_date minus the amount, with month = 30 days and year = 365 days.
  "Lebih dari 1 tahun lalu" (more than a year ago) gives the 1-year date, so it is a latest-possible date.
- `est_units_1d`, `est_units_7d` (mart.sales_momentum): units sold, estimated from Tokopedia's
  public "Terjual" (sold) counter: today's value minus the value at the previous scrape (1d) or at
  the nearest scrape 7–10 days earlier (7d). Never below 0. The counter is rounded ("10 rb+" = at
  least 10,000), so the estimate moves in steps and is often 0 for big sellers: it is a
  lower-bound trend signal, not real sales. Empty until a product has 7 days of history.
- `est_units_per_day`: `est_units_7d` divided by the days between the two scrapes.
- `est_unit_share_pct` (mart.brand_share_est): each brand's share of the summed 7-day units across
  Competitor A–E (`est_units_7d`) and DemoSkin (real units from its own synthetic orders, last
  7 days). Two listings that share one counter (same brand, same sold count and rating count on
  the same day, e.g. two variants of one Competitor D listing) are counted once. Empty until competitors
  have a 7-day baseline.
- `est_search_share_pct`: a competitor's listings on the first results page of all tracked search
  terms, divided by all listings on those pages. Ads excluded. DemoSkin has none (fictional brand).
- `mentions` (mart.review_themes): the AI model's own count of reviews that mention a theme. Treat it as approximate.

</details>

## Run it yourself
Setup, configuration and commands: [docs/SETUP.md](docs/SETUP.md).
How it was built, milestone by milestone: [docs/BUILD_LOG.md](docs/BUILD_LOG.md).
Dashboard layout and queries: [docs/dashboard_design.md](docs/dashboard_design.md).
