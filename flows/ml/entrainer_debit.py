"""Flow `entrainer-debit` : entraîne un modèle de prévision du débit à J+horizon (ADR 0024).

Lit `marts.fct_debit_journalier`, construit les caractéristiques, entraîne un
gradient boosting scikit-learn, journalise tout dans MLflow (paramètres,
métriques, modèle) et pose l'alias `production` si le critère écrit dans
`caracteristiques.decider_promotion` est rempli. Aucun notebook, aucune
décision humaine dans la boucle : la promotion se relit dans l'interface MLflow.
"""

import os
from datetime import date

import polars as pl
from prefect import flow, get_run_logger, task

from ml.caracteristiques import (
    ALIAS_PRODUCTION,
    COLONNE_CIBLE,
    COLONNE_CIBLE_RELATIVE,
    COLONNES_CARACTERISTIQUES,
    HORIZON_DEFAUT_JOURS,
    NOM_MODELE,
    construire_caracteristiques,
    debit_depuis_prediction,
    decider_promotion,
    erreur_absolue_moyenne,
    separer_entrainement_validation,
)
from outils.chargement import lire_requete
from outils.lineage import dataset_mlflow, dataset_postgres, publier_lineage

EXPERIENCE = "prevision-debit"
REQUETE_OBSERVATIONS = """
    SELECT code_station, date_obs, debit_moyen_m3s
    FROM marts.fct_debit_journalier
    WHERE debit_moyen_m3s IS NOT NULL
"""
# Peu d'itérations et de feuilles : avec un an d'historique, un modèle plus gros
# apprend les crues d'hiver par cœur et fait moins bien que la persistance à l'étiage.
HYPERPARAMETRES = {"max_iter": 100, "learning_rate": 0.05, "max_leaf_nodes": 15, "random_state": 42}


def url_mlflow() -> str:
    """URI du serveur MLflow (profil `ml`).

    Raises:
        RuntimeError: si `MLFLOW_TRACKING_URI` est absente.
    """
    uri = os.environ.get("MLFLOW_TRACKING_URI")
    if not uri:
        raise RuntimeError("MLFLOW_TRACKING_URI manquante : démarrer le profil ml (`make ml`).")
    return uri


@task
def lire_observations() -> pl.DataFrame:
    """Charge les débits journaliers validés par dbt."""
    observations = lire_requete(REQUETE_OBSERVATIONS)
    if observations.height == 0:
        raise RuntimeError(
            "marts.fct_debit_journalier est vide : lancer ingestion-complete puis transformation-dbt."
        )
    return observations


def evaluer_modele_production(validation: pl.DataFrame) -> float | None:
    """MAE (m³/s) du modèle actuellement en production sur le même jeu, ou None s'il n'y en a pas."""
    import mlflow
    from mlflow.exceptions import MlflowException

    try:
        modele = mlflow.sklearn.load_model(f"models:/{NOM_MODELE}@{ALIAS_PRODUCTION}")
    except MlflowException:
        return None
    return erreur_absolue_moyenne(validation[COLONNE_CIBLE], predire_debits(modele, validation))


def predire_debits(modele, caracteristiques: pl.DataFrame) -> pl.Series:
    """Applique le modèle (qui prédit une variation relative) et rend des débits en m³/s."""
    entrees = caracteristiques.select(COLONNES_CARACTERISTIQUES).to_numpy()
    prediction_relative = pl.Series(modele.predict(entrees))
    return debit_depuis_prediction(prediction_relative, caracteristiques["debit_j"])


