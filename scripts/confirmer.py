"""Demande une confirmation explicite avant une action destructive.

Exemple :
    python scripts/confirmer.py "Supprimer les volumes ?"
Code de sortie 0 si l'utilisateur tape `oui`, 1 sinon.
"""

import sys


def main() -> None:
    """Pose la question passée en argument et quitte selon la réponse."""
    question = " ".join(sys.argv[1:]) or "Confirmer l'action ?"
    reponse = input(f"{question} Tapez 'oui' pour continuer : ").strip().lower()
    if reponse != "oui":
        print("Action annulée.")
        sys.exit(1)


if __name__ == "__main__":
    main()
