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
| J9 — Agents de construction | Trois agents spécialisés (**ingestion**, **modélisation**, **restitution**) enchaînés par un chef de projet en Python ; le modèle inspecte la source et corrige un **contrat de données** (`contrat.yml`), le code (flow Prefect, `stg_`/`fct_` dbt + `schema.yml`, dashboard Superset avec RLS) est instancié depuis des gabarits puis validé à blanc (AST, sqlglot) ; sortie = **proposition** dans `propositions/<sujet>/` + `RAPPORT.md`, appliquée par un humain (`make construire-appliquer` : branche `agent/<sujet>`, prefect deploy, ingestion, dbt build, Superset) ; `/construire` dans Chainlit ; jeu d'évaluation 3 sources (`make construire-evaluer`) ; [ADR 0019](adr/0019-agents-de-construction.md) ; `make demo-construire` | ✅ |
| J10 — Déploiement 3 VM | Même code, deuxième cible : trois VM VirtualBox créées par Vagrant et configurées par Ansible (voir détail ci-dessous) ; Redpanda en cluster 3 nœuds ; exemple Terraform Proxmox non testé ; ADR 0020 ; `make vm-up`, `make vm-detruire` | à faire |

## Détail du jalon J9 — Agents de construction

> **Réalisé** : les écarts entre ce plan et l'implémentation (gabarits + contrat plutôt que
> code libre, branche git créée à l'application, sqlglot plutôt que `dbt parse`, pas de
> bouton « Appliquer » dans Chainlit) sont consignés dans l'[ADR 0019](adr/0019-agents-de-construction.md).

Objectif : passer d'un assistant qui **répond** (J7 : 13 outils de lecture, 1 action) à des
agents qui **produisent** un pipeline complet — flow d'ingestion, modèles dbt, dashboard — à
partir d'une simple description (« ingère les stations de qualité de l'air d'Hub'Eau et montre
la concentration moyenne par commune »). Le résultat est une **proposition** que l'humain
relit, jamais une exécution directe.

### Principes

| Principe | Traduction concrète |
|---|---|
| Humain dans la boucle | Les agents écrivent dans une branche `agent/<sujet>` du dépôt monté dans le conteneur, plus un rapport Markdown. Rien ne tourne (`prefect deploy`, `dbt run`, API Superset) tant que l'humain n'a pas lancé `make construire-appliquer`. |
| Un agent = un périmètre | Chaque agent n'a que **ses** outils d'écriture ; aucun ne voit le système de fichiers entier. Même liste blanche et annotations `readOnlyHint=false` que `lancer_deploiement` (ADR 0017). |
| Contrat de données explicite | Un fichier `contrat.yml` (source, schéma typé, clé, fréquence, licence) produit par l'agent ingestion, lu par l'agent dbt, lui-même produisant un `schema.yml` lu par l'agent Superset. Les agents ne se parlent **que** par ces fichiers. |
| Réutiliser, pas réinventer | Les agents instancient les patrons existants : `flows/ingestion/hydrometrie.py` comme gabarit de flow, `stg_*.sql` / `fct_*.sql` comme gabarits dbt, `scripts/superset_provisionner.py` comme bibliothèque de graphiques. |
| Mesurable | Un jeu d'évaluation de 3 sources open data (hors de celles déjà ingérées) ; critère de succès = `dbt build` vert + dashboard rendu + rapport cohérent. Score affiché par `make construire-evaluer`. |

### Étapes

