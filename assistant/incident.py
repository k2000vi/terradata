"""Diagnostic d'incident sans modèle : « pourquoi ça ne marche plus ? » (ADR 0020).

Enchaîne les outils MCP dans l'ordre qu'un exploitant suivrait :

    observabilite__alertes_actives -> observabilite__etat_cibles
    -> prefect__lister_executions(FAILED) -> prefect__detail_execution
    -> observabilite__logs(service)

    python -m assistant.incident                      # service par défaut : prefect-worker
    python -m assistant.incident --service superset --depuis 30m

Tourne dans le conteneur `mcp` ou `assistant` ; appelé par `scripts/afficher_incident.py`.
"""

import argparse
import asyncio
import json
import os
import sys

from assistant.impact import appeler


async def diagnostiquer(service: str, depuis: str, mcp_url: str) -> dict:
    """Rassemble alertes, cibles, dernier échec Prefect et logs du service."""
    alertes = await appeler(mcp_url, "observabilite", "alertes_actives", {})
    cibles = await appeler(mcp_url, "observabilite", "etat_cibles", {})
    echecs = await appeler(mcp_url, "prefect", "lister_executions", {"etat": "FAILED", "limite": 3})
    if isinstance(echecs, dict):
        echecs = [echecs]
    detail = None
    if echecs:
        detail = await appeler(mcp_url, "prefect", "detail_execution", {"id_execution": echecs[0]["id"]})
    logs = await appeler(
        mcp_url, "observabilite", "logs", {"service": service, "depuis": depuis, "filtre": ""}
    )
    return {"alertes": alertes, "cibles": cibles, "echecs": echecs, "dernier_echec": detail, "logs": logs}


def afficher(rapport: dict, service: str) -> None:
    """Affiche le diagnostic, de l'alerte à la cause probable."""
    alertes = rapport["alertes"]
    print(f"\n1. Alertes actives (Alertmanager) : {alertes['nombre']}")
    for a in alertes["alertes"]:
        print(f"   [{a.get('severite') or '?'}] {a['nom']} ({a.get('service') or '?'}) — {a['resume']}")
    print(f"   {alertes['url']}")

    cibles = rapport["cibles"]
    print(f"\n2. Cibles Prometheus en panne : {cibles['en_panne']} sur {cibles['total']}")
    for c in cibles["cibles_en_panne"]:
        print(f"   {c['job']} {c['instance']} : {c['erreur']}")

    print(f"\n3. Dernières exécutions Prefect en échec : {len(rapport['echecs'])}")
    for e in rapport["echecs"]:
        print(f"   {e['flow']} / {e['nom']} ({e['debut']}) : {e['message_etat']}")
    if rapport["dernier_echec"]:
        print("   Dernières lignes de log de l'échec le plus récent :")
        for ligne in rapport["dernier_echec"]["logs_dernieres_lignes"][-8:]:
            print(f"      {ligne}")
        print(f"   {rapport['dernier_echec']['url']}")

    logs = rapport["logs"]
    print(f"\n4. Logs Loki de {service} ({logs['fenetre']}) : {logs['nombre']} ligne(s)")
    for ligne in logs["lignes"][-10:]:
        print(f"   {ligne}")
    print(f"   {logs['url']}\n")


def principal(argv: list[str] | None = None) -> int:
    """Point d'entrée : diagnostic puis affichage lisible ou JSON."""
    analyseur = argparse.ArgumentParser(description="Diagnostic d'incident via les serveurs MCP.")
    analyseur.add_argument("--service", default="prefect-worker", help="Service Compose dont lire les logs")
    analyseur.add_argument("--depuis", default="1h", help="Fenêtre des logs (ex. 30m, 2h, 1d)")
    analyseur.add_argument("--mcp-url", default=os.environ.get("MCP_URL", "http://mcp:8000"))
    analyseur.add_argument("--json", action="store_true", help="Sortie JSON brute")
    options = analyseur.parse_args(argv)
    try:
        rapport = asyncio.run(diagnostiquer(options.service, options.depuis, options.mcp_url))
    except (RuntimeError, ConnectionError, json.JSONDecodeError) as erreur:
        print(f"Échec du diagnostic : {erreur}", file=sys.stderr)
        return 1
    if options.json:
        print(json.dumps(rapport, ensure_ascii=False, indent=2))
    else:
        afficher(rapport, options.service)
    return 0


if __name__ == "__main__":
    sys.exit(principal())
