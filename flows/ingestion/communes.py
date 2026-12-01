"""Ingestion des communes (nom, code INSEE, population, surface, centre) via geo.api.gouv.fr.

Source : https://geo.api.gouv.fr (référentiel officiel, sans clé, à jour des fusions).
Cible : `brut.communes`, une ligne par commune des départements demandés.
"""

import polars as pl
from prefect import flow, get_run_logger, task

from outils.chargement import deposer_dans_le_lac, ecrire_table
from outils.lineage import dataset_http, dataset_postgres, dataset_s3, publier_lineage
from outils.telechargement import obtenir_json

URL_COMMUNES = "https://geo.api.gouv.fr/departements/{departement}/communes"
CHAMPS = "nom,code,codesPostaux,population,surface,centre,codeDepartement,codeRegion"


@task(retries=3, retry_delay_seconds=10)
def telecharger_communes(departement: str) -> list[dict]:
    """Récupère les communes d'un département au format JSON."""
    return obtenir_json(URL_COMMUNES.format(departement=departement), {"fields": CHAMPS, "format": "json"})


@task
def mettre_en_forme(communes: list[dict]) -> pl.DataFrame:
    """Aplatit le JSON en table : codes postaux joints, centre éclaté en longitude/latitude.

    Args:
        communes: Liste brute renvoyée par l'API (une liste par département, concaténées).

    Returns:
        DataFrame prêt à charger.
    """
    df = pl.from_dicts(communes, infer_schema_length=None)
    return df.select(
        code_insee=pl.col("code"),
        nom=pl.col("nom"),
        code_departement=pl.col("codeDepartement"),
        code_region=pl.col("codeRegion"),
        codes_postaux=pl.col("codesPostaux").list.join(","),
        population=pl.col("population").cast(pl.Int64),
        surface_ha=pl.col("surface").cast(pl.Float64),
        longitude=pl.col("centre").struct.field("coordinates").list.get(0),
        latitude=pl.col("centre").struct.field("coordinates").list.get(1),
    )


@flow(name="ingestion-communes")
def ingestion_communes(departements: list[str] | None = None) -> int:
    """Charge `brut.communes` pour les départements demandés (défaut : Dordogne).

    Args:
        departements: Codes de département (ex. ["24", "33"]).

    Returns:
        Nombre de communes chargées.
    """
    journal = get_run_logger()
    departements = departements or ["24"]

    communes: list[dict] = []
    for departement in departements:
        communes.extend(telecharger_communes(departement))

    df = mettre_en_forme(communes)
    uri = deposer_dans_le_lac(df, "communes")
    nb_lignes = ecrire_table(df, "brut", "communes")
    journal.info("brut.communes : %d communes chargées pour %s", nb_lignes, ", ".join(departements))
    publier_lineage(
        "ingestion-communes",
        entrees=[dataset_http(URL_COMMUNES.format(departement=d)) for d in departements],
        sorties=[dataset_s3(uri), dataset_postgres("brut", "communes", df.schema)],
        nb_lignes=nb_lignes,
        description="Communes (population, surface, centre) depuis geo.api.gouv.fr vers brut.communes.",
    )
    return nb_lignes


if __name__ == "__main__":
    ingestion_communes()
