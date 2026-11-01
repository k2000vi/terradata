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
| J9 — Déploiement 3 VM | Même code, deuxième cible : trois VM VirtualBox créées par Vagrant et configurées par Ansible (voir détail ci-dessous) ; Redpanda en cluster 3 nœuds ; exemple Terraform Proxmox non testé ; ADR 0019 ; `make vm-up`, `make vm-detruire` | à faire |

## Détail du jalon J9

Objectif : prouver que la plateforme n'est pas liée au poste de développement. Le dépôt reste
unique ; `make demo` sur Docker Desktop continue de fonctionner à l'identique.

### Étapes

| # | Étape | Touche l'existant ? | Validation |
|---|---|---|---|
| 1 | Rendre la stack répartissable : les noms de conteneurs utilisés entre services (`postgresql`, `keycloak`, `minio`, `redpanda`…) deviennent des variables `.env` avec la valeur actuelle par défaut (`${PG_HOTE:-postgresql}`) | Oui, sans changement de comportement | `make demo` + `verifier_sante.py` sur tous les profils + pytest, avant commit |
| 2 | `deploiement/Vagrantfile` : trois VM Ubuntu 22.04 (box déjà présente), réseau host-only `192.168.56.0/24`, IP fixes, ~6 Go chacune | Non | `vagrant validate`, `vagrant up` |
| 3 | `deploiement/ansible/` : rôles `docker` (installation), `terradata` (clone, `.env` propre à chaque VM avec les IP voisines, domaine `terradata.local`), `demarrer` (profils de la VM, puis `verifier_sante.py`) | Non | `ansible-lint`, exécution réelle via Vagrant |
| 4 | Redpanda en cluster : un broker par VM, facteur de réplication 3 ; Debezium et Bytewax pointent vers les trois | `services/redpanda/compose.yml` (variables de seed) | arrêt d'une VM pendant `make demo-stream` : le flux continue |
| 5 | Accès depuis le poste : ligne `hosts` pour `*.terradata.local` → VM 1 (ou `curl -H Host:`), SSO Keycloak, Superset, Grafana | Non | parcours navigateur |
| 6 | `deploiement/terraform-proxmox/` : exemple documenté **non testé** (pas d'hyperviseur disponible) | Non | `terraform validate` |
| 7 | Doc `docs/deploiement.md` (schéma, prérequis, commandes, périmètre assumé : pas de durcissement OS, pare-feu, sauvegarde, HA), ADR 0019, Makefile, CI (`vagrant validate`, `ansible-lint`) | Non | revue |

### Répartition cible

| VM | IP | Rôle | Services |
|---|---|---|---|
| `terradata-1` | 192.168.56.11 | données + exposition | PostgreSQL, MinIO, Traefik, Keycloak, oauth2-proxy, Superset, Redpanda broker 1 |
| `terradata-2` | 192.168.56.12 | traitement | Prefect, dbt docs, Marquez, Debezium, Bytewax, MCP, Chainlit, Redpanda broker 2 |
| `terradata-3` | 192.168.56.13 | observabilité + catalogue | Prometheus, Alertmanager, Loki, Alloy, Grafana, OpenMetadata, OpenSearch, Redpanda broker 3 |

Ollama (profil `ia`) reste sur le poste ou sur la VM 2 selon la RAM disponible ; il est optionnel.

### Prérequis poste

VirtualBox ≥ 7.1 et Vagrant ≥ 2.4 (aucun droit administrateur requis), 20 Go de RAM libres,
30 Go de disque. Docker Desktop peut rester démarré : les VM ont leur propre Docker, leurs
propres volumes et leur propre domaine, sans interaction avec la stack locale.

### Hors périmètre

NiFi reste reporté ([ADR 0016](adr/0016-nifi-reporte.md)). Le durcissement système, le
réseau et la sauvegarde relèvent d'une équipe infrastructure et ne sont que documentés.
