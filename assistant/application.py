"""Application Chainlit : interface de discussion avec l'agent MCP.

Authentification par Keycloak (SSO de la plateforme) ; chaque appel d'outil est
affiché comme une étape, et toute action non lecture seule (lancer un flow)
demande une confirmation explicite à l'utilisateur.

La commande `/construire <sujet> <url> [cle=valeur…] [description]` lance les agents
de construction (ADR 0019) : la proposition est écrite dans `propositions/<sujet>/`
et s'applique ensuite depuis le poste hôte (`make construire-appliquer`).
"""

import os
from typing import Any

import chainlit as cl

from assistant import agent, client_mcp, construire
from assistant.construction import chef_de_projet
from assistant.modele import ClientOllama

MCP_URL = os.environ.get("MCP_URL", "http://mcp:8000")
MAX_ITERATIONS = int(os.environ.get("ASSISTANT_MAX_ITERATIONS", "6"))
GROUPES_AUTORISES = ("administrateurs", "territoires")
GROUPE_APPLICATION = "administrateurs"

STARTERS = [
    (
        "Communes les plus peuplées",
        "Quelles sont les 5 communes les plus peuplées et dans quelle intercommunalité ?",
    ),
    ("Dernier build dbt", "Le dernier build dbt s'est-il bien passé ? Y a-t-il des tests en échec ?"),
    ("Exécutions Prefect", "Quelles sont les dernières exécutions Prefect et leur état ?"),
    ("Tableaux de bord", "Quels tableaux de bord Superset sont disponibles et que contiennent-ils ?"),
    (
        "Construire un pipeline",
        "/construire piezometrie_stations https://hubeau.eaufrance.fr/api/v1/niveaux_nappes/stations "
        "code_departement=24 Stations de mesure du niveau des nappes",
    ),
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
        await cl.Message(content=f"Attention : {erreur}").send()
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
            cl.Action(name="confirmer", payload={"valeur": True}, label="Oui, lancer"),
            cl.Action(name="annuler", payload={"valeur": False}, label="Non"),
        ],
        timeout=120,
    ).send()
    return bool(reponse and reponse.get("payload", {}).get("valeur"))


async def afficher_etape(evenement: agent.EvenementOutil) -> None:
    """Montre l'appel d'outil et son résultat dans une étape repliable."""
    async with cl.Step(name=agent.nom_complet(evenement.outil), type="tool") as etape:
        etape.input = agent.formater_arguments(evenement.arguments)
        etape.output = evenement.resultat


def utilisateur_peut_appliquer() -> bool:
    """Seuls les administrateurs voient les commandes d'application (ADR 0019)."""
    utilisateur = cl.user_session.get("user")
    groupes = (utilisateur.metadata if utilisateur else {}).get("groupes", [])
    return GROUPE_APPLICATION in groupes


def resumer_construction(rapport: chef_de_projet.Rapport) -> str:
    """Compte rendu Markdown des trois agents et de la suite à donner."""
    verdict = "prête à relire" if rapport.ok else "incomplète"
    lignes = [f"### Proposition « {rapport.demande.sujet} » : {verdict}"]
    for etape in rapport.etapes:
        coche = "[OK]" if etape.ok else "[ECHEC]"
        lignes.append(
            f"- {coche} **{etape.agent}** ({etape.essais} essai(s), {etape.duree_s} s) : {etape.resume}"
        )
        lignes.extend(f"    - Attention : {erreur}" for erreur in etape.erreurs)
    lignes.append(f"\nFichiers : {', '.join(f'`{f}`' for f in rapport.fichiers) or 'aucun'}")
    if utilisateur_peut_appliquer():
        sujet = rapport.demande.sujet
        lignes.append(
            "\nSur le poste qui héberge la plateforme :\n"
            f"```\nmake construire-revoir SUJET={sujet}\nmake construire-appliquer SUJET={sujet}\n"
            f"make construire-rejeter SUJET={sujet}\n```"
        )
    else:
        lignes.append(
            "\nUn administrateur peut relire puis appliquer cette proposition (`make construire-appliquer`)."
        )
    return "\n".join(lignes)


async def construire_pipeline(texte: str) -> str:
    """Mode « Construire » : les trois agents produisent une proposition, étapes visibles."""
    try:
        demande = construire.analyser_commande(texte)
        outils = await client_mcp.lister_outils(MCP_URL, ("construction",))
        await cl.Message(
            content=f"Construction de **{demande.sujet}** depuis {demande.url} : "
            "ingestion, modélisation puis restitution. Rien n'est exécuté sur la plateforme."
        ).send()
        rapport = await chef_de_projet.construire(
            demande, outils, executer, construire.fabrique_modele, observer=afficher_etape
        )
    except (ValueError, RuntimeError, ConnectionError) as erreur:
        return f"Construction impossible : {erreur}"
    return resumer_construction(rapport)


@cl.on_message
async def repondre(message: cl.Message) -> None:
    """Traite une question de l'utilisateur via la boucle d'agent (ou une commande /construire)."""
    if message.content.strip().lower().startswith("/construire"):
        await cl.Message(content=await construire_pipeline(message.content)).send()
        return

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
        texte = f"L'assistant n'a pas pu répondre : {erreur}"

    cl.user_session.set("messages", messages)
    await cl.Message(content=texte).send()
