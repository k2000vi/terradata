# Feuille de route

Chaque jalon laisse la plateforme dans un état démarrable et testé.

| Jalon | Contenu | État |
|---|---|---|
| J1 — Socle | Traefik, PostgreSQL (6 bases), Prefect, Superset, `make demo-light`, `make sante`, ADR 1/13/14, CI | ✅ |
| J2 — Données | Open data sans clé (geo.api.gouv.fr, BAN, Hub'Eau v2), flows d'ingestion Polars → `brut` avec cache et hypertable, dashboard Superset provisionné par API, `make demo-donnees` | ✅ |
| J3 — Transformation | dbt (`staging`, `marts` en étoile, `rls`), 57 tests, docs dbt publiées sur `docs.<domaine>`, flow `transformation-dbt`, RLS Superset par territoire (3 comptes), ADR 0006, `make demo-rls` | ✅ |
| J4 — Zone brute & flux | RustFS (zone brute S3 : Parquet partitionné, lu par DuckDB), Redpanda (SASL + ACL), Debezium CDC sur `operationnel.interventions`, Bytewax (fenêtre glissante, anomalies → Timescale + topic), simulateur IoT, ADR 0002/0015/0016, `make demo-lac`, `make demo-stream`, `make demo-cdc` | ✅ |
| J5 — Sécurité & gouvernance | Keycloak (realm importé, groupes `administrateurs`/`territoires`), oauth2-proxy devant Prefect, Redpanda Console, Debezium, dbt docs, Marquez et Traefik ; Superset en OIDC avec rôles mappés sur les groupes ; Marquez + OpenLineage (flows Prefect et `dbt-ol`) ; dbt-expectations ; sops/age ; ADR 0008/0011/0012 ; `make demo-sso`, `make demo-lineage`, `make secrets-*` | ✅ |
| J6 — Observabilité & IA | Prometheus (11 cibles, règles d'alerte), Alertmanager → ntfy, Loki + Alloy (logs de tous les conteneurs, secrets masqués), Grafana en OIDC (4 tableaux de bord provisionnés) ; Ollama CPU (ge-m3, qwen3:4b-instruct), RAG pgvector sur la documentation, flow diagnostic-incident déclenché à l'échec d'un flow (artefact + alerte) ; ADR 0009/0010 ; make demo-observabilite, make demo-ia, make demo-incident | ✅ |
| J7 — Agent conversationnel MCP | Quatre serveurs MCP maison (PostgreSQL lecture seule, dbt, Prefect, Superset ; 14 outils) montés dans un seul service `mcp` ; boucle d'agent testable sans modèle (Ollama qwen3:4b-instruct, appel d'outils natif) ; interface Chainlit en OIDC Keycloak (groupes `administrateurs`/`territoires`), étapes d'outils visibles, confirmation obligatoire pour la seule action (`lancer_deploiement`, liste blanche) ; CLI `python -m assistant.cli` ; ADR 0017 ; make demo-assistant | ✅ |
| J8 — Catalogue (optionnel) | OpenMetadata 2.0 + OpenSearch en profil `catalogue` (≈ 3,5 Go, désactivé par défaut) ; base `openmetadata` sur l'instance PostgreSQL partagée ; ingestion **sans Airflow** (conteneur one-shot : PostgreSQL puis artefacts dbt → descriptions, tests, lineage) ; UI derrière le SSO ; Marquez conservé pour le lineage d'exécution ([ADR 0018](adr/0018-openmetadata-profil-catalogue.md)) ; `make demo-catalogue` | ✅ |
| J9 — Évolution | Rôles Ansible, exemple Terraform Proxmox, trajectoire 3 VM ; NiFi si un besoin le justifie ([ADR 0016](adr/0016-nifi-reporte.md)) | à faire |
