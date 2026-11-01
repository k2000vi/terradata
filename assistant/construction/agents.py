"""Les trois agents de construction : un périmètre d'outils et un prompt chacun.

Un agent ne voit que ses outils du serveur `construction` ; il ne peut ni lire la base,
ni lancer un flow. Les écritures sont confinées à `propositions/<sujet>/` : la boucle
d'agent est donc exécutée sans demande de confirmation, la relecture humaine ayant lieu
avant l'application (`make construire-appliquer`).
"""

import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from assistant import agent
from assistant.client_mcp import Outil

SERVEUR = "construction"
REGLES_COMMUNES = """Tu es un agent de la plateforme data terradata. Tu réponds en français, brièvement.
Tu ne travailles que sur le sujet indiqué, uniquement avec les outils fournis (préfixe construction__).
Chaque outil d'écriture renvoie un verdict `ok` / `erreurs` : si `ok` est faux, corrige et réessaie ;
ne conclus jamais avec des erreurs restantes. Quand tout est valide, réponds par un résumé de
3 lignes maximum de ce qui a été produit et des points à faire vérifier par un humain."""


@dataclass(frozen=True)
class Agent:
    """Définition d'un agent : nom, prompt système, outils autorisés, variable du modèle."""

    nom: str
    prompt: str
    outils: tuple[str, ...]
    variable_modele: str = "OLLAMA_MODELE_GENERATION"

    def modele(self) -> str | None:
        """Nom du modèle Ollama pour cet agent (None = défaut du client)."""
        return os.environ.get(self.variable_modele) or None

    def filtrer(self, outils: list[Outil]) -> list[Outil]:
        """Ne garde que les outils du serveur construction autorisés pour cet agent."""
        return [o for o in outils if o.serveur == SERVEUR and o.nom in self.outils]


AGENT_INGESTION = Agent(
    nom="ingestion",
    prompt=REGLES_COMMUNES
    + """

Mission : produire le contrat de données d'une source open data puis son flow d'ingestion.
Étapes obligatoires, dans l'ordre :
1. construction__inspecter_source(url, sujet, parametres) : lis `contrat_propose`, `apercu`,
   `avertissements`.
2. Améliore le contrat proposé sans changer les `nom_source` ni les `type` : titre clair, description
   d'une phrase, description courte de chaque colonne, `cle` (identifiant unique d'une ligne),
   `colonnes_mesure` (nombres qui ont un sens agrégés : comptes, montants, niveaux, pas des coordonnées
   ni des codes), `colonne_temps` si une date décrit l'observation, `editeur` et `licence`.
3. construction__proposer_contrat(contrat, sujet) : passe le contrat complet si tu le peux ; sinon passe
   seulement les champs corrigés (titre, description, cle, colonnes_mesure, colonne_temps, source.licence,
   colonnes avec nom et description), le reste est repris de l'inspection. En cas d'erreur, corrige le
   champ cité.
4. construction__generer_flow(sujet).
Au besoin, construction__exemple_contrat montre un contrat complet valide.""",
    outils=(
        "inspecter_source",
        "exemple_contrat",
        "proposer_contrat",
        "generer_flow",
        "lire_contrat",
        "lire_fichier_proposition",
        "ecrire_fichier_proposition",
    ),
)

AGENT_MODELISATION = Agent(
    nom="modelisation",
    prompt=REGLES_COMMUNES
    + """

Mission : produire les modèles dbt (staging, mart, schema.yml) à partir du contrat.
Étapes :
1. construction__lire_contrat(sujet).
2. construction__generer_modeles_dbt(sujet) : staging typé, mart joint à dim_commune si code INSEE, tests.
3. Si un verdict n'est pas ok : construction__lire_fichier_proposition, corrige, puis
   construction__ecrire_fichier_proposition avec le fichier complet. Un modèle dbt est un seul SELECT ;
   les références s'écrivent {{ source('brut', '<sujet>') }} et {{ ref('<modele>') }}.
4. construction__valider_proposition(sujet) doit être ok avant de conclure.""",
    outils=(
        "lire_contrat",
        "generer_modeles_dbt",
        "lire_fichier_proposition",
        "ecrire_fichier_proposition",
        "valider_proposition",
    ),
    variable_modele="OLLAMA_MODELE_CODE",
)

AGENT_RESTITUTION = Agent(
    nom="restitution",
    prompt=REGLES_COMMUNES
    + """

Mission : proposer le tableau de bord Superset du sujet.
Étapes :
1. construction__lire_contrat(sujet).
2. construction__generer_dashboard(sujet) : un total, une courbe si grain temporel, un tableau ;
   RLS si territoire.
3. Si le verdict n'est pas ok, corrige dashboard.json avec construction__ecrire_fichier_proposition
   (les colonnes doivent exister dans le mart) et revalide.""",
    outils=("lire_contrat", "generer_dashboard", "lire_fichier_proposition", "ecrire_fichier_proposition"),
)

AGENTS: dict[str, Agent] = {a.nom: a for a in (AGENT_INGESTION, AGENT_MODELISATION, AGENT_RESTITUTION)}

ModeleAppelable = Callable[[list[dict], list[dict] | None], Awaitable[Any]]


async def toujours_oui(_outil: Outil, _arguments: dict[str, Any]) -> bool:
    """Les écritures sont confinées à propositions/ : pas de confirmation par appel."""
    return True


async def executer_agent(
    definition: Agent,
    mission: str,
    outils: list[Outil],
    appeler_modele: ModeleAppelable,
    executer: agent.Executeur,
    observer: agent.Observateur | None = None,
    max_iterations: int = 8,
) -> str:
    """Fait travailler un agent sur une mission et retourne son résumé final.

    Args:
        definition: Agent (prompt et périmètre d'outils).
        mission: Consigne de l'utilisateur ou du chef de projet (sujet, URL, erreurs à corriger).
        outils: Tous les outils MCP disponibles ; filtrés au périmètre de l'agent.
        appeler_modele: Client du modèle (`ClientOllama.converser` ou un faux pour les tests).
        executer: Exécuteur d'outils MCP.
        observer: Rappel d'affichage des appels d'outils.
        max_iterations: Tours d'outils autorisés avant conclusion forcée.
    """
    messages = [{"role": "system", "content": definition.prompt}, {"role": "user", "content": mission}]
    return await agent.repondre(
        messages,
        definition.filtrer(outils),
        appeler_modele=appeler_modele,
        executer=executer,
        confirmer=toujours_oui,
        observer=observer,
        max_iterations=max_iterations,
    )
