"""Chiffre et déchiffre le fichier `.env` avec sops + age (secrets versionnables).

Le `.env` en clair n'est jamais commité ; sa version chiffrée `secrets/env.enc.env`
peut l'être : seul le détenteur de la clé privée age peut la relire.

Prérequis : binaires `sops` et `age` dans le PATH (https://github.com/getsops/sops,
https://github.com/FiloSottile/age), ou installés via `winget` / `brew` / `apt`.

Exemples :
    python scripts/secrets_sops.py cles          # génère secrets/age.key (clé privée, ignorée par git)
    python scripts/secrets_sops.py chiffrer      # .env -> secrets/env.enc.env
    python scripts/secrets_sops.py dechiffrer    # secrets/env.enc.env -> .env
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
FICHIER_ENV = RACINE / ".env"
DOSSIER_SECRETS = RACINE / "secrets"
FICHIER_CHIFFRE = DOSSIER_SECRETS / "env.enc.env"
FICHIER_CLE = DOSSIER_SECRETS / "age.key"
MOTIF_CLE_PUBLIQUE = re.compile(r"^# public key: (age1[0-9a-z]+)$", re.MULTILINE)


def verifier_binaires(*noms: str) -> None:
    """Vérifie que les exécutables demandés sont installés.

    Raises:
        RuntimeError: si un binaire manque, avec le lien d'installation.
    """
    manquants = [nom for nom in noms if shutil.which(nom) is None]
    if manquants:
        raise RuntimeError(
            f"Binaire(s) introuvable(s) : {', '.join(manquants)}. "
            "Installez-les (winget install Mozilla.SOPS FiloSottile.age | brew install sops age | "
            "apt install age) puis relancez."
        )


def generer_cle() -> str:
    """Crée la paire de clés age dans `secrets/age.key` si elle n'existe pas.

    Returns:
        La clé publique (destinataire `age1...`).
    """
    verifier_binaires("age-keygen")
    DOSSIER_SECRETS.mkdir(exist_ok=True)
    if FICHIER_CLE.exists():
        print(f"Clé déjà présente : {FICHIER_CLE}")
    else:
        subprocess.run(["age-keygen", "-o", str(FICHIER_CLE)], check=True, capture_output=True)
        print(f"Clé age générée : {FICHIER_CLE} (à sauvegarder hors du dépôt !)")
    return lire_cle_publique()


def lire_cle_publique() -> str:
    """Extrait la clé publique du fichier `secrets/age.key`.

    Raises:
        RuntimeError: si le fichier est absent ou ne contient pas de clé publique.
    """
    if not FICHIER_CLE.exists():
        raise RuntimeError(f"Clé age absente : {FICHIER_CLE}. Lancez d'abord « secrets_sops.py cles ».")
    correspondance = MOTIF_CLE_PUBLIQUE.search(FICHIER_CLE.read_text(encoding="utf-8"))
    if correspondance is None:
        raise RuntimeError(f"Aucune ligne « # public key: age1... » dans {FICHIER_CLE}")
    return correspondance.group(1)


def environnement_sops() -> dict[str, str]:
    """Prépare l'environnement de sops : destinataire et clé privée age."""
    env = os.environ.copy()
    env.setdefault("SOPS_AGE_RECIPIENTS", lire_cle_publique())
    env.setdefault("SOPS_AGE_KEY_FILE", str(FICHIER_CLE))
    return env


def chiffrer() -> None:
    """Chiffre `.env` vers `secrets/env.enc.env` (format dotenv conservé, valeurs chiffrées)."""
    verifier_binaires("sops")
    if not FICHIER_ENV.exists():
        raise RuntimeError(f"Fichier {FICHIER_ENV} absent : rien à chiffrer (make env).")
    DOSSIER_SECRETS.mkdir(exist_ok=True)
    resultat = subprocess.run(
        ["sops", "--encrypt", "--input-type", "dotenv", "--output-type", "dotenv", str(FICHIER_ENV)],
        env=environnement_sops(),
        capture_output=True,
        text=True,
        check=False,
    )
    if resultat.returncode != 0:
        raise RuntimeError(f"sops a échoué au chiffrement : {resultat.stderr.strip()}")
    FICHIER_CHIFFRE.write_text(resultat.stdout, encoding="utf-8")
    print(f"Chiffré : {FICHIER_ENV.name} -> {FICHIER_CHIFFRE.relative_to(RACINE)} (commitable)")


def dechiffrer(forcer: bool) -> None:
    """Déchiffre `secrets/env.enc.env` vers `.env` (refuse d'écraser sans `--forcer`)."""
    verifier_binaires("sops")
    if not FICHIER_CHIFFRE.exists():
        raise RuntimeError(f"Fichier chiffré absent : {FICHIER_CHIFFRE}")
    if FICHIER_ENV.exists() and not forcer:
        raise RuntimeError(f"{FICHIER_ENV} existe déjà : relancez avec --forcer pour l'écraser.")
    resultat = subprocess.run(
        ["sops", "--decrypt", "--input-type", "dotenv", "--output-type", "dotenv", str(FICHIER_CHIFFRE)],
        env=environnement_sops(),
        capture_output=True,
        text=True,
        check=False,
    )
    if resultat.returncode != 0:
        raise RuntimeError(f"sops a échoué au déchiffrement : {resultat.stderr.strip()}")
    FICHIER_ENV.write_text(resultat.stdout, encoding="utf-8")
    print(f"Déchiffré : {FICHIER_CHIFFRE.relative_to(RACINE)} -> {FICHIER_ENV.name}")


def principal() -> int:
    """Point d'entrée en ligne de commande."""
    analyseur = argparse.ArgumentParser(description="Gestion des secrets chiffrés (sops + age).")
    analyseur.add_argument("action", choices=["cles", "chiffrer", "dechiffrer"])
    analyseur.add_argument("--forcer", action="store_true", help="Écrase le .env existant au déchiffrement")
    arguments = analyseur.parse_args()
    try:
        if arguments.action == "cles":
            print(f"Clé publique : {generer_cle()}")
        elif arguments.action == "chiffrer":
            chiffrer()
        else:
            dechiffrer(arguments.forcer)
    except (RuntimeError, subprocess.CalledProcessError) as erreur:
        print(f"Erreur : {erreur}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(principal())
