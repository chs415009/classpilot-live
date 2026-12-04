{#
  Use the configured schema name as-is (GOLD, REPORT) instead of dbt's default
  <target_schema>_<custom_schema>, so models land in the existing pipeline schemas.
#}
{% macro generate_schema_name(custom_schema_name, node) -%}
  {%- if custom_schema_name is none -%}
    {{ target.schema }}
  {%- else -%}
    {{ custom_schema_name | trim | upper }}
  {%- endif -%}
{%- endmacro %}
