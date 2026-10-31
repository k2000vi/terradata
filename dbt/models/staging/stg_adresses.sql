-- Adresses BAN : on garde l'essentiel et on exclut les lignes sans commune.
-- L'export BAN contient parfois plusieurs positions pour un même identifiant
-- (ex. « entrée » et « bâtiment ») : on ne garde qu'une ligne par adresse, en
-- préférant la position d'entrée, la plus utile pour la géolocalisation.
select distinct on (id)
    id                                   as id_adresse,
    code_insee,
    numero::integer                      as numero,
    nullif(rep, '')                      as repetition,
    nom_voie,
    code_postal,
    lon                                  as longitude,
    lat                                  as latitude,
    type_position,
    certification_commune::integer = 1   as certifiee_commune
from {{ source('brut', 'adresses') }}
where code_insee is not null
order by id, (type_position = 'entrée') desc, lon, lat
