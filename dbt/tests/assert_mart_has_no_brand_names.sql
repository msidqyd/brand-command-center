-- ERROR: public tables (mart) must show "Competitor A-E", never a real brand name.
-- (In Dagster it shows as a check on mart/price_watch; it covers all mart tables.)
-- mart.alerts and mart.review_themes are written by Python, which applies the same rule itself.
-- Every mart row is turned into JSON text and searched for the brand keywords (dbt_project.yml).
{{ config(meta={'dagster': {'ref': {'name': 'price_watch'}}}) }}
{%- set pattern = var('brand_keywords') | join('|') %}
{%- set marts = ['price_watch', 'sales_momentum', 'brand_share_est'] %}
{% for m in marts %}
select '{{ m }}' as model_name, to_json_string(t) as row_json
from {{ ref(m) }} as t
where regexp_contains(lower(to_json_string(t)), r'{{ pattern }}')
{% if not loop.last %}union all{% endif %}
{% endfor %}
