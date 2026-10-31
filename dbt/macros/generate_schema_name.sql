{#
  Par défaut dbt préfixe les schémas personnalisés par le schéma cible
  (`staging_marts`). Ici chaque dossier de modèles vise un schéma PostgreSQL
  existant (staging, marts, rls) : on utilise le nom demandé tel quel.
#}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {%- if custom_schema_name is none -%}
        {{ target.schema }}
    {%- else -%}
        {{ custom_schema_name | trim }}
    {%- endif -%}
{%- endmacro %}
