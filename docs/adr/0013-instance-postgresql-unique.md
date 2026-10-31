# ADR 0013 — Une instance PostgreSQL unique, une base par service

- **Statut** : accepté
- **Date** : 2026-10-30

## Contexte

Prefect, Superset, Keycloak, Marquez et NiFi Registry ont chacun besoin d'une base
PostgreSQL de métadonnées, en plus de la base analytique. Deux options : un conteneur
PostgreSQL par service (pratique courante des composes d'exemple) ou une seule instance
hébergeant plusieurs bases.

## Décision

Une instance unique (`timescale/timescaledb-ha`, qui embarque TimescaleDB, PostGIS et
pgvector), avec :

| Base | Rôles | Usage |
|---|---|---|
| `analytic` | `dbt` (propriétaire), `prefect_worker` (écriture brut/rag), `superset_ro` (lecture marts/rls) | données métier |
| `prefect`, `superset`, `keycloak`, `marquez`, `nifi_registry` | rôle homonyme, propriétaire exclusif | métadonnées |

Créée au premier démarrage par `services/postgresql/init/01_creer_bases.sh`.

## Raisons

- **Mémoire** : six conteneurs PostgreSQL = six fois ~300 Mo de base + six `shared_buffers`.
  Une instance à 2 Go bien réglée fait mieux.
- **Exploitation** : une sauvegarde, un exporter Prometheus, une montée de version.
- **Sécurité équivalente** : l'isolation vient des rôles et des droits (`REVOKE ALL ON
  DATABASE … FROM PUBLIC`), pas du conteneur. Aucun service ne peut lire la base d'un autre.

## Conséquences

- `wal_level=logical` est activé sur toute l'instance pour Debezium : léger surcoût de WAL
  accepté.
- Un incident PostgreSQL touche tous les services en même temps. En production multi-VM,
  l'instance devient primaire + réplique (voir trajectoire d'évolution).
- Les mots de passe sont injectés par variables d'environnement et passés à `psql` en
  variables (`-v`), jamais concaténés dans le SQL.
