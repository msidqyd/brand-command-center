{#- Use the folder's +schema as the dataset name exactly ("silver", "mart").
    dbt's default would glue it to the target dataset ("silver_mart"). -#}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {{ (custom_schema_name or target.schema) | trim }}
{%- endmacro %}
