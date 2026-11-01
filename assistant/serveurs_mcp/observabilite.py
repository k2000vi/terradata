"""Serveur MCP observabilité : alertes, cibles, métriques et logs, en lecture seule.

Permet au modèle de passer de « le flow a échoué » à « il a échoué parce que
PostgreSQL saturait, voici les logs ». Les réponses sont résumées (min/max/dernière
valeur, 50 lignes de logs au plus) : un petit modèle ne lit pas des séries brutes.
Les secrets sont déjà masqués dans les logs par Alloy avant stockage dans Loki.
"""

import os
import re
import time

from mcp.server.fastmcp.exceptions import ToolError

from assistant.serveurs_mcp.commun import LECTURE_SEULE, creer_serveur, lire_json, tronquer, url_publique

serveur = creer_serveur(
    "observabilite",
    "Supervision : alertes actives, cibles Prometheus en panne, métriques PromQL résumées, logs Loki.",
)

MOTIF_DUREE = re.compile(r"^(\d{1,3})([mhd])$")
SECONDES = {"m": 60, "h": 3600, "d": 86400}
SERIES_MAX = 10
LIGNES_LOGS_MAX = 50
POINTS_PAR_SERIE = 60
LABEL_PROJET = 'projet="terradata"'


def url_prometheus() -> str:
    """URL de Prometheus (`PROMETHEUS_URL`, défaut http://prometheus:9090)."""
    return os.environ.get("PROMETHEUS_URL", "http://prometheus:9090").rstrip("/")


def url_alertmanager() -> str:
    """URL d'Alertmanager (`ALERTMANAGER_URL`, défaut http://alertmanager:9093)."""
    return os.environ.get("ALERTMANAGER_URL", "http://alertmanager:9093").rstrip("/")


def url_loki() -> str:
    """URL de Loki (`LOKI_URL`, défaut http://loki:3100)."""
    return os.environ.get("LOKI_URL", "http://loki:3100").rstrip("/")


def duree_en_secondes(depuis: str) -> int:
    """Convertit « 15m », « 2h », « 1d » en secondes.

    Raises:
        ToolError: si le format est inconnu.
    """
    correspondance = MOTIF_DUREE.match(depuis.strip().lower())
    if not correspondance:
        raise ToolError(
            f"Durée invalide « {depuis} » ; attendu un nombre suivi de m, h ou d (ex. 30m, 2h, 1d)"
        )
    valeur, unite = correspondance.groups()
    return int(valeur) * SECONDES[unite]


def resumer_alerte(alerte: dict) -> dict:
    """Garde les champs utiles d'une alerte Alertmanager (API v2)."""
    labels = alerte.get("labels", {})
    annotations = alerte.get("annotations", {})
    return {
        "nom": labels.get("alertname"),
        "severite": labels.get("severity"),
        "service": labels.get("service") or labels.get("job") or labels.get("name"),
        "instance": labels.get("instance"),
        "depuis": alerte.get("startsAt"),
        "resume": tronquer(annotations.get("summary") or annotations.get("description") or "", 200),
    }


def resumer_serie(serie: dict) -> dict:
    """Résume une série `query_range` : étiquettes, min, max, dernière valeur, nombre de points."""
    valeurs = [float(v[1]) for v in serie.get("values", []) if v[1] not in ("NaN", "+Inf", "-Inf")]
    etiquettes = {k: v for k, v in serie.get("metric", {}).items() if k != "__name__"}
    if not valeurs:
        return {"etiquettes": etiquettes, "points": 0}
    return {
        "etiquettes": etiquettes,
        "points": len(valeurs),
        "min": round(min(valeurs), 3),
        "max": round(max(valeurs), 3),
        "derniere": round(valeurs[-1], 3),
    }


def resumer_cible(cible: dict) -> dict:
    """Garde l'essentiel d'une cible Prometheus."""
    return {
        "job": cible.get("labels", {}).get("job"),
        "instance": cible.get("labels", {}).get("instance"),
        "etat": cible.get("health"),
        "erreur": tronquer(cible.get("lastError") or "", 160),
        "dernier_releve": cible.get("lastScrape"),
    }


