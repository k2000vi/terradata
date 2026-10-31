"""Enregistre ou met à jour un connecteur Kafka Connect (Debezium) via son API REST.

Le fichier JSON de configuration peut contenir des références `${VARIABLE}` :
elles sont remplacées par les variables d'environnement du conteneur, ce qui
évite tout secret dans le fichier versionné.

Exemple :
    python enregistrer_connecteur.py connecteur-interventions.json
"""

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

URL_CONNECT = os.environ.get("DEBEZIUM_URL", "http://debezium:8083")
MOTIF_VARIABLE = re.compile(r"\$\{([A-Z0-9_]+)\}")
NB_TENTATIVES = 20
DELAI_SECONDES = 5


def substituer_variables(texte: str) -> str:
    """Remplace chaque `${NOM}` par la variable d'environnement correspondante.

    Raises:
        RuntimeError: si une variable référencée n'est pas définie.
    """
    manquantes = [nom for nom in MOTIF_VARIABLE.findall(texte) if nom not in os.environ]
    if manquantes:
        raise RuntimeError(f"Variables d'environnement manquantes : {', '.join(sorted(set(manquantes)))}")
    return MOTIF_VARIABLE.sub(lambda m: os.environ[m.group(1)], texte)


def appeler(methode: str, chemin: str, corps: dict | None = None) -> tuple[int, dict]:
    """Appelle l'API REST Kafka Connect et retourne (statut HTTP, réponse JSON)."""
    donnees = json.dumps(corps).encode() if corps is not None else None
    requete = urllib.request.Request(
        URL_CONNECT + chemin, data=donnees, method=methode, headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(requete, timeout=30) as reponse:
            contenu = reponse.read()
            return reponse.status, json.loads(contenu) if contenu else {}
    except urllib.error.HTTPError as erreur:
        contenu = erreur.read()
        return erreur.code, json.loads(contenu) if contenu else {}


def attendre_connect() -> None:
    """Patiente jusqu'à ce que l'API Connect réponde (le démarrage JVM est long)."""
    for tentative in range(1, NB_TENTATIVES + 1):
        try:
            statut, _ = appeler("GET", "/connectors")
            if statut == 200:
                return
        except urllib.error.URLError:
            pass
        print(f"Kafka Connect pas encore prêt (tentative {tentative}/{NB_TENTATIVES})…")
        time.sleep(DELAI_SECONDES)
    raise RuntimeError(f"Kafka Connect injoignable sur {URL_CONNECT} après {NB_TENTATIVES} tentatives.")


def enregistrer(fichier: Path) -> None:
    """Crée le connecteur décrit dans `fichier`, ou met à jour sa configuration.

    `PUT /connectors/<nom>/config` est idempotent : il crée le connecteur s'il
    n'existe pas et le reconfigure sinon, sans interrompre la lecture du WAL.

    Raises:
        RuntimeError: si Kafka Connect refuse la configuration.
    """
    definition = json.loads(substituer_variables(fichier.read_text(encoding="utf-8")))
    nom = definition["name"]
    statut, reponse = appeler("PUT", f"/connectors/{nom}/config", definition["config"])
    if statut not in (200, 201):
        raise RuntimeError(f"Connecteur {nom} refusé (HTTP {statut}) : {reponse.get('message', reponse)}")
    print(f"Connecteur {nom} enregistré (HTTP {statut}).")

    time.sleep(3)
    _, etat = appeler("GET", f"/connectors/{nom}/status")
    etat_connecteur = etat.get("connector", {}).get("state", "inconnu")
    etats_taches = [tache.get("state", "inconnu") for tache in etat.get("tasks", [])]
    print(f"État : connecteur={etat_connecteur}, tâches={etats_taches or 'en cours de création'}")
    if etat_connecteur == "FAILED" or "FAILED" in etats_taches:
        raise RuntimeError(f"Le connecteur {nom} est en échec : {json.dumps(etat, indent=2)}")


def main() -> None:
    """Point d'entrée : attend Connect puis enregistre le fichier passé en argument."""
    if len(sys.argv) != 2:
        raise SystemExit("Usage : enregistrer_connecteur.py <fichier.json>")
    attendre_connect()
    enregistrer(Path(sys.argv[1]))


if __name__ == "__main__":
    main()
