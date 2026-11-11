-- Dernière prévision connue par station et jour visé, confrontée au débit réel
-- dès qu'il est observé (NULL tant que la date n'est pas atteinte). Sert à
-- Superset (courbe prévu / observé) et au suivi de la qualité du modèle.
with numerotees as (
    select
        *,
        row_number() over (partition by code_station, date_prevision order by calcule_le desc) as rang
    from {{ ref('stg_prevision_debit') }}
),

derniere_prevision as (
    select * from numerotees where rang = 1
)

select
    p.code_station,
    s.libelle_station,
    s.libelle_cours_eau,
    s.code_insee,
    c.nom                                     as nom_commune,
    c.code_territoire,
    p.date_observation,
    p.date_prevision,
    p.horizon_jours,
    p.debit_prevu_m3s,
    o.debit_moyen_m3s                         as debit_observe_m3s,
    o.debit_moyen_m3s - p.debit_prevu_m3s     as ecart_m3s,
    p.modele,
    p.version_modele,
    p.calcule_le
from derniere_prevision as p
inner join {{ ref('stg_hydrometrie_stations') }} as s on p.code_station = s.code_station
left join {{ ref('dim_commune') }} as c on s.code_insee = c.code_insee
left join {{ ref('stg_hydrometrie_observations') }} as o
    on p.code_station = o.code_station and p.date_prevision = o.date_obs
