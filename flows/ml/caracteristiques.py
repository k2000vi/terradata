"""Caractéristiques (features) et règles de décision pour la prévision de débit.

Fonctions pures, sans MLflow ni scikit-learn : elles se testent sur le poste de
dev (tests/test_ml.py) et sont partagées par les flows `entrainer-debit` et
`predire-debit` pour garantir que l'entraînement et la prédiction calculent
exactement les mêmes colonnes.

Les observations Hub'Eau sont journalières : les décalages se font en nombre de
lignes par station, ce qui suppose une série sans trou (un jour manquant
décale d'un jour la caractéristique « J-7 », ce qui reste acceptable ici).

Tout est exprimé en relatif au débit du jour (différences de log1p) : une crue
à 150 m³/s et un étiage à 4 m³/s pèsent alors autant dans l'apprentissage, et le
modèle prédit « de combien le débit va varier », pas un niveau absolu qu'un
arbre ne sait pas extrapoler hors des valeurs vues à l'entraînement.
"""

import math

import polars as pl

NOM_MODELE = "prevision-debit"
ALIAS_PRODUCTION = "production"
HORIZON_DEFAUT_JOURS = 7
COLONNES_CARACTERISTIQUES = [
    "debit_j_log",
    "variation_j_moins_1",
    "variation_j_moins_7",
    "variation_moyenne_7j",
    "jour_annee_sin",
    "jour_annee_cos",
]
COLONNE_CIBLE = "cible"
COLONNE_CIBLE_RELATIVE = "cible_relative"


def construire_caracteristiques(observations: pl.DataFrame, horizon_jours: int) -> pl.DataFrame:
    """Calcule, par station et par jour, les caractéristiques et la cible à J+horizon.

    Args:
        observations: Colonnes `code_station`, `date_obs`, `debit_moyen_m3s`.
        horizon_jours: Nombre de jours entre l'observation et la valeur à prévoir.

    Returns:
        Une ligne par (station, jour) dont toutes les caractéristiques sont connues.
        `debit_j` (débit du jour, en m³/s) sert de référence pour la persistance
        et pour convertir la prédiction relative en débit. `cible` (débit à
        J+horizon) et `cible_relative` sont NULL sur les derniers jours : le
        débit n'est pas encore observé, ces lignes servent à prédire, pas à
        entraîner.

    Raises:
        ValueError: si une colonne attendue manque ou si l'horizon est nul.
    """
    attendues = {"code_station", "date_obs", "debit_moyen_m3s"}
    manquantes = attendues - set(observations.columns)
    if manquantes:
        raise ValueError(f"Colonnes manquantes dans les observations : {sorted(manquantes)}")
    if horizon_jours < 1:
        raise ValueError(f"L'horizon doit être d'au moins 1 jour (reçu : {horizon_jours}).")

    debit = pl.col("debit_moyen_m3s")
    debit_log = debit.log1p()

    def par_station(expression: pl.Expr) -> pl.Expr:
        return expression.over("code_station", order_by="date_obs")

    def variation_depuis(passe: pl.Expr) -> pl.Expr:
        # log1p(passé) - log1p(aujourd'hui) : ≈ variation relative, sans division par 0.
        return par_station(passe.log1p() - debit_log)

    jour_annee = pl.col("date_obs").dt.ordinal_day() * (2 * math.pi / 365.25)
    return (
        observations.sort("code_station", "date_obs")
        .with_columns(
            debit.alias("debit_j"),
            debit_log.alias("debit_j_log"),
            variation_depuis(debit.shift(1)).alias("variation_j_moins_1"),
            variation_depuis(debit.shift(7)).alias("variation_j_moins_7"),
            variation_depuis(debit.rolling_mean(window_size=7)).alias("variation_moyenne_7j"),
            jour_annee.sin().alias("jour_annee_sin"),
            jour_annee.cos().alias("jour_annee_cos"),
            par_station(debit.shift(-horizon_jours)).alias(COLONNE_CIBLE),
        )
        .with_columns(cible_relative(pl.col(COLONNE_CIBLE), pl.col("debit_j")).alias(COLONNE_CIBLE_RELATIVE))
        .drop_nulls(COLONNES_CARACTERISTIQUES)
    )


