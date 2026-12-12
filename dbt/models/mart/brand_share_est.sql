-- Estimated share per brand per scrape day: Competitor A-E plus our own DemoSkin.
-- est_unit_share_pct:   share of est. units sold in the last 7 days (competitors: est_units_7d from
--                       the rounded "Terjual" counter; DemoSkin: real units from its own orders).
-- est_search_share_pct: share of first-page search listings across all tracked terms.
--                       DemoSkin is fictional and not on Tokopedia, so it has no search share.
with days as (
    select distinct scrape_date from {{ ref('product_daily') }}
),

labels as (
    select label as brand_label, false as is_own_brand
    from unnest({{ var('competitor_labels') | tojson }}) as label
    union all
    select '{{ var("own_brand") }}', true
),

-- Two listings can be variants of one product and share one counter (see config/targets.example.yaml):
-- count each (label, day, sold_total, rating_count) combination once.
competitor_units as (
    select scrape_date, competitor_label as brand_label, sum(est_units_7d) as est_units_7d
    from (
        select distinct m.scrape_date, m.competitor_label, m.sold_total, d.rating_count, m.est_units_7d
        from {{ ref('sales_momentum') }} as m
        join {{ ref('product_daily') }} as d on d.product_day_id = m.sales_momentum_id
        where m.est_units_7d is not null
    )
    group by scrape_date, competitor_label
),

own_units as (
    select days.scrape_date, '{{ var("own_brand") }}' as brand_label, sum(s.units_sold) as est_units_7d
    from days
    join {{ ref('own_sales') }} as s
        on s.order_date_wib between date_sub(days.scrape_date, interval 6 day) and days.scrape_date
    group by days.scrape_date
),

units as (
    select * from competitor_units
    union all
    select * from own_units
),

search as (
    select scrape_date, competitor_label as brand_label, sum(listings_on_page) as search_listings
    from {{ ref('search_rank_daily') }}
    group by scrape_date, competitor_label
),

search_totals as (
    select scrape_date, sum(results_on_page) as total_listings
    from (select distinct scrape_date, search_term, results_on_page from {{ ref('search_rank_daily') }})
    group by scrape_date
),

grid as (
    select
        d.scrape_date, l.brand_label, l.is_own_brand,
        u.est_units_7d,
        coalesce(s.search_listings, 0) as search_listings,
        t.total_listings
    from days as d
    cross join labels as l
    left join units as u using (scrape_date, brand_label)
    left join search as s using (scrape_date, brand_label)
    left join search_totals as t using (scrape_date)
)

select
    concat(format_date('%Y%m%d', scrape_date), '|', brand_label) as brand_share_id,
    scrape_date,
    brand_label,
    is_own_brand,
    est_units_7d,
    -- no share until competitors have a 7-day baseline (else DemoSkin would show 100%)
    if(countif(not is_own_brand and est_units_7d is not null) over (partition by scrape_date) = 0, null,
       round(safe_divide(est_units_7d, sum(est_units_7d) over (partition by scrape_date)) * 100, 1))
        as est_unit_share_pct,
    if(is_own_brand, null, search_listings) as search_listings,
    if(is_own_brand, null, round(safe_divide(search_listings, total_listings) * 100, 1))
        as est_search_share_pct
from grid
