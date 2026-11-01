"""Application Chainlit : interface de discussion avec l'agent MCP.

Authentification par Keycloak (SSO de la plateforme) ; chaque appel d'outil est
affiché comme une étape, et toute action non lecture seule (lancer un flow)
demande une confirmation explicite à l'utilisateur.
"""

import os
from typing import Any

import chainlit as cl

from assistant import agent, client_mcp
from assistant.modele import ClientOllama

MCP_URL = os.environ.get("MCP_URL", "http://mcp:8000")
MAX_ITERATIONS = int(os.environ.get("ASSISTANT_MAX_ITERATIONS", "6"))
GROUPES_AUTORISES = ("administrateurs", "territoires")

STARTERS = [
    (
        "Communes les plus peuplées",
        "Quelles sont les 5 communes les plus peuplées et dans quelle intercommunalité ?",
    ),
    ("Dernier build dbt", "Le dernier build dbt s'est-il bien passé ? Y a-t-il des tests en échec ?"),
    ("Exécutions Prefect", "Quelles sont les dernières exécutions Prefect et leur état ?"),
    ("Tableaux de bord", "Quels tableaux de bord Superset sont disponibles et que contiennent-ils ?"),
]


@cl.oauth_callback
def connexion(
    provider_id: str, token: str, raw_user_data: dict[str, Any], default_user: cl.User
) -> cl.User | None:
    """N'accepte que les membres des groupes métier du realm Keycloak."""
    groupes = {g.strip("/") for g in raw_user_data.get("groups", [])}
    if provider_id != "keycloak" or not groupes.intersection(GROUPES_AUTORISES):
        return None
    default_user.metadata = {**default_user.metadata, "groupes": sorted(groupes)}
    return default_user


@cl.set_starters
async def propositions() -> list[cl.Starter]:
    """Questions proposées à l'ouverture d'une conversation."""
    return [cl.Starter(label=label, message=message) for label, message in STARTERS]


@cl.on_chat_start
async def demarrer() -> None:
    """Charge les outils MCP et prépare l'historique de la conversation."""
    try:
        outils = await client_mcp.lister_outils(MCP_URL)
    except ConnectionError as erreur:
        await cl.Message(content=f"⚠️ {erreur}").send()
        outils = []
    cl.user_session.set("outils", outils)
    cl.user_session.set("messages", [])
    cl.user_session.set("modele", ClientOllama())


async def executer(outil: client_mcp.Outil, arguments: dict[str, Any]) -> str:
    """Appelle l'outil MCP correspondant."""
    return await client_mcp.appeler_outil(MCP_URL, outil.serveur, outil.nom, arguments)


async def confirmer(outil: client_mcp.Outil, arguments: dict[str, Any]) -> bool:
    """Demande l'accord de l'utilisateur avant une action sur la plateforme."""
    reponse = await cl.AskActionMessage(
        content=f"L'assistant souhaite exécuter **{agent.nom_complet(outil)}** avec "
        f"`{agent.formater_arguments(arguments)}`. Confirmer ?",
        actions=[
            cl.Action(name="confirmer", payload={"valeur": True}, label="✅ Oui, lancer"),
            cl.Action(name="annuler", payload={"valeur": False}, label="❌ Non"),
        ],
        timeout=120,
    ).send()
    return bool(reponse and reponse.get("payload", {}).get("valeur"))


async def afficher_etape(evenement: agent.EvenementOutil) -> None:
    """Montre l'appel d'outil et son résultat dans une étape repliable."""
    async with cl.Step(name=agent.nom_complet(evenement.outil), type="tool") as etape:
        etape.input = agent.formater_arguments(evenement.arguments)
        etape.output = evenement.resultat


@cl.on_message
async def repondre(message: cl.Message) -> None:
    """Traite une question de l'utilisateur via la boucle d'agent."""
    outils: list[client_mcp.Outil] = cl.user_session.get("outils") or []
    messages: list[dict] = cl.user_session.get("messages") or []
    modele: ClientOllama = cl.user_session.get("modele")
    messages.append({"role": "user", "content": message.content})

    try:
        texte = await agent.repondre(
            messages,
            outils,
            appeler_modele=modele.converser,
            executer=executer,
            confirmer=confirmer,
            observer=afficher_etape,
            max_iterations=MAX_ITERATIONS,
        )
    except (RuntimeError, ConnectionError) as erreur:
        texte = f"⚠️ L'assistant n'a pas pu répondre : {erreur}"

    cl.user_session.set("messages", messages)
    await cl.Message(content=texte).send()
