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
| J8 — Catalogue (optionnel) | OpenMetadata en profil `catalogue`, alimenté par les mêmes événements OpenLineage et par dbt, en remplacement de Marquez quand il est activé ([ADR 0011](adr/0011-dbt-docs-et-marquez.md)) ; conditionné à la RAM disponible | à étudier |
| J9 — Évolution | Rôles Ansible, exemple Terraform Proxmox, trajectoire 3 VM ; NiFi si un besoin le justifie ([ADR 0016](adr/0016-nifi-reporte.md)) | à faire |
