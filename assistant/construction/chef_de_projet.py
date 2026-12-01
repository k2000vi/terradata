"""Chef de projet : enchaîne les trois agents, gère les reprises et rédige le rapport.

Le chef n'est pas un modèle de langage : c'est du code. Il donne une mission à chaque
agent, vérifie ensuite le résultat avec `valider_proposition` (déterministe), relance
l'agent avec les erreurs si besoin (3 essais), puis écrit `RAPPORT.md`. Le mode
`sans_modele` enchaîne les gabarits sans aucun appel au modèle : c'est la base de
comparaison de l'évaluation et le filet de sécurité quand Ollama est lent.
"""

import json
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime

from assistant import agent
from assistant.client_mcp import Outil
from assistant.construction.agents import (
    AGENT_INGESTION,
    AGENT_MODELISATION,
    AGENT_RESTITUTION,
    Agent,
    executer_agent,
)
from assistant.construction.propositions import FICHIER_CONTRAT, FICHIER_DASHBOARD, FICHIER_RAPPORT

MAX_ESSAIS = 3


@dataclass
class Demande:
    """Ce que l'humain demande : un sujet, une source, une intention."""

    sujet: str
    url: str
    description: str = ""
    parametres: dict[str, str] = field(default_factory=dict)


@dataclass
class Etape:
    """Trace d'un agent : essais, verdict, résumé rendu par le modèle, erreurs vues."""

    agent: str
    essais: int = 0
    ok: bool = False
    resume: str = ""
    erreurs: list[str] = field(default_factory=list)
    duree_s: float = 0.0


@dataclass
class Rapport:
    demande: Demande
    etapes: list[Etape] = field(default_factory=list)
    fichiers: list[str] = field(default_factory=list)
    verdicts: dict = field(default_factory=dict)
    sans_modele: bool = False

    @property
    def ok(self) -> bool:
        return all(e.ok for e in self.etapes) and bool(self.etapes)


class Boite:
    """Petit accès typé aux outils du serveur construction, pour le chef lui-même."""

    def __init__(self, outils: list[Outil], executer: agent.Executeur) -> None:
        self.outils = {o.nom: o for o in outils if o.serveur == "construction"}
        self.executer = executer

    async def appeler(self, outil: str, /, **arguments) -> dict:
        if outil not in self.outils:
            raise RuntimeError(
                f"outil construction__{outil} indisponible : le serveur MCP construction est-il monté ?"
            )
        brut = await self.executer(self.outils[outil], arguments)
        try:
            return json.loads(brut)
        except json.JSONDecodeError:
            raise RuntimeError(
                f"construction__{outil} a échoué : {agent.tronquer_resultat(brut, 500)}"
            ) from None


def fichiers_attendus(definition: Agent, fichiers: list[str]) -> list[str]:
    """Erreurs si les livrables d'un agent manquent."""
    attendus = {
        "ingestion": [FICHIER_CONTRAT, "un flow .py"],
        "modelisation": ["stg_*.sql", "fct_*.sql ou dim_*.sql", "schema.yml"],
        "restitution": [FICHIER_DASHBOARD],
    }[definition.nom]
    presents = {
        FICHIER_CONTRAT: FICHIER_CONTRAT in fichiers,
        "un flow .py": any(f.endswith(".py") for f in fichiers),
        "stg_*.sql": any(f.startswith("stg_") for f in fichiers),
        "fct_*.sql ou dim_*.sql": any(f.startswith(("fct_", "dim_")) for f in fichiers),
        "schema.yml": "schema.yml" in fichiers,
        FICHIER_DASHBOARD: FICHIER_DASHBOARD in fichiers,
    }
    return [f"livrable manquant : {nom}" for nom in attendus if not presents[nom]]


async def verifier(boite: Boite, definition: Agent, sujet: str) -> tuple[list[str], list[str], dict]:
    """Vérification déterministe après un agent : livrables présents et validations vertes."""
    fichiers = (await boite.appeler("lister_proposition", sujet=sujet))["fichiers"]
    erreurs = fichiers_attendus(definition, fichiers)
    verdicts = (await boite.appeler("valider_proposition", sujet=sujet))["fichiers"]
    for nom, verdict in verdicts.items():
        erreurs.extend(f"{nom} : {e}" for e in verdict["erreurs"])
    return erreurs, fichiers, verdicts


def mission(definition: Agent, demande: Demande, erreurs: list[str]) -> str:
    """Consigne donnée à l'agent, enrichie des erreurs du tour précédent."""
    texte = f"Sujet : {demande.sujet}\nURL : {demande.url}\n"
    if demande.parametres:
        texte += f"Paramètres : {json.dumps(demande.parametres, ensure_ascii=False)}\n"
    if demande.description:
        texte += f"Intention : {demande.description}\n"
    if erreurs:
        texte += "\nLe tour précédent a laissé ces erreurs, corrige-les :\n- " + "\n- ".join(erreurs)
    return texte


