"""Alimente le catalogue OpenMetadata : tables PostgreSQL puis artefacts dbt (ADR 0018).

Exécuté dans le conteneur one-shot `openmetadata-ingestion` (image `ingestion-base`,
qui embarque la bibliothèque `openmetadata-ingestion` et son moteur de workflow).
Aucun Airflow : les deux workflows sont lancés directement en Python.

Étapes :
1. attendre que le serveur réponde ;
2. sécuriser le compte `admin` (remplacer le mot de passe par défaut par celui du `.env`) ;
3. récupérer le jeton du compte technique `ingestion-bot` ;
4. cataloguer la base `analytic` (schémas brut, staging, marts) ;
5. importer manifest/catalog/run_results dbt : descriptions, tests, lineage modèle → modèle ;
6. afficher un résumé (tables, descriptions, lineage).

Exemple (depuis la racine du dépôt) :
    docker compose --profile core --profile catalogue run --rm openmetadata-ingestion
"""

from __future__ import annotations

import base64
import os
import sys
import time
from pathlib import Path

import requests

URL_API = os.environ.get("OPENMETADATA_URL", "http://openmetadata:8585/api")
MDP_ADMIN = os.environ["OPENMETADATA_ADMIN_MDP"]
MDP_PAR_DEFAUT = "admin"
# OpenMetadata crée le compte admin avec l'email admin@<AUTHORIZER_PRINCIPAL_DOMAIN>.
EMAIL_ADMIN = f"admin@{os.environ.get('DOMAINE', 'terradata.localhost')}"
NOM_SERVICE = "postgresql-terradata"
BASE_CATALOGUEE = "analytic"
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


def se_connecter(mot_de_passe: str) -> str | None:
    """Tente une connexion `admin` et retourne le jeton d'accès, ou None si refusée."""
    corps = {"email": EMAIL_ADMIN, "password": base64.b64encode(mot_de_passe.encode()).decode()}
    reponse = requests.post(f"{URL_API}/v1/users/login", json=corps, timeout=DELAI_HTTP)
    # 400 ou 401 selon la version : les deux signifient « identifiants refusés ».
    if reponse.status_code in (400, 401, 403):
        return None
    reponse.raise_for_status()
    return reponse.json()["accessToken"]


def securiser_admin() -> str:
    """Connecte `admin` avec le mot de passe du `.env`, en remplaçant celui par défaut si besoin.

    OpenMetadata crée `admin` / `admin` au premier démarrage : on le remplace
    immédiatement par `OPENMETADATA_ADMIN_MDP`, puis on se reconnecte.

    Returns:
        Jeton d'accès de l'administrateur.

    Raises:
        RuntimeError: si aucun des deux mots de passe n'est accepté.
    """
    jeton = se_connecter(MDP_ADMIN)
    if jeton:
        print(">> Compte admin : mot de passe du .env déjà en place.")
        return jeton

    jeton_defaut = se_connecter(MDP_PAR_DEFAUT)
    if not jeton_defaut:
        raise RuntimeError(
            "Connexion admin refusée avec le mot de passe du .env ET le mot de passe par défaut : "
            "OPENMETADATA_ADMIN_MDP a-t-il changé après le premier démarrage ?"
        )
    corps = {
        "username": "admin",
        "oldPassword": MDP_PAR_DEFAUT,
        "newPassword": MDP_ADMIN,
        "confirmPassword": MDP_ADMIN,
        "requestType": "SELF",
    }
    reponse = requests.put(
        f"{URL_API}/v1/users/changePassword",
        json=corps,
        headers={"Authorization": f"Bearer {jeton_defaut}"},
        timeout=DELAI_HTTP,
    )
    if not reponse.ok:
        raise RuntimeError(
            f"Changement du mot de passe admin refusé ({reponse.status_code}) : {reponse.text}"
        )
    print(">> Compte admin : mot de passe par défaut remplacé par celui du .env.")
    jeton = se_connecter(MDP_ADMIN)
    if not jeton:
        raise RuntimeError("Reconnexion admin impossible après le changement de mot de passe.")
    return jeton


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
    except Exception as erreur:  # noqa: BLE001 — l'exception du moteur est opaque, on la traduit.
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
        description = "✔ description" if table.get("description") else "  sans description"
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


def principal() -> int:
    """Point d'entrée : enchaîne les étapes et retourne le code de sortie."""
    try:
        attendre_serveur()
        verifier_artefacts_dbt()
        jeton_admin = securiser_admin()
        jeton_bot = jeton_ingestion_bot(jeton_admin)
        executer_workflow("PostgreSQL (métadonnées)", workflow_postgresql(jeton_bot))
        executer_workflow("dbt (descriptions, tests, lineage)", workflow_dbt(jeton_bot))
        afficher_resume(jeton_admin)
    except RuntimeError as erreur:
        print(f"ERREUR : {erreur}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(principal())
