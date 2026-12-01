# terradata : plateforme data et IA locale sur Docker Compose

> Plateforme data complète (ingestion open data, zone brute S3, transformation dbt, géomatique PostGIS, séries temporelles, streaming, observabilité, MLflow et agents MCP locaux) déployable sur un seul poste avec Docker Compose et documentée par des ADR.

[![CI](https://github.com/k2000vi/terradata/actions/workflows/ci.yml/badge.svg)](https://github.com/k2000vi/terradata/actions/workflows/ci.yml)
![Licence MIT](https://img.shields.io/badge/licence-MIT-green)
![Docker Compose](https://img.shields.io/badge/docker%20compose-%E2%89%A5%202.20-blue)

---

## Objectif du projet

Déployer une chaîne de données complète ne suppose pas nécessairement un cluster Kubernetes ni des services managés. Ce dépôt assemble des briques open source éprouvées autour de Docker Compose et d'un `Makefile` unique pour faire tourner, sur une machine de 16 à 32 Go de RAM, une plateforme sécurisée (SSO Keycloak, moindre privilège PostgreSQL, RLS), supervisée et reproductible.

Les choix d'architecture et les compromis associés sont détaillés dans le dossier [`docs/adr/`](docs/adr/) et l'historique des briques dans [`docs/feuille-de-route.md`](docs/feuille-de-route.md).

## Démarrage rapide

Prérequis : Docker Desktop (ou Docker Engine avec Compose >= 2.20), GNU `make`, Python >= 3.11.

```bash
git clone https://github.com/k2000vi/terradata.git
cd terradata
make demo-light
```

La cible `make demo-light` génère un fichier `.env` avec des mots de passe aléatoires s'il est absent, construit les images locales, démarre le profil `core` et attend que les sondes de santé soient vertes (compter environ 3 minutes au premier lancement).

| Service | URL par défaut | Profil | Rôle |
|---|---|---|---|
| Superset | http://superset.terradata.localhost | `core` | Tableaux de bord et exploration SQL (connexion OIDC Keycloak) |
| Keycloak | http://auth.terradata.localhost | `core` | Fournisseur d'identité OIDC, realm `terradata` |
| Prefect | http://prefect.terradata.localhost | `core` | Orchestration des flows (SSO, groupe `administrateurs`) |
| dbt docs | http://docs.terradata.localhost | `core` | Documentation et graphe des modèles dbt (SSO) |
| RustFS (console) | http://rustfs.terradata.localhost | `core` | Administration du stockage objet S3 (`S3_CLE_ACCES` / `S3_CLE_SECRETE` dans `.env`) |
| API S3 RustFS | http://s3.terradata.localhost (`127.0.0.1:9000`) | `core` | Point d'accès S3 signé pour Prefect, DuckDB et MLflow (renvoie 403 dans un navigateur) |
| Traefik | http://traefik.terradata.localhost | `core` | Reverse proxy HTTP et tableau de bord de routage (SSO) |
| PostgreSQL 16 | `127.0.0.1:5432` | `core` | Base analytique (`PostGIS`, `TimescaleDB`, `pgvector`) et bases de métadonnées |
| Redpanda Console | http://redpanda.terradata.localhost | `streaming` | Topics Kafka, groupes de consommateurs et ACL (SSO) |
| Debezium | http://debezium.terradata.localhost/connectors | `streaming` | API Kafka Connect des connecteurs CDC (SSO) |
| Marquez | http://lineage.terradata.localhost | `gouvernance` | Lignage d'exécution OpenLineage des flows et de dbt (SSO) |
| Grafana | http://grafana.terradata.localhost | `observabilite` | Tableaux de bord de métriques, logs et dérive ML (OIDC) |
| Prometheus / Alertmanager / ntfy | http://prometheus.terradata.localhost · http://alertes.terradata.localhost · http://ntfy.terradata.localhost | `observabilite` | Collecte de métriques, règles d'alerte et notifications push (SSO) |
| Ollama | http://ollama.terradata.localhost/api/tags | `ia` | API des modèles locaux d'embeddings et de génération sur CPU (SSO) |
| Assistant MCP | http://assistant.terradata.localhost | `ia` | Interface conversationnelle Chainlit connectée aux serveurs MCP (OIDC) |
| OpenMetadata | http://catalogue.terradata.localhost | `catalogue` | Catalogue de données, recherche plein texte et glossaire (OIDC) |
| JupyterLab | http://jupyter.terradata.localhost | `atelier` | Carnets d'exploration en lecture seule sur PostgreSQL et S3 (SSO) |
| MLflow | http://mlflow.terradata.localhost | `ml` | Suivi des entraînements et registre des modèles (SSO) |

Compte administrateur unique pour le SSO : `admin` avec le mot de passe `KEYCLOAK_DEMO_MDP` généré dans `.env` (`make demo-sso` rappelle les identifiants et les droits associés).

Les sous-domaines `*.terradata.localhost` pointent automatiquement vers `127.0.0.1` dans les navigateurs récents et sous Windows, macOS et Linux. Pour un client en ligne de commande qui ne résout pas `*.localhost`, passer l'en-tête HTTP explicite (`curl -H "Host: superset.terradata.localhost" http://127.0.0.1/`) ou déclarer l'entrée dans le fichier `hosts`.

Vérification de l'état global et test de bout en bout :

```bash
make sante
docker exec terradata-prefect-worker prefect deployment run verification-plateforme/demo
```

## Ingestion de données open data

```bash
make demo-donnees
```

Cette cible exécute successivement le flow `ingestion-complete`, le flow `transformation-dbt` (seeds, modèles, 62 tests et génération de la documentation) puis le script de configuration de Superset. Les jeux de données proviennent d'API publiques françaises sans clé, paramétrées par défaut sur le département de la Dordogne (`24`, modifiable via le paramètre `departements`) :

| Source | Table cible | Volume indicatif (`24`) | Particularités techniques |
|---|---|---|---|
| [geo.api.gouv.fr](https://geo.api.gouv.fr) | `brut.communes` | 503 lignes | Population, superficie, centroïde communal |
| [Base Adresse Nationale](https://adresse.data.gouv.fr) | `brut.adresses` | ~273 000 lignes | Fichier CSV gzip lu et typé avec Polars, écrit via ADBC |
| [Hub'Eau hydrométrie v2](https://hubeau.eaufrance.fr) | `brut.hydrometrie_stations`, `brut.hydrometrie_observations` | 51 stations, ~16 000 mesures | Pagination par curseur, stockage en hypertable TimescaleDB |

Les fichiers téléchargés sont conservés localement dans `donnees/cache/` (exclu de Git) pour accélérer les relances. Les tables du schéma `brut` sont vidées et rechargées à chaque passage ([ADR 0004](docs/adr/0004-polars-et-adbc.md), [ADR 0005](docs/adr/0005-prefect-orchestration.md)).

## Zone brute S3 et lecture directe avec DuckDB

Avant toute écriture dans PostgreSQL, chaque flow d'ingestion dépose une copie brute de la source au format Parquet compressé (`zstd`) dans RustFS selon un partitionnement Hive `s3://brut/<source>/annee=AAAA/mois=MM/<fichier>.parquet`. Cela permet de conserver l'historique des collectes et de rejouer les chargements sans solliciter les API externes ([ADR 0015](docs/adr/0015-rustfs-plutot-que-minio.md)).

DuckDB peut interroger ces partitions directement sur S3 via `httpfs` :

```bash
make demo-lac
```

```text
Zone brute s3://brut : 4 fichier(s) Parquet
      5354 Kio  adresses/annee=2026/mois=10/adresses_2026-10-31T042456.parquet
  ...
Comptage DuckDB directement sur les Parquet (partitions Hive annee=/mois=) :
  adresses                        273,318 lignes dans 1 fichier(s)
```

## Modélisation SQL, PostGIS et tests de qualité (dbt)

Le projet [`dbt/`](dbt/) structure la base `analytic` en trois couches ([ADR 0003](docs/adr/0003-couches-brut-staging-marts.md), [ADR 0007](docs/adr/0007-postgresql-postgis-timescaledb-pgvector.md)) :

```text
brut.*  ─►  staging.stg_*  (vues : typage, dédoublonnage BAN, géométries PostGIS EPSG:4326)
        ─►  marts.dim_territoire · dim_commune · fct_adresses_commune · fct_debit_journalier
        ─►  rls.perimetre_utilisateur  (droits d'accès par territoire)
```

- `dim_commune` calcule la densité de population et rattache chaque commune au territoire de démonstration dont le chef-lieu est le plus proche à l'aide de `ST_Distance` (PostGIS).
- 62 tests de qualité contrôlent les sources, les seeds, les vues et les marts : tests natifs (`unique`, `not_null`, `relationships`), macro `valeur_positive` et contrôles [dbt-expectations](https://github.com/metaplane/dbt-expectations) (volumétrie minimale, expression régulière des codes INSEE, bornes de population, de densité et de débit). Le moindre test en échec fait passer le flow Prefect en erreur et publie le détail dans un artefact Markdown.
- La documentation statique générée par dbt est exposée sur http://docs.terradata.localhost.

```bash
make dbt                              # exécute dbt deps + dbt build dans le worker
make dbt ARGS="test --select marts"   # passe des arguments spécifiques à dbt
```

## Sécurité au niveau ligne (RLS) dans Superset

```bash
make demo-rls
```

Le tableau de bord **Mon territoire** est partagé entre trois comptes de démonstration (`demo_perigueux`, `demo_bergerac`, `demo_sarlat`, rattachés au groupe Keycloak `territoires`). Une règle RLS Superset filtre dynamiquement toutes les requêtes SQL sur la table `rls.perimetre_utilisateur` produite par dbt : l'ajout ou le retrait d'un périmètre se gère par une simple ligne dans le seed versionné, sans intervention manuelle dans l'interface Superset ([ADR 0006](docs/adr/0006-rls-superset-alimentee-par-dbt.md)).

Un second tableau de bord global (`Territoire : vue d'ensemble`) reste réservé aux administrateurs. L'ensemble est créé de manière idempotente via l'API REST par `scripts/superset_provisionner.py`.

## Identité centralisée : Keycloak et oauth2-proxy

```bash
make demo-sso
```

Keycloak (realm `terradata` importé automatiquement depuis `services/keycloak/realm/terradata.template.json`) gère les utilisateurs et deux groupes : `administrateurs` et `territoires`.

- Les applications compatibles OIDC (Superset, Grafana, Chainlit, OpenMetadata) délèguent directement l'authentification à Keycloak et associent les groupes à leurs rôles internes.
- Les interfaces d'exploitation dépourvues d'OIDC natif (Prefect, Redpanda Console, Debezium, dbt docs, Marquez, Prometheus, Alertmanager, ntfy, Ollama, JupyterLab, MLflow, dashboard Traefik) sont placées derrière `oauth2-proxy` via le middleware Traefik `sso`, accessible au seul groupe `administrateurs` ([ADR 0008](docs/adr/0008-keycloak-identite.md)).

| Compte | Groupe Keycloak | Périmètre |
|---|---|---|
| `admin` | `administrateurs` | Toutes les interfaces techniques et Superset (rôle `Admin`) |
| `demo_*` | `territoires` | Superset (rôle `Territoire` filtré par la RLS) et assistant Chainlit |

## Lignage d'exécution et catalogue de données

### Marquez + OpenLineage (profil `gouvernance`)

```bash
make demo-lineage     # environ 500 Mo de RAM supplémentaires
```

Les flows Prefect d'ingestion publient leurs entrées/sorties OpenLineage (API source, fichier Parquet S3, table `brut`), tandis que la transformation s'exécute via `dbt-ol` pour tracer chaque modèle, colonne et test. Le graphe de dépendances est consultable sur http://lineage.terradata.localhost ou en CLI via `python scripts/afficher_lineage.py`. Si le profil `gouvernance` est éteint, les flows s'exécutent normalement sans émettre d'événements ([ADR 0011](docs/adr/0011-dbt-docs-et-marquez.md)).

### OpenMetadata (profil optionnel `catalogue`)

```bash
make demo-catalogue   # environ 3,5 Go de RAM (OpenMetadata + OpenSearch)
```

Ce profil ajoute un portail de recherche plein texte, de glossaire métier et de suivi des tests sur http://catalogue.terradata.localhost (connexion OIDC Keycloak). L'alimentation s'effectue sans déployer Airflow : un conteneur ponctuel `openmetadata-ingestion` inspecte les schémas PostgreSQL (`brut`, `staging`, `marts`, `rls`), importe les artefacts dbt (`manifest.json`, `catalog.json`, `run_results.json`) et référence également les modèles MLflow lorsque le profil `ml` est actif. Marquez conserve le suivi des runs d'exécution et OpenMetadata la vue documentaire ([ADR 0018](docs/adr/0018-openmetadata-profil-catalogue.md)).

## Partage chiffré des secrets : sops et age

```bash
make secrets-cles        # crée secrets/age.key (clé privée exclue de Git)
make secrets-chiffrer    # chiffre .env vers secrets/env.enc.env
make secrets-dechiffrer  # restaure .env à partir de secrets/env.enc.env
```

Docker Compose lit toujours le fichier `.env` local au démarrage ; `sops` et `age` permettent de versionner ou transmettre une copie chiffrée dont seuls les noms de variables restent en clair, sans administrer de serveur Vault ([ADR 0012](docs/adr/0012-secrets-sops-age.md), [`secrets/README.md`](secrets/README.md)).

## Flux temps réel et capture de changements (profil `streaming`)

### Capteurs vers Redpanda et Bytewax

```bash
make demo-stream      # environ 2,5 Go de RAM : Redpanda, Console, Debezium, Bytewax, simulateur
```

Un simulateur rejoue les débits Hub'Eau sous forme de relevés capteurs sur le topic `mesures.debit` (un point toutes les 2 secondes par station, léger bruit aléatoire et injection périodique de pics). Un dataflow **Bytewax** calcule une moyenne glissante sur 15 minutes par station et isole tout écart supérieur à 50 % :

```text
 mesures reçues (15 dernières minutes) | 384
 stations actives                      | 6
 anomalies détectées (total)           | 2

  heure   | code_station |         station          | debit_ls | moyenne_15min_ls | ecart
 05:38:55 | P248401001   | Le Céou à Saint-Cybranet |      558 |              140 | 297 %
```

Les mesures enrichies sont stockées dans l'hypertable `brut.mesures_debit_temps_reel`, et les anomalies sont à la fois écrites dans `brut.anomalies_debit` et publiées sur le topic `anomalies.debit`. La fonction de détection (`streaming/detection.py`) est couverte par des tests unitaires indépendants du broker.

### CDC PostgreSQL avec Debezium

```bash
make demo-cdc
```

Un premier flow applique des insertions, mises à jour et suppressions sur la table métier `operationnel.interventions`. **Debezium** lit le journal de réplication logique PostgreSQL (`pgoutput`) et diffuse chaque événement sur `cdc.operationnel.interventions`, qu'un second flow Prefect consolide dans `brut.interventions_evenements` avec l'état avant/après modification ([ADR 0002](docs/adr/0002-redpanda-et-usage-du-bus.md), [ADR 0016](docs/adr/0016-nifi-reporte.md)).

## Observabilité : métriques, logs et alertes (profil `observabilite`)

```bash
make demo-observabilite   # environ 1 Go de RAM : Prometheus, Alertmanager, ntfy, Loki, Alloy, Grafana
```

- **Prometheus** interroge 11 cibles (Traefik, PostgreSQL via `postgres-exporter`, Prefect, Keycloak, Grafana, Loki, Alloy, cAdvisor) et évalue les règles d'alerte : arrêt de service, saturation de connexions PostgreSQL, transactions bloquées, deadlocks, pression mémoire des conteneurs et erreurs HTTP 5xx.
- **Alertmanager** achemine les notifications vers **ntfy** (sujet local `terradata`, consultable sur navigateur ou mobile).
- **Alloy** collecte les journaux de tous les conteneurs du projet, applique un masquage automatique sur les secrets éventuels (`password=`, `token=`, URL de connexion) et les transmet à **Loki** (rétention locale de 7 jours, [ADR 0010](docs/adr/0010-loki-plutot-qu-elastic.md)).
- **Grafana** provisionne cinq tableaux de bord : état de la plateforme, PostgreSQL, exécutions Prefect & dbt, explorateur de logs et suivi de dérive des prévisions ML.

## IA locale, RAG et serveurs MCP (profil `ia`)

### Recherche documentaire (RAG) et diagnostic d'incident

```bash
make demo-ia              # environ 5 Go de RAM ; télécharge bge-m3 et qwen3:4b-instruct au 1er lancement
make demo-ia QUESTION="Comment les secrets sont-ils partagés ?"
make demo-incident        # simule une anomalie -> échec dbt -> diagnostic RAG -> alerte -> remise en état
```

Le flow `indexer-documentation` découpe `docs/` et ce `README.md` en segments, calcule leurs vecteurs avec `bge-m3` via Ollama et les indexe dans `rag.documents` (`pgvector`, index HNSW). Le flow `question-documentation` extrait les passages les plus proches et génère une réponse sourcée avec `qwen3:4b-instruct`, intégralement sur CPU et hors ligne ([ADR 0009](docs/adr/0009-ia-locale-cpu.md)).

Lorsqu'un flow Prefect échoue, un hook `on_failure` déclenche `diagnostic-incident` : les lignes d'erreur du run sont croisées avec la documentation pour produire un artefact Markdown de diagnostic dans Prefect et pousser une alerte critique vers Alertmanager et `ntfy`.

### Assistant conversationnel et architecture MCP

```bash
make demo-assistant
make demo-assistant QUESTION="Le dernier build dbt est-il passé ?"
```

L'interface Chainlit (http://assistant.terradata.localhost) dialogue avec un service ASGI interne `mcp` qui regroupe **9 serveurs FastMCP** (43 outils au total) : **8 serveurs exposés à l'assistant conversationnel** (32 outils, dont 31 en lecture seule) et **1 serveur dédié aux agents de construction** (11 outils confinés au dossier `propositions/`).

| Serveur MCP | Outils | Portée et garde-fous |
|---|---|---|
| `postgresql` | 3 | Exploration et requêtes `SELECT` uniques sur `marts` (rôle lecture seule, timeout 15 s, max 100 lignes) |
| `dbt` | 4 | Lecture des artefacts `manifest.json`, `catalog.json` et `run_results.json` |
| `prefect` | 4 | Consultation des déploiements, runs et logs ; `lancer_deploiement` limité à une liste blanche avec confirmation |
| `superset` | 4 | Inventaire des dashboards, datasets et recherche des tableaux utilisant une table donnée |
| `catalogue` | 5 | Recherche, fiches descriptives, glossaire et lignage amont/aval sur 3 niveaux (OpenMetadata ou repli Marquez) |
| `observabilite` | 4 | Alertes actives Alertmanager, cibles Prometheus en défaut, métriques PromQL résumées et logs Loki |
| `acces` | 3 | Groupes Keycloak (`view-users`), membres et visibilité effective des dashboards avec règles RLS |
| `modeles` | 5 | Consultation du registre MLflow, scores de validation, raisons de promotion et comparaison de runs |
| `construction` | 11 | Inspection de sources, validation Pydantic/AST/`sqlglot` et génération de fichiers sous `propositions/<sujet>/` |

Pour l'analyse d'impact et le diagnostic opérationnel, deux scripts déterministes permettent d'interroger ces mêmes serveurs MCP sans passer par le LLM ([ADR 0017](docs/adr/0017-agent-mcp-chainlit.md), [ADR 0020](docs/adr/0020-assistant-augmente.md)) :

```bash
make demo-impact                         # impact d'une modification de marts.dim_commune (tables, dashboards, groupes)
make demo-impact TABLE=marts.fct_debit_journalier
make demo-incident DIAGNOSTIC=1          # croise alertes, cibles Prometheus, dernier échec Prefect et logs Loki
```

### Agents de construction de pipelines

```bash
make demo-construire
make construire SUJET=qualite_eau_potable \
     URL=https://hubeau.eaufrance.fr/api/v1/qualite_eau_potable/resultats_dis \
     PARAMS=code_departement=24 DESCRIPTION="Analyses de l'eau distribuée"
make construire-revoir SUJET=qualite_eau_potable      # inspection du rapport et des fichiers générés
make construire-appliquer SUJET=qualite_eau_potable   # création de la branche agent/<sujet> et déploiement
make construire-rejeter SUJET=qualite_eau_potable     # suppression de la proposition
```

Un coordinateur Python (`assistant/construction/chef_de_projet.py`) orchestre trois agents spécialisés (ingestion, modélisation, restitution). L'outil `inspecter_source` télécharge un échantillon et vérifie d'abord dans PostgreSQL et Marquez si le jeu de données existe déjà ; le modèle complète ensuite un contrat de données (`contrat.yml`), à partir duquel des gabarits déterministes génèrent le flow Prefect, les modèles et tests dbt ainsi que la définition du dashboard Superset.

Chaque fichier généré est validé statiquement (AST Python sur liste blanche de modules, syntaxe PostgreSQL via `sqlglot`, schéma du dashboard) et écrit uniquement dans `propositions/<sujet>/`. Aucune modification n'est appliquée au dépôt ni exécutée tant qu'un opérateur ne lance pas `make construire-appliquer` ([ADR 0019](docs/adr/0019-agents-de-construction.md)). La commande `/construire` offre le même flux depuis Chainlit, et `make construire-evaluer` mesure la génération sur trois sources de référence.

## Atelier d'exploration JupyterLab (profil `atelier`)

```bash
make atelier            # démarre JupyterLab (+ ~1 Go de RAM) derrière le SSO administrateurs
make atelier-executer   # exécute les 3 carnets de référence en conteneur (identique à la CI)
make atelier-hook       # active le filtre Git nbstripout sur le clone local
```

Accessible sur http://jupyter.terradata.localhost, l'atelier dispose de DuckDB (`httpfs` vers RustFS), Polars, du client Ollama et d'un accès SQLAlchemy à la base `analytic` via le rôle PostgreSQL `atelier` restreint à `SELECT`.

| Carnet | Usage opérationnel |
|---|---|
| `01_explorer_une_source` | Profiler une API open data (types, valeurs nulles, clés candidates) et produire une ébauche de `contrat.yml` |
| `02_zone_brute_duckdb` | Inventorier les partitions Parquet sur S3 et contrôler leur cohérence avec les tables `brut.*` |
| `03_prompt_rag` | Évaluer le `rappel@3` de la recherche vectorielle `pgvector` et comparer le comportement des consignes système |

Les carnets ne sont jamais appelés par Prefect (règle vérifiée par `tests/test_atelier.py`) et leurs sorties sont purgées automatiquement à l'indexation Git par `nbstripout` ([ADR 0021](docs/adr/0021-atelier-exploration.md)).

## Apprentissage automatique : MLflow (profil `ml`)

```bash
make ml                 # démarre le serveur MLflow (+ ~0,8 Go de RAM)
```

Le serveur MLflow (http://mlflow.terradata.localhost, groupe `administrateurs`) enregistre les paramètres et métriques dans la base dédiée `mlflow` et stocke les modèles sérialisés dans le bucket S3 `mlflow` sur RustFS en mode proxy (`--serve-artifacts`, ce qui évite d'exposer les clés S3 aux clients).

L'entraînement et la prédiction sont exécutés par des flows Prefect ([ADR 0024](docs/adr/0024-mlflow-profil-ml.md)), illustrés sur la prévision de débit à J+7 par station (`flows/ml/`) :

```bash
docker exec terradata-prefect-worker prefect deployment run entrainer-debit/demo --watch
docker exec terradata-prefect-worker prefect deployment run predire-debit/demo --watch
make dbt
```

- `entrainer-debit` entraîne un modèle `HistGradientBoostingRegressor` sur les variations relatives de débit, journalise le run dans MLflow et n'attribue l'alias `production` que si la MAE sur le jeu de validation temporel améliore celle du modèle en place (ou celle de la persistance au premier entraînement).
- `predire-debit` refuse de s'exécuter en l'absence d'alias `production` ; il écrit ses prévisions dans `brut.prevision_debit`, puis dbt type, teste et publie `marts.prevision_debit_journalier`.
- Dès que les observations réelles arrivent, le tableau de bord Grafana « Prévisions de débit (ML) » affiche la MAE glissante sur 30 jours et le biais par horizon afin de suivre une éventuelle dérive.

## Vue d'ensemble de l'architecture

```text
                   ┌──────────────── Traefik (:80) + oauth2-proxy (SSO) ───────────────────┐
                   │ auth.*  superset.*  prefect.*  docs.*  lineage.*  rustfs.*  s3.*  ... │
                   └───┬────────┬───────────┬──────────────────┬──────────────┬────────────┘
                       │        │           │                  │              │
  ┌──────────┐   ┌─────▼────┐ ┌─▼──────────┐ ┌─▼────────────┐  ┌──▼───────┐  ┌───▼────────┐  ┌───────────┐
  │ Keycloak │◄──┤ Superset │ │  Marquez   │ │   Prefect    │  │  RustFS  │  │  Redpanda  │◄─┤ Simulateur│
  │ OIDC SSO │   │dataviz+RLS│ │ OpenLineage│◄┤ server+worker│──► zone brute│  │ bus Kafka  │  │  (IoT)    │
  └──────────┘   └─────┬────┘ └────────────┘ │ flows/ + dbt/│  │ Parquet  │  │ SASL + ACL │  └───────────┘
                       │                     └───┬──────┬───┘  └──────────┘  └──┬─────▲───┘
                       │                         │      │  lit cdc.*            │     │ cdc.*
                       │                         │      └───────────────────────┘     │
                       │                         │                              ┌─────┴──────┐  ┌──────────┐
                       │                         │ brut · staging · marts       │  Debezium  │  │  Bytewax │
                       │                         │                              │ CDC pgoutput│  │ fenêtres │
                 ┌─────▼─────────────────────────▼────────────────────────────────▼────────────┐  │ anomalies│
                 │  PostgreSQL 16 · TimescaleDB · PostGIS · pgvector                            │◄─┤          │
                 │  analytic : brut ─► staging ─► marts · rls · rag · operationnel              │  └──────────┘
                 │  + bases dédiées : prefect · superset · keycloak · marquez · grafana · ...   │
                 └──────────────────────────────────────────────────────────────────────────────┘

  Observabilité (profil observabilite)              IA locale (profil ia)
  ┌──────────────────────────────────────────┐     ┌──────────────────────────────────────┐
  │ Alloy ─► Loki (logs)  exporters ─► Prom. │     │ Ollama (bge-m3 + qwen3:4b-instruct)  │
  │ Prometheus ─► Alertmanager ─► ntfy       │     │ flows/ia : RAG pgvector + diagnostic │
  │ Grafana (OIDC) : métriques, logs, ML     │     │ assistant.* : Chainlit (OIDC) ──► mcp│
  └──────────────────────────────────────────┘     │   9 serveurs MCP (43 outils)         │
                                                   └──────────────────────────────────────┘

  Catalogue (profil catalogue) : OpenMetadata + OpenSearch (OIDC) ◄── PostgreSQL · artefacts dbt · MLflow
  Atelier   (profil atelier)   : JupyterLab (SSO) ── rôle atelier lecture seule ──► analytic · S3 · Ollama
  ML        (profil ml)        : MLflow (SSO) ◄── flows Prefect (entraîner, prédire) ──► base mlflow · S3 mlflow
```

Chaque profil optionnel (`streaming`, `gouvernance`, `observabilite`, `ia`, `catalogue`, `atelier`, `ml`) peut être démarré indépendamment autour du socle `core` ; les flows détectent l'absence de Marquez, d'Ollama ou d'Alertmanager et poursuivent leur exécution sans erreur bloquante.

### Principes directeurs

1. Un seul outil par responsabilité fonctionnelle.
2. Déploiement déclaratif par Docker Compose (`include` d'un fichier par service, [ADR 0014](docs/adr/0014-compose-include-par-service.md)) et pilotage par `Makefile` ([ADR 0001](docs/adr/0001-compose-plutot-que-kubernetes.md)).
3. Une instance PostgreSQL unique mutualisant les extensions analytiques, avec une base et un compte dédié par service ([ADR 0013](docs/adr/0013-instance-postgresql-unique.md)).
4. Aucun secret en clair dans Git ; génération automatique locale et chiffrement `sops` + `age`.
5. Authentification centralisée sur Keycloak (OIDC direct ou délégation `oauth2-proxy`).
6. Vérifiabilité systématique : `healthcheck` sur les conteneurs, `make sante`, tests unitaires `pytest`, analyse statique `ruff` et intégration continue.

## Organisation du dépôt

```text
terradata/
├── docker-compose.yml        # assemblage par include des services + réseau partagé
├── Makefile                  # point d'entrée unique des démonstrations et contrôles
├── .env.example              # catalogue des variables d'environnement (sans secret)
├── .sops.yaml                # règle de chiffrement age pour secrets/*.enc.*
├── AGENTS.md                 # conventions techniques du dépôt
├── services/                 # un sous-dossier par service (compose.yml, Dockerfile, config)
│   ├── traefik/ · keycloak/ · oauth2-proxy/
│   ├── postgresql/           # image timescaledb-ha + script init/01_creer_bases.sh
│   ├── prefect/ · superset/ · dbt-docs/ · rustfs/
│   ├── redpanda/ · debezium/ · streaming/
│   ├── marquez/ · openmetadata/
│   ├── prometheus/ · alertmanager/ · loki/ · alloy/ · grafana/
│   └── ollama/ · assistant/ · jupyter/ · mlflow/
├── dbt/                      # projet dbt : models/{staging,marts,rls}, seeds, macros, packages.yml
├── flows/                    # flows Prefect + déploiements flows/prefect.yaml
│   ├── outils/               # cache HTTP, chargement Polars/ADBC, S3/DuckDB, Kafka, OpenLineage, alertes
│   ├── ingestion/            # communes, adresses BAN, hydrométrie Hub'Eau, orchestration complète
│   ├── cdc/                  # simulation sur operationnel.interventions et consommation Debezium
│   ├── ia/                   # client Ollama, indexation pgvector, RAG et diagnostic d'échec
│   ├── ml/                   # caractéristiques temporelles, entraînement et prédiction MLflow
│   └── transformation/       # exécution dbt-ol / dbt build et publication du rapport
├── streaming/                # simulateur de débits et détection d'anomalies Bytewax
├── assistant/                # boucle d'agent, interface Chainlit, CLI, parcours impact/incident
│   ├── serveurs_mcp/         # application ASGI regroupant les 9 serveurs FastMCP
│   └── construction/         # contrat Pydantic, inspection HTTP, gabarits, validations, coordinateur
├── notebooks/                # 3 carnets d'exploitation (sorties nettoyées via nbstripout)
├── evaluation/sources.yml    # sources open data utilisées par make construire-evaluer
├── secrets/                  # documentation et éventuel fichier env.enc.env chiffré
├── scripts/                  # utilitaires Python du Makefile (bibliothèque standard)
├── docs/                     # feuille de route et Architecture Decision Records (docs/adr/)
└── tests/                    # suite de tests pytest (hors Docker)
```

## Aide-mémoire des commandes `make`

```bash
make aide                     # liste toutes les cibles disponibles
make demo-light               # génère .env si absent, démarre le profil core et vérifie la santé
make demo-donnees             # ingestion open data -> dbt build -> provisionnement Superset
make demo-rls                 # rappelle les comptes territoriaux et le fonctionnement de la RLS
make demo-sso                 # affiche les accès Keycloak et la couverture OIDC / oauth2-proxy
make demo-lac                 # inventaire S3 RustFS et requêtes DuckDB sur les Parquet
make demo-lineage             # profil gouvernance : Marquez + exécution tracée OpenLineage
make demo-catalogue           # profil catalogue : OpenMetadata + ingestion PostgreSQL/dbt/MLflow
make demo-stream              # profil streaming : Redpanda, Debezium, Bytewax et simulateur
make demo-cdc                 # scénario complet CDC PostgreSQL -> Debezium -> Prefect
make demo-observabilite       # profil observabilite : Prometheus, Alertmanager, ntfy, Loki, Grafana
make demo-ia                  # profil ia : indexation RAG de la doc puis question (QUESTION="...")
make demo-assistant           # profil ia : serveurs MCP + Chainlit + question en CLI
make demo-incident            # panne simulée -> diagnostic RAG -> alerte (DIAGNOSTIC=1 avec MCP)
make demo-impact              # analyse déterministe d'impact aval (TABLE=marts.dim_commune)
make demo-construire          # proposition complète de pipeline sur une source Hub'Eau
make construire-revoir / construire-appliquer / construire-rejeter SUJET=...
make atelier                  # profil atelier : JupyterLab en lecture seule (atelier-executer, atelier-hook)
make ml                       # profil ml : suivi d'entraînements et registre MLflow
make sante PROFILS="core ..." # contrôle l'état de santé des services actifs
make dbt ARGS="..."           # exécute une commande dbt dans le worker
make secrets-cles / secrets-chiffrer / secrets-dechiffrer
make ps                       # état des conteneurs
make logs SERVICE=prefect-server
make down                     # arrête les conteneurs en conservant les volumes
make clean                    # arrête tout et supprime les volumes (avec confirmation)
make lint                     # ruff + validation de tous les fichiers Compose
make test                     # suite de tests unitaires pytest
```

## Mesures de sécurité intégrées

- Génération aléatoire locale des mots de passe et clés secrètes (`.env` exclu de Git), chiffrement de transport via `sops` et `age`.
- Authentification OIDC centralisée sur Keycloak avec PKCE ; interfaces d'administration filtrées par `oauth2-proxy` sur le groupe `administrateurs`.
- Cloisonnement PostgreSQL : une base et un rôle par service (`REVOKE ALL ON DATABASE ... FROM PUBLIC`) ; `superset_ro`, `grafana`, `catalogue`, `assistant` et `atelier` disposent uniquement de droits `SELECT` sur leurs schémas respectifs.
- Réseau Docker interne par défaut : seuls Traefik (`80`) et les accès locaux de développement (`127.0.0.1` pour PostgreSQL, S3 et Redpanda) sont publiés sur l'hôte.
- Redpanda configuré avec SASL/SCRAM obligatoire, désactivation de l'auto-création de topics et ACL par préfixe (`debezium` restreint à `cdc.*`).
- Rôle PostgreSQL `debezium` limité à `REPLICATION` et au `SELECT` sur la table publiée.
- Socket Docker monté en lecture seule pour Traefik, Alloy et cAdvisor ; masquage des motifs sensibles par Alloy avant indexation des journaux dans Loki.
- Modèles Ollama et service `mcp` isolés sur le réseau interne Docker ; aucune donnée ni requête n'est transmise vers une API externe.
- Défense en profondeur sur l'assistant MCP : rôle SQL en lecture seule, session PostgreSQL `default_transaction_read_only=on`, `statement_timeout` à 15 s, validation syntaxique d'un unique `SELECT`, confirmation utilisateur obligatoire pour `lancer_deploiement` et écriture des agents de construction strictement confinée à `propositions/<sujet>/`.
- Quotas `mem_limit` et `cpus` définis sur chaque conteneur.

## Licence

Distribué sous licence MIT. Voir le fichier [LICENSE](LICENSE).