def cible_relative(debit_futur: pl.Expr | pl.Series, debit_j: pl.Expr | pl.Series) -> pl.Expr | pl.Series:
    """Ce que le modèle apprend : log1p(débit futur) - log1p(débit du jour)."""
    return debit_futur.log1p() - debit_j.log1p()


def debit_depuis_prediction(prediction_relative: pl.Series, debit_j: pl.Series) -> pl.Series:
    """Inverse de `cible_relative` : reconstruit un débit en m³/s, jamais négatif."""
    return ((debit_j.log1p() + prediction_relative).exp() - 1.0).clip(lower_bound=0.0)


def separer_entrainement_validation(
    caracteristiques: pl.DataFrame, part_validation: float = 0.2
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Sépare dans le temps : les jours les plus récents servent à valider.

    Une séparation aléatoire surestimerait le score (le modèle verrait le
    lendemain d'un jour qu'il doit prédire). Seules les lignes dont la cible
    est connue sont conservées.

    Args:
        caracteristiques: Sortie de `construire_caracteristiques`.
        part_validation: Part des dates réservée à la validation (0 < part < 1).

    Returns:
        (entraînement, validation).
    """
    if not 0 < part_validation < 1:
        raise ValueError(f"part_validation doit être entre 0 et 1 exclus (reçu : {part_validation}).")
    connues = caracteristiques.drop_nulls(COLONNE_CIBLE)
    date_coupure = connues["date_obs"].quantile(1 - part_validation, interpolation="lower")
    entrainement = connues.filter(pl.col("date_obs") < date_coupure)
    validation = connues.filter(pl.col("date_obs") >= date_coupure)
    return entrainement, validation


def dernieres_observations_par_station(caracteristiques: pl.DataFrame) -> pl.DataFrame:
    """Garde, pour chaque station, la ligne la plus récente : c'est elle qu'on projette à J+horizon."""
    return caracteristiques.sort("date_obs").group_by("code_station", maintain_order=True).last()


def erreur_absolue_moyenne(valeurs: pl.Series, predictions: pl.Series) -> float:
    """MAE en m³/s : lisible par un hydrologue, robuste aux crues extrêmes."""
    if len(valeurs) == 0:
        raise ValueError("Impossible de calculer une erreur sur un jeu de validation vide.")
    return float((valeurs - predictions).abs().mean())


def decider_promotion(mae_candidat: float, mae_production: float | None, mae_naif: float) -> tuple[bool, str]:
    """Applique le critère écrit de l'ADR 0024 pour poser l'alias `production`.

    - Un modèle en production existe : le candidat doit faire strictement mieux sur le
      même jeu de validation.
    - Aucun modèle en production : le candidat doit battre la prévision naïve
      « le débit dans 7 jours = le débit d'aujourd'hui », sinon il n'apporte rien.

    Args:
        mae_candidat: Erreur du modèle qui vient d'être entraîné.
        mae_production: Erreur du modèle actuellement en production, ou None.
        mae_naif: Erreur de la persistance (prédire la dernière valeur connue).

    Returns:
        (promouvoir, raison lisible pour les logs et le tag MLflow).
    """
    if mae_production is not None:
        if mae_candidat < mae_production:
            return True, f"meilleur que la production ({mae_candidat:.3f} < {mae_production:.3f} m³/s)"
        return False, f"pas meilleur que la production ({mae_candidat:.3f} ≥ {mae_production:.3f} m³/s)"
    if mae_candidat < mae_naif:
        return True, f"premier modèle, meilleur que la persistance ({mae_candidat:.3f} < {mae_naif:.3f} m³/s)"
    return (
        False,
        f"premier modèle mais pas meilleur que la persistance ({mae_candidat:.3f} ≥ {mae_naif:.3f} m³/s)",
    )
