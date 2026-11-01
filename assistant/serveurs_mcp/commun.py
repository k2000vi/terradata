"""Briques partagées par les quatre serveurs MCP.

Chaque serveur est une instance FastMCP créée par `creer_serveur` : même
transport (Streamable HTTP sans état), même politique de sécurité réseau
(service interne, jamais exposé par Traefik) et mêmes conventions de nommage
des outils (verbes français, descriptions courtes : le modèle est petit).
"""

import os

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations

LECTURE_SEULE = ToolAnnotations(readOnlyHint=True, destructiveHint=False)
ACTION = ToolAnnotations(readOnlyHint=False, destructiveHint=False)

# Le service n'est joignable que sur le réseau Docker : la protection contre le
# DNS rebinding (liste blanche d'en-têtes Host) n'apporte rien et bloquerait le
# nom de service `mcp`.
SANS_PROTECTION_HOTE = TransportSecuritySettings(enable_dns_rebinding_protection=False)


def creer_serveur(nom: str, instructions: str) -> FastMCP:
    """Crée un serveur FastMCP configuré pour être monté sous un préfixe d'URL.

    Args:
        nom: Identifiant du serveur (aussi préfixe des outils côté agent).
        instructions: Phrase décrivant ce que le serveur sait faire.
    """
    return FastMCP(
        nom,
        instructions=instructions,
        streamable_http_path="/",
        stateless_http=True,
        json_response=True,
        transport_security=SANS_PROTECTION_HOTE,
    )


def variable_obligatoire(nom: str) -> str:
    """Lit une variable d'environnement et échoue clairement si elle manque."""
    valeur = os.environ.get(nom, "")
    if not valeur:
        raise RuntimeError(f"La variable d'environnement {nom} est requise par les serveurs MCP")
    return valeur


def url_publique(sous_domaine: str) -> str:
    """URL d'un service vue depuis le navigateur (ex. http://prefect.terradata.localhost)."""
    domaine = os.environ.get("DOMAINE", "terradata.localhost")
    return f"http://{sous_domaine}.{domaine}{os.environ.get('SUFFIXE_PORT', '')}"


def tronquer(texte: str, maximum: int = 400) -> str:
    """Raccourcit un texte libre (description, log) pour ménager le contexte du modèle."""
    texte = " ".join(texte.split())
    return texte if len(texte) <= maximum else texte[: maximum - 1] + "…"
