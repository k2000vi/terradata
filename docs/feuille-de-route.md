# Feuille de route

Chaque jalon laisse la plateforme dans un état démarrable et testé.

| Jalon | Contenu | État |
|---|---|---|
| J1 — Socle | Traefik, PostgreSQL (6 bases), Prefect, Superset, `make demo-light`, `make sante`, ADR 1/13/14, CI | ✅ |
| J2 ? Donn?es | Open data sans cl? (geo.api.gouv.fr, BAN, Hub'Eau v2), flows d'ingestion Polars ? `brut` avec cache et hypertable, dashboard Superset provisionn? par API, `make demo-donnees` | ? |
| J3 — Transformation | dbt (`staging`, `marts`), tests, `dbt docs`, RLS Superset alimentée par dbt | à faire |
| J4 — Ingestion & flux | NiFi, MinIO (zone brute Parquet), Redpanda, Debezium CDC, Bytewax | à faire |
| J5 — Sécurité & gouvernance | Keycloak (SSO Superset/Prefect/Traefik), sops/age, Marquez (lineage), dbt-expectations | à faire |
| J6 — Observabilité & IA | Prometheus, Grafana, Loki, Alloy, alertes ; Ollama + RAG sur la documentation ; flow de diagnostic | à faire |
| J7 — Évolution | Rôles Ansible, exemple Terraform Proxmox, trajectoire 3 VM | à faire |
