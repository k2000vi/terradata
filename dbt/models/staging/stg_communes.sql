-- Communes nettoyées : types sûrs, point géographique PostGIS pour les calculs de distance.
select
    code_insee,
    nom,
    code_departement,
    code_region,
    codes_postaux,
    population::integer                                   as population,
    surface_ha::numeric(12, 2)                            as surface_ha,
    longitude,
    latitude,
    st_setsrid(st_makepoint(longitude, latitude), 4326)::geography as geo_point
from {{ source('brut', 'communes') }}
where code_insee is not null
