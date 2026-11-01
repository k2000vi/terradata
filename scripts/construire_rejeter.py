"""Supprime une proposition d'agents refusée (ADR 0019). Ne touche pas au dépôt.

Exemple :
    python scripts/construire_rejeter.py piezometrie_stations
"""

import shutil
import sys

from construire_commun import DOSSIER_PROPOSITIONS, dossier_proposition


def main() -> None:
    if len(sys.argv) != 2:
        print("Usage : python scripts/construire_rejeter.py <sujet>")
        sys.exit(2)
    try:
        dossier = dossier_proposition(sys.argv[1])
    except (FileNotFoundError, ValueError) as erreur:
        print(f"Erreur : {erreur}")
        sys.exit(1)
    # Garde-fou : on ne supprime qu'un sous-dossier direct de propositions/.
    if dossier.parent != DOSSIER_PROPOSITIONS:
        print(f"Erreur : {dossier} n'est pas dans {DOSSIER_PROPOSITIONS}")
        sys.exit(1)
    shutil.rmtree(dossier)
    print(f"Proposition « {dossier.name} » supprimée ({dossier.relative_to(DOSSIER_PROPOSITIONS.parent)}).")


if __name__ == "__main__":
    main()
