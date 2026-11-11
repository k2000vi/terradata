"""Briques partagées par les serveurs MCP.

Chaque serveur est une instance FastMCP créée par `creer_serveur` : même
transport (Streamable HTTP sans état), même politique de sécurité réseau
(service interne, jamais exposé par Traefik) et mêmes conventions de nommage
des outils (verbes français, descriptions courtes : le modèle est petit).
"""

import os

import httpx
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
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


async def lire_json(
    service: str,
    url: str,
    parametres: dict | None = None,
    entetes: dict | None = None,
    delai_s: float = 20.0,
) -> object:
    """Fait un `GET` JSON vers une API interne avec des erreurs lisibles par le modèle.

    Args:
        service: Nom humain du service (dans les messages d'erreur).
        url: URL complète à interroger.
        parametres: Paramètres de requête éventuels.
        entetes: En-têtes HTTP éventuels (jeton…).
        delai_s: Délai maximal.

    Raises:
        ToolError: si le service est injoignable ou répond une erreur HTTP.
    """
    try:
        async with httpx.AsyncClient(timeout=delai_s) as client:
            reponse = await client.get(url, params=parametres, headers=entetes)
    except httpx.HTTPError as erreur:
        raise ToolError(
            f"{service} injoignable ({url}) : {erreur}. Le profil correspondant est-il démarré ?"
        ) from None
    if reponse.status_code >= 400:
        raise ToolError(
            f"{service} a répondu {reponse.status_code} sur {url} : {tronquer(reponse.text, 200)}"
        )
    return reponse.json() if reponse.content else {}


async def envoyer_json(
    service: str,
    url: str,
    corps: dict,
    entetes: dict | None = None,
    delai_s: float = 20.0,
) -> object:
    """Fait un `POST` JSON vers une API interne (recherches qui n'acceptent pas `GET`).

    Même politique d'erreurs que `lire_json` ; réservé aux appels sans effet de bord.

    Raises:
        ToolError: si le service est injoignable ou répond une erreur HTTP.
    """
    try:
        async with httpx.AsyncClient(timeout=delai_s) as client:
            reponse = await client.post(url, json=corps, headers=entetes)
    except httpx.HTTPError as erreur:
        raise ToolError(
            f"{service} injoignable ({url}) : {erreur}. Le profil correspondant est-il démarré ?"
        ) from None
    if reponse.status_code >= 400:
        raise ToolError(
            f"{service} a répondu {reponse.status_code} sur {url} : {tronquer(reponse.text, 200)}"
        )
    return reponse.json() if reponse.content else {}


def url_keycloak() -> str:
    """URL interne de Keycloak (`KEYCLOAK_URL`, défaut http://keycloak:8080)."""
    return os.environ.get("KEYCLOAK_URL", "http://keycloak:8080").rstrip("/")


async def jeton_assistant_lecture() -> str:
    """Obtient un jeton d'accès pour le compte de service `assistant-lecture` du realm.

    Ce client Keycloak ne possède que le rôle `view-users` : il lit groupes et
    membres, et OpenMetadata ne lui reconnaît que des droits de lecture.

    Raises:
        ToolError: si Keycloak refuse ou est injoignable.
    """
    url = f"{url_keycloak()}/realms/terradata/protocol/openid-connect/token"
    corps = {
        "grant_type": "client_credentials",
        "client_id": "assistant-lecture",
        "client_secret": variable_obligatoire("KEYCLOAK_ASSISTANT_LECTURE_SECRET"),
    }
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            reponse = await client.post(url, data=corps)
    except httpx.HTTPError as erreur:
        raise ToolError(f"Keycloak injoignable ({url}) : {erreur}") from None
    if reponse.status_code != 200:
        raise ToolError(
            f"Keycloak refuse le jeton du client assistant-lecture ({reponse.status_code}) : "
            "le realm a-t-il été réimporté après l'ajout du client ?"
        )
    return reponse.json()["access_token"]
