-- Périmètre de chaque utilisateur Superset : une ligne par (utilisateur, territoire).
-- Superset applique sur les marts :
--   code_territoire in (select code_territoire from rls.perimetre_utilisateur
--                       where utilisateur = '{{ "{{ current_username() }}" }}')
-- Ajouter un droit = ajouter une ligne au seed, relancer dbt. Rien à toucher dans Superset.
select
    p.utilisateur,
    p.code_territoire,
    t.nom_territoire
from {{ ref('perimetres_utilisateurs') }} as p
inner join {{ ref('dim_territoire') }} as t on p.code_territoire = t.code_territoire
