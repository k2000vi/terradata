# Architecture Decision Records (ADR)

Chaque décision structurante de la plateforme est documentée dans une fiche dédiée : contexte, choix retenu, critères de comparaison et conséquences opérationnelles. La numérotation suit l'ordre chronologique des sujets étudiés.

| N° | Titre | Statut |
|---|---|---|
| [0001](0001-compose-plutot-que-kubernetes.md) | Docker Compose plutôt que Kubernetes, k3s ou Swarm | accepté |
| [0002](0002-redpanda-et-usage-du-bus.md) | Redpanda plutôt que Kafka, et périmètre d'usage du bus | accepté |
| [0003](0003-couches-brut-staging-marts.md) | Structuration en couches (`brut`, `staging`, `marts`) avec dbt et lecture du lac via DuckDB | accepté |
| [0004](0004-polars-et-adbc.md) | Polars et ADBC plutôt que pandas ou Dask pour l'ingestion | accepté |
| [0005](0005-prefect-orchestration.md) | Prefect 3 plutôt qu'Airflow ou Dagster pour l'orchestration | accepté |
| [0006](0006-rls-superset-alimentee-par-dbt.md) | RLS côté Superset alimentée par dbt | accepté |
| [0007](0007-postgresql-postgis-timescaledb-pgvector.md) | Extensions PostGIS, TimescaleDB et pgvector dans PostgreSQL | accepté |
| [0008](0008-keycloak-identite.md) | Keycloak pour l'identité, oauth2-proxy devant les outils techniques | accepté |
| [0009](0009-ia-locale-cpu.md) | IA locale sur CPU (Ollama) plutôt qu'API externe | accepté |
| [0010](0010-loki-plutot-qu-elastic.md) | Loki et Alloy plutôt qu'Elasticsearch pour les logs | accepté |
| [0011](0011-dbt-docs-et-marquez.md) | dbt docs et Marquez (OpenLineage) pour la documentation et le lignage | accepté |
| [0012](0012-secrets-sops-age.md) | sops et age plutôt que Vault pour le partage des secrets | accepté |
| [0013](0013-instance-postgresql-unique.md) | Une instance PostgreSQL unique, une base dédiée par service | accepté |
| [0014](0014-compose-include-par-service.md) | Un fichier `compose.yml` par service, assemblés par `include` | accepté |
| [0015](0015-rustfs-plutot-que-minio.md) | RustFS plutôt que MinIO pour la zone brute S3 | accepté |
| [0016](0016-nifi-reporte.md) | Report d'Apache NiFi au profit de Prefect et Polars | accepté |
| [0017](0017-agent-mcp-chainlit.md) | Assistant conversationnel : serveurs MCP internes et Chainlit | accepté |
| [0018](0018-openmetadata-profil-catalogue.md) | OpenMetadata en profil optionnel `catalogue`, en complément de Marquez | accepté |
| [0019](0019-agents-de-construction.md) | Agents de construction : contrat de données, gabarits et validation humaine | accepté |
| [0020](0020-assistant-augmente.md) | Assistant augmenté : serveurs MCP catalogue, observabilité et accès en lecture seule | accepté |
| [0021](0021-atelier-exploration.md) | Atelier d'exploration : JupyterLab derrière SSO en lecture seule | accepté |
| [0023](0023-rgpd-droits-des-personnes.md) | RGPD : droits d'accès et d'effacement par registre dbt, clé pivot et pseudonymisation | proposé |
| [0024](0024-mlflow-profil-ml.md) | Apprentissage automatique : MLflow en profil `ml`, entraînement et prédiction via Prefect | accepté |
