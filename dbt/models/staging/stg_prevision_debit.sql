-- Prévisions brutes du flow `predire-debit` (ADR 0024), typées.
-- La table n'existe qu'après un premier run du flow : tant qu'elle manque, la vue
-- est vide (même structure) pour que `dbt build` reste vert sans le profil ml.
{% set relation = adapter.get_relation(database=target.database, schema='brut', identifier='prevision_debit') %}

{% if relation is none %}
select
    null::text              as code_station,
    null::date              as date_observation,
    null::date              as date_prevision,
    null::integer           as horizon_jours,
    null::double precision  as debit_prevu_m3s,
    null::text              as modele,
    null::text              as version_modele,
    null::timestamp         as calcule_le
where false
{% else %}
select
    code_station,
    date_observation,
    date_prevision,
    horizon_jours::integer                 as horizon_jours,
    debit_prevu_m3s::double precision      as debit_prevu_m3s,
    modele,
    version_modele,
    calcule_le
from {{ source('brut', 'prevision_debit') }}
{% endif %}
