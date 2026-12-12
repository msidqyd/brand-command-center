-- Competitor prices per product per day, compared with the previous scrape of that product.
-- Public: competitor labels and product aliases only, never brand or product names.
with daily as (
    select d.*, p.product_alias
    from {{ ref('product_daily') }} as d
    join {{ ref('products') }} as p using (product_key)
),

with_prev as (
    select
        *,
        coalesce(original_price > price, false) as promo_flag,
        lag(scrape_date) over w as prev_scrape_date,
        lag(price) over w as prev_price,
        lag(coalesce(original_price > price, false)) over w as prev_promo_flag
    from daily
    window w as (partition by product_id order by scrape_date)
)

select
    product_day_id as price_watch_id,
    scrape_date,
    platform,
    competitor_label,
    product_id,
    product_alias,
    price,
    original_price,
    discount_pct,
    in_stock,
    prev_scrape_date,
    date_diff(scrape_date, prev_scrape_date, day) as days_since_prev,
    prev_price,
    price - prev_price as price_change,
    round(safe_divide(price - prev_price, prev_price) * 100, 1) as price_change_pct,
    -- promo = a crossed-out "before discount" price is shown
    promo_flag,
    promo_flag and prev_promo_flag is not null and not prev_promo_flag as new_promo_flag
from with_prev
