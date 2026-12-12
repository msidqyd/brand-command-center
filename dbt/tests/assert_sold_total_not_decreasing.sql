-- WARNING (not error): Tokopedia's "Terjual" counter should only go up. A drop usually means
-- the site changed its rounding or the parser misread the number. Worth a look, not a stop.
{{ config(severity='warn') }}

select product_day_id, product_id, scrape_date, sold_total, prev_sold_total
from (
    select
        product_day_id, product_id, scrape_date, sold_total,
        lag(sold_total) over (partition by product_id order by scrape_date) as prev_sold_total
    from {{ ref('product_daily') }}
)
where sold_total < prev_sold_total
