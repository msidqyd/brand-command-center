-- Estimated units sold per competitor product, from the change in Tokopedia's "Terjual" counter.
-- est_units_7d = sold_total today minus sold_total 7 days earlier (nearest scrape 7-10 days back).
-- The counter is rounded ("10 rb+"), so estimates move in steps and are often 0. See README.
with daily as (
    select d.*, p.product_alias
    from {{ ref('product_daily') }} as d
    join {{ ref('products') }} as p using (product_key)
),

prev_day as (
    select
        *,
        lag(sold_total) over (partition by product_id order by scrape_date) as prev_sold_total,
        lag(scrape_date) over (partition by product_id order by scrape_date) as prev_scrape_date
    from daily
),

week_baseline as (
    select
        cur.product_day_id,
        base.scrape_date as baseline_date,
        base.sold_total as baseline_sold_total,
        row_number() over (partition by cur.product_day_id order by base.scrape_date desc) as rn
    from daily as cur
    join daily as base
        on base.product_id = cur.product_id
        and base.scrape_date between date_sub(cur.scrape_date, interval 10 day)
                                 and date_sub(cur.scrape_date, interval 7 day)
)

select
    p.product_day_id as sales_momentum_id,
    p.scrape_date,
    p.platform,
    p.competitor_label,
    p.product_id,
    p.product_alias,
    p.sold_total,
    p.prev_scrape_date,
    greatest(p.sold_total - p.prev_sold_total, 0) as est_units_1d,
    b.baseline_date,
    b.baseline_sold_total,
    greatest(p.sold_total - b.baseline_sold_total, 0) as est_units_7d,
    round(safe_divide(greatest(p.sold_total - b.baseline_sold_total, 0),
                      date_diff(p.scrape_date, b.baseline_date, day)), 1) as est_units_per_day,
    coalesce(p.sold_total < p.prev_sold_total, false) as sold_total_decreased
from prev_day as p
left join week_baseline as b
    on b.product_day_id = p.product_day_id and b.rn = 1
