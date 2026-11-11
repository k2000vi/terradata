"""Client MCP minimal : découverte des outils et appel d'un outil.

Le serveur `mcp` est sans état (Streamable HTTP, `stateless_http=True`) :
ouvrir une session par appel est donc simple et suffisant.
"""

from dataclasses import dataclass
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

NOMS_SERVEURS = ("postgresql", "prefect", "dbt", "superset", "catalogue", "observabilite", "acces", "modeles")


@dataclass(frozen=True)
class Outil:
    """Description d'un outil exposé par un serveur MCP."""

    serveur: str
    nom: str
    description: str
    schema: dict[str, Any]
    lecture_seule: bool


def url_serveur(url_base: str, serveur: str) -> str:
    """URL d'un serveur monté sous un préfixe (ex. http://mcp:8000/dbt/)."""
    return f"{url_base.rstrip('/')}/{serveur}/"


async def lister_outils(url_base: str, serveurs: tuple[str, ...] = NOMS_SERVEURS) -> list[Outil]:
    """Interroge chaque serveur MCP et retourne la liste complète des outils.

    Raises:
        ConnectionError: si un serveur est injoignable.
    """
    outils: list[Outil] = []
    for serveur in serveurs:
        try:
            async with streamablehttp_client(url_serveur(url_base, serveur)) as (lecture, ecriture, _):
                async with ClientSession(lecture, ecriture) as session:
                    await session.initialize()
                    reponse = await session.list_tools()
        except Exception as erreur:
            raise ConnectionError(
                f"Serveur MCP « {serveur} » injoignable sur {url_base} : {erreur}"
            ) from erreur
        for outil in reponse.tools:
            annotations = outil.annotations
            outils.append(
                Outil(
                    serveur=serveur,
                    nom=outil.name,
                    description=outil.description or "",
                    schema=outil.inputSchema,
                    lecture_seule=bool(annotations and annotations.readOnlyHint),
                )
            )
    return outils


async def appeler_outil(url_base: str, serveur: str, nom: str, arguments: dict[str, Any]) -> str:
    """Appelle un outil et retourne son résultat sous forme de texte.

    Les erreurs métier renvoyées par l'outil (`isError`) sont retournées comme
    texte préfixé « Erreur : » afin que le modèle puisse se corriger.
    """
    async with streamablehttp_client(url_serveur(url_base, serveur)) as (lecture, ecriture, _):
        async with ClientSession(lecture, ecriture) as session:
            await session.initialize()
            resultat = await session.call_tool(nom, arguments)
    texte = "\n".join(bloc.text for bloc in resultat.content if getattr(bloc, "text", None))
    if resultat.isError:
        return f"Erreur : {texte or 'échec sans détail'}"
    return texte or "(aucun résultat)"
