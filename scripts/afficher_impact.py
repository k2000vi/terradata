"""Analyse d'impact d'une table : lignage aval -> tableaux de bord -> personnes concernées.

Le parcours tourne dans le conteneur `mcp` (`assistant.impact`), qui voit le réseau
interne ; rien n'est exposé sur le poste.

Exemple :
    python scripts/afficher_impact.py                       # marts.dim_commune
    python scripts/afficher_impact.py marts.fait_intervention
"""

import argparse
import subprocess
import sys

from commun import lire_env, url_service_simple

CONTENEUR_MCP = "terradata-mcp"


def main() -> int:
    """Point d'entrée : lance l'analyse dans le conteneur et rappelle les liens utiles."""
    analyseur = argparse.ArgumentParser(description=__doc__)
    analyseur.add_argument("table", nargs="?", default="marts.dim_commune", help="table schema.table")
    arguments = analyseur.parse_args()
    env = lire_env()

    commande = [
        "docker",
        "exec",
        CONTENEUR_MCP,
        "python",
        "-X",
        "utf8",
        "-m",
        "assistant.impact",
        arguments.table,
    ]
    code = subprocess.run(commande, check=False).returncode
    if code == 0:
        print(f"Même question à l'assistant : {url_service_simple('assistant', env)}")
        print(f"  « Si je modifie {arguments.table}, quels tableaux de bord et qui sont impactés ? »\n")
    return code


if __name__ == "__main__":
    sys.exit(main())
