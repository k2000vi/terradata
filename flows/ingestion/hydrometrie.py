"""Ingestion hydrométrique Hub'Eau : stations et débits moyens journaliers.

Source : https://hubeau.eaufrance.fr/api/v2/hydrometrie (API publique, pagination
par curseur). La grandeur `QmnJ` est le débit moyen journalier en l/s.
Cibles : `brut.hydrometrie_stations` et `brut.hydrometrie_observations` (hypertable
TimescaleDB partitionnée par date).
"""

from datetime import date, timedelta

import polars as pl
from prefect import flow, get_run_logger, task

from outils.chargement import convertir_en_hypertable, deposer_dans_le_lac, ecrire_table
from outils.lineage import dataset_http, dataset_postgres, dataset_s3, publier_lineage
from outils.telechargement import parcourir_pages_hubeau

URL_STATIONS = "https://hubeau.eaufrance.fr/api/v2/hydrometrie/referentiel/stations"
URL_OBSERVATIONS = "https://hubeau.eaufrance.fr/api/v2/hydrometrie/obs_elab"
TAILLE_PAGE = 10_000  # maximum accepté par Hub'Eau v2
STATIONS_PAR_APPEL = 20  # limite prudente de codes dans un même paramètre `code_entite`


@task(retries=3, retry_delay_seconds=15)
def telecharger_stations(departement: str) -> pl.DataFrame:
    """Récupère les stations en service d'un département."""
    champs = (
        "code_station,libelle_station,code_commune_station,libelle_commune,code_departement,"
        "code_cours_eau,libelle_cours_eau,longitude_station,latitude_station,date_ouverture_station"
    )
    lignes = parcourir_pages_hubeau(
        URL_STATIONS,
        {"code_departement": departement, "en_service": "true", "fields": champs, "size": TAILLE_PAGE},
    )
    return pl.from_dicts(lignes, infer_schema_length=None).rename(
        {
            "code_commune_station": "code_insee",
            "longitude_station": "longitude",
            "latitude_station": "latitude",
            "date_ouverture_station": "date_ouverture",
        }
    )


@task(retries=3, retry_delay_seconds=15)
def telecharger_observations(codes_stations: list[str], date_debut: date) -> pl.DataFrame:
    """Récupère les débits moyens journaliers d'un lot de stations depuis `date_debut`."""
    champs = ",".join(
        [
            "code_station",
            "date_obs_elab",
            "resultat_obs_elab",
            "code_statut",
            "libelle_statut",
            "code_qualification",
            "libelle_qualification",
        ]
    )
    lignes = parcourir_pages_hubeau(
        URL_OBSERVATIONS,
        {
            "code_entite": ",".join(codes_stations),
            "grandeur_hydro_elab": "QmnJ",
            "date_debut_obs_elab": date_debut.isoformat(),
            "fields": champs,
            "size": TAILLE_PAGE,
        },
    )
    if not lignes:
        return pl.DataFrame()
    return pl.from_dicts(lignes, infer_schema_length=None).select(
        code_station=pl.col("code_station"),
        date_obs=pl.col("date_obs_elab").str.to_date(),
        debit_moyen_ls=pl.col("resultat_obs_elab").cast(pl.Float64),
        code_statut=pl.col("code_statut").cast(pl.Int64),
        libelle_statut=pl.col("libelle_statut"),
        code_qualification=pl.col("code_qualification").cast(pl.Int64),
        libelle_qualification=pl.col("libelle_qualification"),
    )


def decouper(liste: list[str], taille: int) -> list[list[str]]:
    """Découpe une liste en lots de `taille` éléments."""
    return [liste[i : i + taille] for i in range(0, len(liste), taille)]


@flow(name="ingestion-hydrometrie")
def ingestion_hydrometrie(departements: list[str] | None = None, nb_jours: int = 365) -> dict[str, int]:
    """Charge stations et débits journaliers des départements demandés.

    Args:
        departements: Codes de département (défaut : Dordogne).
        nb_jours: Profondeur d'historique à charger.

    Returns:
        Nombre de lignes par table.
    """
    journal = get_run_logger()
    departements = departements or ["24"]
    date_debut = date.today() - timedelta(days=nb_jours)

    stations = pl.concat([telecharger_stations(departement) for departement in departements])
    uri_stations = deposer_dans_le_lac(stations, "hydrometrie_stations")
    nb_stations = ecrire_table(stations, "brut", "hydrometrie_stations")

    lots = decouper(stations["code_station"].to_list(), STATIONS_PAR_APPEL)
    observations = pl.concat([telecharger_observations(lot, date_debut) for lot in lots])
    uri_observations = deposer_dans_le_lac(observations, "hydrometrie_observations")
    nb_observations = ecrire_table(observations, "brut", "hydrometrie_observations")
    convertir_en_hypertable("brut", "hydrometrie_observations", "date_obs")

    journal.info(
        "brut.hydrometrie_stations : %d stations ; brut.hydrometrie_observations : %d mesures",
        nb_stations,
        nb_observations,
    )
    publier_lineage(
        "ingestion-hydrometrie-stations",
        entrees=[dataset_http(URL_STATIONS)],
        sorties=[dataset_s3(uri_stations), dataset_postgres("brut", "hydrometrie_stations", stations.schema)],
        nb_lignes=nb_stations,
        description="Référentiel des stations hydrométriques Hub'Eau vers brut.hydrometrie_stations.",
    )
    publier_lineage(
        "ingestion-hydrometrie-observations",
        entrees=[dataset_http(URL_OBSERVATIONS), dataset_postgres("brut", "hydrometrie_stations")],
        sorties=[
            dataset_s3(uri_observations),
            dataset_postgres("brut", "hydrometrie_observations", observations.schema),
        ],
        nb_lignes=nb_observations,
        description="Débits journaliers Hub'Eau (hypertable Timescale) vers brut.hydrometrie_observations",
    )
    return {"stations": nb_stations, "observations": nb_observations}


if __name__ == "__main__":
    ingestion_hydrometrie()
