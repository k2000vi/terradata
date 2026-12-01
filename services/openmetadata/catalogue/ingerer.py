"""Alimente le catalogue OpenMetadata : tables PostgreSQL puis artefacts dbt (ADR 0018).

Exécuté dans le conteneur one-shot `openmetadata-ingestion` (image `ingestion-base`,
qui embarque la bibliothèque `openmetadata-ingestion` et son moteur de workflow).
Aucun Airflow : les deux workflows sont lancés directement en Python.

Étapes :
1. attendre que le serveur réponde ;
2. obtenir un jeton administrateur auprès de Keycloak (compte `admin` du realm) ;
3. déclarer le compte de service de l'assistant (lecture du catalogue, ADR 0020) ;
4. récupérer le jeton du compte technique `ingestion-bot` ;
5. cataloguer la base `analytic` (schémas brut, staging, marts, rls) ;
6. importer manifest/catalog/run_results dbt : descriptions, tests, lineage modèle → modèle ;
7. si le profil `ml` tourne, cataloguer les modèles du registre MLflow (ADR 0024) ;
8. afficher un résumé (tables, descriptions, lineage, modèles).

Exemple (depuis la racine du dépôt) :
    docker compose --profile core --profile catalogue run --rm openmetadata-ingestion
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import requests

URL_API = os.environ.get("OPENMETADATA_URL", "http://openmetadata:8585/api")
URL_JETON_KEYCLOAK = (
    os.environ.get("KEYCLOAK_URL", "http://auth.terradata.localhost")
    + "/realms/terradata/protocol/openid-connect/token"
)
SECRET_CLIENT_KEYCLOAK = os.environ["KEYCLOAK_OPENMETADATA_SECRET"]
MDP_ADMIN_KEYCLOAK = os.environ["KEYCLOAK_DEMO_MDP"]
NOM_SERVICE = "postgresql-terradata"
NOM_SERVICE_MLFLOW = "mlflow-terradata"
BASE_CATALOGUEE = "analytic"
COMPTE_ASSISTANT = "service-account-assistant-lecture"
DOMAINE = os.environ.get("DOMAINE", "terradata.localhost")
URL_MLFLOW = os.environ.get("MLFLOW_URL", "http://mlflow:5000")
SCHEMAS = [
    s.strip() for s in os.environ.get("CATALOGUE_SCHEMAS", "brut,staging,marts,rls").split(",") if s.strip()
]
DOSSIER_DBT = Path(os.environ.get("DBT_TARGET", "/opt/dbt/target"))
DELAI_HTTP = 30


def attendre_serveur(tentatives: int = 40, pause: float = 5.0) -> None:
    """Attend que l'API OpenMetadata réponde, sinon lève une erreur explicite.

    Raises:
        RuntimeError: si le serveur ne répond pas après `tentatives` essais.
    """
    for _ in range(tentatives):
        try:
            reponse = requests.get(f"{URL_API}/v1/system/version", timeout=DELAI_HTTP)
            if reponse.ok:
                print(f">> Serveur OpenMetadata {reponse.json().get('version', '?')} joignable.")
                return
        except requests.RequestException:
            pass
        time.sleep(pause)
    raise RuntimeError(f"Le serveur OpenMetadata ne répond pas sur {URL_API} : profil catalogue démarré ?")


def jeton_admin_keycloak() -> str:
    """Obtient un jeton d'accès pour le compte `admin` du realm Keycloak.

    OpenMetadata accepte les jetons signés par Keycloak (AUTHENTICATION_PUBLIC_KEYS) :
    le compte `admin` du realm est reconnu comme administrateur (AUTHORIZER_ADMIN_PRINCIPALS).
    Le flux « mot de passe » (direct access grant) est activé sur le seul client
    `openmetadata`, pour ce conteneur sans navigateur.

    Returns:
        Jeton d'accès (JWT) à présenter en `Authorization: Bearer`.

    Raises:
        RuntimeError: si Keycloak refuse les identifiants ou le client.
    """
    corps = {
        "grant_type": "password",
        "client_id": "openmetadata",
        "client_secret": SECRET_CLIENT_KEYCLOAK,
        "username": "admin",
        "password": MDP_ADMIN_KEYCLOAK,
        "scope": "openid email profile",
    }
    try:
        reponse = requests.post(URL_JETON_KEYCLOAK, data=corps, timeout=DELAI_HTTP)
    except requests.RequestException as erreur:
        raise RuntimeError(f"Keycloak injoignable sur {URL_JETON_KEYCLOAK} : {erreur}") from erreur
    if not reponse.ok:
        raise RuntimeError(
            f"Keycloak refuse le jeton admin ({reponse.status_code}) : {reponse.text[:200]}. "
            "KEYCLOAK_DEMO_MDP ou KEYCLOAK_OPENMETADATA_SECRET ont-ils changé après l'import du realm ?"
        )
    print(">> Jeton administrateur obtenu auprès de Keycloak (compte admin du realm).")
    return reponse.json()["access_token"]


def jeton_ingestion_bot(jeton_admin: str) -> str:
    """Retourne le JWT du compte technique `ingestion-bot` (créé par OpenMetadata).

    Raises:
        RuntimeError: si le bot ou son jeton est introuvable.
    """
    entetes = {"Authorization": f"Bearer {jeton_admin}"}
    bot = requests.get(f"{URL_API}/v1/users/name/ingestion-bot", headers=entetes, timeout=DELAI_HTTP)
    if not bot.ok:
        raise RuntimeError(f"Compte ingestion-bot introuvable ({bot.status_code}) : {bot.text}")
    mecanisme = requests.get(
        f"{URL_API}/v1/users/auth-mechanism/{bot.json()['id']}", headers=entetes, timeout=DELAI_HTTP
    )
    if not mecanisme.ok:
        raise RuntimeError(f"Jeton ingestion-bot illisible ({mecanisme.status_code}) : {mecanisme.text}")
    jeton = mecanisme.json().get("config", {}).get("JWTToken")
    if not jeton:
        raise RuntimeError("Le compte ingestion-bot n'a pas de JWT configuré.")
    return jeton


def config_serveur(jeton_bot: str) -> dict:
    """Bloc `workflowConfig` commun aux deux workflows (authentification par le bot)."""
    return {
        "loggerLevel": "INFO",
        "openMetadataServerConfig": {
            "hostPort": URL_API,
            "authProvider": "openmetadata",
            "securityConfig": {"jwtToken": jeton_bot},
        },
    }


def workflow_postgresql(jeton_bot: str) -> dict:
    """Workflow de métadonnées : tables et vues des schémas retenus de `analytic`."""
    return {
        "source": {
            "type": "postgres",
            "serviceName": NOM_SERVICE,
            "serviceConnection": {
                "config": {
                    "type": "Postgres",
                    "hostPort": "postgresql:5432",
                    "username": "catalogue",
                    "authType": {"password": os.environ["CATALOGUE_PG_MDP"]},
                    "database": BASE_CATALOGUEE,
                    "ingestAllDatabases": False,
                }
            },
            "sourceConfig": {
                "config": {
                    "type": "DatabaseMetadata",
                    "schemaFilterPattern": {"includes": [f"^{schema}$" for schema in SCHEMAS]},
                    "includeViews": True,
                    "includeTags": True,
                    "markDeletedTables": True,
                }
            },
        },
        "sink": {"type": "metadata-rest", "config": {}},
        "workflowConfig": config_serveur(jeton_bot),
    }


def workflow_dbt(jeton_bot: str) -> dict:
    """Workflow dbt : descriptions, tests et lineage lus dans `dbt/target`."""
    return {
        "source": {
            "type": "dbt",
            "serviceName": NOM_SERVICE,
            "sourceConfig": {
                "config": {
                    "type": "DBT",
                    "dbtConfigSource": {
                        "dbtConfigType": "local",
                        "dbtManifestFilePath": str(DOSSIER_DBT / "manifest.json"),
                        "dbtCatalogFilePath": str(DOSSIER_DBT / "catalog.json"),
                        "dbtRunResultsFilePath": str(DOSSIER_DBT / "run_results.json"),
                    },
                    "dbtUpdateDescriptions": True,
                    "dbtUpdateOwners": False,
                    "includeTags": True,
                    "dbtClassificationName": "dbt",
                    "databaseFilterPattern": {"includes": [f"^{BASE_CATALOGUEE}$"]},
                }
            },
        },
        "sink": {"type": "metadata-rest", "config": {}},
        "workflowConfig": config_serveur(jeton_bot),
    }


def mlflow_joignable() -> bool:
    """Indique si le serveur MLflow répond : le profil `ml` est optionnel (ADR 0024)."""
    try:
        return requests.get(f"{URL_MLFLOW}/health", timeout=5).ok
    except requests.RequestException:
        return False


def workflow_mlflow(jeton_bot: str) -> dict:
    """Workflow MLflow : modèles enregistrés, dernière version, hyperparamètres, métriques.

    Le serveur MLflow fait aussi registre et proxy d'artefacts : une seule URL suffit,
    le conteneur d'ingestion n'a besoin ni des clés S3 ni de la base `mlflow`.
    """
    return {
        "source": {
            "type": "mlflow",
            "serviceName": NOM_SERVICE_MLFLOW,
            "serviceConnection": {
                "config": {"type": "Mlflow", "trackingUri": URL_MLFLOW, "registryUri": URL_MLFLOW}
            },
            "sourceConfig": {"config": {"type": "MlModelMetadata", "markDeletedMlModels": True}},
        },
        "sink": {"type": "metadata-rest", "config": {}},
        "workflowConfig": config_serveur(jeton_bot),
    }


def executer_workflow(nom: str, configuration: dict) -> None:
    """Lance un workflow d'ingestion et échoue explicitement s'il a rencontré des erreurs."""
    # Import local : la bibliothèque n'existe que dans l'image ingestion-base.
    from metadata.workflow.metadata import MetadataWorkflow

    print(f">> Workflow {nom}…")
    workflow = MetadataWorkflow.create(configuration)
    workflow.execute()
    workflow.print_status()
    try:
        workflow.raise_from_status()
    except Exception as erreur:  # noqa: BLE001 : l'exception du moteur est opaque, on la traduit.
        raise RuntimeError(f"Le workflow {nom} a échoué : {erreur}") from erreur
    finally:
        workflow.stop()


def verifier_artefacts_dbt() -> None:
    """Vérifie la présence des fichiers dbt, sinon explique comment les produire.

    Raises:
        RuntimeError: si manifest.json ou catalog.json manque.
    """
    manquants = [nom for nom in ("manifest.json", "catalog.json") if not (DOSSIER_DBT / nom).exists()]
    if manquants:
        raise RuntimeError(
            f"Artefacts dbt absents dans {DOSSIER_DBT} : {', '.join(manquants)}. "
            "Lancez d'abord `make demo-donnees` (dbt build + docs generate)."
        )


def afficher_resume(jeton_admin: str) -> None:
    """Affiche tables cataloguées, descriptions héritées de dbt et nombre de liens de lineage."""
    entetes = {"Authorization": f"Bearer {jeton_admin}"}
    tables = requests.get(
        f"{URL_API}/v1/tables",
        params={"database": f"{NOM_SERVICE}.{BASE_CATALOGUEE}", "limit": 200, "fields": "tags"},
        headers=entetes,
        timeout=DELAI_HTTP,
    ).json()["data"]

    print(f"\n{len(tables)} tables/vues cataloguées dans {NOM_SERVICE}.{BASE_CATALOGUEE} :")
    nb_liens = 0
    for table in sorted(tables, key=lambda t: t["fullyQualifiedName"]):
        schema = table["databaseSchema"]["name"]
        description = "avec description" if table.get("description") else "  sans description"
        lineage = requests.get(
            f"{URL_API}/v1/lineage/table/name/{table['fullyQualifiedName']}",
            params={"upstreamDepth": 1, "downstreamDepth": 0},
            headers=entetes,
            timeout=DELAI_HTTP,
        ).json()
        amont = len(lineage.get("upstreamEdges", []))
        nb_liens += amont
        print(f"  {schema:<8} {table['name']:<40} {description}  amont : {amont}")
    print(f"\n{nb_liens} liens de lineage (modèle dbt -> table amont).")


def afficher_modeles(jeton_admin: str) -> None:
    """Affiche les modèles MLflow catalogués (nom, algorithme, nombre d'hyperparamètres)."""
    entetes = {"Authorization": f"Bearer {jeton_admin}"}
    reponse = requests.get(
        f"{URL_API}/v1/mlmodels",
        params={"service": NOM_SERVICE_MLFLOW, "limit": 100, "fields": "mlHyperParameters"},
        headers=entetes,
        timeout=DELAI_HTTP,
    )
    if not reponse.ok:
        print(f"Modèles ML illisibles ({reponse.status_code}) : {reponse.text[:200]}")
        return
    modeles = reponse.json()["data"]
    print(f"\n{len(modeles)} modèle(s) ML catalogué(s) dans {NOM_SERVICE_MLFLOW} :")
    for modele in sorted(modeles, key=lambda m: m["name"]):
        nb_params = len(modele.get("mlHyperParameters") or [])
        print(f"  {modele['name']:<30} {modele.get('algorithm', '?'):<32} {nb_params} hyperparamètres")


def declarer_compte_assistant(jeton_admin: str) -> None:
    """Crée, s'il manque, l'utilisateur OpenMetadata du compte de service de l'assistant (ADR 0020).

    OpenMetadata n'accepte un jeton Keycloak que si le `preferred_username` correspond à un
    utilisateur connu ; le compte de service ne se connecte jamais par l'interface, le self-signup
    ne joue donc pas. Utilisateur ordinaire (rôle DataConsumer par défaut) : lecture du catalogue.
    """
    entetes = {"Authorization": f"Bearer {jeton_admin}"}
    existant = requests.get(
        f"{URL_API}/v1/users/name/{COMPTE_ASSISTANT}", headers=entetes, timeout=DELAI_HTTP
    )
    if existant.status_code == 200:
        print(f">> Compte {COMPTE_ASSISTANT} déjà présent dans OpenMetadata.")
        return
    corps = {
        "name": COMPTE_ASSISTANT,
        "displayName": "Assistant terradata (lecture)",
        "email": f"{COMPTE_ASSISTANT}@{DOMAINE}",
        "description": "Compte de service de l'assistant : lecture du catalogue, sans connexion interactive.",
    }
    reponse = requests.post(f"{URL_API}/v1/users", json=corps, headers=entetes, timeout=DELAI_HTTP)
    if reponse.status_code not in (200, 201):
        raise RuntimeError(
            f"Création du compte {COMPTE_ASSISTANT} refusée ({reponse.status_code}) : {reponse.text[:200]}"
        )
    print(f">> Compte {COMPTE_ASSISTANT} créé dans OpenMetadata (lecture seule).")


def principal() -> int:
    """Point d'entrée : enchaîne les étapes et retourne le code de sortie."""
    try:
        attendre_serveur()
        verifier_artefacts_dbt()
        jeton_admin = jeton_admin_keycloak()
        declarer_compte_assistant(jeton_admin)
        jeton_bot = jeton_ingestion_bot(jeton_admin)
        executer_workflow("PostgreSQL (métadonnées)", workflow_postgresql(jeton_bot))
        executer_workflow("dbt (descriptions, tests, lineage)", workflow_dbt(jeton_bot))
        afficher_resume(jeton_admin)
        if mlflow_joignable():
            executer_workflow("MLflow (modèles enregistrés)", workflow_mlflow(jeton_bot))
            afficher_modeles(jeton_admin)
        else:
            print(f"\n>> MLflow absent sur {URL_MLFLOW} (profil ml arrêté) : modèles non catalogués.")
    except RuntimeError as erreur:
        print(f"ERREUR : {erreur}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(principal())
