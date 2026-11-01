"""Serveur MCP Superset : catalogue des tableaux de bord et jeux de données.

Lecture seule via l'API REST de Superset, authentifiée avec le compte
d'administration interne. L'agent ne reçoit jamais les données des graphiques,
uniquement leur description et des liens publics vers Superset (où la RLS
s'applique à l'utilisateur connecté).
"""

import urllib.parse

import httpx
from mcp.server.fastmcp.exceptions import ToolError

from assistant.serveurs_mcp.commun import (
    LECTURE_SEULE,
    creer_serveur,
    tronquer,
    url_publique,
    variable_obligatoire,
)

serveur = creer_serveur(
    "superset",
    "Tableaux de bord, graphiques et jeux de données publiés dans Superset.",
)

DELAI_SECONDES = 30


async def _jeton() -> str:
    """Obtient un jeton Bearer auprès de Superset (connexion `db`)."""
    base = variable_obligatoire("SUPERSET_URL")
    identifiants = {
        "username": variable_obligatoire("SUPERSET_ADMIN_UTILISATEUR"),
        "password": variable_obligatoire("SUPERSET_ADMIN_MDP"),
        "provider": "db",
    }
    async with httpx.AsyncClient(base_url=base, timeout=DELAI_SECONDES) as client:
        reponse = await client.post("/api/v1/security/login", json=identifiants)
    if reponse.status_code != 200:
        raise ToolError(f"Connexion à Superset refusée ({reponse.status_code})")
    return reponse.json()["access_token"]


async def lire(ressource: str, requete_rison: str | None = None) -> dict:
    """Appelle `GET /api/v1/<ressource>` avec une requête rison optionnelle.

    Raises:
        ToolError: si Superset est injoignable ou répond une erreur HTTP.
    """
    base = variable_obligatoire("SUPERSET_URL")
    chemin = f"/api/v1/{ressource}"
    if requete_rison:
        chemin += "?q=" + urllib.parse.quote(requete_rison)
    entetes = {"Authorization": "Bearer " + await _jeton()}
    try:
        async with httpx.AsyncClient(base_url=base, timeout=DELAI_SECONDES) as client:
            reponse = await client.get(chemin, headers=entetes)
    except httpx.HTTPError as erreur:
        raise ToolError(f"Superset injoignable sur {base} : {erreur}") from None
    if reponse.status_code != 200:
        raise ToolError(f"Superset a répondu {reponse.status_code} sur {chemin}")
    return reponse.json()


def resumer_dashboard(dashboard: dict) -> dict:
    """Garde les champs utiles d'un tableau de bord et ajoute son URL publique."""
    return {
        "id": dashboard["id"],
        "titre": dashboard.get("dashboard_title"),
        "publie": dashboard.get("published", False),
        "proprietaires": [p.get("username") for p in dashboard.get("owners", [])],
        "url": url_publique("superset") + (dashboard.get("url") or f"/superset/dashboard/{dashboard['id']}/"),
    }


@serveur.tool(annotations=LECTURE_SEULE)
async def lister_dashboards() -> list[dict]:
    """Liste les tableaux de bord Superset (titre, publié ou non, lien)."""
    reponse = await lire(
        "dashboard/", "(page:0,page_size:100,order_column:dashboard_title,order_direction:asc)"
    )
    return [resumer_dashboard(d) for d in reponse.get("result", [])]


@serveur.tool(annotations=LECTURE_SEULE)
async def lister_jeux_de_donnees() -> list[dict]:
    """Liste les jeux de données Superset (nom, schéma, type physique ou virtuel)."""
    reponse = await lire("dataset/", "(page:0,page_size:100,order_column:table_name,order_direction:asc)")
    return [
        {
            "id": jeu["id"],
            "nom": jeu.get("table_name"),
            "schema": jeu.get("schema"),
            "type": "virtuel (SQL)" if jeu.get("sql") else "physique (table)",
            "url": url_publique("superset") + f"/tablemodelview/edit/{jeu['id']}",
        }
        for jeu in reponse.get("result", [])
    ]


@serveur.tool(annotations=LECTURE_SEULE)
async def dashboards_utilisant(table: str) -> list[dict]:
    """Tableaux de bord qui lisent une table (analyse d'impact).

    Args:
        table: Nom de table, avec ou sans schéma (ex. marts.dim_commune ou dim_commune).
    """
    nom_table = table.strip().split(".")[-1].lower()
    if not nom_table:
        raise ToolError("Donnez un nom de table")
    dashboards = (await lire("dashboard/", "(page_size:100,columns:!(id,slug,dashboard_title,url))")).get(
        "result", []
    )
    concernes = []
    for dashboard in dashboards:
        jeux = (await lire(f"dashboard/{dashboard['id']}/datasets")).get("result", [])
        tables = {(j.get("table_name") or "").lower() for j in jeux}
        if nom_table in tables:
            resume = resumer_dashboard(dashboard)
            resume["slug"] = dashboard.get("slug")
            concernes.append(resume)
    return concernes


@serveur.tool(annotations=LECTURE_SEULE)
async def detail_dashboard(id_dashboard: int) -> dict:
    """Décrit un tableau de bord : graphiques qu'il contient, jeux de données, lien."""
    dashboard = (await lire(f"dashboard/{id_dashboard}")).get("result")
    if not dashboard:
        raise ToolError(f"Aucun tableau de bord Superset avec l'id {id_dashboard}")
    graphiques = (await lire(f"dashboard/{id_dashboard}/charts")).get("result", [])
    resume = resumer_dashboard(dashboard)
    resume["graphiques"] = [
        {
            "nom": g.get("slice_name"),
            "type": g.get("viz_type") or (g.get("form_data") or {}).get("viz_type"),
            "description": tronquer(g.get("description") or "", 200),
        }
        for g in graphiques
    ]
    resume["jeux_de_donnees"] = sorted(
        {(g.get("form_data") or {}).get("datasource", "") for g in graphiques if g.get("form_data")}
    )
    return resume
