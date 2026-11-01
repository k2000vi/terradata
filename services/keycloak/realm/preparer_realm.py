"""Rend le gabarit de realm Keycloak avec les variables d'environnement du `.env`.

Chaque `${NOM}` du gabarit est remplacé par la variable d'environnement du même
nom ; une variable absente arrête le rendu avec un message explicite. Le fichier
produit est importé par Keycloak au démarrage (`--import-realm`).

Exécuté dans un conteneur `python:alpine` éphémère (voir compose.yml) ; aucune
dépendance externe.

Exemple :
    python preparer_realm.py terradata.template.json /opt/import/terradata.json
"""

import json
import os
import re
import sys
from pathlib import Path

MOTIF_VARIABLE = re.compile(r"\$\{([A-Z0-9_]+)\}")
# Variables qui peuvent légitimement être vides (ex. pas de suffixe de port sur le port 80).
VARIABLES_OPTIONNELLES = {"SUFFIXE_PORT"}


def substituer_variables(gabarit: str, variables: dict[str, str]) -> str:
    """Remplace chaque `${NOM}` par sa valeur, échappée pour tenir dans une chaîne JSON.

    Args:
        gabarit: Contenu du fichier gabarit.
        variables: Valeurs disponibles.

    Returns:
        Le texte rendu.

    Raises:
        KeyError: si une variable référencée n'est pas définie ou est vide.
    """
    referencees = set(MOTIF_VARIABLE.findall(gabarit))
    manquantes = sorted(
        nom for nom in referencees if not variables.get(nom) and nom not in VARIABLES_OPTIONNELLES
    )
    if manquantes:
        raise KeyError(f"Variables manquantes pour le realm Keycloak : {', '.join(manquantes)}")

    def remplacer(correspondance: re.Match) -> str:
        valeur = variables.get(correspondance.group(1), "")
        return json.dumps(valeur)[1:-1]

    return MOTIF_VARIABLE.sub(remplacer, gabarit)


def main() -> None:
    """Lit le gabarit, rend le realm, vérifie que c'est du JSON valide et l'écrit."""
    if len(sys.argv) != 3:
        print("Usage : preparer_realm.py <gabarit.json> <sortie.json>")
        sys.exit(2)
    gabarit, sortie = Path(sys.argv[1]), Path(sys.argv[2])

    try:
        rendu = substituer_variables(gabarit.read_text(encoding="utf-8"), dict(os.environ))
        json.loads(rendu)
    except KeyError as erreur:
        print(erreur.args[0])
        sys.exit(1)
    except json.JSONDecodeError as erreur:
        print(f"Le realm rendu n'est pas un JSON valide : {erreur}")
        sys.exit(1)

    sortie.parent.mkdir(parents=True, exist_ok=True)
    sortie.write_text(rendu, encoding="utf-8")
    print(f"Realm Keycloak rendu dans {sortie} ({len(rendu)} caractères).")


if __name__ == "__main__":
    main()
