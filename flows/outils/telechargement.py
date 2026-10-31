"""Téléchargement de fichiers et d'API open data, avec cache local.

Le cache (`TERRADATA_CACHE`, par défaut `donnees/cache`) évite de re-télécharger
les mêmes fichiers à chaque exécution : utile en démo et en développement.
"""

import os
from pathlib import Path

import httpx

DELAI_SECONDES = 120
CACHE = Path(os.environ.get("TERRADATA_CACHE", Path(__file__).resolve().parents[2] / "donnees" / "cache"))


def telecharger_fichier(url: str, nom_fichier: str, forcer: bool = False) -> Path:
    """Télécharge un fichier dans le cache s'il n'y est pas déjà.

    Args:
        url: Adresse du fichier.
        nom_fichier: Nom sous lequel le stocker dans le cache.
        forcer: Re-télécharge même si le fichier existe.

    Returns:
        Chemin local du fichier.

    Raises:
        httpx.HTTPStatusError: si le serveur répond une erreur.
    """
    CACHE.mkdir(parents=True, exist_ok=True)
    destination = CACHE / nom_fichier
    if destination.exists() and not forcer:
        return destination

    with httpx.stream("GET", url, timeout=DELAI_SECONDES, follow_redirects=True) as reponse:
        reponse.raise_for_status()
        with destination.open("wb") as fichier:
            for morceau in reponse.iter_bytes():
                fichier.write(morceau)
    return destination


def obtenir_json(url: str, parametres: dict[str, str | int] | None = None) -> dict | list:
    """Appelle une API JSON et retourne la réponse décodée.

    Args:
        url: Endpoint à interroger.
        parametres: Paramètres de requête (query string).

    Returns:
        Le JSON décodé (dictionnaire ou liste).

    Raises:
        httpx.HTTPStatusError: si le serveur répond une erreur 4xx/5xx.
    """
    reponse = httpx.get(url, params=parametres, timeout=DELAI_SECONDES, follow_redirects=True)
    reponse.raise_for_status()
    return reponse.json()


def parcourir_pages_hubeau(url: str, parametres: dict[str, str | int]) -> list[dict]:
    """Suit la pagination par curseur de Hub'Eau et concatène toutes les données.

    Hub'Eau renvoie `next` (URL complète de la page suivante) ou `null` à la fin,
    et un code HTTP 206 tant qu'il reste des pages.

    Args:
        url: Endpoint Hub'Eau v2.
        parametres: Paramètres de la première page (`size` maximum : 10000).

    Returns:
        Toutes les lignes de toutes les pages.
    """
    lignes: list[dict] = []
    page = obtenir_json(url, parametres)
    while True:
        lignes.extend(page.get("data", []))
        suivante = page.get("next")
        if not suivante:
            return lignes
        page = obtenir_json(suivante)
