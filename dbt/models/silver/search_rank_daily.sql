-- One row per (scrape day, search term, competitor) that appeared on the first results page.
-- A competitor missing for a term/day was not on the first page. Ads are left out.
with results as (
    select *
    from {{ source('bronze', 'raw_search_results') }}
    where status = 'ok' and not coalesce(is_ad, false)
),

terms as (
    select scrape_date, search_term, max(result_count) as results_on_page
    from results
    group by scrape_date, search_term
)

select
    concat(format_date('%Y%m%d', r.scrape_date), '|', r.search_term, '|', r.competitor_label) as search_rank_id,
    r.scrape_date,
    any_value(r.platform) as platform,
    r.search_term,
    r.competitor_label,
    min(r.position) as best_position,
    count(*) as listings_on_page,
    countif(r.position <= 10) as listings_top10,
    any_value(t.results_on_page) as results_on_page
from results as r
join terms as t using (scrape_date, search_term)
where r.competitor_label is not null
group by r.scrape_date, r.search_term, r.competitor_label
