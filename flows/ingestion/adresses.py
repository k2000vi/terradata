"""Ingestion de la Base Adresse Nationale (BAN) par département.

Source : https://adresse.data.gouv.fr/data/ban/adresses/latest/csv/ — un CSV gzip
par département (~10 Mo, ~300 000 lignes pour la Dordogne).
Cible : `brut.adresses`.
"""

import polars as pl
from prefect import flow, get_run_logger, task

from outils.chargement import deposer_dans_le_lac, ecrire_table
from outils.lineage import dataset_http, dataset_postgres, dataset_s3, publier_lineage
from outils.telechargement import telecharger_fichier

URL_BAN = "https://adresse.data.gouv.fr/data/ban/adresses/latest/csv/adresses-{departement}.csv.gz"

# Les codes (INSEE, postal) sont lus en texte pour garder les zéros initiaux.
TYPES_COLONNES = {
    "id": pl.Utf8,
    "numero": pl.Int64,
    "rep": pl.Utf8,
    "nom_voie": pl.Utf8,
    "code_postal": pl.Utf8,
    "code_insee": pl.Utf8,
    "nom_commune": pl.Utf8,
    "lon": pl.Float64,
    "lat": pl.Float64,
    "type_position": pl.Utf8,
    "source_position": pl.Utf8,
    "certification_commune": pl.Int64,
}


@task(retries=3, retry_delay_seconds=30)
def telecharger_ban(departement: str, forcer: bool) -> str:
    """Télécharge (ou reprend du cache) le CSV gzip du département."""
    return str(
        telecharger_fichier(URL_BAN.format(departement=departement), f"ban-{departement}.csv.gz", forcer)
    )


@task
def lire_ban(chemin: str) -> pl.DataFrame:
    """Lit le CSV compressé en ne gardant que les colonnes utiles.

    Polars décompresse le gzip et parallélise la lecture : quelques secondes
    pour 300 000 lignes, là où pandas prendrait dix fois plus.
    """
    return pl.read_csv(chemin, separator=";", columns=list(TYPES_COLONNES), schema_overrides=TYPES_COLONNES)


@flow(name="ingestion-adresses")
def ingestion_adresses(departements: list[str] | None = None, forcer_telechargement: bool = False) -> int:
    """Charge `brut.adresses` pour les départements demandés (défaut : Dordogne).

    Args:
        departements: Codes de département.
        forcer_telechargement: Ignore le cache local.

    Returns:
        Nombre d'adresses chargées.
    """
    journal = get_run_logger()
    departements = departements or ["24"]

    tables = [lire_ban(telecharger_ban(departement, forcer_telechargement)) for departement in departements]
    df = pl.concat(tables)
    uri = deposer_dans_le_lac(df, "adresses")
    nb_lignes = ecrire_table(df, "brut", "adresses")
    journal.info("brut.adresses : %d adresses chargées pour %s", nb_lignes, ", ".join(departements))
    publier_lineage(
        "ingestion-adresses",
        entrees=[dataset_http(URL_BAN.format(departement=d)) for d in departements],
        sorties=[dataset_s3(uri), dataset_postgres("brut", "adresses", df.schema)],
        nb_lignes=nb_lignes,
        description="Base Adresse Nationale (CSV gzip) vers le lac RustFS et brut.adresses.",
    )
    return nb_lignes


if __name__ == "__main__":
    ingestion_adresses()
