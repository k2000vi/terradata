"""Hook Prefect `on_failure` : déclenche le flow `diagnostic-incident` quand un flow échoue.

À brancher sur les flows critiques : `@flow(on_failure=[signaler_incident])`.
Le diagnostic tourne dans un flow run séparé pour ne pas retarder ni masquer
l'échec d'origine ; si le déploiement est absent (worker pas encore prêt),
l'échec est simplement journalisé.
"""

from prefect import Flow, get_run_logger
from prefect.client.schemas.objects import FlowRun, State
from prefect.deployments import run_deployment

DEPLOIEMENT_DIAGNOSTIC = "diagnostic-incident/demo"


def signaler_incident(flow: Flow, flow_run: FlowRun, state: State) -> None:
    """Lance le diagnostic du flow run en échec sans attendre son résultat.

    Args:
        flow: Flow concerné.
        flow_run: Exécution en échec (son identifiant est transmis au diagnostic).
        state: État final (Failed ou Crashed).
    """
    journal = get_run_logger()
    # Un diagnostic qui échoue ne doit pas relancer un diagnostic : on s'arrête là.
    if flow.name == "diagnostic-incident":
        return
    try:
        run_deployment(
            name=DEPLOIEMENT_DIAGNOSTIC,
            parameters={"id_flow_run": str(flow_run.id)},
            timeout=0,
            as_subflow=False,
            tags=["incident", flow.name],
        )
        journal.info("Diagnostic d'incident déclenché pour %s (%s)", flow.name, flow_run.id)
    except Exception as erreur:  # noqa: BLE001 — le hook ne doit jamais masquer l'erreur d'origine
        journal.warning("Diagnostic non déclenché (%s) : %s", DEPLOIEMENT_DIAGNOSTIC, erreur)
