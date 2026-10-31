-- Stations hydrométriques : date d'ouverture typée, point géographique.
select
    code_station,
    libelle_station,
    code_insee,
    libelle_commune,
    code_departement,
    code_cours_eau,
    libelle_cours_eau,
    nullif(date_ouverture, '')::timestamp::date           as date_ouverture,
    longitude,
    latitude,
    st_setsrid(st_makepoint(longitude, latitude), 4326)::geography as geo_point
from {{ source('brut', 'hydrometrie_stations') }}
