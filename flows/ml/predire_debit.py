"""Flow `predire-debit` : produit les prévisions de débit avec le modèle en production (ADR 0024).

Charge `models:/prevision-debit@production`, reprend l'horizon avec lequel ce
modèle a été entraîné, calcule une prévision par station à partir de la
dernière observation connue et ajoute les lignes à `brut.prevision_debit`.
dbt construit ensuite `marts.prevision_debit_journalier` (dernière prévision
par station et jour, confrontée au débit réel quand il arrive) et la teste.
"""

from datetime import UTC, datetime, timedelta

import polars as pl
from prefect import flow, get_run_logger, task

from ml.caracteristiques import (
    ALIAS_PRODUCTION,
    NOM_MODELE,
    construire_caracteristiques,
    dernieres_observations_par_station,
)
from ml.entrainer_debit import lire_observations, predire_debits, url_mlflow
from outils.chargement import ajouter_lignes
from outils.lineage import dataset_mlflow, dataset_postgres, publier_lineage

TABLE_PREVISIONS = "prevision_debit"


@task
def charger_modele_production() -> tuple[object, str, int]:
    """Charge le modèle portant l'alias `production` et l'horizon de son entraînement.

    Returns:
        (modèle scikit-learn, version, horizon_jours).

    Raises:
        RuntimeError: si aucun modèle n'est en production.
    """
    import mlflow
    from mlflow.exceptions import MlflowException

    mlflow.set_tracking_uri(url_mlflow())
    client = mlflow.MlflowClient()
    try:
        version_modele = client.get_model_version_by_alias(NOM_MODELE, ALIAS_PRODUCTION)
    except MlflowException as erreur:
        raise RuntimeError(
            f"Aucun modèle « {NOM_MODELE} » avec l'alias {ALIAS_PRODUCTION} : "
            "lancer d'abord le flow entrainer-debit."
        ) from erreur
    horizon = int(client.get_run(version_modele.run_id).data.params["horizon_jours"])
    modele = mlflow.sklearn.load_model(f"models:/{NOM_MODELE}@{ALIAS_PRODUCTION}")
    return modele, version_modele.version, horizon


@task
def calculer_previsions(
    observations: pl.DataFrame, modele: object, version: str, horizon: int
) -> pl.DataFrame:
    """Une prévision par station, projetée à J+horizon depuis sa dernière observation."""
    dernieres = dernieres_observations_par_station(construire_caracteristiques(observations, horizon))
    return dernieres.select(
        "code_station",
        pl.col("date_obs").alias("date_observation"),
        (pl.col("date_obs") + timedelta(days=horizon)).alias("date_prevision"),
        pl.lit(horizon, dtype=pl.Int32).alias("horizon_jours"),
        predire_debits(modele, dernieres).alias("debit_prevu_m3s"),
        pl.lit(NOM_MODELE).alias("modele"),
        pl.lit(str(version)).alias("version_modele"),
        pl.lit(datetime.now(UTC).replace(tzinfo=None)).alias("calcule_le"),
    )


@flow(name="predire-debit")
def predire_debit() -> dict:
    """Calcule les prévisions de débit par station et les ajoute à `brut.prevision_debit`.

    Returns:
        {version_modele, horizon_jours, nb_previsions}.
    """
    journal = get_run_logger()
    modele, version, horizon = charger_modele_production()
    observations = lire_observations()
    previsions = calculer_previsions(observations, modele, version, horizon)
    nb_lignes = ajouter_lignes(previsions, "brut", TABLE_PREVISIONS)
    journal.info(
        "brut.%s : %d prévisions à J+%d avec %s v%s",
        TABLE_PREVISIONS,
        nb_lignes,
        horizon,
        NOM_MODELE,
        version,
    )
    publier_lineage(
        "predire-debit",
        entrees=[dataset_postgres("marts", "fct_debit_journalier"), dataset_mlflow(NOM_MODELE, version)],
        sorties=[dataset_postgres("brut", TABLE_PREVISIONS, previsions.schema)],
        nb_lignes=nb_lignes,
        description=f"Prévisions de débit à J+{horizon} par station ({NOM_MODELE} v{version}).",
    )
    return {"version_modele": version, "horizon_jours": horizon, "nb_previsions": nb_lignes}
