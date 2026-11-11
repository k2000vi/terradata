#!/bin/bash
# ------------------------------------------------------------------------------
# Création des bases et utilisateurs de terradata (exécuté une seule fois, au
# premier démarrage du volume, par l'entrypoint officiel PostgreSQL).
#
# Principe du moindre privilège : chaque service possède sa base ; la base
# `analytic` a quatre rôles (propriétaire dbt, écriture prefect_worker,
# lecture seule superset_ro et atelier).
# ------------------------------------------------------------------------------
set -euo pipefail

# Les mots de passe passent par des variables psql (-v) : jamais concaténés
# dans la requête, donc aucun risque d'injection ni de problème de quotes.
psql_super() {
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres "$@"
}

creer_role() {
  local nom="$1" mdp="$2"
  psql_super -v nom="$nom" -v mdp="$mdp" <<'SQL'
    SELECT format('CREATE ROLE %I LOGIN PASSWORD %L', :'nom', :'mdp') \gexec
SQL
}

creer_base_dediee() {
  local base="$1" proprietaire="$2"
  psql_super -v base="$base" -v proprio="$proprietaire" <<'SQL'
    SELECT format('CREATE DATABASE %I OWNER %I ENCODING UTF8', :'base', :'proprio') \gexec
    SELECT format('REVOKE ALL ON DATABASE %I FROM PUBLIC', :'base') \gexec
    -- L'exporter Prometheus découvre toutes les bases : il doit pouvoir s'y connecter.
    SELECT format('GRANT CONNECT ON DATABASE %I TO exporter', :'base') \gexec
SQL
}

echo ">> Rôles des services"
# L'exporter Prometheus lit les vues statistiques : pg_monitor suffit.
# Créé en premier : chaque base dédiée lui accorde CONNECT à sa création.
creer_role exporter        "$PG_MDP_EXPORTER"
psql_super -c 'GRANT pg_monitor TO exporter'

creer_role dbt             "$PG_MDP_DBT"
creer_role prefect_worker  "$PG_MDP_PREFECT_WORKER"
creer_role superset_ro     "$PG_MDP_SUPERSET_RO"
creer_role prefect         "$PG_MDP_PREFECT"
creer_role superset        "$PG_MDP_SUPERSET"
creer_role keycloak        "$PG_MDP_KEYCLOAK"
creer_role marquez         "$PG_MDP_MARQUEZ"
creer_role nifi_registry   "$PG_MDP_NIFI_REGISTRY"
creer_role streaming       "$PG_MDP_STREAMING"
creer_role grafana         "$PG_MDP_GRAFANA"
creer_role assistant       "$PG_MDP_ASSISTANT"
# Catalogue OpenMetadata (profil catalogue, ADR 0018) : base de métadonnées
# `openmetadata` + rôle `catalogue` qui lit le schéma des tables de analytic.
creer_role openmetadata    "$PG_MDP_OPENMETADATA"
creer_role catalogue       "$PG_MDP_CATALOGUE"
# Atelier JupyterLab (profil atelier, ADR 0021) : lecture seule, jamais d'écriture.
creer_role atelier         "$PG_MDP_ATELIER"
# MLflow (profil ml, ADR 0024) : base de suivi des entraînements et du registre.
creer_role mlflow          "$PG_MDP_MLFLOW"

# Debezium lit le WAL : il lui faut l'attribut REPLICATION (pas superuser).
creer_role debezium        "$PG_MDP_DEBEZIUM"
psql_super -c 'ALTER ROLE debezium REPLICATION'

echo ">> Bases de métadonnées (une par service)"
creer_base_dediee prefect        prefect
creer_base_dediee superset       superset
creer_base_dediee keycloak       keycloak
creer_base_dediee marquez        marquez
creer_base_dediee nifi_registry  nifi_registry
creer_base_dediee grafana        grafana
creer_base_dediee openmetadata   openmetadata
creer_base_dediee mlflow         mlflow

# Grafana lit les tables Prefect (dashboards « Prefect & dbt ») en lecture seule.
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname prefect <<'SQL'
    GRANT CONNECT ON DATABASE prefect TO grafana;
    GRANT USAGE ON SCHEMA public TO grafana;
    ALTER DEFAULT PRIVILEGES FOR ROLE prefect IN SCHEMA public
        GRANT SELECT ON TABLES TO grafana;
SQL

