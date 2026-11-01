"""Scénario d'incident : provoque une donnée invalide, puis affiche le diagnostic IA et l'alerte.

Tout passe par le worker Prefect (`docker exec`) : accès à la base analytic et au
réseau interne sans rien exposer sur le poste.

Exemple :
    python scripts/afficher_incident.py --provoquer   # population négative sur une commune
    python scripts/afficher_incident.py               # attend et affiche le diagnostic
    python scripts/afficher_incident.py --diagnostic  # + alertes, cibles et logs via les serveurs MCP
"""

import argparse
import subprocess
import sys

from commun import lire_env, url_service_simple

CONTENEUR_WORKER = "terradata-prefect-worker"

# Rend une commune invalide : le test dbt `valeur_positive` sur stg_communes.population échouera.
PROGRAMME_PROVOQUER = """
import os, psycopg
with psycopg.connect(os.environ["ANALYTIC_URL"]) as connexion:
    ligne = connexion.execute(
        "UPDATE brut.communes SET population = -1 "
        "WHERE code_insee = (SELECT min(code_insee) FROM brut.communes) RETURNING code_insee, nom"
    ).fetchone()
if ligne:
    print(f"Commune rendue invalide (population = -1) : {ligne[1]} ({ligne[0]})")
else:
    print("brut.communes est vide : lancer d'abord make demo-donnees")
"""


def executer_dans_worker(arguments: list[str]) -> int:
    """Lance une commande Python dans le worker en relayant sa sortie ; retourne son code."""
    commande = ["docker", "exec", CONTENEUR_WORKER, "python", "-X", "utf8", *arguments]
    return subprocess.run(commande, check=False).returncode


def main() -> int:
    """Point d'entrée : `--provoquer` casse une donnée, sinon affiche l'état de l'incident."""
    analyseur = argparse.ArgumentParser(description=__doc__)
    analyseur.add_argument("--provoquer", action="store_true", help="rend une commune invalide")
    analyseur.add_argument(
        "--diagnostic", action="store_true", help="ajoute le diagnostic MCP (profils observabilite et ia)"
    )
    arguments = analyseur.parse_args()
    env = lire_env()

    if arguments.provoquer:
        print("\nProvocation de l'incident : donnée invalide dans brut.communes…")
        code = executer_dans_worker(["-c", PROGRAMME_PROVOQUER])
        if code == 0:
            print("Le prochain `transformation-dbt` échouera sur le test valeur_positive → diagnostic.\n")
        return code

    code = executer_dans_worker(["-m", "ia.etat_incident"])
    if code == 0:
        print(f"\nArtefacts : {url_service_simple('prefect', env)}/artifacts  (SSO admin)")
        print(f"Notifications : {url_service_simple('ntfy', env)}/terradata\n")
        print("Réparation : la cible relance l'ingestion des communes puis dbt.\n")
    if arguments.diagnostic:
        print("Diagnostic par les outils MCP (alertes, cibles, échec Prefect, logs Loki)…")
        commande = ["docker", "exec", "terradata-mcp", "python", "-X", "utf8", "-m", "assistant.incident"]
        code = subprocess.run(commande, check=False).returncode or code
    return code


if __name__ == "__main__":
    sys.exit(main())
