"""Serveur MCP Prefect : déploiements, exécutions, logs, et lancement sous liste blanche.

Parle directement à l'API REST de Prefect 3 (pas de SDK : image légère). Le seul
outil d'écriture, `lancer_deploiement`, n'accepte que les déploiements listés
dans `ASSISTANT_DEPLOIEMENTS_AUTORISES` ; l'agent demande en plus une
confirmation à l'utilisateur avant de l'appeler (annotation non lecture seule).
"""

import os

import httpx
from mcp.server.fastmcp.exceptions import ToolError

from assistant.serveurs_mcp.commun import ACTION, LECTURE_SEULE, creer_serveur, tronquer, url_publique

DELAI_S = 20.0
LIMITE_EXECUTIONS_MAX = 50
LIGNES_LOGS = 40
ETATS_PREFECT = {"COMPLETED", "FAILED", "CRASHED", "RUNNING", "PENDING", "SCHEDULED", "CANCELLED", "PAUSED"}
NIVEAUX_LOG = {10: "DEBUG", 20: "INFO", 30: "WARNING", 40: "ERROR", 50: "CRITICAL"}

serveur = creer_serveur(
    "prefect",
    "Orchestrateur Prefect : déploiements (ingestion, dbt, IA), exécutions récentes, logs, lancement.",
)


def url_api() -> str:
    """URL de l'API Prefect (`PREFECT_API_URL`, défaut http://prefect-server:4200/api)."""
    return os.environ.get("PREFECT_API_URL", "http://prefect-server:4200/api").rstrip("/")


def deploiements_autorises() -> tuple[str, ...]:
    """Déploiements `flow/deploiement` que l'assistant a le droit de lancer."""
    brut = os.environ.get("ASSISTANT_DEPLOIEMENTS_AUTORISES", "")
    return tuple(d.strip() for d in brut.split(",") if d.strip())


async def appeler(methode: str, chemin: str, corps: dict | None = None) -> object:
    """Requête JSON vers l'API Prefect avec une erreur lisible par le modèle."""
    async with httpx.AsyncClient(base_url=url_api(), timeout=DELAI_S) as client:
        try:
            reponse = await client.request(methode, chemin, json=corps)
        except httpx.HTTPError as erreur:
            raise ToolError(f"Prefect injoignable ({url_api()}) : {erreur}") from None
    if reponse.status_code >= 400:
        raise ToolError(
            f"Prefect {methode} {chemin} a répondu {reponse.status_code} : {tronquer(reponse.text, 200)}"
        )
    return reponse.json() if reponse.content else {}


async def noms_des_flows() -> dict[str, str]:
    """Correspondance id de flow → nom (l'API des déploiements ne renvoie que l'id)."""
    flows = await appeler("POST", "/flows/filter", {"limit": 200})
    return {f["id"]: f["name"] for f in flows}


def resumer_execution(execution: dict, flows: dict[str, str]) -> dict:
    """Garde les champs utiles d'un flow run et ajoute le lien vers l'UI."""
    etat = execution.get("state") or {}
    return {
        "id": execution["id"],
        "nom": execution.get("name"),
        "flow": flows.get(execution.get("flow_id", ""), execution.get("flow_id")),
        "etat": etat.get("type"),
        "message_etat": tronquer(etat.get("message") or "", 200),
        "debut": execution.get("start_time"),
        "duree_s": round(execution.get("total_run_time") or 0, 1),
        "url": f"{url_publique('prefect')}/runs/flow-run/{execution['id']}",
    }


@serveur.tool(annotations=LECTURE_SEULE)
async def lister_deploiements() -> list[dict]:
    """Liste les déploiements Prefect (nom `flow/deploiement`, planification, dernier état)."""
    flows = await noms_des_flows()
    deploiements = await appeler("POST", "/deployments/filter", {"limit": 100, "sort": "NAME_ASC"})
    return [
        {
            "nom": f"{flows.get(d['flow_id'], '?')}/{d['name']}",
            "description": tronquer(d.get("description") or "", 160),
            "planifications": [s.get("schedule", {}).get("cron", "") for s in d.get("schedules", [])],
            "lancable_par_assistant": f"{flows.get(d['flow_id'], '?')}/{d['name']}"
            in deploiements_autorises(),
        }
        for d in deploiements
    ]


@serveur.tool(annotations=LECTURE_SEULE)
async def lister_executions(etat: str = "", limite: int = 10) -> list[dict]:
    """Liste les exécutions (flow runs) les plus récentes, éventuellement filtrées par état.

    Args:
        etat: Vide pour tous, sinon COMPLETED, FAILED, CRASHED, RUNNING, SCHEDULED…
        limite: Nombre maximal d'exécutions (1 à 50).
    """
    etat = etat.strip().upper()
    if etat and etat not in ETATS_PREFECT:
        raise ToolError(f"État inconnu « {etat} » ; valeurs possibles : {', '.join(sorted(ETATS_PREFECT))}")
    corps: dict = {"limit": max(1, min(int(limite), LIMITE_EXECUTIONS_MAX)), "sort": "START_TIME_DESC"}
    if etat:
        corps["flow_runs"] = {"state": {"type": {"any_": [etat]}}}
    flows = await noms_des_flows()
    executions = await appeler("POST", "/flow_runs/filter", corps)
    return [resumer_execution(e, flows) for e in executions]


@serveur.tool(annotations=LECTURE_SEULE)
async def detail_execution(id_execution: str) -> dict:
    """Détaille une exécution : état, durée, paramètres et dernières lignes de log.

    Args:
        id_execution: Identifiant (UUID) obtenu via lister_executions.
    """
    execution = await appeler("GET", f"/flow_runs/{id_execution}")
    logs = await appeler(
        "POST",
        "/logs/filter",
        {"logs": {"flow_run_id": {"any_": [id_execution]}}, "limit": 200, "sort": "TIMESTAMP_ASC"},
    )
    lignes = [
        f"{NIVEAUX_LOG.get(log.get('level'), log.get('level'))} {tronquer(log['message'], 300)}"
        for log in logs
    ]
    resume = resumer_execution(execution, await noms_des_flows())
    resume["parametres"] = execution.get("parameters") or {}
    resume["logs_dernieres_lignes"] = lignes[-LIGNES_LOGS:]
    return resume


@serveur.tool(annotations=ACTION)
async def lancer_deploiement(nom: str) -> dict:
    """Lance un déploiement autorisé (format `flow/deploiement`) et retourne l'exécution créée.

    Args:
        nom: Nom complet, ex. `transformation-dbt/demo` (voir lister_deploiements).
    """
    nom = nom.strip()
    if nom not in deploiements_autorises():
        raise ToolError(
            f"Le déploiement « {nom} » n'est pas dans la liste blanche de l'assistant "
            f"({', '.join(deploiements_autorises()) or 'vide'})"
        )
    flow, _, deploiement = nom.partition("/")
    detail = await appeler("GET", f"/deployments/name/{flow}/{deploiement}")
    execution = await appeler("POST", f"/deployments/{detail['id']}/create_flow_run", {})
    return {"lance": True, **resumer_execution(execution, {detail["flow_id"]: flow})}
