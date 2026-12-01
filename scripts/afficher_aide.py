"""Affiche l'aide d'un Makefile à partir des commentaires `## ` de chaque cible.

Exemple :
    python scripts/afficher_aide.py Makefile
"""

import re
import sys
from pathlib import Path

MOTIF_CIBLE = re.compile(r"^([a-zA-Z0-9_-]+):.*?## (.+)$")


def extraire_cibles(texte: str) -> list[tuple[str, str]]:
    """Retourne la liste (cible, description) trouvée dans le texte du Makefile.

    Args:
        texte: Contenu complet du Makefile.

    Returns:
        Liste de couples (nom de la cible, description).
    """
    cibles: list[tuple[str, str]] = []
    for ligne in texte.splitlines():
        correspondance = MOTIF_CIBLE.match(ligne)
        if correspondance:
            cibles.append((correspondance.group(1), correspondance.group(2)))
    return cibles


def main() -> None:
    """Lit le Makefile passé en argument et affiche les cibles alignées."""
    chemin = Path(sys.argv[1] if len(sys.argv) > 1 else "Makefile")
    if not chemin.exists():
        raise FileNotFoundError(f"Makefile introuvable : {chemin}")

    cibles = extraire_cibles(chemin.read_text(encoding="utf-8"))
    largeur = max(len(nom) for nom, _ in cibles)

    print("terradata : cibles disponibles :\n")
    for nom, description in cibles:
        print(f"  make {nom.ljust(largeur)}   {description}")
    print()


if __name__ == "__main__":
    main()
