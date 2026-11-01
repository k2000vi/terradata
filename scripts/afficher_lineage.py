"""Affiche le lineage collecté par Marquez : jobs, datasets et chaîne source -> mart.

Interroge l'API Marquez depuis le worker Prefect (`docker exec … python`) : aucune
dépendance sur le poste et pas besoin d'ouvrir le port 5000.

Exemple :
    python scripts/afficher_lineage.py
    python scripts/afficher_lineage.py --namespace terradata
"""

import argparse
import json
import subprocess
import sys

from commun import lire_env, url_service_simple

CONTENEUR_WORKER = "terradata-prefect-worker"
URL_MARQUEZ = "http://marquez:5000/api/v1"

# Petit programme exécuté DANS le worker : lit l'API et renvoie du JSON sur stdout.
PROGRAMME_LECTURE = """
import json, sys, urllib.parse, urllib.request
base, espace = sys.argv[1], sys.argv[2]
def lire(chemin):
    with urllib.request.urlopen(f"{base}{chemin}", timeout=10) as reponse:
        return json.load(reponse)
jobs = lire(f"/namespaces/{espace}/jobs?limit=200")["jobs"]
# Les datasets sont rangés par namespace de source (postgres://..., s3://...), pas celui des jobs.
datasets = []
for ns in lire("/namespaces?limit=100")["namespaces"]:
    datasets += lire(f"/namespaces/{urllib.parse.quote(ns['name'], safe='')}/datasets?limit=200")["datasets"]
print(json.dumps({"jobs": jobs, "datasets": datasets}))
"""


def lire_depuis_marquez(namespace: str) -> dict:
    """Récupère jobs et datasets d'un namespace Marquez via le worker Prefect.

    Raises:
        RuntimeError: si le worker est arrêté ou si Marquez ne répond pas.
    """
    commande = ["docker", "exec", CONTENEUR_WORKER, "python", "-c", PROGRAMME_LECTURE, URL_MARQUEZ, namespace]
    resultat = subprocess.run(commande, capture_output=True, text=True, encoding="utf-8", check=False)
    if resultat.returncode != 0:
        raise RuntimeError(
            "Lecture de Marquez impossible (worker démarré ? profil gouvernance actif ?) : "
            + resultat.stderr.strip()
        )
    return json.loads(resultat.stdout)


def nom_court(dataset: dict) -> str:
    """Retourne « espace / nom » sans le préfixe de namespace technique trop long."""
    espace = dataset["namespace"].replace("postgres://postgresql:5432", "postgres").replace("s3://", "s3 ")
    return f"{espace} / {dataset['name']}"


def afficher(jobs: list[dict], datasets: list[dict]) -> None:
    """Imprime les jobs avec leurs entrées/sorties puis le catalogue des datasets."""
    print(f"\n{len(jobs)} jobs et {len(datasets)} datasets dans Marquez.\n")
    print("Jobs (dernière exécution) :")
    for job in sorted(jobs, key=lambda j: j["name"]):
        derniere = job.get("latestRun") or {}
        etat = derniere.get("state", "?")
        entrees = ", ".join(e["name"] for e in job.get("inputs", [])) or "-"
        sorties = ", ".join(s["name"] for s in job.get("outputs", [])) or "-"
        print(f"  {job['name'].ljust(48)} {etat.ljust(10)} {entrees}  ->  {sorties}")

    print("\nDatasets (colonnes connues) :")
    for dataset in sorted(datasets, key=nom_court):
        nb_colonnes = len(dataset.get("fields", []))
        print(f"  {nom_court(dataset).ljust(70)} {nb_colonnes:>3} colonnes")


def main() -> int:
    """Point d'entrée : lit Marquez, affiche le lineage et l'URL de l'interface graphique."""
    analyseur = argparse.ArgumentParser(description=__doc__)
    analyseur.add_argument(
        "--namespace", default=None, help="namespace OpenLineage (défaut : OPENLINEAGE_NAMESPACE)"
    )
    arguments = analyseur.parse_args()

    env = lire_env()
    namespace = arguments.namespace or env.get("OPENLINEAGE_NAMESPACE", "terradata")
    try:
        contenu = lire_depuis_marquez(namespace)
    except RuntimeError as erreur:
        print(f"Erreur : {erreur}", file=sys.stderr)
        return 1
    afficher(contenu["jobs"], contenu["datasets"])
    print(
        f"\nGraphe interactif : {url_service_simple('lineage', env)} (namespace « {namespace} », SSO admin)\n"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