| # | Étape | Touche l'existant ? | Validation |
|---|---|---|---|
| 1 | **Contrat de données** : schéma Pydantic `ContratDonnees` (source, colonnes typées, clé, grain temporel, territoire), sérialisé en `contrat.yml` ; tests unitaires | Non (nouveau module `assistant/construction/`) | pytest |
| 2 | **Outils d'écriture MCP** sous liste blanche : `ecrire_fichier_proposition` (uniquement sous `propositions/<sujet>/`), `creer_branche_proposition`, `valider_sql_dbt` (`dbt parse` + `dbt compile` à blanc), `valider_flow` (import Python + `prefect deployment build --dry`), `previsualiser_dashboard` (rendu JSON sans création) | `assistant/serveurs_mcp/` : nouveaux outils, aucun existant modifié | pytest sans modèle (comme J7) |
| 3 | **Agent ingestion** : URL ou description → inspection de la source (HEAD, échantillon, détection CSV/JSON/GeoJSON/API paginée) → `contrat.yml` + `flows/ingestion/<source>.py` sur le patron Polars → `brut` + Parquet S3 + enregistrement du déploiement | Non | flow généré pour les 3 sources d'évaluation passe `valider_flow` |
| 4 | **Agent modélisation** : `contrat.yml` → `stg_<source>.sql`, `fct_`/`dim_` adapté au grain, `schema.yml` avec tests génériques (`not_null`, `unique`, `accepted_values`, `relationships` vers `dim_commune` si un code INSEE est détecté) et descriptions en français | Non | `valider_sql_dbt` vert ; après application humaine, `dbt build` vert |
| 5 | **Agent restitution** : `schema.yml` + `contrat.yml` → dataset Superset, 3 graphiques (total, courbe si grain temporel, tableau ou carte si géo), dashboard, règle RLS si colonne territoire | Non | `previsualiser_dashboard` ; après application, dashboard visible pour `demo_perigueux` filtré |
| 6 | **Chef de projet** : agent d'orchestration qui enchaîne les trois, gère les reprises (un agent échoue → relance avec le message d'erreur, 3 essais max), produit `propositions/<sujet>/RAPPORT.md` (ce qui a été généré, tests prévus, ce qui reste à décider) | `assistant/agent.py` : généralisation de la boucle en classe réutilisable | parcours complet sur une source en CLI |
| 7 | **Application humaine** : `make construire SUJET="…"` (génère), `make construire-revoir` (affiche le diff et le rapport), `make construire-appliquer` (merge dans la branche courante, `prefect deploy`, `dbt build`, provisionnement Superset), `make construire-rejeter` | Makefile | parcours complet |
| 8 | **Modèle** : `qwen3:4b-instruct` suffit pour le chef de projet et la restitution ; la génération SQL/Python passe sur `qwen2.5-coder:7b` (≈ 5 Go, CPU acceptable) sélectionné par agent via `.env` ; option `MODELE_FOURNISSEUR=openai-compatible` pour une API externe **sans jamais envoyer de données**, seulement le contrat | `services/ollama/` : second modèle téléchargé au premier `make demo-construire` | comparaison des scores d'évaluation entre modèles, consignée dans l'ADR |
| 9 | **Évaluation** : `evaluation/sources.yml` (3 sources open data sans clé : qualité de l'air, stations de recharge IRVE, résultats d'élections par commune, à confirmer) ; `make construire-evaluer` rejoue les 3 et affiche un tableau (flow valide, dbt vert, dashboard rendu, durée, tokens) | Non | les 3 passent avec `qwen2.5-coder:7b` |
| 10 | Interface Chainlit : onglet « Construire » avec les étapes de chaque agent visibles et le bouton **Appliquer** réservé au groupe `administrateurs` ; ADR 0019 ; README (section « Construire un pipeline en une phrase ») ; module 20 bis du cours | `services/assistant/` | parcours navigateur, pytest, ruff, CI |

### Ce que le jalon ne fait pas

- Pas d'exécution autonome : aucun agent ne modifie PostgreSQL, Prefect ou Superset sans
  `make construire-appliquer` lancé par un humain. C'est une position assumée et documentée.
- Pas de sources authentifiées ni de scraping : open data avec licence explicite uniquement.
- Pas de fine-tuning : les gabarits et le contrat remplacent l'entraînement.
- Pas de garantie de qualité métier : l'agent produit des tests techniques, l'humain ajoute
  les règles métier.

### Prérequis

Profil `ia` fonctionnel (J6/J7), ≈ 5 Go de disque pour le second modèle, 16 Go de RAM Docker
(le profil `catalogue` doit être éteint pendant `make demo-construire`).

## Détail du jalon J10 — Déploiement 3 VM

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
| 7 | Doc `docs/deploiement.md` (schéma, prérequis, commandes, périmètre assumé : pas de durcissement OS, pare-feu, sauvegarde, HA), ADR 0020, Makefile, CI (`vagrant validate`, `ansible-lint`) | Non | revue |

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
