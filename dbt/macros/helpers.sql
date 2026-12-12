{#- Short stable id for a product, safe to show publicly (the product_key contains the brand). -#}
{% macro product_id(product_key) -%}
    substr(to_hex(md5({{ product_key }})), 1, 10)
{%- endmacro %}

{#- Generic test: the column is > 0 (NULLs pass; use not_null for those). -#}
{% test positive(model, column_name) %}
select {{ column_name }} from {{ model }} where {{ column_name }} <= 0
{% endtest %}
