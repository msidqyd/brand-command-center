# Dashboard design: Brand Command Center (Looker Studio)

Question it answers: **"What changed at the competitors, and do I need to act?"**

Rules: `mart` dataset only, `Competitor A-E` labels only, estimated numbers marked "(est.)".

## Style
- Canvas 1200 x 900, white background, one accent colour (dark blue).
- One fixed colour per brand on every page (Resource > Manage dimension value colors):
  A blue, B orange, C green, D purple, E blue-grey, DemoSkin red.
- Every page: title, one sentence of explanation, filters top right (date range, competitor).
- Footer: "Public Tokopedia data, updated daily. Brand names are masked."

## Page 1: Summary

    [ Title ]                                   [ Date ] [ Competitor ]
    [ Products tracked ] [ On promo ] [ Price drop >=10% ] [ Latest data ]
    [ Table: latest price changes, sorted from the biggest drop             ]
    [ Bar: search share per brand (est.) ] [ List: last 5 alerts            ]

| Element | Source | Field |
|---|---|---|
| 4 scorecards | `latest_price` | COUNT(product_id), SUM(is_promo), SUM(is_big_drop), MAX(scrape_date) |
| Change table | `latest_price` | product_alias, prev_price, price, price_change_pct, discount_pct |
| Share bar | `latest_share` | brand_label, est_search_share_pct |
| 5 alerts | `alerts_wib` | sent_wib, message |

In the table: conditional formatting, green if price_change_pct < 0, red if > 0.

## Page 2: Price & promo

    [ Title ]                          [ Date ] [ Competitor ] [ Product ]
    [ Line: price per product over time                                    ]
    [ Bar: current discount per product ]  [ Heatmap: product x date, discount ]

Source: `mart.price_watch` (line and heatmap), `latest_price` (bar).
Line: dimension scrape_date, breakdown product_alias, metric AVG(price).

## Page 3: Search & sales

    [ Title ]                                        [ Date ] [ Brand ]
    [ 100% area: search share per brand per day (est.)                     ]
    [ Line: 7-day units per brand (est.) ]  [ Scorecard: DemoSkin units    ]

Source: `mart.brand_share_est`. Write on the page: "Competitor units are estimates from the
rounded Sold counter, often 0."

Suggested addition: a **position per keyword** chart (line, Y axis reversed). The data is still
in `silver`, so it needs one new dbt model, `mart.search_position`.

## Page 4: Reviews & alert history

    [ Title ]                                              [ Competitor ]
    [ Stacked bar: praise vs complaint themes per competitor                ]
    [ Theme table: theme, type, mentions, reviews analysed                 ]
    [ Alert table: time (WIB), type, message                               ]

Source: `latest_themes`, `alerts_wib`. Write on the page: "Themes are made by AI from 3-20 reviews
per competitor; treat them as hints."

## Data source (Custom Query)
In Looker Studio: Add data > BigQuery > Custom Query > project `citric-bee-460614-c9`.
`mart.price_watch` and `mart.brand_share_est` are added directly as tables.
The rest use the queries below; name each one after its heading.

### latest_price
```sql
select *,
       if(promo_flag, 1, 0) as is_promo,
       if(price_change_pct <= -10, 1, 0) as is_big_drop
from `citric-bee-460614-c9.mart.price_watch`
where scrape_date = (select max(scrape_date) from `citric-bee-460614-c9.mart.price_watch`)
```

### latest_share
```sql
select *
from `citric-bee-460614-c9.mart.brand_share_est`
where scrape_date = (select max(scrape_date) from `citric-bee-460614-c9.mart.brand_share_est`)
  and not is_own_brand
```

### latest_themes
```sql
select competitor_label, theme, sentiment, mentions, reviews_analyzed, generated_date
from `citric-bee-460614-c9.mart.review_themes`
qualify generated_date = max(generated_date) over (partition by competitor_label)
```

### alerts_wib
```sql
select datetime(sent_at, 'Asia/Jakarta') as sent_wib, alert_type, competitor_label, message
from `citric-bee-460614-c9.mart.alerts`
where sent_at is not null and alert_type != 'weekly_summary'
```

## Looker Studio notes
- `price_change_pct`, `discount_pct` and `est_*_pct` are already percentages (for example -16.7).
  Leave them as Number; do not change them to the Percent type.
- The history is only a few days long so far. Line charts will look good after 2-4 weeks.
- Before sharing the link: Share > "Anyone with the link can view", and check that the data
  source credentials are "Owner's credentials" so visitors can see the numbers.
