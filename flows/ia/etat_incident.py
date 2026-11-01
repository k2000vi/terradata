"""Suivi d'un incident depuis le worker : attend le diagnostic, affiche l'artefact et les notifications.

Exécuté par `scripts/afficher_incident.py` via `docker exec` (accès au réseau
interne : API Prefect, Alertmanager, ntfy). Exemple direct :
    docker exec terradata-prefect-worker python -X utf8 -m ia.etat_incident
"""

import json
import sys
import time
import urllib.request

from prefect.client.orchestration import get_client
from prefect.client.schemas.filters import (
    ArtifactFilter,
    ArtifactFilterFlowRunId,
    ArtifactFilterKey,
    FlowFilter,
    FlowFilterName,
)
from prefect.client.schemas.sorting import FlowRunSort

NOM_FLOW = "diagnostic-incident"
ETATS_TERMINAUX = {"COMPLETED", "FAILED", "CRASHED", "CANCELLED"}
DELAI_MAX_S = 900
URL_NTFY = "http://ntfy/terradata/json?poll=1&since=1h"
URL_ALERTES = "http://alertmanager:9093/api/v2/alerts?active=true&filter=origine%3D%22prefect%22"


def dernier_diagnostic(client) -> object | None:
    """Retourne le flow run `diagnostic-incident` le plus récent, ou None."""
    runs = client.read_flow_runs(
        flow_filter=FlowFilter(name=FlowFilterName(any_=[NOM_FLOW])),
        sort=FlowRunSort.START_TIME_DESC,
        limit=1,
    )
    return runs[0] if runs else None


def attendre_fin(client, delai_max_s: int = DELAI_MAX_S) -> object:
    """Attend que le dernier diagnostic atteigne un état terminal (Ollama sur CPU peut prendre du temps).

    Raises:
        RuntimeError: si aucun diagnostic n'existe ou si le délai est dépassé.
    """
    debut = time.monotonic()
    while time.monotonic() - debut < delai_max_s:
        run = dernier_diagnostic(client)
        if run is not None and run.state_type and run.state_type.value in ETATS_TERMINAUX:
            return run
        etat = run.state_name if run is not None else "non déclenché"
        print(f"  … diagnostic en cours ({etat}), {int(time.monotonic() - debut)} s", flush=True)
        time.sleep(10)
    raise RuntimeError(f"Le diagnostic n'a pas abouti en {delai_max_s} s (voir l'UI Prefect).")


def lire_artefact(client, id_run) -> str:
    """Retourne le Markdown de l'artefact `diagnostic-incident` du flow run."""
    artefacts = client.read_artifacts(
        artifact_filter=ArtifactFilter(
            key=ArtifactFilterKey(any_=["diagnostic-incident"]),
            flow_run_id=ArtifactFilterFlowRunId(any_=[id_run]),
        )
    )
    return str(artefacts[0].data) if artefacts else "_aucun artefact publié_"


def lire_json(url: str) -> list[dict]:
    """GET JSON (ou flux de lignes JSON pour ntfy) ; liste vide si le service est injoignable."""
    try:
        with urllib.request.urlopen(url, timeout=10) as reponse:
            contenu = reponse.read().decode("utf-8").strip()
    except Exception as erreur:  # noqa: BLE001 — affichage best effort
        print(f"  (indisponible : {erreur})")
        return []
    if not contenu:
        return []
    if contenu.startswith("["):
        return json.loads(contenu)
    return [json.loads(ligne) for ligne in contenu.splitlines() if ligne.strip()]


def main() -> int:
    """Attend le diagnostic, puis affiche artefact, alertes Alertmanager et notifications ntfy."""
    print("\nDiagnostic d'incident (flow diagnostic-incident) :")
    with get_client(sync_client=True) as client:
        try:
            run = attendre_fin(client)
        except RuntimeError as erreur:
            print(f"Erreur : {erreur}", file=sys.stderr)
            return 1
        print(f"  état : {run.state_name}  (run {run.name})\n")
        print(lire_artefact(client, run.id))

    print("\nAlertes Prefect actives dans Alertmanager :")
    alertes = lire_json(URL_ALERTES)
    for alerte in alertes:
        labels = alerte.get("labels", {})
        print(f"  [{labels.get('severity')}] {labels.get('alertname')} — flow {labels.get('flow')}")
    if not alertes:
        print("  aucune")

    print("\nNotifications ntfy (sujet terradata, dernière heure) :")
    messages = [m for m in lire_json(URL_NTFY) if m.get("event") == "message"]
    for message in messages[-5:]:
        print(f"  • {message.get('title', '')} — {message.get('message', '')[:160]}")
    if not messages:
        print("  aucune")
    return 0


if __name__ == "__main__":
    sys.exit(main())
