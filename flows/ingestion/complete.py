"""Flow parent : enchaîne toutes les ingestions open data vers la couche `brut`."""

from prefect import flow, get_run_logger

from ingestion.adresses import ingestion_adresses
from ingestion.communes import ingestion_communes
from ingestion.hydrometrie import ingestion_hydrometrie
from outils.incident import signaler_incident


@flow(name="ingestion-complete", on_failure=[signaler_incident])
def ingestion_complete(
    departements: list[str] | None = None, nb_jours_hydrometrie: int = 365
) -> dict[str, int]:
    """Charge communes, adresses et hydrométrie pour les départements demandés.

    Args:
        departements: Codes de département (défaut : Dordogne).
        nb_jours_hydrometrie: Historique de débits à charger.

    Returns:
        Volumes chargés par table.
    """
    journal = get_run_logger()
    departements = departements or ["24"]

    bilan = {
        "communes": ingestion_communes(departements),
        "adresses": ingestion_adresses(departements),
        **ingestion_hydrometrie(departements, nb_jours_hydrometrie),
    }
    journal.info("Ingestion terminée : %s", bilan)
    return bilan


if __name__ == "__main__":
    ingestion_complete()
