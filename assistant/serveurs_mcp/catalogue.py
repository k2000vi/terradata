"""Serveur MCP catalogue : lignage Marquez et fiches OpenMetadata, en lecture seule.

Répond à « d'où vient cette table, qui la consomme, qui en est responsable ? ».
Marquez (profil `gouvernance`) connaît le lignage réel observé à l'exécution ;
OpenMetadata (profil `catalogue`, optionnel) apporte descriptions, propriétaires,
tags et glossaire. Chaque réponse indique sa source ; si OpenMetadata est éteint,
la recherche et la description retombent sur Marquez.
"""

import os
from collections import deque

from mcp.server.fastmcp.exceptions import ToolError

from assistant.serveurs_mcp.commun import (
    LECTURE_SEULE,
    creer_serveur,
    jeton_assistant_lecture,
    lire_json,
    tronquer,
    url_publique,
)

serveur = creer_serveur(
    "catalogue",
    "Catalogue et lignage : rechercher une table, la décrire, remonter ou descendre ses dépendances.",
)

ESPACE_POSTGRES = "postgres://postgresql:5432"
BASE = "analytic"
SERVICE_OPENMETADATA = "postgresql-terradata"
PROFONDEUR_MAX = 3
RESULTATS_MAX = 10


def url_marquez() -> str:
    """URL de l'API Marquez (`MARQUEZ_URL`, défaut http://marquez:5000/api/v1)."""
    return os.environ.get("MARQUEZ_URL", "http://marquez:5000/api/v1").rstrip("/")


def url_openmetadata() -> str:
    """URL de l'API OpenMetadata (`OPENMETADATA_URL`, vide = profil catalogue absent)."""
    return os.environ.get("OPENMETADATA_URL", "").rstrip("/")


def normaliser_table(nom: str) -> str:
    """Ramène « marts.communes », « analytic.marts.communes » ou « communes » à `schema.table`.

    Raises:
        ToolError: si le nom ne ressemble pas à une table.
    """
    parties = [p for p in nom.strip().lower().split(".") if p]
    if parties and parties[0] == BASE:
        parties = parties[1:]
    if len(parties) == 1:
        parties = ["marts", parties[0]]
    if len(parties) != 2 or not all(p.replace("_", "").isalnum() for p in parties):
        raise ToolError(f"Nom de table invalide « {nom} » ; attendu `schema.table`, ex. marts.dim_commune")
    return ".".join(parties)


def identifiant_marquez(table: str) -> str:
    """Identifiant de nœud Marquez d'une table PostgreSQL (`dataset:<namespace>:<nom>`)."""
    return f"dataset:{ESPACE_POSTGRES}:{BASE}.{table}"


def nom_lisible(identifiant: str) -> dict:
    """Transforme un identifiant Marquez en {type, nom} court pour le modèle."""
    genre, _, reste = identifiant.partition(":")
    if genre == "dataset":
        espace, _, nom = reste.rpartition(":")
        if espace == ESPACE_POSTGRES:
            nom = nom.removeprefix(f"{BASE}.")
        elif espace.startswith("s3://"):
            nom = f"{espace} {nom}"
        return {"type": "table", "nom": nom}
    nom = reste.partition(":")[2]
    return {"type": "job", "nom": nom.removeprefix("dbt-run-terradata.")}


