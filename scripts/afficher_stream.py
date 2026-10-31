"""Montre ce que produisent les flux : anomalies Bytewax ou événements CDC.

Interroge PostgreSQL via `docker exec … psql` : aucune dépendance Python sur le
poste, et les identifiants restent dans le conteneur.

Exemple :
    python scripts/afficher_stream.py          # mesures temps réel et anomalies
    python scripts/afficher_stream.py --cdc    # événements Debezium historisés
"""

import argparse
import subprocess
import sys

CONTENEUR_POSTGRESQL = "terradata-postgresql"

SQL_STREAM = """
select 'mesures reçues (15 dernières minutes)' as indicateur, count(*)::text as valeur
from brut.mesures_debit_temps_reel where horodatage > now() - interval '15 minutes'
union all
select 'stations actives', count(distinct code_station)::text
from brut.mesures_debit_temps_reel where horodatage > now() - interval '15 minutes'
union all
select 'anomalies détectées (total)', count(*)::text from brut.anomalies_debit;
"""
SQL_ANOMALIES = """
select to_char(horodatage at time zone 'Europe/Paris', 'HH24:MI:SS') as heure,
       code_station, left(libelle_station, 32) as station,
       round(debit_ls) as debit_ls, round(moyenne_15min_ls) as moyenne_15min_ls,
       round(ecart_relatif * 100) || ' %' as ecart
from brut.anomalies_debit
order by horodatage desc
limit 10;
"""
SQL_CDC = """
select operation, count(*) as evenements
from brut.interventions_evenements
group by operation order by operation;
"""
SQL_CDC_DETAIL = """
select to_char(horodatage_source at time zone 'Europe/Paris', 'HH24:MI:SS') as heure,
       operation, id, code_insee, type, statut_avant, statut_apres, cout_estime_eur
from brut.interventions_evenements
order by horodatage_source desc, lsn desc
limit 15;
"""


def psql(requete: str) -> str:
    """Exécute une requête dans le conteneur PostgreSQL et retourne la sortie texte.

    Raises:
        RuntimeError: si psql échoue (conteneur arrêté, table absente…).
    """
    commande = [
        "docker",
        "exec",
        CONTENEUR_POSTGRESQL,
        "psql",
        "-U",
        "postgres",
        "-d",
        "analytic",
        "-v",
        "ON_ERROR_STOP=1",
        "-c",
        requete,
    ]
    resultat = subprocess.run(commande, capture_output=True, text=True, encoding="utf-8")
    if resultat.returncode != 0:
        raise RuntimeError(resultat.stderr.strip() or "psql a échoué sans message")
    return resultat.stdout


def afficher_stream() -> None:
    """Résumé des mesures temps réel et dernières anomalies."""
    print("\nFlux IoT → Redpanda → Bytewax → Timescale\n")
    print(psql(SQL_STREAM))
    print("Dernières anomalies (débit > ±50 % de la moyenne glissante 15 min) :")
    print(psql(SQL_ANOMALIES))
    print("  Suivre en direct : docker logs -f terradata-bytewax")
    print("  Voir les topics  : http://redpanda.terradata.localhost\n")


def afficher_cdc() -> None:
    """Résumé des événements CDC historisés."""
    print("\nCDC : operationnel.interventions → Debezium → Redpanda → brut.interventions_evenements\n")
    print(psql(SQL_CDC))
    print(psql(SQL_CDC_DETAIL))


def main() -> None:
    """Point d'entrée : choisit la vue selon `--cdc`."""
    analyseur = argparse.ArgumentParser(description=__doc__)
    analyseur.add_argument(
        "--cdc", action="store_true", help="affiche les événements CDC plutôt que le flux IoT"
    )
    arguments = analyseur.parse_args()
    try:
        afficher_cdc() if arguments.cdc else afficher_stream()
    except RuntimeError as erreur:
        print(f"Impossible d'interroger PostgreSQL : {erreur}")
        print("Les tables sont créées au premier message traité : patientez une minute puis relancez.")
        sys.exit(1)


if __name__ == "__main__":
    main()
