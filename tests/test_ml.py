"""Tests des fonctions pures de la brique ML (ADR 0024) : caractéristiques et critère de promotion."""

import math
from datetime import date, timedelta

import polars as pl
import pytest

from ml.caracteristiques import (
    COLONNES_CARACTERISTIQUES,
    cible_relative,
    construire_caracteristiques,
    debit_depuis_prediction,
    decider_promotion,
    dernieres_observations_par_station,
    erreur_absolue_moyenne,
    separer_entrainement_validation,
)


def serie(code_station: str, debits: list[float], debut: date = date(2026, 1, 1)) -> pl.DataFrame:
    """Une station, un débit par jour consécutif."""
    return pl.DataFrame(
        {
            "code_station": [code_station] * len(debits),
            "date_obs": [debut + timedelta(days=i) for i in range(len(debits))],
            "debit_moyen_m3s": debits,
        }
    )


def test_caracteristiques_decalages_et_cible_par_station() -> None:
    # Deux stations mélangées : les décalages ne doivent jamais traverser une station.
    a = serie("A", [float(v) for v in range(10, 30)])  # 20 jours : 10, 11, …, 29
    b = serie("B", [100.0] * 20)
    resultat = construire_caracteristiques(pl.concat([b, a]), horizon_jours=3)

    ligne_a = resultat.filter((pl.col("code_station") == "A") & (pl.col("date_obs") == date(2026, 1, 8)))
    assert ligne_a["debit_j"][0] == 17.0
    assert ligne_a["debit_j_log"][0] == pytest.approx(math.log1p(17.0))
    assert ligne_a["variation_j_moins_1"][0] == pytest.approx(math.log1p(16.0) - math.log1p(17.0))
    assert ligne_a["variation_j_moins_7"][0] == pytest.approx(math.log1p(10.0) - math.log1p(17.0))
    assert ligne_a["variation_moyenne_7j"][0] == pytest.approx(math.log1p(14.0) - math.log1p(17.0))  # 11..17
    assert ligne_a["cible"][0] == 20.0  # débit 3 jours plus tard
    assert ligne_a["cible_relative"][0] == pytest.approx(math.log1p(20.0) - math.log1p(17.0))

    # Les 7 premiers jours de chaque station n'ont pas de J-7 : écartés.
    assert resultat.filter(pl.col("code_station") == "A").height == 13
    # Les 3 derniers jours n'ont pas de cible connue mais restent présents (pour prédire).
    assert resultat.filter(pl.col("code_station") == "A")["cible"].null_count() == 3
    # Station constante : aucune variation.
    assert resultat.filter(pl.col("code_station") == "B")["variation_j_moins_7"].unique().to_list() == [0.0]
    assert set(COLONNES_CARACTERISTIQUES) <= set(resultat.columns)


def test_cible_relative_et_debit_depuis_prediction_sont_inverses() -> None:
    debit_j = pl.Series([0.0, 4.0, 150.0])
    debit_futur = pl.Series([2.0, 3.0, 90.0])
    relative = cible_relative(debit_futur, debit_j)
    assert debit_depuis_prediction(relative, debit_j).to_list() == pytest.approx(debit_futur.to_list())
    # Une prédiction très négative ne peut pas donner un débit négatif.
    assert debit_depuis_prediction(pl.Series([-50.0]), pl.Series([1.0]))[0] == 0.0


def test_caracteristiques_refuse_colonnes_manquantes_et_horizon_nul() -> None:
    with pytest.raises(ValueError, match="Colonnes manquantes"):
        construire_caracteristiques(pl.DataFrame({"code_station": ["A"]}), horizon_jours=7)
    with pytest.raises(ValueError, match="horizon"):
        construire_caracteristiques(serie("A", [1.0] * 10), horizon_jours=0)


def test_separation_temporelle_met_les_dates_recentes_en_validation() -> None:
    caracteristiques = construire_caracteristiques(serie("A", [float(v) for v in range(40)]), horizon_jours=2)
    entrainement, validation = separer_entrainement_validation(caracteristiques, part_validation=0.25)

    assert entrainement["date_obs"].max() < validation["date_obs"].min()
    assert validation["cible"].null_count() == 0
    assert entrainement.height + validation.height == caracteristiques.drop_nulls("cible").height
    with pytest.raises(ValueError):
        separer_entrainement_validation(caracteristiques, part_validation=1.5)


def test_dernieres_observations_une_ligne_par_station_la_plus_recente() -> None:
    caracteristiques = construire_caracteristiques(
        pl.concat([serie("A", [1.0] * 12), serie("B", [2.0] * 15)]), horizon_jours=7
    )
    dernieres = dernieres_observations_par_station(caracteristiques)

    assert dernieres.height == 2
    assert dernieres.filter(pl.col("code_station") == "A")["date_obs"][0] == date(2026, 1, 12)
    assert dernieres.filter(pl.col("code_station") == "B")["date_obs"][0] == date(2026, 1, 15)


def test_erreur_absolue_moyenne() -> None:
    assert erreur_absolue_moyenne(pl.Series([1.0, 2.0, 3.0]), pl.Series([1.0, 4.0, 0.0])) == pytest.approx(
        5 / 3
    )
    with pytest.raises(ValueError, match="vide"):
        erreur_absolue_moyenne(pl.Series([], dtype=pl.Float64), pl.Series([], dtype=pl.Float64))


@pytest.mark.parametrize(
    ("candidat", "production", "naif", "attendu", "mot_cle"),
    [
        (1.0, 2.0, 5.0, True, "meilleur que la production"),
        (2.0, 2.0, 5.0, False, "pas meilleur que la production"),
        (1.0, None, 2.0, True, "premier modèle, meilleur"),
        (3.0, None, 2.0, False, "pas meilleur que la persistance"),
    ],
)
def test_decider_promotion(
    candidat: float, production: float | None, naif: float, attendu: bool, mot_cle: str
):
    promouvoir, raison = decider_promotion(candidat, production, naif)
    assert promouvoir is attendu
    assert mot_cle in raison
