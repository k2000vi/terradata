"""Tests de la logique streaming et CDC (sans Kafka, sans Bytewax, sans Docker)."""

from datetime import UTC, datetime, timedelta

import detection
from cdc.consommer_interventions import aplatir
from detection import Fenetre, Mesure, decoder_mesure, mettre_a_jour_fenetre

DEBUT = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


def mesure(debit: float, minutes: int = 0) -> Mesure:
    return Mesure("P1", "Isle à Périgueux", DEBUT + timedelta(minutes=minutes), debit)


def alimenter(fenetre: Fenetre | None, debits: list[float]) -> Fenetre:
    for indice, debit in enumerate(debits):
        fenetre, _ = mettre_a_jour_fenetre(fenetre, mesure(debit, minutes=indice))
    return fenetre


def test_pas_de_verdict_avant_le_minimum_de_points() -> None:
    fenetre = alimenter(None, [100.0] * (detection.MIN_POINTS_FENETRE - 1))
    _, enrichie = mettre_a_jour_fenetre(fenetre, mesure(400.0, minutes=10))

    assert enrichie.est_anomalie is False
    assert enrichie.ecart_relatif is None
    assert enrichie.moyenne_15min_ls == 100.0


def test_pic_detecte_et_exclu_de_la_reference() -> None:
    fenetre = alimenter(None, [100.0] * detection.MIN_POINTS_FENETRE)
    fenetre, pic = mettre_a_jour_fenetre(fenetre, mesure(400.0, minutes=6))
    _, suivante = mettre_a_jour_fenetre(fenetre, mesure(102.0, minutes=7))

    assert pic.est_anomalie is True
    assert pic.ecart_relatif == 3.0
    # La référence n'a pas été polluée par le pic : la mesure normale suivante reste normale.
    assert suivante.est_anomalie is False
    assert suivante.moyenne_15min_ls == 100.0


def test_les_points_anciens_sortent_de_la_fenetre() -> None:
    fenetre = alimenter(None, [100.0] * detection.MIN_POINTS_FENETRE)
    decalage = int(detection.FENETRE.total_seconds() // 60) + 10
    _, enrichie = mettre_a_jour_fenetre(fenetre, mesure(400.0, minutes=decalage))

    assert enrichie.nb_points_fenetre == 0
    assert enrichie.est_anomalie is False


def test_decoder_mesure_ignore_les_messages_invalides() -> None:
    valide = b'{"code_station": "P1", "horodatage": "2026-01-01T12:00:00+00:00", "debit_ls": "12.5"}'
    assert decoder_mesure(valide) == Mesure("P1", "", DEBUT, 12.5)
    assert decoder_mesure(b"pas du json") is None
    assert decoder_mesure(b'{"code_station": "P1"}') is None
    assert decoder_mesure(b'{"code_station": "P1", "horodatage": "hier", "debit_ls": 1}') is None


def test_aplatir_enveloppe_debezium_mise_a_jour() -> None:
    evenement = {
        "op": "u",
        "ts_ms": 1767268800000,
        "source": {"lsn": 42},
        "before": {"id": 7, "code_insee": "24322", "type": "voirie", "statut": "planifiee"},
        "after": {
            "id": 7,
            "code_insee": "24322",
            "type": "voirie",
            "statut": "en_cours",
            "cout_estime_eur": 1200.5,
        },
    }
    ligne = aplatir(evenement)

    assert ligne["operation"] == "mise_a_jour"
    assert ligne["horodatage_source"] == datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    assert ligne["lsn"] == 42
    assert (ligne["statut_avant"], ligne["statut_apres"]) == ("planifiee", "en_cours")
    assert ligne["cout_estime_eur"] == 1200.5


def test_aplatir_suppression_utilise_before() -> None:
    evenement = {
        "op": "d",
        "ts_ms": 0,
        "before": {"id": 3, "code_insee": "24037", "statut": "terminee"},
        "after": None,
    }
    ligne = aplatir(evenement)

    assert ligne["operation"] == "suppression"
    assert ligne["id"] == 3
    assert ligne["statut_avant"] == "terminee"
    assert ligne["statut_apres"] is None
