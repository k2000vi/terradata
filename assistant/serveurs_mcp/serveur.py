"""Point d'entrée ASGI : les neuf serveurs MCP montés sous un même port.

    http://mcp:8000/sante          -> état et liste des serveurs
    http://mcp:8000/postgresql/    -> outils SQL en lecture seule
    http://mcp:8000/prefect/       -> exécutions et déploiements Prefect
    http://mcp:8000/dbt/           -> modèles, tests et dernier build dbt
    http://mcp:8000/superset/      -> tableaux de bord et jeux de données
    http://mcp:8000/catalogue/     -> recherche, fiches et lignage (OpenMetadata, Marquez)
    http://mcp:8000/observabilite/ -> alertes, cibles, métriques et logs
    http://mcp:8000/acces/         -> groupes Keycloak et visibilité des tableaux de bord
    http://mcp:8000/modeles/       -> registre MLflow, versions et scores (lecture seule)
    http://mcp:8000/construction/  -> agents de construction (écriture confinée à propositions/)

Chaque serveur FastMCP possède son gestionnaire de sessions, qui doit tourner
pendant toute la vie de l'application : le `lifespan` les démarre ensemble.
"""

import contextlib
from collections.abc import AsyncIterator

from mcp.server.fastmcp import FastMCP
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

from assistant.serveurs_mcp import (
    acces,
    catalogue,
    construction,
    dbt,
    modeles,
    observabilite,
    postgresql,
    prefect,
    superset,
)

SERVEURS: dict[str, FastMCP] = {
    "postgresql": postgresql.serveur,
    "prefect": prefect.serveur,
    "dbt": dbt.serveur,
    "superset": superset.serveur,
    "catalogue": catalogue.serveur,
    "observabilite": observabilite.serveur,
    "acces": acces.serveur,
    "modeles": modeles.serveur,
    "construction": construction.serveur,
}

# `streamable_http_app()` doit être appelé avant d'accéder à `session_manager`.
APPLICATIONS_MCP = {nom: serveur.streamable_http_app() for nom, serveur in SERVEURS.items()}


@contextlib.asynccontextmanager
async def cycle_de_vie(_: Starlette) -> AsyncIterator[None]:
    """Démarre les gestionnaires de sessions MCP et les arrête proprement."""
    async with contextlib.AsyncExitStack() as pile:
        for serveur in SERVEURS.values():
            await pile.enter_async_context(serveur.session_manager.run())
        yield


async def sante(_: Request) -> JSONResponse:
    """Sonde de santé Docker : liste les serveurs et le nombre d'outils de chacun."""
    outils = {nom: len(await serveur.list_tools()) for nom, serveur in SERVEURS.items()}
    return JSONResponse({"etat": "ok", "serveurs": outils})


application = Starlette(
    routes=[
        Route("/sante", sante),
        *[Mount(f"/{nom}", app=app) for nom, app in APPLICATIONS_MCP.items()],
    ],
    lifespan=cycle_de_vie,
)
