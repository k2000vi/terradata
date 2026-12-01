"""Flow `diagnostic-incident` : explique un échec de flow Prefect et alerte l'équipe.

Déclenché par le hook `outils.incident.signaler_incident`. Étapes :
1. lecture du flow run et de ses logs via l'API Prefect ;
2. extraction des lignes d'erreur ;
3. explication par le RAG (documentation + Ollama), avec repli sans IA si le profil
   `ia` n'est pas démarré ;
4. artefact Markdown « diagnostic-incident » dans l'UI Prefect ;
5. alerte vers Alertmanager (→ ntfy) si le profil `observabilite` est démarré.
"""

import os
import socket
from datetime import UTC, datetime, timedelta
from urllib.parse import urlparse
from uuid import UUID

import httpx
from prefect import flow, get_run_logger, task
from prefect.artifacts import create_markdown_artifact
from prefect.client.orchestration import get_client
from prefect.client.schemas.filters import LogFilter, LogFilterFlowRunId
from prefect.client.schemas.sorting import LogSort

from ia.ollama import ia_active
from ia.repondre import repondre

NIVEAU_ERREUR = 40  # logging.ERROR
NB_LIGNES_ERREUR_MAX = 15
MOTS_CLES_ERREUR = ("error", "erreur", "échec", "echec", "fail", "exception", "traceback")
DELAI_CONNEXION_S = 2.0
DUREE_ALERTE = timedelta(hours=2)


def url_alertmanager() -> str:
    """Retourne l'URL d'Alertmanager (`ALERTMANAGER_URL`, défaut http://alertmanager:9093)."""
    return os.environ.get("ALERTMANAGER_URL", "http://alertmanager:9093").rstrip("/")


def alertmanager_actif() -> bool:
    """Vrai si Alertmanager accepte une connexion TCP (profil `observabilite` démarré)."""
    partie = urlparse(url_alertmanager())
    try:
        with socket.create_connection((partie.hostname, partie.port or 9093), timeout=DELAI_CONNEXION_S):
            return True
    except OSError:
        return False


def extraire_erreurs(logs: list[dict], maximum: int = NB_LIGNES_ERREUR_MAX) -> list[str]:
    """Garde les lignes de niveau ERROR ou contenant un mot-clé d'erreur, les plus récentes en dernier.

    Args:
        logs: Liste de {level, message} dans l'ordre chronologique.
        maximum: Nombre de lignes conservées (les dernières).

    Returns:
        Messages d'erreur, sans doublons consécutifs.
    """
    retenues: list[str] = []
    for entree in logs:
        message = str(entree.get("message", "")).strip()
        if not message:
            continue
        niveau = int(entree.get("level", 0))
        if niveau >= NIVEAU_ERREUR or any(mot in message.lower() for mot in MOTS_CLES_ERREUR):
            if not retenues or retenues[-1] != message:
                retenues.append(message)
    return retenues[-maximum:]


def construire_question(nom_flow: str, erreurs: list[str]) -> str:
    """Formule la question posée au RAG à partir du flow et de ses erreurs."""
    extrait = "\n".join(f"- {e[:300]}" for e in erreurs) or "- (aucun message d'erreur capturé)"
    return (
        f"Le flow Prefect « {nom_flow} » a échoué avec les messages suivants :\n{extrait}\n\n"
        "Quelle est la cause probable, et quelles actions concrètes permettent de corriger ?"
    )


PAGE_LOGS = 200  # maximum accepté par l'API Prefect (/api/logs/filter)
MAX_LOGS = 1000


def lire_logs_pagines(client, id_flow_run: UUID) -> list:
    """Lit les logs d'un flow run par pages de 200 (limite de l'API), au plus MAX_LOGS."""
    filtre = LogFilter(flow_run_id=LogFilterFlowRunId(any_=[id_flow_run]))
    logs = []
    while len(logs) < MAX_LOGS:
        page = client.read_logs(
            log_filter=filtre, limit=PAGE_LOGS, offset=len(logs), sort=LogSort.TIMESTAMP_ASC
        )
        logs.extend(page)
        if len(page) < PAGE_LOGS:
            break
    return logs


@task
def lire_flow_run(id_flow_run: str) -> dict:
    """Récupère le nom du flow, l'état final et les logs du flow run via l'API Prefect.

    Raises:
        RuntimeError: si le flow run n'existe pas.
    """
    try:
        identifiant = UUID(id_flow_run)
    except ValueError:
        raise RuntimeError(f"Identifiant de flow run invalide : {id_flow_run}") from None
    with get_client(sync_client=True) as client:
        flow_run = client.read_flow_run(identifiant)
        flow_ = client.read_flow(flow_run.flow_id)
        logs = lire_logs_pagines(client, identifiant)
    return {
        "id": str(flow_run.id),
        "nom_flow": flow_.name,
        "nom_run": flow_run.name,
        "etat": flow_run.state_name or "inconnu",
        "message_etat": (flow_run.state.message or "") if flow_run.state else "",
        "debut": flow_run.start_time.isoformat() if flow_run.start_time else "",
        "logs": [{"level": journal.level, "message": journal.message} for journal in logs],
    }


