"""Affiche l'état de l'observabilité : cibles Prometheus, alertes actives, volume de logs Loki.

Interroge les API internes depuis le worker Prefect (`docker exec … python`) :
aucune dépendance sur le poste et rien à exposer hors du réseau Docker.

Exemple :
    python scripts/afficher_observabilite.py
"""

import json
import subprocess
import sys

from commun import lire_env, url_service_simple

CONTENEUR_WORKER = "terradata-prefect-worker"

# Petit programme exécuté DANS le worker : lit les API et renvoie du JSON sur stdout.
PROGRAMME_LECTURE = """
import json, urllib.parse, urllib.request
def lire(url):
    try:
        with urllib.request.urlopen(url, timeout=10) as reponse:
            return json.load(reponse)
    except Exception as erreur:
        return {"erreur": str(erreur)}
cibles = lire("http://prometheus:9090/api/v1/targets?state=active")
alertes = lire("http://alertmanager:9093/api/v2/alerts?active=true&silenced=false")
requete = urllib.parse.quote('sum by (service) (count_over_time({projet="terradata"}[15m]))')
logs = lire(f"http://loki:3100/loki/api/v1/query?query={requete}")
print(json.dumps({"cibles": cibles, "alertes": alertes, "logs": logs}))
"""


def lire_depuis_worker() -> dict:
    """Exécute le programme de lecture dans le worker et retourne son JSON.

    Raises:
        RuntimeError: si le worker est arrêté.
    """
    commande = ["docker", "exec", CONTENEUR_WORKER, "python", "-c", PROGRAMME_LECTURE]
    resultat = subprocess.run(commande, capture_output=True, text=True, encoding="utf-8", check=False)
    if resultat.returncode != 0:
        raise RuntimeError("Lecture impossible (worker Prefect démarré ?) : " + resultat.stderr.strip())
    return json.loads(resultat.stdout)


def resumer_cibles(cibles: dict) -> list[tuple[str, str, str]]:
    """Transforme la réponse `/api/v1/targets` en lignes (job, état, erreur)."""
    if "erreur" in cibles:
        return [("prometheus", "injoignable", cibles["erreur"])]
    lignes = []
    for cible in cibles.get("data", {}).get("activeTargets", []):
        lignes.append((cible["labels"].get("job", "?"), cible.get("health", "?"), cible.get("lastError", "")))
    return sorted(lignes)


def resumer_logs(logs: dict) -> list[tuple[str, int]]:
    """Transforme une réponse Loki instantanée en (service, nombre de lignes)."""
    if "erreur" in logs:
        return []
    lignes = []
    for serie in logs.get("data", {}).get("result", []):
        lignes.append((serie["metric"].get("service", "?"), int(float(serie["value"][1]))))
    return sorted(lignes, key=lambda ligne: -ligne[1])


def afficher(contenu: dict, env: dict[str, str]) -> None:
    """Imprime cibles, alertes, logs et URL des interfaces."""
    cibles = resumer_cibles(contenu["cibles"])
    nb_up = sum(etat == "up" for _, etat, _ in cibles)
    print(f"\nCibles Prometheus : {nb_up}/{len(cibles)} disponibles")
    for job, etat, erreur in cibles:
        icone = "OK " if etat == "up" else "KO "
        print(f"  {icone} {job.ljust(20)} {etat.ljust(8)} {erreur[:70]}")

    alertes = contenu["alertes"]
    if isinstance(alertes, dict) and "erreur" in alertes:
        print(f"\nAlertmanager injoignable : {alertes['erreur']}")
    else:
        print(f"\nAlertes actives : {len(alertes)}")
        for alerte in alertes:
            labels = alerte.get("labels", {})
            print(
                f"  [{labels.get('severity', '?')}] {labels.get('alertname', '?')} "
                f"({labels.get('service') or labels.get('job', '-')}) : "
                f"{alerte.get('annotations', {}).get('summary', '')[:80]}"
            )

    logs = resumer_logs(contenu["logs"])
    print("\nLogs collectés par Alloy -> Loki (15 dernières minutes) :")
    if not logs:
        print("  aucune ligne (Loki injoignable ou collecte en cours de démarrage)")
    for service, nombre in logs:
        print(f"  {service.ljust(24)} {nombre:>6} lignes")

    print("\nInterfaces (SSO Keycloak) :")
    print(f"  Grafana      {url_service_simple('grafana', env)}  (dossier « terradata » : 4 dashboards)")
    print(f"  Prometheus   {url_service_simple('prometheus', env)}/targets")
    print(f"  Alertmanager {url_service_simple('alertes', env)}")
    print(f"  ntfy         {url_service_simple('ntfy', env)}/terradata  (sujet des notifications)\n")


def main() -> int:
    """Point d'entrée : lit les API d'observabilité et affiche la synthèse."""
    env = lire_env()
    try:
        contenu = lire_depuis_worker()
    except RuntimeError as erreur:
        print(f"Erreur : {erreur}", file=sys.stderr)
        return 1
    afficher(contenu, env)
    return 0


if __name__ == "__main__":
    sys.exit(main())
