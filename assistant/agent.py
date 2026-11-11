"""Boucle d'agent : le modèle choisit des outils, l'agent les exécute, jusqu'à la réponse.

Le module est indépendant de Chainlit et d'Ollama : les fonctions `appeler_modele`,
`executer` et `confirmer` sont injectées, ce qui rend la boucle testable avec un
faux modèle (voir tests/test_assistant.py).
"""

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from assistant.client_mcp import Outil
from assistant.modele import AppelOutil, ReponseModele

SEPARATEUR = "__"
MAX_RESULTAT = 3000

PROMPT_SYSTEME = """Tu es l'assistant de la plateforme data terradata. Tu réponds en français, de façon
concise.

Tu disposes d'outils préfixés par leur domaine : postgresql__ (requêtes SQL en lecture seule sur
les tables du schéma marts), dbt__ (modèles, tests et dernier build), prefect__ (exécutions et
déploiements), superset__ (tableaux de bord), catalogue__ (recherche, fiches et lignage des
tables), observabilite__ (alertes, cibles, métriques, logs), acces__ (groupes Keycloak, qui
voit quel tableau de bord) et modeles__ (registre MLflow : modèle en production, versions, scores,
comparaison de deux entraînements ; lecture seule, l'entraînement reste aux flows Prefect).

Règles :
- Appelle un outil dès qu'une question porte sur des données, des modèles, des exécutions, des
  tableaux de bord, des droits ou l'état de la plateforme ; ne devine jamais une valeur.
- Avant d'écrire du SQL, découvre les tables avec postgresql__lister_tables puis
  postgresql__decrire_table.
- Analyse d'impact (« si je change la table X ») : catalogue__lignage_aval puis, pour chaque table
  finale, superset__ pour retrouver les tableaux de bord et acces__qui_voit pour les personnes.
- Incident (« pourquoi ça ne marche plus ») : observabilite__alertes_actives, puis
  observabilite__logs sur le service en cause, puis prefect__ ou dbt__ pour la dernière exécution.
- Cite les chiffres exactement comme renvoyés par les outils, nomme l'outil utilisé et donne les
  liens fournis.
- Si un outil renvoie une erreur, corrige ta demande ou explique le problème à l'utilisateur.
"""


@dataclass
class EvenementOutil:
    """Trace d'un appel d'outil, remontée à l'interface pour affichage."""

    outil: Outil
    arguments: dict[str, Any]
    resultat: str


Executeur = Callable[[Outil, dict[str, Any]], Awaitable[str]]
Confirmateur = Callable[[Outil, dict[str, Any]], Awaitable[bool]]
ModeleAppelable = Callable[[list[dict], list[dict] | None], Awaitable[ReponseModele]]
Observateur = Callable[[EvenementOutil], Awaitable[None]]


def nom_complet(outil: Outil) -> str:
    """Nom vu par le modèle : `serveur__outil` (les noms MCP ne sont uniques que par serveur)."""
    return f"{outil.serveur}{SEPARATEUR}{outil.nom}"


def decoder_nom(nom: str, outils: list[Outil]) -> Outil | None:
    """Retrouve l'outil désigné par le modèle, ou None s'il a inventé un nom."""
    for outil in outils:
        if nom_complet(outil) == nom or outil.nom == nom:
            return outil
    return None


def vers_outils_ollama(outils: list[Outil]) -> list[dict]:
    """Convertit les outils MCP au format attendu par Ollama / OpenAI."""
    return [
        {
            "type": "function",
            "function": {
                "name": nom_complet(outil),
                "description": outil.description,
                "parameters": outil.schema,
            },
        }
        for outil in outils
    ]


def tronquer_resultat(texte: str, maximum: int = MAX_RESULTAT) -> str:
    """Évite qu'un gros résultat sature le contexte du modèle."""
    if len(texte) <= maximum:
        return texte
    return texte[:maximum] + f"\n… (résultat tronqué, {len(texte) - maximum} caractères omis)"


def message_outil(nom: str, contenu: str) -> dict:
    """Message `tool` renvoyé au modèle après exécution."""
    return {"role": "tool", "tool_name": nom, "content": contenu}


async def traiter_appel(
    appel: AppelOutil,
    outils: list[Outil],
    executer: Executeur,
    confirmer: Confirmateur,
    observer: Observateur | None,
) -> str:
    """Exécute un appel demandé par le modèle, après confirmation si l'outil agit sur la plateforme."""
    outil = decoder_nom(appel.nom, outils)
    if outil is None:
        return f"Erreur : l'outil « {appel.nom} » n'existe pas. Outils disponibles : " + ", ".join(
            nom_complet(o) for o in outils
        )
    if not outil.lecture_seule and not await confirmer(outil, appel.arguments):
        resultat = (
            "Action refusée par l'utilisateur : ne la relance pas, explique simplement qu'elle a été annulée."
        )
    else:
        resultat = tronquer_resultat(await executer(outil, appel.arguments))
    if observer is not None:
        await observer(EvenementOutil(outil=outil, arguments=appel.arguments, resultat=resultat))
    return resultat


async def repondre(
    messages: list[dict],
    outils: list[Outil],
    appeler_modele: ModeleAppelable,
    executer: Executeur,
    confirmer: Confirmateur,
    observer: Observateur | None = None,
    max_iterations: int = 6,
) -> str:
    """Fait dialoguer le modèle et les outils jusqu'à obtenir une réponse textuelle.

    Args:
        messages: Historique de conversation (le prompt système est ajouté s'il manque). Modifié sur place.
        outils: Outils MCP disponibles.
        appeler_modele: Fonction (messages, outils_ollama | None) -> ReponseModele.
        executer: Fonction (outil, arguments) -> texte résultat.
        confirmer: Fonction (outil, arguments) -> bool, appelée avant toute action non lecture seule.
        observer: Rappel optionnel notifié après chaque appel d'outil (affichage dans l'UI).
        max_iterations: Nombre maximal de tours avec outils ; au-delà, le modèle doit conclure sans outil.

    Returns:
        La réponse finale du modèle.
    """
    if not messages or messages[0].get("role") != "system":
        messages.insert(0, {"role": "system", "content": PROMPT_SYSTEME})
    definitions = vers_outils_ollama(outils)

    for _ in range(max_iterations):
        reponse = await appeler_modele(messages, definitions)
        if not reponse.appels:
            messages.append({"role": "assistant", "content": reponse.contenu})
            return reponse.contenu
        messages.append(
            {
                "role": "assistant",
                "content": reponse.contenu,
                "tool_calls": [
                    {"function": {"name": appel.nom, "arguments": appel.arguments}}
                    for appel in reponse.appels
                ],
            }
        )
        for appel in reponse.appels:
            resultat = await traiter_appel(appel, outils, executer, confirmer, observer)
            messages.append(message_outil(appel.nom, resultat))

    messages.append(
        {
            "role": "user",
            "content": "Tu as atteint la limite d'appels d'outils : "
            "réponds maintenant avec les informations déjà obtenues.",
        }
    )
    conclusion = await appeler_modele(messages, None)
    messages.append({"role": "assistant", "content": conclusion.contenu})
    return conclusion.contenu


def formater_arguments(arguments: dict[str, Any]) -> str:
    """Rendu lisible des arguments d'un appel (pour l'UI et la CLI)."""
    return json.dumps(arguments, ensure_ascii=False) if arguments else "(sans argument)"