@task
def entrainer_et_journaliser(caracteristiques: pl.DataFrame, horizon_jours: int) -> dict:
    """Entraîne, mesure, enregistre dans MLflow et décide de la promotion.

    Returns:
        {run_id, version, mae_validation, mae_naif, mae_production, promu, raison}.
    """
    # Imports locaux : mlflow et scikit-learn ne sont installés que dans le worker.
    import mlflow
    from sklearn.ensemble import HistGradientBoostingRegressor

    journal = get_run_logger()
    entrainement, validation = separer_entrainement_validation(caracteristiques)
    if validation.height < 30:
        raise RuntimeError(
            f"Jeu de validation trop petit ({validation.height} lignes) : "
            "charger plus d'historique (ingestion-hydrometrie nb_jours)."
        )
    x_ent = entrainement.select(COLONNES_CARACTERISTIQUES).to_numpy()
    y_ent = entrainement[COLONNE_CIBLE_RELATIVE].to_numpy()
    x_val = validation.select(COLONNES_CARACTERISTIQUES).to_numpy()
    y_val = validation[COLONNE_CIBLE]

    mlflow.set_tracking_uri(url_mlflow())
    mlflow.set_experiment(EXPERIENCE)
    with mlflow.start_run(run_name=f"entrainement-{date.today().isoformat()}") as run:
        mlflow.log_params(
            {
                **HYPERPARAMETRES,
                "algorithme": "HistGradientBoostingRegressor",
                "cible": "log1p(debit J+horizon) - log1p(debit J)",
                "horizon_jours": horizon_jours,
                "caracteristiques": ",".join(COLONNES_CARACTERISTIQUES),
                "nb_lignes_entrainement": entrainement.height,
                "nb_lignes_validation": validation.height,
                "nb_stations": caracteristiques["code_station"].n_unique(),
                "date_debut": str(caracteristiques["date_obs"].min()),
                "date_fin": str(caracteristiques["date_obs"].max()),
            }
        )
        modele = HistGradientBoostingRegressor(**HYPERPARAMETRES).fit(x_ent, y_ent)

        # Toutes les MAE sont en m³/s : comparables entre elles et lisibles par un hydrologue.
        mae_validation = erreur_absolue_moyenne(y_val, predire_debits(modele, validation))
        mae_naif = erreur_absolue_moyenne(y_val, validation["debit_j"])
        mae_production = evaluer_modele_production(validation)
        promu, raison = decider_promotion(mae_validation, mae_production, mae_naif)

        mlflow.log_metrics({"mae_validation_m3s": mae_validation, "mae_naif_m3s": mae_naif})
        if mae_production is not None:
            mlflow.log_metric("mae_production_m3s", mae_production)
        mlflow.set_tags({"promu": str(promu).lower(), "raison_promotion": raison, "flow": "entrainer-debit"})

        # cloudpickle plutôt que skops (défaut MLflow 3) : skops refuse de recharger
        # HistGradientBoosting (« untrusted types ») et load_model n'a pas d'option
        # pour déclarer les types de confiance.
        info = mlflow.sklearn.log_model(
            modele,
            name="modele",
            registered_model_name=NOM_MODELE,
            input_example=x_val[:5],
            serialization_format=mlflow.sklearn.SERIALIZATION_FORMAT_CLOUDPICKLE,
        )
        version = info.registered_model_version
        if promu:
            mlflow.MlflowClient().set_registered_model_alias(NOM_MODELE, ALIAS_PRODUCTION, version)

    journal.info(
        "Modèle %s v%s : MAE validation %.3f m³/s (naïf %.3f, production %s) — %s",
        NOM_MODELE,
        version,
        mae_validation,
        mae_naif,
        f"{mae_production:.3f}" if mae_production is not None else "aucun",
        "PROMU en production" if promu else "non promu",
    )
    return {
        "run_id": run.info.run_id,
        "version": version,
        "mae_validation": mae_validation,
        "mae_naif": mae_naif,
        "mae_production": mae_production,
        "promu": promu,
        "raison": raison,
    }


@flow(name="entrainer-debit")
def entrainer_debit(horizon_jours: int = HORIZON_DEFAUT_JOURS) -> dict:
    """Entraîne et versionne le modèle de prévision du débit à J+horizon.

    Args:
        horizon_jours: Nombre de jours d'avance de la prévision.

    Returns:
        Résumé de l'entraînement (version, métriques, promotion).
    """
    observations = lire_observations()
    caracteristiques = construire_caracteristiques(observations, horizon_jours)
    resultat = entrainer_et_journaliser(caracteristiques, horizon_jours)
    publier_lineage(
        "entrainer-debit",
        entrees=[dataset_postgres("marts", "fct_debit_journalier")],
        sorties=[dataset_mlflow(NOM_MODELE, resultat["version"])],
        nb_lignes=caracteristiques.height,
        description=f"Entraînement du modèle {NOM_MODELE} (J+{horizon_jours}) ; {resultat['raison']}.",
    )
    return resultat
