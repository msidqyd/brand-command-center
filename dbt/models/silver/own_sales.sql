-- DemoSkin order lines (synthetic), one row per order line. units_sold counts completed orders only.
with ranked as (
    select
        *,
        row_number() over (partition by order_id, order_line order by scrape_date desc) as rn
    from {{ source('bronze', 'raw_own_sales') }}
)

select
    concat(order_id, '-', cast(order_line as string)) as order_line_id,
    order_id,
    order_line,
    scrape_date,
    order_created_at,                                          -- UTC
    date(order_created_at, 'Asia/Jakarta') as order_date_wib,
    'tokopedia' as platform,                                   -- simulated seller-center export
    order_status,
    order_status = 'Selesai' as is_completed,
    sku,
    product_name,
    quantity,
    if(order_status = 'Selesai', quantity, 0) as units_sold,
    unit_list_price,
    discount_pct,
    unit_paid_price,
    line_total,
    shipping_fee,
    payment_method,
    courier,
    shipping_province,
    brand,
    is_synthetic
from ranked
where rn = 1