echo ">> Base analytique"
creer_base_dediee analytic dbt

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname analytic <<'SQL'
    CREATE EXTENSION IF NOT EXISTS timescaledb;
    CREATE EXTENSION IF NOT EXISTS postgis;
    CREATE EXTENSION IF NOT EXISTS vector;

    -- Couches de données (ADR 0003) : brut -> staging -> marts ; rls et rag à part.
    CREATE SCHEMA brut    AUTHORIZATION dbt;
    CREATE SCHEMA staging AUTHORIZATION dbt;
    CREATE SCHEMA marts   AUTHORIZATION dbt;
    CREATE SCHEMA rls     AUTHORIZATION dbt;
    CREATE SCHEMA rag     AUTHORIZATION dbt;

    GRANT CONNECT ON DATABASE analytic TO prefect_worker, superset_ro, streaming, debezium, grafana, assistant, catalogue, atelier;

    -- atelier (JupyterLab, ADR 0021) : SELECT sur toutes les couches, y compris les
    -- embeddings rag ; aucun CREATE, donc impossible d'y laisser une table de brouillon.
    GRANT USAGE ON SCHEMA brut, staging, marts, rls, rag TO atelier;
    ALTER DEFAULT PRIVILEGES FOR ROLE dbt IN SCHEMA staging, marts, rls
        GRANT SELECT ON TABLES TO atelier;
    ALTER DEFAULT PRIVILEGES FOR ROLE prefect_worker IN SCHEMA brut, rag
        GRANT SELECT ON TABLES TO atelier;
    ALTER DEFAULT PRIVILEGES FOR ROLE streaming IN SCHEMA brut
        GRANT SELECT ON TABLES TO atelier;

    -- catalogue (OpenMetadata) lit les métadonnées des couches dbt et de rls ; SELECT
    -- sur les tables pour que le profilage reste possible si on l'active.
    GRANT USAGE ON SCHEMA brut, staging, marts, rls TO catalogue;
    ALTER DEFAULT PRIVILEGES FOR ROLE dbt IN SCHEMA staging, marts, rls
        GRANT SELECT ON TABLES TO catalogue;
    ALTER DEFAULT PRIVILEGES FOR ROLE prefect_worker IN SCHEMA brut
        GRANT SELECT ON TABLES TO catalogue;

    -- grafana (dashboards métier) et assistant (serveur MCP, ADR 0017) lisent les marts.
    GRANT USAGE ON SCHEMA marts TO grafana, assistant;
    ALTER DEFAULT PRIVILEGES FOR ROLE dbt IN SCHEMA marts
        GRANT SELECT ON TABLES TO grafana, assistant;

    -- prefect_worker charge les données brutes et les embeddings.
    GRANT USAGE, CREATE ON SCHEMA brut, rag TO prefect_worker;
    GRANT USAGE ON SCHEMA staging, marts TO prefect_worker;
    ALTER DEFAULT PRIVILEGES FOR ROLE dbt IN SCHEMA staging, marts
        GRANT SELECT ON TABLES TO prefect_worker;

    -- streaming (Bytewax, simulateur) lit les observations et écrit les
    -- mesures temps réel et les anomalies dans brut.
    GRANT USAGE, CREATE ON SCHEMA brut TO streaming;
    ALTER DEFAULT PRIVILEGES FOR ROLE streaming IN SCHEMA brut
        GRANT SELECT ON TABLES TO dbt, prefect_worker, superset_ro;

    -- superset_ro lit les marts et les périmètres RLS ; `brut` est ouvert en
    -- lecture pour l'exploration SQL Lab (les dashboards finaux pointent marts).
    GRANT USAGE ON SCHEMA marts, rls, brut TO superset_ro;
    ALTER DEFAULT PRIVILEGES FOR ROLE dbt IN SCHEMA marts, rls
        GRANT SELECT ON TABLES TO superset_ro;
    ALTER DEFAULT PRIVILEGES FOR ROLE prefect_worker IN SCHEMA brut
        GRANT SELECT ON TABLES TO dbt, superset_ro, streaming;

    -- Schéma `operationnel` : simule la base d'une application métier dont
    -- les changements sont capturés par Debezium (CDC). La table doit exister
    -- avant la publication, d'où sa création ici.
    CREATE SCHEMA operationnel AUTHORIZATION prefect_worker;
    CREATE TABLE operationnel.interventions (
        id              bigserial PRIMARY KEY,
        code_insee      text        NOT NULL,
        type            text        NOT NULL,
        statut          text        NOT NULL DEFAULT 'planifiee',
        description     text,
        cout_estime_eur numeric(10, 2),
        cree_le         timestamptz NOT NULL DEFAULT now(),
        modifie_le      timestamptz NOT NULL DEFAULT now()
    );
    ALTER TABLE operationnel.interventions OWNER TO prefect_worker;
    -- REPLICA IDENTITY FULL : les événements UPDATE/DELETE contiennent la
    -- ligne complète « avant », pas seulement la clé primaire.
    ALTER TABLE operationnel.interventions REPLICA IDENTITY FULL;
    CREATE PUBLICATION debezium_interventions FOR TABLE operationnel.interventions;

    GRANT USAGE ON SCHEMA operationnel TO debezium;
    GRANT SELECT ON operationnel.interventions TO debezium;
SQL

echo ">> Initialisation terminée"
