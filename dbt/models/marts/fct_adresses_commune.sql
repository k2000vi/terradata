-- Fait : nombre d'adresses par commune, avec le territoire pour la RLS.
with adresses as (
    select
        code_insee,
        count(*)                                   as nb_adresses,
        count(*) filter (where certifiee_commune)  as nb_adresses_certifiees
    from {{ ref('stg_adresses') }}
    group by code_insee
)

select
    c.code_insee,
    c.nom,
    c.code_territoire,
    coalesce(a.nb_adresses, 0)             as nb_adresses,
    coalesce(a.nb_adresses_certifiees, 0)  as nb_adresses_certifiees,
    c.population,
    round(coalesce(a.nb_adresses, 0) * 1000.0 / nullif(c.population, 0), 1) as adresses_pour_1000_hab
from {{ ref('dim_commune') }} as c
left join adresses as a on c.code_insee = a.code_insee
