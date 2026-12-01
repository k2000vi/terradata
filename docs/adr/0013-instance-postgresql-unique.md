# ADR 0013 : Une instance PostgreSQL unique, une base dédiée par service

- **Statut** : accepté
- **Date** : 2026-10-30

## Contexte

Outre la base analytique métier, plusieurs briques de la plateforme requièrent une base PostgreSQL pour leurs propres métadonnées : Prefect, Superset, Keycloak, Marquez, Grafana, OpenMetadata et MLflow (ainsi que NiFi Registry en réserve). Déployer un conteneur PostgreSQL distinct par outil, comme le proposent souvent les fichiers Compose fournis par chaque éditeur, multiplie inutilement la consommation mémoire et les tâches d'administration.

## Décision

Une seule instance PostgreSQL 16 (`timescale/timescaledb-ha`, voir [ADR 0007](0007-postgresql-postgis-timescaledb-pgvector.md)) héberge toutes les bases, initialisées au premier démarrage du volume par `services/postgresql/init/01_creer_bases.sh` :

| Base | Rôles autorisés | Usage |
|---|---|---|
| `analytic` | `dbt` (propriétaire `staging`/`marts`/`rls`), `prefect_worker` (écriture `brut`/`rag`/`operationnel`), `streaming` (écriture `brut`), `debezium` (`REPLICATION` + lecture `operationnel`), et rôles en lecture seule stricte (`superset_ro`, `grafana`, `assistant`, `catalogue`, `atelier`) | Données métier, séries temporelles, géométries et vecteurs RAG |
| `prefect`, `superset`, `keycloak`, `marquez`, `grafana`, `openmetadata`, `mlflow`, `nifi_registry` | Rôle homonyme propriétaire exclusif (+ `exporter` avec `pg_monitor`, et lecture de `prefect` accordée à `grafana`) | Métadonnées applicatives isolées |

## Raisons

- **Sobriété mémoire** : mutualiser le cache mémoire (`shared_buffers=512MB`, limite conteneur à 2 Go) consomme nettement moins de RAM que huit instances PostgreSQL séparées.
- **Exploitation unifiée** : un seul point de sauvegarde logique, un seul `postgres-exporter` pour Prometheus et une seule version moteur à maintenir.
- **Cloisonnement effectif** : chaque création de base révoque immédiatement les droits par défaut (`REVOKE ALL ON DATABASE ... FROM PUBLIC`), empêchant un service de lire ou d'altérer les métadonnées d'un autre.

## Conséquences

- Le paramètre `wal_level=logical` est activé dès l'initialisation sur l'instance afin de permettre la capture CDC par Debezium sans redémarrage.
- Une indisponibilité du conteneur PostgreSQL impacte l'ensemble de la pile ; dans un déploiement de production sur plusieurs machines, cette instance a vocation à être doublée d'une réplique.
- Dans `01_creer_bases.sh`, tous les mots de passe sont passés à `psql` via l'option `-v` et formatés avec `%I` / `%L` (`\gexec`), évitant toute interpolation directe de chaînes dans le SQL.