async def executer_sans_modele(boite: Boite, definition: Agent, demande: Demande) -> str:
    """Même enchaînement que l'agent, sans modèle : contrat proposé tel quel, gabarits bruts."""
    if definition.nom == "ingestion":
        inspection = await boite.appeler(
            "inspecter_source", url=demande.url, sujet=demande.sujet, parametres=demande.parametres or None
        )
        contrat = inspection["contrat_propose"]
        if demande.description:
            contrat["description"] = demande.description
        await boite.appeler("proposer_contrat", contrat=contrat)
        await boite.appeler("generer_flow", sujet=demande.sujet)
        return "contrat proposé par inspection, flow instancié (mode sans modèle)"
    if definition.nom == "modelisation":
        await boite.appeler("generer_modeles_dbt", sujet=demande.sujet)
        return "modèles dbt instanciés (mode sans modèle)"
    await boite.appeler("generer_dashboard", sujet=demande.sujet)
    return "dashboard instancié (mode sans modèle)"


async def construire(
    demande: Demande,
    outils: list[Outil],
    executer: agent.Executeur,
    fabrique_modele,
    observer: agent.Observateur | None = None,
    sans_modele: bool = False,
    max_essais: int = MAX_ESSAIS,
    max_iterations: int = 8,
) -> Rapport:
    """Produit la proposition complète d'un sujet et son rapport.

    Args:
        demande: Sujet, URL, intention.
        outils: Outils MCP (le serveur construction doit en faire partie).
        executer: Exécuteur d'outils.
        fabrique_modele: Fonction (agent) -> callable modèle, pour choisir un modèle par agent.
        observer: Affichage des appels d'outils.
        sans_modele: Enchaîne les gabarits sans modèle de langage.
        max_essais: Essais par agent avant abandon.
        max_iterations: Tours d'outils par essai.
    """
    boite = Boite(outils, executer)
    rapport = Rapport(demande=demande, sans_modele=sans_modele)

    for definition in (AGENT_INGESTION, AGENT_MODELISATION, AGENT_RESTITUTION):
        etape = Etape(agent=definition.nom)
        rapport.etapes.append(etape)
        debut = time.monotonic()
        erreurs: list[str] = []
        while etape.essais < max_essais and not etape.ok:
            etape.essais += 1
            try:
                if sans_modele:
                    etape.resume = await executer_sans_modele(boite, definition, demande)
                else:
                    etape.resume = await executer_agent(
                        definition,
                        mission(definition, demande, erreurs),
                        outils,
                        fabrique_modele(definition),
                        executer,
                        observer,
                        max_iterations,
                    )
                erreurs, rapport.fichiers, rapport.verdicts = await verifier(boite, definition, demande.sujet)
            except (RuntimeError, ValueError) as erreur:
                erreurs = [str(erreur)]
            etape.ok = not erreurs
            etape.erreurs = erreurs
        etape.duree_s = round(time.monotonic() - debut, 1)
        if not etape.ok:
            break

    await boite.appeler(
        "ecrire_fichier_proposition", sujet=demande.sujet, nom=FICHIER_RAPPORT, contenu=rediger(rapport)
    )
    return rapport


def rediger(rapport: Rapport) -> str:
    """RAPPORT.md : ce qui a été produit, comment, et ce qu'il reste à décider."""
    d = rapport.demande
    lignes = [
        f"# Proposition « {d.sujet} »",
        "",
        f"- Source : {d.url}",
        f"- Intention : {d.description or '(non précisée)'}",
        f"- Généré le {datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')}"
        + (" en mode sans modèle" if rapport.sans_modele else ""),
        f"- Verdict global : {'prêt à relire' if rapport.ok else 'incomplet'}",
        "",
        "## Agents",
        "",
        "| Agent | Essais | Durée | Résultat |",
        "|---|---|---|---|",
    ]
    for e in rapport.etapes:
        resume = " ".join(e.resume.split())[:200] or "-"
        detail = resume if e.ok else "; ".join(e.erreurs)[:300]
        statut = "[OK]" if e.ok else "[ECHEC]"
        lignes.append(f"| {e.agent} | {e.essais} | {e.duree_s} s | {statut} {detail} |")
    lignes += ["", "## Fichiers proposés", ""]
    for nom in rapport.fichiers:
        verdict = rapport.verdicts.get(nom)
        if verdict is None:
            etat = ""
        elif verdict["ok"]:
            etat = " [OK]"
        else:
            etat = " [ECHEC] " + "; ".join(verdict["erreurs"])
        avert = (
            ""
            if not verdict or not verdict["avertissements"]
            else " [Attention] " + "; ".join(verdict["avertissements"])
        )
        lignes.append(f"- `{nom}`{etat}{avert}")
    lignes += [
        "",
        "## À vérifier par un humain",
        "",
        "- La licence et l'éditeur de la source dans `contrat.yml`.",
        "- La clé (`cle`) : une ligne de la source est-elle vraiment unique sur ces colonnes ?",
        "- Les `colonnes_mesure` : seuls des nombres qui ont un sens agrégés.",
        "- Les tests dbt proposés sont techniques ; ajoutez les règles métier.",
        "",
        "## Appliquer",
        "",
        "```",
        f"make construire-revoir SUJET={d.sujet}      # diff et rapport",
        f"make construire-appliquer SUJET={d.sujet}   # branche agent/{d.sujet}, flow, dbt build, dashboard",
        f"make construire-rejeter SUJET={d.sujet}     # supprime la proposition",
        "```",
        "",
    ]
    return "\n".join(lignes)