@task
def expliquer(nom_flow: str, erreurs: list[str]) -> dict:
    """Demande une explication au RAG ; sans Ollama, retourne un repli descriptif."""
    journal = get_run_logger()
    question = construire_question(nom_flow, erreurs)
    if not ia_active():
        journal.warning("Ollama injoignable : diagnostic sans IA (profil ia arrêté).")
        return {
            "reponse": "_IA locale indisponible (profil `ia` arrêté) : voir les erreurs ci-dessous "
            "et la documentation `docs/`._",
            "extraits": [],
        }
    try:
        return repondre(question)
    except RuntimeError as erreur:
        journal.warning("Diagnostic IA impossible : %s", erreur)
        return {"reponse": f"_Diagnostic IA impossible : {erreur}_", "extraits": []}


@task
def publier_diagnostic(infos: dict, erreurs: list[str], explication: dict) -> str:
    """Écrit l'artefact Markdown du diagnostic et retourne son contenu."""
    bloc_erreurs = "\n".join(f"- `{e[:400]}`" for e in erreurs) or "_aucune ligne d'erreur capturée_"
    sources = "\n".join(f"- `{e['source']}` : {e['titre']}" for e in explication["extraits"])
    markdown = (
        f"# Incident : {infos['nom_flow']} ({infos['etat']})\n\n"
        f"- Exécution : `{infos['nom_run']}` ({infos['id']})\n"
        f"- Début : {infos['debut']}\n"
        f"- Message d'état : {infos['message_etat'] or '-'}\n\n"
        f"## Analyse\n\n{explication['reponse']}\n\n"
        f"## Erreurs relevées dans les logs\n\n{bloc_erreurs}\n"
    )
    if sources:
        markdown += f"\n## Documentation consultée\n\n{sources}\n"
    create_markdown_artifact(
        key="diagnostic-incident",
        markdown=markdown,
        description=f"Diagnostic de l'échec du flow {infos['nom_flow']}",
    )
    return markdown


@task
def alerter(infos: dict, erreurs: list[str], explication: dict) -> bool:
    """Envoie l'alerte à Alertmanager (API v2) ; ignorée si le profil observabilite est arrêté.

    Returns:
        True si l'alerte a été acceptée.
    """
    journal = get_run_logger()
    if not alertmanager_actif():
        journal.warning("Alerte non envoyée : Alertmanager injoignable (profil observabilite arrêté).")
        return False
    maintenant = datetime.now(UTC)
    resume = erreurs[-1][:200] if erreurs else infos["message_etat"][:200]
    alerte = {
        "labels": {
            "alertname": "FlowPrefectEnEchec",
            "severity": "critical",
            "origine": "prefect",
            "service": "prefect-worker",
            "flow": infos["nom_flow"],
        },
        "annotations": {
            "summary": f"Flow {infos['nom_flow']} en échec ({infos['etat']})",
            "description": f"{resume}\n\nDiagnostic : {explication['reponse'][:600]}",
        },
        "startsAt": maintenant.isoformat(),
        "endsAt": (maintenant + DUREE_ALERTE).isoformat(),
        "generatorURL": f"{os.environ.get('PREFECT_UI_URL', '')}/runs/flow-run/{infos['id']}",
    }
    reponse = httpx.post(f"{url_alertmanager()}/api/v2/alerts", json=[alerte], timeout=10)
    if reponse.status_code != 200:
        raise RuntimeError(f"Alertmanager a refusé l'alerte ({reponse.status_code}) : {reponse.text[:300]}")
    journal.info("Alerte envoyée à Alertmanager pour le flow %s", infos["nom_flow"])
    return True


@flow(name="diagnostic-incident")
def diagnostic_incident(id_flow_run: str) -> str:
    """Diagnostique un flow run en échec, publie l'artefact et alerte.

    Args:
        id_flow_run: Identifiant (UUID) du flow run échoué.

    Returns:
        Le diagnostic en Markdown.
    """
    infos = lire_flow_run(id_flow_run)
    erreurs = extraire_erreurs(infos["logs"])
    explication = expliquer(infos["nom_flow"], erreurs)
    markdown = publier_diagnostic(infos, erreurs, explication)
    alerter(infos, erreurs, explication)
    return markdown


if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("Usage : python -m ia.diagnostic <id_flow_run>")
        sys.exit(2)
    print(diagnostic_incident(sys.argv[1]))
