-- Fait : débit moyen journalier par station, enrichi de la commune, du cours d'eau
-- et du territoire (via la commune de la station) pour la RLS Superset.
select
    o.code_station,
    s.libelle_station,
    s.libelle_cours_eau,
    s.code_insee,
    c.nom                      as nom_commune,
    c.code_territoire,
    o.date_obs,
    o.debit_moyen_m3s,
    o.libelle_qualification,
    o.est_valide
from {{ ref('stg_hydrometrie_observations') }} as o
inner join {{ ref('stg_hydrometrie_stations') }} as s on o.code_station = s.code_station
left join {{ ref('dim_commune') }} as c on s.code_insee = c.code_insee
