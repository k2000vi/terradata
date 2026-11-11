# terradata — plateforme data portable, clonable, reproductible

> Une plateforme data complète (ingestion, transformation, orchestration, visualisation,
> IA locale) qui tourne sur un seul poste avec Docker Compose, et dont chaque choix
> technique est documenté. Clonez, lancez `make demo-light`, explorez.

[![CI](https://github.com/k2000vi/terradata/actions/workflows/ci.yml/badge.svg)](https://github.com/k2000vi/terradata/actions/workflows/ci.yml)
![Licence MIT](https://img.shields.io/badge/licence-MIT-green)
![Docker Compose](https://img.shields.io/badge/docker%20compose-%E2%89%A5%202.20-blue)

---

## Pourquoi ce projet

Les plateformes data « modernes » sont souvent présentées avec Kubernetes, un cloud et dix
équipes. Ce dépôt montre qu'une **petite équipe** peut construire une plateforme sérieuse —
sécurisée, observée, documentée — avec des briques open source et Docker Compose, sur
une machine de 32 Go.

Chaque décision est tracée dans une [ADR](docs/adr/) : pourquoi Compose et pas Kubernetes,
pourquoi une seule instance PostgreSQL, pourquoi Prefect et pas Airflow…

## Démarrage en 3 commandes

Prérequis : Docker Desktop (ou Docker Engine + Compose ≥ 2.20), GNU make, Python ≥ 3.11.

```bash
git clone https://github.com/k2000vi/terradata.git
cd terradata
make demo-light
```

`make demo-light` génère un fichier `.env` avec des secrets aléatoires, construit les
images, démarre le socle et attend que chaque service soit sain (≈ 3 min la première fois).

| Service | URL | Rôle |
|---|---|---|
| Superset | http://superset.terradata.localhost | Tableaux de bord (bouton **Keycloak**, comptes dans `.env`) |
| Keycloak | http://auth.terradata.localhost | Identité unique (SSO), realm `terradata` |
| Prefect | http://prefect.terradata.localhost | Orchestration des flows (SSO, groupe `administrateurs`) |
| dbt docs | http://docs.terradata.localhost | Catalogue des modèles dbt (SSO) |
| RustFS | http://rustfs.terradata.localhost | Console de la zone brute S3 (pas d'OIDC dans RustFS : identifiants `S3_*` dans `.env`) |
| Traefik | http://traefik.terradata.localhost | Point d'entrée HTTP, dashboard (SSO) |
| PostgreSQL | `127.0.0.1:5432` | Base analytique et métadonnées |
| API S3 | http://s3.terradata.localhost (ou `127.0.0.1:9000`) | Zone brute, pour `aws s3`, DuckDB, Polars — API signée, pas de page web (403 attendu dans un navigateur) |
| Redpanda Console | http://redpanda.terradata.localhost | Topics, consommateurs, ACL du bus d'événements (profil `streaming`, SSO) |
| Debezium | http://debezium.terradata.localhost/connectors | API Kafka Connect : état des connecteurs CDC (profil `streaming`, SSO) |
| Marquez | http://lineage.terradata.localhost | Lineage OpenLineage des runs dbt (profil `gouvernance`, SSO) |
| Grafana | http://grafana.terradata.localhost | Métriques et logs (profil `observabilite`, OIDC) |
| Prometheus / Alertmanager / ntfy | http://prometheus.terradata.localhost · http://alertes.terradata.localhost · http://ntfy.terradata.localhost | Collecte, alertes, notifications (SSO) |
| Ollama | http://ollama.terradata.localhost/api/tags | Modèles locaux (profil `ia`, SSO) |
| Assistant IA | http://assistant.terradata.localhost | Chat avec la plateforme via MCP (profil `ia`, OIDC) |
| OpenMetadata | http://catalogue.terradata.localhost | Catalogue de données : recherche, descriptions dbt, tests, lineage (profil `catalogue`, OIDC) |
| JupyterLab | http://jupyter.terradata.localhost | Atelier d'exploration : DuckDB sur S3, Polars, `analytic` en lecture seule, Ollama (profil `atelier`, SSO) |
| MLflow | http://mlflow.terradata.localhost | Suivi des entraînements et registre de modèles ; entraînement et prédiction par Prefect (profil `ml`, SSO) |

Un seul compte ouvre tout : `admin` / `KEYCLOAK_DEMO_MDP` (dans `.env`). `make demo-sso`
affiche les comptes et ce que chacun peut voir.

Les adresses `*.terradata.localhost` sont résolues vers `127.0.0.1` par Chrome, Edge et
Firefox sans configuration. Pour d'autres outils, ajoutez-les au fichier `hosts` ou
utilisez `curl -H "Host: superset.terradata.localhost" http://127.0.0.1/`.

Vérifier que tout répond, puis lancer le flow de bout en bout :

```bash
make sante
docker exec terradata-prefect-worker prefect deployment run verification-plateforme/demo
```

## Charger des données réelles

```bash
make demo-donnees
```

Cette commande enchaîne trois étapes (≈ 3 min) : le flow `ingestion-complete`, le flow
`transformation-dbt` (seeds, modèles, 62 tests, docs) puis le provisionnement de Superset.
Les sources sont de l'open data français, sans clé d'API, pour un département (Dordogne
par défaut, paramètre `departements` du flow) :

| Source | Table | Volume (24) | Particularité |
|---|---|---|---|
| [geo.api.gouv.fr](https://geo.api.gouv.fr) | `brut.communes` | 503 lignes | population, surface, centroïde |
| [Base Adresse Nationale](https://adresse.data.gouv.fr) | `brut.adresses` | ≈ 273 000 lignes | CSV gzip de 10 Mo, lu en flux par Polars |
| [Hub'Eau hydrométrie v2](https://hubeau.eaufrance.fr) | `brut.hydrometrie_stations`, `brut.hydrometrie_observations` | 51 stations, ≈ 16 000 débits journaliers | pagination par curseur, hypertable TimescaleDB |

Les téléchargements sont mis en cache dans `donnees/cache/` (ignoré par git) pour que
les relances soient instantanées. Les tables du schéma `brut` sont remplacées à chaque
exécution : c'est la zone brute, dbt (J3) construira les modèles dessus.

## Zone brute S3 : rejouer sans retélécharger

Chaque source est archivée **telle que téléchargée**, en Parquet, dans RustFS (compatible
S3) avant d'être écrite en base : `s3://brut/<source>/annee=AAAA/mois=MM/…parquet`.
DuckDB lit ces fichiers directement, sans passer par PostgreSQL :

```bash
make demo-lac
```

```
Zone brute s3://brut : 4 fichier(s) Parquet
      5354 Kio  adresses/annee=2026/mois=10/adresses_2026-10-31T042456.parquet
  ...
Comptage DuckDB directement sur les Parquet (partitions Hive annee=/mois=) :
  adresses                        273,318 lignes dans 1 fichier(s)
```

Pourquoi RustFS et pas MinIO : [ADR 0015](docs/adr/0015-rustfs-plutot-que-minio.md).

## Transformer avec dbt

Le projet [`dbt/`](dbt/) construit une petite étoile dans PostgreSQL, testée à chaque run :

```
brut.*  ─►  staging.stg_*  (vues : types, dédoublonnage BAN, points PostGIS)
        ─►  marts.dim_territoire · dim_commune · fct_adresses_commune · fct_debit_journalier
        ─►  rls.perimetre_utilisateur  (qui a le droit de voir quel territoire)
```

- `dim_commune` rattache chaque commune au territoire de démonstration dont le chef-lieu
  est le plus proche (`ST_Distance` PostGIS) ; `fct_debit_journalier` est en m³/s.
- 62 tests (`unique`, `not_null`, `relationships`, test maison `valeur_positive`,
  dbt-expectations sur les marts) ; le flow Prefect passe en `Failed` et publie un
  artefact Markdown si un seul échoue.
- La documentation générée (`dbt docs`) est servie sur http://docs.terradata.localhost.

```bash
make dbt                              # dbt build dans le worker
make dbt ARGS="test --select marts"   # n'importe quelle commande dbt
```

## Sécurité au niveau ligne (RLS)

```bash
make demo-rls
```

Un seul dashboard **Mon territoire**, trois comptes Keycloak (`demo_perigueux`,
`demo_bergerac`, `demo_sarlat`, groupe `territoires`) : la population, les communes et les
débits affichés changent selon le compte. La règle Superset lit la table
`rls.perimetre_utilisateur` **construite par dbt** : ajouter un droit = une ligne dans un
seed, pas un clic dans Superset ([ADR 0006](docs/adr/0006-rls-superset-alimentee-par-dbt.md)).

Le dashboard admin **Territoire — vue d'ensemble** reste disponible sur le schéma `brut`.
Les deux sont créés par `scripts/superset_provisionner.py` (API REST, idempotent).

## Identité unique : Keycloak + oauth2-proxy

```bash
make demo-sso
```

Keycloak (realm `terradata`, importé au démarrage depuis un gabarit versionné) porte tous
les comptes et deux groupes. Superset se connecte en OIDC et mappe les groupes sur ses rôles
(`administrateurs` → Admin, `territoires` → Territoire). Les outils techniques (Prefect,
Redpanda Console, Debezium, dbt docs, Marquez, dashboard Traefik) sont protégés par
**oauth2-proxy** via un middleware Traefik : seul le groupe `administrateurs` passe
([ADR 0008](docs/adr/0008-keycloak-identite.md)).

| Compte | Groupe | Accès |
|---|---|---|
| `admin` | `administrateurs` | tout : outils techniques + Superset (Admin) |
| `demo_*` | `territoires` | Superset uniquement, données limitées à leur territoire |

## Lineage : Marquez + OpenLineage (profil `gouvernance`)

```bash
make demo-lineage     # + ≈ 500 Mo de RAM : Marquez API + interface web
```

Les flows Prefect d'ingestion émettent un événement OpenLineage par run (API source → Parquet
du lac → table `brut`) ; le flow de transformation passe par `dbt-ol`, qui publie un job par
modèle et par test avec les colonnes. Le résultat se lit sur http://lineage.terradata.localhost
(graphe interactif, SSO) ou avec `python scripts/afficher_lineage.py`. Sans le profil
`gouvernance`, les flows s'exécutent à l'identique, sans émettre
([ADR 0011](docs/adr/0011-dbt-docs-et-marquez.md)).

## Catalogue : OpenMetadata (profil optionnel `catalogue`)

```bash
make demo-catalogue   # + ≈ 3,5 Go de RAM : OpenMetadata + OpenSearch ; à lancer avec core seul sur 16 Go
```

Pour les utilisateurs non développeurs : recherche plein texte, descriptions et tags
hérités de dbt, résultats des tests de qualité et lineage modèle → modèle, sur
http://catalogue.terradata.localhost (connexion Keycloak native : `admin` est administrateur,
les comptes `territoires` lecteurs). L'ingestion
tourne **sans Airflow** : un conteneur one-shot catalogue PostgreSQL (`brut`, `staging`,
`marts`, `rls`) puis lit les artefacts dbt déjà produits par `make demo-donnees`. Si le profil
`ml` tourne, il catalogue aussi les modèles du registre MLflow (algorithme, hyperparamètres,
dernière version) : `prevision-debit` apparaît à côté des tables qu'il lit et produit. Marquez
reste le lineage d'exécution, OpenMetadata le catalogue
([ADR 0018](docs/adr/0018-openmetadata-profil-catalogue.md)).

## Qualité des données : dbt tests + dbt-expectations

Aux tests dbt natifs (unicité, non-nullité, relations) s'ajoutent des tests
[dbt-expectations](https://github.com/metaplane/dbt-expectations) sur les marts : volume
minimal de lignes, format des codes INSEE, bornes de population, densité et débit. 62 tests
au total, exécutés à chaque `transformation-dbt`.

## Secrets partagés : sops + age

```bash
make secrets-cles        # génère secrets/age.key (jamais versionnée)
make secrets-chiffrer    # .env -> secrets/env.enc.env (versionnable, valeurs chiffrées)
make secrets-dechiffrer  # sur un autre poste, avec la même clé
```

Le `.env` reste la source au démarrage ; sops sert à le partager et à le restaurer sans
service de coffre-fort ([ADR 0012](docs/adr/0012-secrets-sops-age.md), [`secrets/README.md`](secrets/README.md)).

## Temps réel : capteurs → Redpanda → Bytewax (profil `streaming`)

```bash
make demo-stream      # + ≈ 2,5 Go de RAM : Redpanda, Console, Debezium, Bytewax, simulateur
```

Un **simulateur** rejoue les débits journaliers Hub'Eau comme des mesures capteur (une
toutes les 2 s par station, bruit de 5 %, un pic ×4 injecté périodiquement) sur le topic
`mesures.debit`. **Bytewax** maintient par station une fenêtre glissante de 15 minutes et
signale tout écart supérieur à ±50 % :

```
 mesures reçues (15 dernières minutes) | 384
 stations actives                      | 6
 anomalies détectées (total)           | 2

  heure   | code_station |         station          | debit_ls | moyenne_15min_ls | ecart
 05:38:55 | P248401001   | Le Céou à Saint-Cybranet |      558 |              140 | 297 %
```

Chaque mesure enrichie va dans l'hypertable `brut.mesures_debit_temps_reel` ; les
anomalies vont dans `brut.anomalies_debit` **et** sur le topic `anomalies.debit`
(prêtes pour une alerte). La règle de détection (`streaming/detection.py`) est testée
par `pytest` sans Kafka ni Bytewax. Topics, comptes et ACL : http://redpanda.terradata.localhost.

## Capture des changements (CDC) : Debezium → Prefect

```bash
make demo-cdc
```

Un flow Prefect insère, modifie et supprime des lignes dans `operationnel.interventions`.
**Debezium** lit le journal de réplication PostgreSQL (`pgoutput`, pas de polling) et publie
chaque changement sur `cdc.operationnel.interventions` ; un second flow les historise dans
`brut.interventions_evenements` (une ligne par événement, avec état avant/après) :

```
  operation  | evenements
 insertion   |          5
 mise_a_jour |          2
 suppression |          1
```

Pourquoi un bus, et pourquoi Redpanda : [ADR 0002](docs/adr/0002-redpanda-et-usage-du-bus.md).
Pourquoi pas NiFi pour l'instant : [ADR 0016](docs/adr/0016-nifi-reporte.md).

## Observabilité : Prometheus, Grafana, Loki, alertes (profil `observabilite`)

```bash
make demo-observabilite   # + ≈ 1 Go de RAM : Prometheus, Alertmanager, ntfy, Loki, Alloy, Grafana, exporters
```

- **Prometheus** collecte 11 cibles (Traefik, PostgreSQL via `postgres-exporter`, Prefect,
  Keycloak, Grafana, Loki, Alloy, cAdvisor pour les conteneurs…) et évalue des règles
  d'alerte : service indisponible, connexions PostgreSQL saturées, transactions longues,
  deadlocks, conteneur proche de sa limite mémoire ou redémarrant en boucle, erreurs HTTP 5xx.
- **Alertmanager** route les alertes vers **ntfy**, un serveur de notifications push
  auto-hébergé (sujet `terradata`, consultable dans le navigateur ou l'application mobile).
- **Alloy** lit les logs de tous les conteneurs du projet via le démon Docker, les étiquette
  par service, **masque les secrets** et les envoie à **Loki** (rétention 7 jours).
- **Grafana** s'ouvre avec le compte Keycloak (groupe `administrateurs` → rôle Admin, les
  autres → Viewer) et provisionne cinq tableaux de bord : plateforme, PostgreSQL,
  Prefect & dbt (lus directement dans la base Prefect et les `marts`), logs, et
  **Prévisions de débit (ML)** : MAE glissante, biais par horizon, prévu contre observé par
  station, version du modèle en production (lu dans `marts.prevision_debit_journalier`,
  vide tant que le profil `ml` n'a pas produit de prévision).

```
Cibles Prometheus : 11/11 disponibles
Alertes actives : 0
Logs collectés par Alloy -> Loki (15 dernières minutes) :
  prefect-worker   266 lignes
  postgresql       829 lignes
```

Pourquoi Loki et pas Elastic : [ADR 0010](docs/adr/0010-loki-plutot-qu-elastic.md).

## IA locale : assistant documentaire et diagnostic d'incident (profil `ia`)

```bash
make demo-ia              # + ≈ 5 Go de RAM : Ollama télécharge bge-m3 et qwen3:4b-instruct au 1er lancement
make demo-ia QUESTION="Comment les secrets sont-ils partagés ?"
```

Le flow `indexer-documentation` découpe `docs/` et ce README en chunks, les vectorise avec
`bge-m3` et les range dans `rag.documents` (pgvector, index HNSW). Le flow
`question-documentation` retrouve les cinq extraits les plus proches et fait répondre
`qwen3:4b-instruct` **en citant ses sources** — entièrement sur CPU, sans clé d'API, sans
donnée qui sorte du poste.

```bash
make demo-incident        # provoque une donnée invalide -> dbt échoue -> diagnostic IA -> alerte -> réparation
```

Quand un flow Prefect échoue, un hook `on_failure` lance `diagnostic-incident` : il lit les
logs du run, interroge la documentation et publie un **artefact** avec la cause probable et
les actions à mener, puis pousse une alerte `FlowPrefectEnEchec` (critique) vers
Alertmanager → ntfy. Sans le profil `ia`, le hook se contente de l'alerte.

Pourquoi des modèles locaux CPU : [ADR 0009](docs/adr/0009-ia-locale-cpu.md).

## Assistant conversationnel : parler à la plateforme via MCP (profil `ia`)

```bash
make demo-assistant                                   # démarre mcp + assistant, pose une question en CLI
make demo-assistant QUESTION="Le dernier build dbt est-il passé ?"
```

Puis ouvrez http://assistant.terradata.localhost (connexion Keycloak : `admin` ou
`demo_perigueux`) et demandez par exemple :

- « Quelles sont les 5 communes les plus peuplées et dans quelle intercommunalité ? »
  → l'assistant liste les tables de `marts`, en décrit deux, écrit le `SELECT`, répond
  avec les chiffres exacts ;
- « Que fait le modèle `dim_commune` ? » → colonnes, tests, parents/enfants, lien dbt docs ;
- « Quelles sont les dernières exécutions Prefect ? » → états, durées, liens vers l'UI ;
- « Relance la transformation dbt » → **demande de confirmation** avant de lancer.

Quatre **serveurs MCP** maison (Model Context Protocol) exposent 15 outils dans un seul
service interne `mcp` : PostgreSQL (lecture seule sur `marts`, `SELECT` unique, 100 lignes
max), dbt (artefacts `manifest`/`run_results`/`catalog`), Prefect (déploiements,
exécutions, logs, lancement sur liste blanche) et Superset (tableaux de bord, jeux de
données). L'interface **Chainlit** montre chaque appel d'outil comme une étape repliable ;
le modèle `qwen3:4b-instruct` tourne sur CPU via Ollama. La boucle d'agent (150 lignes,
sans framework) est testée avec un faux modèle.

Pourquoi MCP + Chainlit, et quelles limites : [ADR 0017](docs/adr/0017-agent-mcp-chainlit.md).

### Impact et incident : l'assistant lit aussi le catalogue, la supervision et les droits

```bash
make demo-impact                                      # « si je change marts.dim_commune, quels dashboards, qui prévenir ? »
make demo-impact TABLE=marts.fait_intervention
make demo-incident DIAGNOSTIC=1                       # + alertes, cibles Prometheus, dernier échec Prefect, logs Loki
```

Trois serveurs MCP de **lecture** s'ajoutent quand les profils correspondants tournent :
`catalogue` (OpenMetadata, repli Marquez : recherche, fiche, lignage amont/aval, glossaire),
`observabilite` (Alertmanager, Prometheus, Loki : alertes, cibles, métrique PromQL, logs d'un
service) et `acces` (Keycloak via un compte de service `view-users` : groupes d'un login,
membres d'un groupe, **qui voit** un tableau de bord et avec quelle règle RLS). Les deux
parcours ci-dessus sont **déterministes** (`assistant/impact.py`, `assistant/incident.py`) :
ils servent de référence pour juger la réponse du modèle à la même question posée dans Chainlit.
Les agents de construction en profitent : `inspecter_source` signale une table ou un dataset
déjà existant. [ADR 0020](docs/adr/0020-assistant-augmente.md).

Un quatrième serveur de lecture, `modeles`, s'ajoute avec le profil `ml` : registre MLflow
(`lister_modeles`, `decrire_modele` avec alias, scores et raison de promotion de chaque version,
`detail_entrainement`, `comparer_versions` avec l'écart de chaque métrique et les paramètres qui
diffèrent, `derniers_entrainements`). « Quel modèle est en production et pourquoi ? » se répond
sans ouvrir MLflow ; entraîner ou promouvoir reste réservé aux flows Prefect
([ADR 0024](docs/adr/0024-mlflow-profil-ml.md)).

## Construire un pipeline en une phrase : agents de construction (profil `ia`)

```bash
make demo-construire                                  # démarre le profil ia, puis les agents proposent un pipeline Hub'Eau
make construire SUJET=qualite_eau_potable \
     URL=https://hubeau.eaufrance.fr/api/v1/qualite_eau_potable/resultats_dis \
     PARAMS=code_departement=24 DESCRIPTION="Analyses de l'eau distribuée"
make construire-revoir SUJET=qualite_eau_potable      # rapport, destinations, code, dashboard
make construire-appliquer SUJET=qualite_eau_potable   # branche agent/…, prefect deploy, ingestion, dbt build, Superset
make construire-rejeter SUJET=qualite_eau_potable     # ou on jette
```

Trois **agents** spécialisés — ingestion, modélisation, restitution — enchaînés par un chef de
projet (du Python, pas un modèle) produisent dans `propositions/<sujet>/` un flow Prefect, un
`stg_` et un `fct_`/`dim_` dbt avec `schema.yml` et tests, une spécification de dashboard
Superset (RLS si un code INSEE est détecté) et un `RAPPORT.md`. Le modèle n'écrit **pas de
code** : il inspecte la source, corrige un **contrat de données** (`contrat.yml`), et le code
est instancié depuis des gabarits qui portent les conventions du projet. Chaque fichier est
validé à blanc (AST Python sur liste blanche, SQL par sqlglot, colonnes du dashboard) et
**rien n'est exécuté** tant qu'un humain n'a pas lancé `construire-appliquer`. Le même parcours
est disponible dans Chainlit avec `/construire <sujet> <url> [cle=valeur] [description]`, et
`make construire-evaluer` rejoue trois sources de référence avec et sans modèle.

Décisions et limites (ce que les gabarits couvrent, ce qu'ils ne couvrent pas) :
[ADR 0019](docs/adr/0019-agents-de-construction.md).

## Explorer avant d'industrialiser : atelier JupyterLab (profil `atelier`)

```bash
make atelier            # démarre le profil atelier (+ ≈ 1 Go de RAM), affiche l'URL et les droits
make atelier-executer   # exécute les trois carnets de référence dans le conteneur (comme la CI)
make atelier-hook       # active une fois le filtre git nbstripout après le clone
```

http://jupyter.terradata.localhost (SSO, groupe `administrateurs`) ouvre un JupyterLab déjà
connecté : DuckDB avec `httpfs` sur la zone brute S3, Polars, SQLAlchemy vers `analytic` avec
le rôle **`atelier` en lecture seule** (un `INSERT` est refusé par PostgreSQL), client Ollama.
Trois carnets dans `notebooks/` montrent le parcours attendu :

| Carnet | Question | Ce qu'il produit |
|---|---|---|
| `01_explorer_une_source` | à quoi ressemble cette source open data ? | profil des colonnes, clé candidate, brouillon de `contrat.yml` pour les agents de construction |
| `02_zone_brute_duckdb` | la zone brute S3 et `brut.*` racontent-ils la même chose ? | inventaire des Parquet, comparaison des volumes et des top-N |
| `03_prompt_rag` | le RAG retrouve-t-il le bon passage ? | rappel@3 sur un jeu de questions, réponse citée, question piège refusée |

Règle du projet : **le notebook est un brouillon, jamais un pipeline**. Aucun carnet n'est
planifié ni appelé par Prefect (un test CI l'interdit), les sorties ne sont jamais commitées
(filtre git `nbstripout`), et le résultat d'un carnet est un artefact — contrat, constat,
mesure — qui devient ensuite un flow ou un modèle dbt. Les carnets sont exécutés en CI comme
des tests. Pourquoi pas JupyterHub ni papermill :
[ADR 0021](docs/adr/0021-atelier-exploration.md).

## Apprentissage automatique : MLflow (profil `ml`)

```bash
make ml                 # démarre MLflow (+ ≈ 0,8 Go de RAM), affiche l'URL et les droits
```

http://mlflow.terradata.localhost (SSO, groupe `administrateurs`) ouvre le suivi des
entraînements et le registre des modèles. Métadonnées dans la base `mlflow` de l'instance
PostgreSQL, artefacts dans le bucket S3 `mlflow` de RustFS, servis par le serveur lui-même :
un client n'a besoin que de `MLFLOW_TRACKING_URI=http://mlflow:5000`, jamais des clés S3.

Règle du projet : **un modèle s'entraîne dans un flow Prefect, jamais dans un notebook**. Le
notebook explore et journalise des essais (expérience `brouillons`) ; le flow
`entrainer-<domaine>` lit `marts`, entraîne, journalise, et promeut la version par l'alias
`production` si elle bat la précédente (ou, pour la première, la prévision naïve) ; le flow
`predire-<domaine>` charge l'alias et écrit `brut.prevision_<domaine>`, que dbt type, teste et
expose en `marts.prevision_<domaine>_journalier` pour Superset. Pourquoi MLflow et pas une API
d'inférence ni Kubeflow : [ADR 0024](docs/adr/0024-mlflow-profil-ml.md).

Premier domaine : la prévision de débit à J+7 par station (`flows/ml/`).

```bash
docker exec terradata-prefect-worker prefect deployment run entrainer-debit/demo --watch   # modèle prevision-debit, promu si meilleur
docker exec terradata-prefect-worker prefect deployment run predire-debit/demo --watch     # 1 prévision par station → brut.prevision_debit
make dbt                                                                                   # → marts.prevision_debit_journalier (+ tests)
```

Le second flow refuse de tourner tant qu'aucune version ne porte l'alias `production` : pas de
prévision sans modèle validé. Dans MLflow, chaque entraînement garde ses paramètres, sa MAE en
m³/s contre la persistance et la raison de la promotion (tag `raison_promotion`).

La qualité **après coup** se lit dans Grafana (profil `observabilite`, tableau de bord
« Prévisions de débit (ML) ») : dès qu'une observation arrive pour une date prévue, le mart
calcule l'écart, et le tableau de bord affiche la MAE glissante sur 30 jours et le biais par
horizon. Une MAE qui remonte durablement au-dessus de celle de l'entraînement signale une dérive :
on relance `entrainer-debit`, qui ne promeut que s'il fait mieux.

## Architecture

```
                   ┌──────────────── Traefik (:80) + oauth2-proxy (SSO) ───────────────────┐
                   │ auth.*  superset.*  prefect.*  docs.*  lineage.*  rustfs.*  s3.*  redpanda.* │
                   └───┬────────┬───────────┬──────────────────┬──────────────┬────────────────┘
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
                 │  analytic : brut → staging → marts · rls · rag · operationnel                │  └──────────┘
                 │  + bases prefect · superset · keycloak · marquez · grafana                   │
                 └──────────────────────────────────────────────────────────────────────────────┘

  Observabilité (profil observabilite)              IA locale (profil ia)
  ┌──────────────────────────────────────────┐     ┌──────────────────────────────────────┐
  │ Alloy → Loki (logs)   exporters → Prometheus │ │ Ollama (bge-m3 + qwen3:4b-instruct) │
  │ Prometheus → Alertmanager → ntfy (+ Prefect) │ │ flows/ia : RAG sur docs/ (pgvector), │
  │ Grafana (SSO) : métriques + logs + alertes   │ │ diagnostic d'incident Prefect         │
  └──────────────────────────────────────────┘     │ assistant.* : Chainlit (OIDC) ──► mcp │
  │   9 serveurs MCP : postgresql · dbt · │
  │   prefect · superset · catalogue ·    │
  │   observabilite · acces · modeles ·   │
  │   construction (43 outils)            │
  └──────────────────────────────────────┘

  Atelier (profil atelier) : JupyterLab (SSO) ── rôle `atelier` lecture seule ──► analytic · S3 (DuckDB) · Ollama
  ML (profil ml)           : MLflow (SSO) ◄── worker Prefect (entraîner, prédire) · JupyterLab (essais) ──► base `mlflow` · S3 `mlflow`
```

Profils Compose : `core` (socle, RustFS, Keycloak et oauth2-proxy inclus), `streaming`
(Redpanda, Console, Debezium, Bytewax, simulateur), `gouvernance` (Marquez),
`observabilite` (Prometheus, Alertmanager, ntfy, Loki, Alloy, Grafana, exporters), `ia`
(Ollama, serveurs MCP, assistant Chainlit), `catalogue` (OpenMetadata, OpenSearch),
`atelier` (JupyterLab) et `ml` (MLflow). Chaque
profil est optionnel : les flows
détectent l'absence de Marquez, d'Ollama ou d'Alertmanager et continuent sans eux. Les
étapes suivantes sont décrites dans la [feuille de route](docs/feuille-de-route.md).

### Principes

1. **Un rôle par outil**, pas de doublon.
2. **Compose + Makefile**, pas d'orchestrateur ; la haute disponibilité future vient des
   services eux-mêmes (réplication PostgreSQL, Raft Redpanda) — voir [ADR 0001](docs/adr/0001-compose-plutot-que-kubernetes.md).
3. **Une instance PostgreSQL**, une base et un utilisateur par service, moindre
   privilège — voir [ADR 0013](docs/adr/0013-instance-postgresql-unique.md).
4. **Un `compose.yml` par service**, assemblés par `include` — voir [ADR 0014](docs/adr/0014-compose-include-par-service.md).
5. **Zéro secret versionné** : `.env` généré localement, partageable chiffré avec sops/age.
6. **Une identité** : Keycloak pour tous, oauth2-proxy devant ce qui ne sait pas parler OIDC.
7. **Tout est vérifiable** : healthchecks Docker, `make sante`, flow de vérification, CI.

## Structure du dépôt

```
terradata/
├── docker-compose.yml        # racine : include des services + réseau partagé
├── Makefile                  # demo-light, demo-donnees, demo-rls, demo-sso, demo-lineage, demo-stream, …
├── .env.example              # toutes les variables, aucune valeur secrète
├── .sops.yaml                # destinataires age pour secrets/
├── services/
│   ├── traefik/compose.yml
│   ├── postgresql/{compose.yml, init/01_creer_bases.sh}
│   ├── keycloak/{compose.yml, realm/terradata.template.json, realm/preparer_realm.py}
│   ├── oauth2-proxy/compose.yml                               # middleware Traefik `sso`
│   ├── prefect/{compose.yml, Dockerfile, requirements.txt}   # worker = Polars + dbt + OpenLineage
│   ├── superset/{compose.yml, Dockerfile, config/superset_config.py}
│   ├── dbt-docs/{compose.yml, default.conf}                   # nginx pour dbt docs
│   ├── marquez/{compose.yml, marquez.yml}                     # lineage (profil gouvernance)
│   ├── rustfs/compose.yml                                     # zone brute S3
│   ├── redpanda/{compose.yml, config/, initialiser.sh}        # bus, topics, comptes, ACL
│   ├── debezium/{compose.yml, connecteur-interventions.json}  # CDC PostgreSQL → Redpanda
│   ├── streaming/{compose.yml, Dockerfile, requirements.txt}  # image Bytewax + simulateur
│   ├── prometheus/{compose.yml, prometheus.yml, regles/}      # métriques + exporters + règles d'alerte
│   ├── alertmanager/{compose.yml, alertmanager.yml}           # routage des alertes → ntfy + Prefect
│   ├── loki/ · alloy/                                         # logs centralisés, collecte Docker + masquage
│   ├── grafana/{compose.yml, provisioning/}                   # dashboards + datasources, SSO Keycloak
│   ├── ollama/compose.yml                                     # LLM et embeddings locaux (CPU)
│   ├── assistant/{compose.yml, Dockerfile, requirements.txt}  # image commune aux services mcp et assistant
│   ├── openmetadata/{compose.yml, catalogue/ingerer.py}       # catalogue (profil catalogue), ingestion sans Airflow
│   ├── jupyter/{compose.yml, Dockerfile}                      # atelier d'exploration (profil atelier), SSO, lecture seule
│   └── mlflow/{compose.yml, Dockerfile, demarrer.py}          # suivi des entraînements et registre de modèles (profil ml), SSO
├── notebooks/                # carnets de référence (01 source, 02 zone brute DuckDB, 03 prompt RAG), sorties nettoyées ; brouillons/ ignoré
├── assistant/                # agent conversationnel : client_mcp, modele (Ollama), agent (boucle), application (Chainlit), cli, impact, incident
│   ├── serveurs_mcp/         # serveur.py (Starlette) + postgresql, dbt, prefect, superset, catalogue, observabilite, acces, construction
│   └── construction/         # agents de construction : contrat, inspection, gabarits, validations, chef de projet
├── propositions/             # sorties des agents (ignoré par git), appliquées par scripts/construire_appliquer.py
├── evaluation/sources.yml    # sources rejouées par make construire-evaluer
├── dbt/                      # projet dbt : models/{staging,marts,rls}, seeds, macros, packages.yml
├── flows/                    # flows Prefect + prefect.yaml (déploiements)
│   ├── outils/               # téléchargement avec cache, PostgreSQL, zone brute S3, Kafka, lineage, incident
│   ├── ingestion/            # communes, adresses, hydrométrie, complète
│   ├── cdc/                  # simulation d'interventions, consommation des événements Debezium
│   ├── ia/                   # client Ollama, indexation RAG, assistant documentaire, diagnostic d'incident
│   ├── ml/                   # caractéristiques (fonctions pures testées), entrainer-debit, predire-debit (MLflow)
│   └── transformation/       # dbt build (via dbt-ol) + docs, rapport en artefact Prefect
├── streaming/                # simulateur IoT et dataflow Bytewax (detection.py testé sans Bytewax)
├── secrets/                  # README + .env chiffré par sops (clé age jamais versionnée)
├── donnees/cache/            # fichiers téléchargés (ignoré par git)
├── scripts/                  # outillage Python du Makefile (stdlib uniquement)
├── docs/adr/                 # Architecture Decision Records
├── tests/                    # tests pytest des scripts et des flows
└── .github/workflows/ci.yml
```

## Commandes utiles

```bash
make aide          # liste des cibles
make demo-donnees  # ingestion open data → dbt → dashboards Superset
make demo-rls      # comptes de démonstration RLS
make demo-sso      # comptes Keycloak et périmètre d'accès de chacun
make demo-lac      # zone brute S3 : listing + requête DuckDB sur les Parquet
make demo-lineage  # profil gouvernance : Marquez, rejeu ingestion + dbt-ol, affichage du lineage
make demo-stream   # profil streaming : Redpanda, Debezium, Bytewax, simulateur
make demo-cdc      # scénario CDC : modifications → Debezium → Prefect → brut
make demo-observabilite  # profil observabilite : cibles Prometheus, alertes, logs Loki, Grafana
make demo-ia       # profil ia : indexation de docs/ puis question à l'assistant documentaire
make demo-assistant # profil ia : serveurs MCP + Chainlit, question à l'agent en CLI (QUESTION="…")
make demo-incident # flow cassé volontairement → alerte → diagnostic par le LLM → réparation (DIAGNOSTIC=1 : + outils MCP)
make demo-impact   # profils gouvernance + ia : lignage aval → dashboards → personnes à prévenir (TABLE=marts.…)
make demo-catalogue # profil catalogue : OpenMetadata, ingestion PostgreSQL + dbt (+ modèles MLflow si profil ml), résumé du catalogue
make demo-construire # profil ia : les agents proposent un pipeline complet (SUJET= URL= PARAMS= avec make construire)
make construire-revoir / construire-appliquer / construire-rejeter SUJET=…   # relecture humaine puis application
make atelier       # profil atelier : JupyterLab (SSO) ; atelier-executer rejoue les carnets, atelier-hook active nbstripout
make ml            # profil ml : MLflow (SSO), suivi des entraînements et registre de modèles
make sante PROFILS="core streaming gouvernance observabilite ia catalogue atelier ml"
make dbt ARGS=...  # commande dbt dans le worker
make secrets-chiffrer / secrets-dechiffrer   # .env <-> secrets/env.enc.env (sops + age)
make ps            # état et santé des conteneurs
make logs SERVICE=prefect-server
make down          # arrêt, volumes conservés
make clean         # arrêt + suppression des volumes (confirmation demandée)
make lint          # ruff + validation Compose
make test          # pytest
```

## Sécurité (ce qui est déjà en place)

- Secrets générés aléatoirement, jamais versionnés (`.gitignore`, `.gitattributes`) ;
  partage chiffré par sops/age.
- Identité unique Keycloak (OIDC + PKCE) ; outils techniques derrière oauth2-proxy,
  réservés au groupe `administrateurs` ; rôles Superset synchronisés depuis les groupes.
- Un utilisateur PostgreSQL par service ; `superset_ro` ne voit que `marts` et `rls`.
- Ports internes non exposés sauf PostgreSQL, S3 et Kafka sur `127.0.0.1` pour les outils du poste.
- Redpanda : authentification SASL/SCRAM obligatoire, ACL par préfixe de topic et de groupe
  (`debezium` n'écrit que `cdc.*`, `applicatif` ne lit `cdc.*` qu'en lecture), pas de
  création automatique de topics.
- Debezium se connecte avec un rôle PostgreSQL dédié (`REPLICATION` + `SELECT` sur la
  seule table publiée).
- Socket Docker monté en lecture seule dans Traefik, Alloy et cAdvisor.
- Grafana en OIDC Keycloak (rôles depuis les groupes), compte local de secours uniquement.
- Logs centralisés avec masquage des secrets (`password=`, `token=`, `api_key=`, mots de
  passe dans les URL de connexion) avant stockage dans Loki ; `postgres-exporter` lit avec
  un rôle `pg_monitor` dédié.
- Ollama n'est jamais exposé hors du réseau Docker ; aucune donnée ne quitte le poste.
- Assistant MCP : serveurs joignables uniquement sur le réseau Docker ; rôle PostgreSQL
  `assistant` en lecture seule sur `marts` + transaction `read only` + filtre `SELECT`
  unique ; une seule action possible (`lancer_deploiement`), sur liste blanche et après
  confirmation explicite dans l'interface ; accès Chainlit réservé aux groupes Keycloak
  `administrateurs` et `territoires`.
- Limites mémoire et CPU sur chaque conteneur.

## Licence

MIT — voir [LICENSE](LICENSE).
