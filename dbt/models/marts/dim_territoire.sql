-- Dimension territoire : les trois territoires de démonstration (seed) avec leur
-- chef-lieu géolocalisé, prêt pour le rattachement des communes par proximité.
select
    code_territoire,
    nom_territoire,
    code_insee_chef_lieu,
    longitude,
    latitude,
    st_setsrid(st_makepoint(longitude, latitude), 4326)::geography as geo_point
from {{ ref('territoires') }}
