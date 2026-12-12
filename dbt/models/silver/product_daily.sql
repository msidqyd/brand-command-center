-- One row per product per scrape day, only pages that parsed OK with a price.
with ok as (
    select
        *,
        row_number() over (partition by product_key, scrape_date order by scraped_at desc) as rn
    from {{ source('bronze', 'raw_product_snapshots') }}
    where status = 'ok' and price is not null
)

select
    concat({{ product_id('product_key') }}, '_', format_date('%Y%m%d', scrape_date)) as product_day_id,
    scrape_date,
    scraped_at,
    platform,
    product_key,
    {{ product_id('product_key') }} as product_id,
    competitor_label,
    price,
    original_price,
    discount_pct,
    sold_text,
    sold_total,          -- Tokopedia shows rounded buckets ("10 rb+" = 10000)
    rating,
    rating_count,
    review_count,
    stock,
    in_stock,
    parser_version
from ok
where rn = 1
