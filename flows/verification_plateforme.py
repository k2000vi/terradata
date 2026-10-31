"""Flow de vérification : confirme que Prefect parle à PostgreSQL.

Déployé automatiquement sur le work pool `demo`. Sert de test de bout en bout
après `make demo-light` et de modèle pour les flows suivants.
"""

import os

import psycopg
from prefect import flow, get_run_logger, task


@task(retries=2, retry_delay_seconds=5)
def compter_schemas_analytic() -> list[str]:
    """Liste les schémas métier de la base `analytic` avec le rôle `prefect_worker`.

    Returns:
        Noms des schémas trouvés (brut, staging, marts, rls, rag attendus).

    Raises:
        RuntimeError: si la variable ANALYTIC_URL est absente.
    """
    url = os.environ.get("ANALYTIC_URL")
    if not url:
        raise RuntimeError("ANALYTIC_URL manquante : le worker n'a pas reçu l'accès à la base analytic.")

    requete = """
        SELECT nspname FROM pg_namespace
        WHERE nspname = ANY(%s)
        ORDER BY nspname
    """
    attendus = ["brut", "staging", "marts", "rls", "rag"]
    with psycopg.connect(url) as connexion:
        lignes = connexion.execute(requete, (attendus,)).fetchall()
    return [ligne[0] for ligne in lignes]


@flow(name="verification-plateforme")
def verification_plateforme() -> list[str]:
    """Vérifie l'accès à la base analytique et journalise le résultat."""
    journal = get_run_logger()
    schemas = compter_schemas_analytic()
    journal.info("Schémas accessibles dans analytic : %s", ", ".join(schemas))
    if len(schemas) < 5:
        journal.warning("Schémas manquants : l'initialisation PostgreSQL est incomplète.")
    return schemas


if __name__ == "__main__":
    verification_plateforme()
