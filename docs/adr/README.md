# Architecture Decision Records

Chaque décision structurante tient en une page : contexte, décision, raisons, conséquences.
La numérotation suit le plan du projet ; les numéros manquants sont des ADR à venir.

| N° | Titre | Statut |
|---|---|---|
| [0001](0001-compose-plutot-que-kubernetes.md) | Docker Compose plutôt que Kubernetes, k3s ou Swarm | accepté |
| [0002](0002-redpanda-et-usage-du-bus.md) | Redpanda plutôt que Kafka, et quand un bus est justifié | accepté |
| 0003 | dbt + DuckDB plutôt que Spark | à rédiger |
| 0004 | Polars plutôt que Dask ou pandas | à rédiger |
| 0005 | Prefect plutôt qu'Airflow ou Dagster | à rédiger |
| [0006](0006-rls-superset-alimentee-par-dbt.md) | RLS côté Superset alimentée par dbt | accepté |
| 0007 | PostgreSQL « tout-en-un » (TimescaleDB, PostGIS, pgvector) | à rédiger |
| [0008](0008-keycloak-identite.md) | Keycloak pour l'identité, oauth2-proxy devant les outils techniques | accepté |
| [0009](0009-ia-locale-cpu.md) | IA locale CPU (Ollama) plutôt qu'API externe | accepté |
| [0010](0010-loki-plutot-qu-elastic.md) | Loki + Alloy plutôt qu'Elastic pour les logs | accepté |
| [0011](0011-dbt-docs-et-marquez.md) | dbt docs + Marquez (OpenLineage) plutôt qu'OpenMetadata | accepté |
| [0012](0012-secrets-sops-age.md) | sops + age plutôt que Vault | accepté |
| [0013](0013-instance-postgresql-unique.md) | Une instance PostgreSQL unique, une base par service | accepté |
| [0014](0014-compose-include-par-service.md) | Un `compose.yml` par service, assemblés par `include` | accepté |
| [0015](0015-rustfs-plutot-que-minio.md) | RustFS plutôt que MinIO pour la zone brute S3 | accepté |
| [0016](0016-nifi-reporte.md) | NiFi reporté : Prefect + Polars couvrent l'ingestion | accepté |
| [0017](0017-agent-mcp-chainlit.md) | Assistant conversationnel : serveurs MCP + Chainlit | accepté |
| [0018](0018-openmetadata-profil-catalogue.md) | OpenMetadata en profil optionnel `catalogue`, complémentaire de Marquez | accepté |
| [0019](0019-agents-de-construction.md) | Agents de construction : contrat de données + gabarits, proposition relue par un humain | accepté |
| [0020](0020-assistant-augmente.md) | Assistant augmenté : serveurs MCP catalogue, observabilité et accès en lecture seule | accepté |
| [0021](0021-atelier-exploration.md) | Atelier d'exploration : JupyterLab en brouillon derrière SSO, rôle lecture seule, jamais en pipeline | accepté |
| 0022 | Déploiement sur trois VM | à rédiger |
| [0023](0023-rgpd-droits-des-personnes.md) | RGPD : droits d'accès et d'effacement par registre dbt, clé pivot et pseudonymisation — pas de base graphe | proposé |
| [0024](0024-mlflow-profil-ml.md) | Apprentissage automatique : MLflow en profil `ml`, entraînement et prédiction par flows Prefect, pas d'API d'inférence | accepté |
