"""Génère le fichier `.env` à partir de `.env.example` avec des secrets aléatoires.

Chaque valeur `changez-moi` est remplacée par un mot de passe fort. Le fichier
`.env` existant n'est jamais écrasé sans l'option `--forcer`.

Exemple :
    python scripts/generer_env.py
    python scripts/generer_env.py --forcer
"""

import argparse
import secrets
import string
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
FICHIER_EXEMPLE = RACINE / ".env.example"
FICHIER_ENV = RACINE / ".env"
MARQUEUR = "changez-moi"

# Lettres et chiffres uniquement : évite les caractères spéciaux qui cassent
# les URL de connexion (`postgresql://user:mdp@hote`) ou l'interpolation Compose.
ALPHABET = string.ascii_letters + string.digits


def generer_mot_de_passe(longueur: int = 32) -> str:
    """Retourne un mot de passe aléatoire sûr composé de lettres et de chiffres.

    Args:
        longueur: Nombre de caractères souhaité.

    Returns:
        Le mot de passe généré.
    """
    return "".join(secrets.choice(ALPHABET) for _ in range(longueur))


def remplacer_marqueurs(contenu: str) -> str:
    """Remplace chaque `changez-moi` par un secret différent.

    La clé Superset reçoit 64 caractères car Flask recommande une clé longue ;
    le mot de passe admin OpenMetadata reçoit un suffixe `!` (caractère spécial exigé).

    Args:
        contenu: Texte du fichier `.env.example`.

    Returns:
        Le texte avec les secrets injectés.
    """
    lignes_resultat: list[str] = []
    for ligne in contenu.splitlines():
        if MARQUEUR in ligne:
            longueur = 64 if "SECRET_KEY" in ligne else 32
            secret = generer_mot_de_passe(longueur)
            if ligne.startswith("OPENMETADATA_ADMIN_MDP"):
                secret += "!"
            ligne = ligne.replace(MARQUEUR, secret)
        lignes_resultat.append(ligne)
    return "\n".join(lignes_resultat) + "\n"


def main() -> None:
    """Point d'entrée : lit l'exemple, écrit `.env`, refuse d'écraser sans `--forcer`."""
    analyseur = argparse.ArgumentParser(description=__doc__)
    analyseur.add_argument("--forcer", action="store_true", help="écrase un .env existant")
    arguments = analyseur.parse_args()

    if FICHIER_ENV.exists() and not arguments.forcer:
        print(f"Le fichier {FICHIER_ENV.name} existe déjà : rien n'a été modifié (utilisez --forcer).")
        return

    if not FICHIER_EXEMPLE.exists():
        raise FileNotFoundError(f"Fichier modèle introuvable : {FICHIER_EXEMPLE}")

    FICHIER_ENV.write_text(remplacer_marqueurs(FICHIER_EXEMPLE.read_text(encoding="utf-8")), encoding="utf-8")
    print(f"Fichier {FICHIER_ENV.name} généré avec des secrets aléatoires.")


if __name__ == "__main__":
    main()
