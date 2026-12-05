# Feuille de route et jalons de construction

La plateforme a été construite par incréments fonctionnels autonomes : chaque jalon ajoute une capacité complète, vérifiable localement par une cible `make` et couverte par des tests automatisés.

## Vue d'ensemble des jalons livrés

| Jalon | Périmètre | Contenu principal | Statut |
|---|---|---|---|
| J1 | Socle | Traefik, PostgreSQL 16 (instance unique multi-bases), Prefect 3, Superset, `make demo-light`, `make sante`, CI GitHub Actions ([ADR 0001](adr/0001-compose-plutot-que-kubernetes.md), [0013](adr/0013-instance-postgresql-unique.md), [0014](adr/0014-compose-include-par-service.md)) | Livré |
| J2 | Ingestion open data | Sources publiques sans clé (`geo.api.gouv.fr`, Base Adresse Nationale, Hub'Eau hydrométrie v2), flows Prefect + Polars vers `brut` avec cache local et hypertable TimescaleDB, provisionnement Superset par API, `make demo-donnees` ([ADR 0004](adr/0004-polars-et-adbc.md), [0005](adr/0005-prefect-orchestration.md), [0007](adr/0007-postgresql-postgis-timescaledb-pgvector.md)) | Livré |
| J3 | Transformation et RLS | Projet dbt (`staging`, `marts` en étoile, `rls`), tests de qualité, publication statique `dbt docs`, flow `transformation-dbt`, sécurité au niveau ligne (RLS) Superset par territoire, `make demo-rls` ([ADR 0003](adr/0003-couches-brut-staging-marts.md), [0006](adr/0006-rls-superset-alimentee-par-dbt.md)) | Livré |
| J4 | Zone brute S3 et temps réel | RustFS (archivage Parquet partitionné, requêtable via DuckDB), Redpanda (SASL + ACL), CDC Debezium sur `operationnel.interventions`, traitement de flux Bytewax (fenêtres glissantes et anomalies), simulateur IoT, `make demo-lac`, `make demo-stream`, `make demo-cdc` ([ADR 0002](adr/0002-redpanda-et-usage-du-bus.md), [0015](adr/0015-rustfs-plutot-que-minio.md), [0016](adr/0016-nifi-reporte.md)) | Livré |
| J5 | Sécurité et gouvernance | Keycloak OIDC (realm versionné, groupes `administrateurs` et `territoires`), `oauth2-proxy` devant les interfaces techniques, lineage d'exécution Marquez + OpenLineage (`dbt-ol` et flows), tests `dbt-expectations`, chiffrement `.env` via `sops` + `age`, `make demo-sso`, `make demo-lineage`, `make secrets-*` ([ADR 0008](adr/0008-keycloak-identite.md), [0011](adr/0011-dbt-docs-et-marquez.md), [0012](adr/0012-secrets-sops-age.md)) | Livré |
| J6 | Observabilité et RAG | Prometheus (11 cibles et règles d'alerte), Alertmanager et notifications `ntfy`, collecte et masquage des logs par Alloy vers Loki, tableaux de bord Grafana en OIDC ; Ollama sur CPU (`bge-m3`, `qwen3:4b-instruct`), indexation RAG `pgvector` de la documentation, diagnostic automatique d'échec Prefect, `make demo-observabilite`, `make demo-ia`, `make demo-incident` ([ADR 0009](adr/0009-ia-locale-cpu.md), [0010](adr/0010-loki-plutot-qu-elastic.md)) | Livré |
| J7 | Assistant MCP | Serveurs MCP internes (PostgreSQL lecture seule, dbt, Prefect, Superset) regroupés dans le service `mcp`, boucle d'agent légère testable hors modèle, interface Chainlit protégée par Keycloak OIDC, confirmation explicite sur l'unique action autorisée (`lancer_deploiement`), CLI `assistant.cli`, `make demo-assistant` ([ADR 0017](adr/0017-agent-mcp-chainlit.md)) | Livré |
| J8 | Catalogue de données | OpenMetadata 2.0 + OpenSearch en profil optionnel `catalogue`, authentification OIDC Keycloak native, ingestion one-shot sans Airflow (schémas PostgreSQL puis artefacts dbt), complémentarité avec Marquez, `make demo-catalogue` ([ADR 0018](adr/0018-openmetadata-profil-catalogue.md)) | Livré |
| J9 | Agents de construction | Génération assistée d'un pipeline complet (contrat YAML, flow Prefect, modèles et tests dbt, dashboard Superset avec RLS) dans `propositions/<sujet>/`, validation statique à blanc (AST Python, `sqlglot`), revue et application manuelle par `make construire-appliquer`, banc d'évaluation sur 3 sources, `make demo-construire` ([ADR 0019](adr/0019-agents-de-construction.md)) | Livré |
| J10 | Analyse d'impact et d'incident | Serveurs MCP de lecture supplémentaires (`catalogue`, `observabilite`, `acces`), compte de service Keycloak dédié (`view-users`), parcours déterministes `make demo-impact` et `make demo-incident DIAGNOSTIC=1`, détection des tables existantes lors de l'inspection d'une source ([ADR 0020](adr/0020-assistant-augmente.md)) | Livré |
| J11 | Atelier d'exploration | JupyterLab en profil `atelier` derrière `oauth2-proxy`, rôle PostgreSQL `atelier` en lecture seule, accès DuckDB/S3 et Ollama, nettoyage automatique des sorties via filtre Git `nbstripout`, 3 carnets d'exploitation exécutés en CI, `make atelier` ([ADR 0021](adr/0021-atelier-exploration.md)) | Livré |
| J12 | Apprentissage automatique | MLflow en profil `ml` (base dédiée et proxy d'artefacts S3), flows Prefect `entrainer-debit` et `predire-debit` avec promotion conditionnelle par alias `production`, exposition dbt `marts.prevision_debit_journalier`, suivi de dérive dans Grafana, serveur MCP `modeles` en lecture seule, `make ml` ([ADR 0024](adr/0024-mlflow-profil-ml.md)) | Livré |

---

## Détail des briques avancées (J9 à J12)

### J9 : Agents de construction de pipelines ([ADR 0019](adr/0019-agents-de-construction.md))

Cette brique permet d'amorcer l'intégration d'une nouvelle source open data tabulaire à partir de son URL et d'une courte description, tout en gardant la validation et le déploiement sous contrôle humain.

- **Séparation contrat / code** : un modèle local de 4 milliards de paramètres est peu fiable pour écrire directement plusieurs fichiers Python et SQL cohérents. L'outil `inspecter_source` télécharge un échantillon, infère les types et prépare une ébauche que le modèle affine sous forme d'un contrat typé (`contrat.yml`, validé par Pydantic). Les fichiers finaux (flow Prefect, modèles `stg_` et `fct_`/`dim_` dbt, `schema.yml` et spécification Superset) sont ensuite générés à partir de gabarits déterministes.
- **Orchestration et contrôles statiques** : un coordinateur en Python (`assistant/construction/chef_de_projet.py`) enchaîne trois agents spécialisés (`ingestion`, `modelisation`, `restitution`), valide chaque fichier produit sans l'exécuter (analyse AST sur liste blanche d'imports pour Python, parsing PostgreSQL via `sqlglot` pour le SQL dbt, cohérence des colonnes du dashboard) et rédige `propositions/<sujet>/RAPPORT.md`.
- **Confinement et application explicite** : le conteneur `mcp` n'écrit que dans le volume isolé `propositions/<sujet>/` et n'a accès ni à Git ni au démon Docker. L'opérateur relit la proposition sur l'hôte (`make construire-revoir`), puis choisit de l'appliquer (`make construire-appliquer`, qui crée la branche `agent/<sujet>`, déploie le flow, lance l'ingestion, exécute `dbt build` et provisionne le dashboard Superset) ou de la supprimer (`make construire-rejeter`). Depuis Chainlit, la commande `/construire` génère la proposition et affiche les commandes d'application aux administrateurs.
- **Banc d'évaluation** : `make construire-evaluer` rejoue les trois sources définies dans `evaluation/sources.yml` avec et sans modèle afin de vérifier la non-régression des gabarits et des prompts.

### J10 : Analyse d'impact et diagnostic d'incident ([ADR 0020](adr/0020-assistant-augmente.md))

Trois serveurs MCP en lecture seule complètent l'assistant pour croiser le lignage, la supervision et les droits d'accès :

- **`catalogue`** : recherche de tables, lecture des fiches descriptives et du glossaire dans OpenMetadata (avec repli automatique sur Marquez lorsque le profil `catalogue` est arrêté), ainsi que lignage amont et aval sur trois niveaux.
- **`observabilite`** : récupération des alertes actives dans Alertmanager, de l'état des cibles Prometheus, de résumés de métriques PromQL (min, max, dernière valeur) et des dernières lignes de logs dans Loki (déjà masquées par Alloy).
- **`acces`** : interrogation de Keycloak via un compte de service restreint au rôle `view-users` (groupes et identifiants uniquement, sans exposition des adresses e-mail) croisée avec `superset__dashboards_utilisant` et la table de correspondance des rôles pour déterminer quels profils consultent une table donnée.

Deux parcours déterministes (`assistant/impact.py` et `assistant/incident.py`, exposés par `make demo-impact` et `make demo-incident DIAGNOSTIC=1`) exécutent ces enchaînements sans modèle et donnent une référence face aux réponses formulées dans Chainlit. En complément, `inspecter_source` vérifie dans PostgreSQL et Marquez si un jeu de données du même nom existe déjà avant toute nouvelle proposition.

### J11 : Atelier d'exploration JupyterLab ([ADR 0021](adr/0021-atelier-exploration.md))

Le profil optionnel `atelier` fournit un environnement JupyterLab destiné à l'analyse exploratoire avant industrialisation :

- **Accès et cloisonnement** : interface protégée par `oauth2-proxy` (groupe `administrateurs`) et connectée à la base `analytic` via le rôle PostgreSQL `atelier` strictement limité à `SELECT` sur `brut`, `staging`, `marts`, `rls` et `rag`.
- **Séparation avec la production** : aucun notebook n'est appelé par Prefect ni importé par le code applicatif ; le test `tests/test_atelier.py` bloque en CI toute référence à `notebooks/`, `nbconvert` ou `papermill` depuis les dossiers de production.
- **Hygiène Git et CI** : un filtre `.gitattributes` appuyé sur `nbstripout` (`make atelier-hook`) empêche de versionner des sorties ou des extraits de données. Les trois carnets fournis (`01_explorer_une_source`, `02_zone_brute_duckdb`, `03_prompt_rag`) sont vérifiés par `ruff` et exécutés en intégration continue via `make atelier-executer`.

### J12 : Apprentissage automatique avec MLflow ([ADR 0024](adr/0024-mlflow-profil-ml.md))

Le profil optionnel `ml` encadre le cycle de vie des modèles tabulaires classiques (scikit-learn) :

- **Service MLflow allégé** : serveur construit sur `python:3.12-slim` (un seul worker Uvicorn, exécuteur de jobs désactivé pour tenir sous 768 Mo de RAM), métadonnées dans la base dédiée `mlflow` et stockage des modèles dans le bucket S3 `mlflow` sur RustFS en mode `--serve-artifacts` (les clients n'ont besoin que de `MLFLOW_TRACKING_URI`).
- **Entraînement et prédiction orchestrés** : le flow `entrainer-debit` prépare les variables explicatives en variations relatives (`log1p`), entraîne un modèle de prévision de débit à J+7 et ne déplace l'alias `production` que si la MAE sur le jeu de validation temporel bat le modèle actif (ou la persistance au premier passage). Le flow `predire-debit` écrit dans `brut.prevision_debit`, puis dbt construit et teste `marts.prevision_debit_journalier`.
- **Suivi de dérive et gouvernance** : confrontation automatique entre prévisions et observations réelles dans le tableau de bord Grafana « Prévisions de débit (ML) », référencement des modèles dans Marquez et OpenMetadata, et exposition en lecture seule via le serveur MCP `modeles`.

---

## Pistes d'évolution hors périmètre actuel

- **Outillage RGPD automatisé ([ADR 0023](adr/0023-rgpd-droits-des-personnes.md), statut proposé)** : les jeux de données actuels ne contiennent aucune donnée personnelle. L'ADR 0023 spécifie le mécanisme prévu si des données nominatives devaient être intégrées (clé pivot pseudonymisée `id_personne`, génération du registre article 30 depuis les métadonnées `schema.yml` dbt, schéma isolé `rgpd.identites` et flows déterministes d'accès et d'effacement).
- **Ingestion spécialisée ([ADR 0016](adr/0016-nifi-reporte.md))** : ajout éventuel d'un profil Apache NiFi uniquement si des protocoles spécifiques (SFTP avec reprise, MQTT, surveillance de répertoires) ne sont plus couverts simplement par Prefect et Polars.
- **Déploiement réparti multi-hôtes** : externalisation des noms d'hôtes internes dans `.env` et déploiement automatisé par Ansible sur plusieurs serveurs Linux (séparation base de données/stockage, traitements et observabilité, avec Redpanda en cluster et réplication PostgreSQL).
