"""Simulateur IoT : rejoue les débits Hub'Eau comme un flux de capteurs.

Pour chaque station retenue, le débit moyen journalier le plus récent sert de
valeur de référence. Toutes les `SIMULATEUR_INTERVALLE_SECONDES`, une mesure
par station est publiée dans le topic `mesures.debit` avec un bruit de ±5 %.
Tous les `SIMULATEUR_ANOMALIE_TOUS_LES` envois, une station reçoit une valeur
multipliée par 4 : c'est l'anomalie que Bytewax doit détecter.

Message JSON (clé = code_station) :
    {"code_station": "P2320010", "horodatage": "2026-10-31T10:15:02+00:00",
     "debit_ls": 1234.5, "libelle_station": "La Dordogne à Bergerac"}
"""

import json
import os
import random
import time
from dataclasses import dataclass
from datetime import UTC, datetime

import psycopg
from confluent_kafka import Producer

from commun import configuration_kafka, signaler_activite, url_analytic

TOPIC = "mesures.debit"
BRUIT_RELATIF = 0.05
FACTEUR_ANOMALIE = 4.0


@dataclass(frozen=True)
class Station:
    """Une station hydrométrique et son débit de référence (l/s)."""

    code: str
    libelle: str
    debit_reference_ls: float


def lire_entier(nom: str, defaut: int) -> int:
    """Lit un entier dans l'environnement avec une valeur par défaut."""
    return int(os.environ.get(nom, defaut))


def charger_stations(nb_stations: int) -> list[Station]:
    """Sélectionne les stations ayant le plus de mesures valides et leur dernier débit.

    Raises:
        RuntimeError: si aucune observation n'est chargée (lancer `make demo-donnees`).
    """
    requete = """
        with dernieres as (
            select distinct on (o.code_station)
                   o.code_station, o.debit_moyen_ls
            from brut.hydrometrie_observations o
            where o.debit_moyen_ls is not null and o.debit_moyen_ls > 0
            order by o.code_station, o.date_obs desc
        ),
        volumes as (
            select code_station, count(*) as nb
            from brut.hydrometrie_observations
            group by code_station
        )
        select d.code_station, s.libelle_station, d.debit_moyen_ls
        from dernieres d
        join volumes v using (code_station)
        join brut.hydrometrie_stations s using (code_station)
        order by v.nb desc, d.code_station
        limit %s
    """
    with psycopg.connect(url_analytic()) as connexion:
        lignes = connexion.execute(requete, (nb_stations,)).fetchall()
    if not lignes:
        raise RuntimeError(
            "Aucune observation dans brut.hydrometrie_observations : lancez d'abord make demo-donnees."
        )
    return [Station(code, libelle, float(debit)) for code, libelle, debit in lignes]


def fabriquer_mesure(station: Station, anomalie: bool) -> dict:
    """Construit une mesure bruitée, multipliée par 4 si `anomalie`."""
    facteur = FACTEUR_ANOMALIE if anomalie else 1.0
    debit = station.debit_reference_ls * facteur * random.gauss(1.0, BRUIT_RELATIF)
    return {
        "code_station": station.code,
        "libelle_station": station.libelle,
        "horodatage": datetime.now(UTC).isoformat(),
        "debit_ls": round(max(debit, 0.0), 1),
    }


def publier(producteur: Producer, mesure: dict) -> None:
    """Envoie une mesure dans Redpanda, clé = code station (ordre garanti par station)."""
    producteur.produce(TOPIC, key=mesure["code_station"], value=json.dumps(mesure, ensure_ascii=False))


def main() -> None:
    """Boucle infinie d'émission ; s'arrête proprement sur Ctrl+C / SIGTERM."""
    intervalle = lire_entier("SIMULATEUR_INTERVALLE_SECONDES", 2)
    anomalie_tous_les = lire_entier("SIMULATEUR_ANOMALIE_TOUS_LES", 40)
    stations = charger_stations(lire_entier("SIMULATEUR_NB_STATIONS", 6))
    producteur = Producer(configuration_kafka())

    print(
        f"Simulateur : {len(stations)} stations, une mesure toutes les {intervalle}s, "
        f"anomalie tous les {anomalie_tous_les} envois."
    )
    for station in stations:
        print(f"  {station.code}  {station.libelle}  référence {station.debit_reference_ls:.0f} l/s")

    numero_envoi = 0
    try:
        while True:
            numero_envoi += 1
            station_anormale = random.choice(stations) if numero_envoi % anomalie_tous_les == 0 else None
            for station in stations:
                mesure = fabriquer_mesure(station, anomalie=station is station_anormale)
                publier(producteur, mesure)
            producteur.flush(timeout=10)
            signaler_activite("dernier_envoi")
            if station_anormale:
                print(f"[envoi {numero_envoi}] anomalie injectée sur {station_anormale.code}")
            time.sleep(intervalle)
    except KeyboardInterrupt:
        print("Arrêt du simulateur.")
    finally:
        producteur.flush(timeout=10)


if __name__ == "__main__":
    main()