def formater_lignes_loki(reponse: dict) -> list[str]:
    """Aplatis les flux Loki en lignes « horodatage service : message », les plus récentes en dernier."""
    lignes: list[tuple[int, str]] = []
    for flux in reponse.get("data", {}).get("result", []):
        service = flux.get("stream", {}).get("service", "?")
        for horodatage_ns, texte in flux.get("values", []):
            secondes = int(horodatage_ns) // 1_000_000_000
            heure = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(secondes))
            lignes.append((int(horodatage_ns), f"{heure} {service} : {tronquer(texte, 300)}"))
    return [ligne for _, ligne in sorted(lignes)][-LIGNES_LOGS_MAX:]


@serveur.tool(annotations=LECTURE_SEULE)
async def alertes_actives() -> dict:
    """Liste les alertes actuellement actives (non silencées) dans Alertmanager."""
    alertes = await lire_json(
        "Alertmanager", f"{url_alertmanager()}/api/v2/alerts", {"active": "true", "silenced": "false"}
    )
    return {
        "nombre": len(alertes),
        "alertes": [resumer_alerte(a) for a in alertes],
        "url": url_publique("alertes"),
    }


@serveur.tool(annotations=LECTURE_SEULE)
async def etat_cibles() -> dict:
    """Compte les cibles de collecte Prometheus et détaille celles qui ne répondent pas."""
    reponse = await lire_json("Prometheus", f"{url_prometheus()}/api/v1/targets", {"state": "active"})
    cibles = reponse.get("data", {}).get("activeTargets", [])
    en_panne = [resumer_cible(c) for c in cibles if c.get("health") != "up"]
    return {"total": len(cibles), "en_panne": len(en_panne), "cibles_en_panne": en_panne}


@serveur.tool(annotations=LECTURE_SEULE)
async def metrique(promql: str, depuis: str = "1h") -> dict:
    """Évalue une requête PromQL sur une période et résume chaque série (min, max, dernière valeur).

    Args:
        promql: Requête, ex. `pg_stat_activity_count{datname="analytic"}` ou `up`.
        depuis: Fenêtre passée : 15m, 1h (défaut), 6h, 1d.
    """
    promql = promql.strip()
    if not promql:
        raise ToolError("Requête PromQL vide")
    fenetre = duree_en_secondes(depuis)
    maintenant = int(time.time())
    reponse = await lire_json(
        "Prometheus",
        f"{url_prometheus()}/api/v1/query_range",
        {
            "query": promql,
            "start": maintenant - fenetre,
            "end": maintenant,
            "step": max(15, fenetre // POINTS_PAR_SERIE),
        },
    )
    if reponse.get("status") != "success":
        raise ToolError(f"Prometheus a rejeté la requête : {tronquer(reponse.get('error', ''), 200)}")
    series = reponse.get("data", {}).get("result", [])
    return {
        "requete": promql,
        "fenetre": depuis,
        "nombre_series": len(series),
        "series": [resumer_serie(s) for s in series[:SERIES_MAX]],
    }


@serveur.tool(annotations=LECTURE_SEULE)
async def logs(service: str, depuis: str = "1h", filtre: str = "") -> dict:
    """Dernières lignes de logs d'un service Compose (via Loki), avec un filtre texte optionnel.

    Args:
        service: Nom du service Compose, ex. prefect-worker, postgresql, superset.
        depuis: Fenêtre passée : 15m, 1h (défaut), 6h, 1d.
        filtre: Texte que les lignes doivent contenir, ex. ERROR, FAILED, timeout.
    """
    service = service.strip()
    if not re.fullmatch(r"[a-z0-9_-]+", service):
        raise ToolError(f"Nom de service invalide « {service} » (lettres, chiffres, tirets)")
    requete = f'{{{LABEL_PROJET}, service="{service}"}}'
    if filtre.strip():
        requete += " |= " + '"' + filtre.strip().replace('"', "") + '"'
    fenetre = duree_en_secondes(depuis)
    fin_ns = time.time_ns()
    reponse = await lire_json(
        "Loki",
        f"{url_loki()}/loki/api/v1/query_range",
        {
            "query": requete,
            "start": fin_ns - fenetre * 1_000_000_000,
            "end": fin_ns,
            "limit": LIGNES_LOGS_MAX,
            "direction": "backward",
        },
    )
    lignes = formater_lignes_loki(reponse)
    return {
        "service": service,
        "fenetre": depuis,
        "filtre": filtre.strip(),
        "nombre": len(lignes),
        "lignes": lignes,
        "url": f"{url_publique('grafana')}/explore",
    }
