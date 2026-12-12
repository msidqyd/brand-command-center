-- One row per tracked competitor product (latest known name/shop/url).
-- Internal: contains real brand and product names. Marts expose only product_id / product_alias.
with snaps as (
    select * from {{ source('bronze', 'raw_product_snapshots') }}
),

latest as (
    select
        product_key, platform, brand, competitor_label, url, product_name, shop_name,
        -- prefer the newest page that parsed OK, else the newest attempt
        row_number() over (
            partition by product_key
            order by if(status = 'ok', 0, 1), scrape_date desc, scraped_at desc
        ) as rn
    from snaps
),

seen as (
    select
        product_key,
        min(scrape_date) as first_seen_date,
        max(scrape_date) as last_seen_date,
        max(if(status = 'ok', scrape_date, null)) as last_ok_date
    from snaps
    group by product_key
)

select
    l.product_key,
    {{ product_id('l.product_key') }} as product_id,
    l.competitor_label,
    -- display name for dashboards, e.g. "Competitor B · P2" (numbered by first appearance)
    concat(l.competitor_label, ' · P', cast(row_number() over (
        partition by l.competitor_label order by s.first_seen_date, l.product_key) as string)) as product_alias,
    l.platform,
    l.brand,
    l.product_name,
    l.shop_name,
    l.url,
    s.first_seen_date,
    s.last_seen_date,
    s.last_ok_date
from latest as l
join seen as s using (product_key)
where l.rn = 1
