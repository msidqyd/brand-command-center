-- One row per review, de-duplicated by review_id (the same review is re-read every day).
-- Kept: the first time we saw it (its date estimate is most accurate then). No reviewer data.
with ranked as (
    select
        *,
        row_number() over (partition by review_id order by scrape_date, position) as rn,
        min(scrape_date) over (partition by review_id) as first_seen_date,
        max(scrape_date) over (partition by review_id) as last_seen_date
    from {{ source('bronze', 'raw_reviews') }}
    where review_id is not null
)

select
    review_id,
    platform,
    product_key,
    {{ product_id('product_key') }} as product_id,
    competitor_label,
    stars,
    review_text,
    variant,
    date_text as date_text_first_seen,
    est_review_date,       -- estimate from "5 bulan lalu"; see README est_* section
    first_seen_date,
    last_seen_date,
    parser_version
from ranked
where rn = 1
