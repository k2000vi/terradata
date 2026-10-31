-- Observations : débit converti en m³/s (unité usuelle), qualification lisible.
select
    code_station,
    date_obs,
    debit_moyen_ls / 1000.0                               as debit_moyen_m3s,
    code_statut::integer                                  as code_statut,
    libelle_statut,
    code_qualification::integer                           as code_qualification,
    libelle_qualification,
    code_qualification = 20                               as est_valide
from {{ source('brut', 'hydrometrie_observations') }}
where debit_moyen_ls is not null