def parcourir_graphe(graphe: list[dict], depart: str, sens: str) -> list[dict]:
    """Parcourt le graphe Marquez depuis `depart` vers l'amont (`inEdges`) ou l'aval (`outEdges`).

    Args:
        graphe: Liste de nœuds telle que renvoyée par `/lineage`.
        depart: Identifiant du nœud de départ.
        sens: « amont » ou « aval ».

    Returns:
        Les nœuds atteints, avec leur profondeur, hors nœud de départ.
    """
    noeuds = {n["id"]: n for n in graphe}
    cle_aretes, cle_voisin = ("inEdges", "origin") if sens == "amont" else ("outEdges", "destination")
    vus = {depart}
    file: deque[tuple[str, int]] = deque([(depart, 0)])
    resultat = []
    while file:
        courant, profondeur = file.popleft()
        if profondeur >= PROFONDEUR_MAX * 2:  # un niveau = table -> job -> table
            continue
        for arete in noeuds.get(courant, {}).get(cle_aretes, []):
            voisin = arete[cle_voisin]
            if voisin in vus:
                continue
            vus.add(voisin)
            resultat.append({**nom_lisible(voisin), "profondeur": (profondeur + 2) // 2})
            file.append((voisin, profondeur + 1))
    return resultat


async def lignage(table: str, sens: str) -> dict:
    """Interroge Marquez et renvoie les dépendances d'une table dans un sens."""
    table = normaliser_table(table)
    depart = identifiant_marquez(table)
    graphe = await lire_json(
        "Marquez", f"{url_marquez()}/lineage", {"nodeId": depart, "depth": PROFONDEUR_MAX * 2}
    )
    noeuds = graphe.get("graph", [])
    if not any(n["id"] == depart for n in noeuds):
        raise ToolError(f"Table « {table} » inconnue de Marquez : jamais produite ni lue par un job tracé")
    dependances = parcourir_graphe(noeuds, depart, sens)
    return {
        "table": table,
        "sens": sens,
        "tables": [d for d in dependances if d["type"] == "table"],
        "jobs": [d for d in dependances if d["type"] == "job"],
        "source": "marquez",
        "url": f"{url_publique('lineage')}/lineage/{depart}",
    }


async def entetes_openmetadata() -> dict:
    """En-tête d'autorisation OpenMetadata (jeton Keycloak du compte de service)."""
    return {"Authorization": f"Bearer {await jeton_assistant_lecture()}"}


def resumer_fiche_openmetadata(fiche: dict) -> dict:
    """Garde l'essentiel d'une fiche de table OpenMetadata."""
    return {
        "table": ".".join(fiche.get("fullyQualifiedName", "").split(".")[-2:]),
        "description": tronquer(fiche.get("description") or "", 300),
        "proprietaires": [p.get("name") for p in fiche.get("owners", [])],
        "tags": [t.get("tagFQN") for t in fiche.get("tags", [])],
        "colonnes": [
            {
                "colonne": c.get("name"),
                "type": c.get("dataType"),
                "description": tronquer(c.get("description") or "", 120),
            }
            for c in fiche.get("columns", [])
        ],
        "source": "openmetadata",
    }


def resumer_resultats_recherche(reponse: dict) -> list[dict]:
    """Aplatis les résultats d'une recherche OpenMetadata."""
    resultats = []
    for hit in reponse.get("hits", {}).get("hits", [])[:RESULTATS_MAX]:
        source = hit.get("_source", {})
        resultats.append(
            {
                "table": ".".join(source.get("fullyQualifiedName", "").split(".")[-2:]),
                "description": tronquer(source.get("description") or "", 160),
                "proprietaires": [p.get("name") for p in source.get("owners", [])],
                "source": "openmetadata",
            }
        )
    return resultats


async def datasets_marquez() -> list[dict]:
    """Toutes les tables PostgreSQL connues de Marquez (repli quand OpenMetadata est absent)."""
    espace = ESPACE_POSTGRES.replace("/", "%2F").replace(":", "%3A")
    reponse = await lire_json("Marquez", f"{url_marquez()}/namespaces/{espace}/datasets", {"limit": 500})
    return reponse.get("datasets", [])


async def chercher_marquez(texte: str) -> list[dict]:
    """Recherche de repli dans les datasets Marquez (nom de table ou de colonne)."""
    mot = texte.lower()
    return [
        {
            "table": d["name"].removeprefix(f"{BASE}."),
            "description": "",
            "proprietaires": [],
            "source": "marquez",
        }
        for d in await datasets_marquez()
        if mot in d["name"].lower() or any(mot in (c.get("name") or "").lower() for c in d.get("fields", []))
    ][:RESULTATS_MAX]


async def decrire_marquez(table: str) -> dict:
    """Fiche de repli depuis Marquez (pas de description de colonnes ni de propriétaires)."""
    for dataset in await datasets_marquez():
        if dataset["name"] == f"{BASE}.{table}":
            return {
                "table": table,
                "description": tronquer(dataset.get("description") or "", 300),
                "proprietaires": [],
                "tags": [t for t in dataset.get("tags", [])],
                "colonnes": [
                    {"colonne": c["name"], "type": c.get("type"), "description": ""}
                    for c in dataset["fields"]
                ],
                "derniere_modification": dataset.get("lastModifiedAt"),
                "source": "marquez",
            }
    raise ToolError(
        f"Table « {table} » absente du catalogue (profil gouvernance démarré ? dbt déjà exécuté ?)"
    )


@serveur.tool(annotations=LECTURE_SEULE)
async def chercher_jeu_de_donnees(texte: str) -> list[dict]:
    """Cherche des tables par mot-clé (nom, description, colonne) dans le catalogue.

    Args:
        texte: Mot ou expression, ex. « commune », « débit », « population ».
    """
    texte = texte.strip()
    if len(texte) < 2:
        raise ToolError("Donnez au moins deux caractères à chercher")
    if url_openmetadata():
        try:
            reponse = await lire_json(
                "OpenMetadata",
                f"{url_openmetadata()}/v1/search/query",
                {"q": texte, "index": "table_search_index", "size": RESULTATS_MAX},
                await entetes_openmetadata(),
            )
            return resumer_resultats_recherche(reponse)
        except ToolError:
            pass  # OpenMetadata arrêté ou jeton refusé : Marquez suffit pour retrouver la table
    return await chercher_marquez(texte)


@serveur.tool(annotations=LECTURE_SEULE)
async def decrire_table(nom: str) -> dict:
    """Décrit une table du catalogue : description, propriétaires, tags, colonnes.

    Args:
        nom: Table `schema.table`, ex. marts.dim_commune.
    """
    table = normaliser_table(nom)
    if url_openmetadata():
        try:
            fiche = await lire_json(
                "OpenMetadata",
                f"{url_openmetadata()}/v1/tables/name/{SERVICE_OPENMETADATA}.{BASE}.{table}",
                {"fields": "owners,tags,columns"},
                await entetes_openmetadata(),
            )
            return resumer_fiche_openmetadata(fiche)
        except ToolError:
            pass
    return await decrire_marquez(table)


@serveur.tool(annotations=LECTURE_SEULE)
async def lignage_amont(table: str) -> dict:
    """D'où vient une table : les tables et jobs qui la produisent, jusqu'à 3 niveaux.

    Args:
        table: Table `schema.table`, ex. marts.fct_debit_journalier.
    """
    return await lignage(table, "amont")


@serveur.tool(annotations=LECTURE_SEULE)
async def lignage_aval(table: str) -> dict:
    """Qui dépend d'une table : les jobs et tables en aval, jusqu'à 3 niveaux (analyse d'impact).

    Args:
        table: Table `schema.table`, ex. staging.stg_communes.
    """
    return await lignage(table, "aval")


@serveur.tool(annotations=LECTURE_SEULE)
async def glossaire(terme: str) -> list[dict]:
    """Cherche un terme métier dans le glossaire OpenMetadata (profil catalogue requis).

    Args:
        terme: Mot à chercher, ex. « territoire ».
    """
    if not url_openmetadata():
        raise ToolError("Le glossaire demande OpenMetadata (profil catalogue), non configuré ici")
    reponse = await lire_json(
        "OpenMetadata",
        f"{url_openmetadata()}/v1/search/query",
        {"q": terme.strip(), "index": "glossary_term_search_index", "size": RESULTATS_MAX},
        await entetes_openmetadata(),
    )
    return [
        {
            "terme": hit["_source"].get("displayName") or hit["_source"].get("name"),
            "definition": tronquer(hit["_source"].get("description") or "", 300),
            "glossaire": hit["_source"].get("glossary", {}).get("name"),
        }
        for hit in reponse.get("hits", {}).get("hits", [])
    ]
