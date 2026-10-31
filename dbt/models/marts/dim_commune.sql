-- Dimension commune : chaque commune est rattachée au territoire dont le chef-lieu
-- est le plus proche (distance géodésique PostGIS). C'est cette colonne
-- `code_territoire` que la RLS Superset filtre.
with communes as (
    select * from {{ ref('stg_communes') }}
),

territoires as (
    select * from {{ ref('dim_territoire') }}
),

rattachement as (
    select
        c.code_insee,
        t.code_territoire,
        round((st_distance(c.geo_point, t.geo_point) / 1000.0)::numeric, 1) as distance_chef_lieu_km,
        row_number() over (partition by c.code_insee order by st_distance(c.geo_point, t.geo_point)) as rang
    from communes as c
    cross join territoires as t
)

select
    c.code_insee,
    c.nom,
    c.code_departement,
    c.code_region,
    c.codes_postaux,
    c.population,
    c.surface_ha,
    round(c.population / nullif(c.surface_ha, 0) * 100, 1) as densite_hab_km2,
    c.longitude,
    c.latitude,
    r.code_territoire,
    r.distance_chef_lieu_km
from communes as c
inner join rattachement as r
    on c.code_insee = r.code_insee and r.rang = 1
