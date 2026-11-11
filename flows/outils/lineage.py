"""Émission d'événements OpenLineage vers Marquez depuis les flows Prefect (ADR 0011).

Chaque flow d'ingestion déclare en une ligne ce qu'il a lu (URL source) et écrit
(objet S3, table PostgreSQL). Les noms de datasets suivent la convention
OpenLineage, la même que `dbt-ol` : le graphe de Marquez relie ainsi la source
web → `brut` → `staging` → `marts` sans rupture.

Le lineage est facultatif : sans `OPENLINEAGE_URL`, ou si Marquez est arrêté
(profil `gouvernance` non démarré), l'ingestion continue et un avertissement
est journalisé.

Exemple :
    publier_lineage(
        "ingestion-communes",
        entrees=[dataset_http("https://geo.api.gouv.fr/departements/24/communes")],
        sorties=[dataset_postgres("brut", "communes", df.schema), dataset_s3(uri)],
        nb_lignes=df.height,
    )
"""

import os
import socket
import uuid
from datetime import UTC, datetime
from urllib.parse import urlparse

import polars as pl
from prefect import get_run_logger

NAMESPACE_POSTGRES = "postgres://postgresql:5432"
BASE_ANALYTIC = "analytic"
DELAI_CONNEXION_S = 2.0


def dataset_http(url: str) -> dict:
    """Décrit une source web (API ou fichier) comme dataset d'entrée.

    Args:
        url: Adresse téléchargée.

    Returns:
        {namespace, name} au format OpenLineage (namespace = schéma + hôte).
    """
    partie = urlparse(url)
    return {"namespace": f"{partie.scheme}://{partie.netloc}", "name": partie.path or "/"}


def dataset_s3(uri: str) -> dict:
    """Décrit un objet de la zone brute (`s3://bucket/chemin`) comme dataset."""
    partie = urlparse(uri)
    return {"namespace": f"s3://{partie.netloc}", "name": partie.path.lstrip("/")}


def dataset_mlflow(nom_modele: str, version: str | int) -> dict:
    """Décrit une version de modèle du registre MLflow (ADR 0024) comme dataset.

    Permet à Marquez de relier `marts.x` → `entrainer-<domaine>` → modèle → `predire-<domaine>`.

    Args:
        nom_modele: Nom dans le registre (ex. `prevision-debit`).
        version: Numéro de version MLflow.
    """
    return {"namespace": "mlflow://mlflow:5000", "name": f"modeles/{nom_modele}/{version}"}


def dataset_postgres(schema: str, table: str, colonnes: pl.Schema | None = None) -> dict:
    """Décrit une table PostgreSQL avec, si fourni, son schéma de colonnes.

    Le nom `analytic.<schema>.<table>` est celui que produit dbt-ol : les deux
    sources d'événements désignent donc exactement le même nœud dans Marquez.

    Args:
        schema: Schéma PostgreSQL.
        table: Nom de la table.
        colonnes: Schéma Polars du DataFrame écrit (facet `schema` de Marquez).

    Returns:
        {namespace, name, colonnes}.
    """
    description = {"namespace": NAMESPACE_POSTGRES, "name": f"{BASE_ANALYTIC}.{schema}.{table}"}
    if colonnes is not None:
        description["colonnes"] = [(nom, str(type_)) for nom, type_ in colonnes.items()]
    return description


def lineage_actif() -> bool:
    """Vrai si `OPENLINEAGE_URL` est définie ET que Marquez accepte une connexion TCP.

    Le test de connexion (2 s) évite les cinq tentatives avec attente croissante
    du client OpenLineage quand le profil `gouvernance` n'est pas démarré.
    """
    url = os.environ.get("OPENLINEAGE_URL")
    if not url:
        return False
    partie = urlparse(url)
    try:
        with socket.create_connection((partie.hostname, partie.port or 80), timeout=DELAI_CONNEXION_S):
            return True
    except OSError:
        return False


def publier_lineage(
    job: str,
    entrees: list[dict],
    sorties: list[dict],
    nb_lignes: int | None = None,
    description: str = "",
) -> bool:
    """Envoie à Marquez un run terminé (événements START puis COMPLETE) pour un job.

    Args:
        job: Nom du job (celui du flow Prefect, ex. `ingestion-communes`).
        entrees: Datasets lus (voir `dataset_http`).
        sorties: Datasets écrits (voir `dataset_postgres`, `dataset_s3`).
        nb_lignes: Nombre de lignes écrites, affiché dans Marquez.
        description: Phrase décrivant le job (facet documentation).

    Returns:
        True si les événements ont été acceptés, False s'ils ont été ignorés
        (lineage désactivé ou Marquez injoignable).
    """
    journal = get_run_logger()
    if not lineage_actif():
        journal.warning(
            "Lineage ignoré : OPENLINEAGE_URL absente ou Marquez injoignable (profil gouvernance arrêté)."
        )
        return False

    # Import local : openlineage n'est installé que dans le worker.
    from openlineage.client import OpenLineageClient
    from openlineage.client.event_v2 import InputDataset, Job, OutputDataset, Run, RunEvent, RunState
    from openlineage.client.facet_v2 import (
        documentation_job,
        output_statistics_output_dataset,
        schema_dataset,
    )

    namespace = os.environ.get("OPENLINEAGE_NAMESPACE", "terradata")
    run = Run(runId=str(uuid.uuid4()))
    facets_job = (
        {"documentation": documentation_job.DocumentationJobFacet(description)} if description else {}
    )
    job_ol = Job(namespace=namespace, name=job, facets=facets_job)

    def facets_dataset(dataset: dict) -> dict:
        if "colonnes" not in dataset:
            return {}
        champs = [schema_dataset.SchemaDatasetFacetFields(name=n, type=t) for n, t in dataset["colonnes"]]
        return {"schema": schema_dataset.SchemaDatasetFacet(fields=champs)}

    entrees_ol = [InputDataset(namespace=d["namespace"], name=d["name"]) for d in entrees]
    sorties_ol = []
    for dataset in sorties:
        facets_sortie = {}
        if nb_lignes is not None:
            facets_sortie["outputStatistics"] = (
                output_statistics_output_dataset.OutputStatisticsOutputDatasetFacet(rowCount=nb_lignes)
            )
        sorties_ol.append(
            OutputDataset(
                namespace=dataset["namespace"],
                name=dataset["name"],
                facets=facets_dataset(dataset),
                outputFacets=facets_sortie,
            )
        )

    def evenement(etat: RunState) -> RunEvent:
        return RunEvent(
            eventType=etat,
            eventTime=datetime.now(UTC).isoformat(),
            run=run,
            job=job_ol,
            inputs=entrees_ol,
            outputs=sorties_ol,
            producer="https://github.com/k2000vi/terradata",
        )

    try:
        client = OpenLineageClient()
        client.emit(evenement(RunState.START))
        client.emit(evenement(RunState.COMPLETE))
    except Exception as erreur:  # noqa: BLE001 — le lineage ne doit jamais faire échouer l'ingestion
        journal.warning("Lineage non envoyé à Marquez (%s) : %s", os.environ["OPENLINEAGE_URL"], erreur)
        return False

    journal.info(
        "Lineage publié dans Marquez : job %s, %d entrée(s), %d sortie(s)", job, len(entrees), len(sorties)
    )
    return True
