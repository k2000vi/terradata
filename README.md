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
| Superset | http://superset.terradata.localhost | Tableaux de bord (identifiants dans `.env`) |
| Prefect | http://prefect.terradata.localhost | Orchestration des flows |
| dbt docs | http://docs.terradata.localhost | Catalogue et lineage des modèles dbt |
| RustFS | http://rustfs.terradata.localhost | Console de la zone brute S3 (identifiants `S3_*` dans `.env`) |
| Traefik | http://traefik.terradata.localhost | Point d'entrée HTTP, dashboard |
| PostgreSQL | `127.0.0.1:5432` | Base analytique et métadonnées |
| API S3 | http://s3.terradata.localhost (ou `127.0.0.1:9000`) | Zone brute, pour `aws s3`, DuckDB, Polars |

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
`transformation-dbt` (seeds, modèles, 57 tests, docs) puis le provisionnement de Superset.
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
- 57 tests (`unique`, `not_null`, `relationships`, test maison `valeur_positive`) ; le
  flow Prefect passe en `Failed` et publie un artefact Markdown si un seul échoue.
- La documentation générée (`dbt docs`) est servie sur http://docs.terradata.localhost.

```bash
make dbt                              # dbt build dans le worker
make dbt ARGS="test --select marts"   # n'importe quelle commande dbt
```

## Sécurité au niveau ligne (RLS)

```bash
make demo-rls
```

Un seul dashboard **Mon territoire**, trois comptes (`demo_perigueux`, `demo_bergerac`,
`demo_sarlat`) : la population, les communes et les débits affichés changent selon le
compte. La règle Superset lit la table `rls.perimetre_utilisateur` **construite par
dbt** : ajouter un droit = une ligne dans un seed, pas un clic dans Superset
([ADR 0006](docs/adr/0006-rls-superset-alimentee-par-dbt.md)).

Le dashboard admin **Territoire — vue d'ensemble** reste disponible sur le schéma `brut`.
Les deux sont créés par `scripts/superset_provisionner.py` (API REST, idempotent).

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

## Architecture

```
                   ┌──────────────────── Traefik (:80) ────────────────────────────────┐
                   │ superset.*  prefect.*  docs.*  rustfs.*  s3.*  redpanda.*  debezium.* │
                   └────┬───────────┬──────────────────┬──────────────┬───────────────────┘
                        │           │                  │              │
  ┌───────┐      ┌──────▼─────┐ ┌───▼──────────┐  ┌────▼─────┐  ┌─────▼──────┐  ┌───────────┐
  │ Redis │◄─────┤  Superset  │ │   Prefect    │  │  RustFS  │  │  Redpanda  │◄─┤ Simulateur│
  │ cache │      │ dataviz+RLS│ │ server+worker│──► zone brute│  │ bus Kafka  │  │  (IoT)    │
  └───────┘      └──────┬─────┘ │ flows/ + dbt/│  │ Parquet  │  │ SASL + ACL │  └───────────┘
                        │       └───┬──────┬───┘  └──────────┘  └──┬─────▲───┘
                        │           │      │  lit cdc.*            │     │ cdc.*
                        │           │      └───────────────────────┘     │
                        │           │                              ┌─────┴──────┐  ┌──────────┐
                        │           │ brut · staging · marts       │  Debezium  │  │  Bytewax │
                        │           │                              │ CDC pgoutput│  │ fenêtres │
                 ┌──────▼───────────▼──────────────────────────────▼────────────┐  │ anomalies│
                 │  PostgreSQL 16 · TimescaleDB · PostGIS · pgvector             │◄─┤          │
                 │  analytic : brut → staging → marts · rls · rag · operationnel │  └──────────┘
                 │  + bases prefect · superset · keycloak · marquez…             │
                 └───────────────────────────────────────────────────────────────┘
```

Profils Compose : `core` (socle, RustFS inclus) et `streaming` (Redpanda, Console, Debezium,
Bytewax, simulateur). Les profils suivants (identité Keycloak, IA locale Ollama,
observabilité, gouvernance) sont décrits dans la [feuille de route](docs/feuille-de-route.md).
### Principes

1. **Un rôle par outil**, pas de doublon.
2. **Compose + Makefile**, pas d'orchestrateur ; la haute disponibilité future vient des
   services eux-mêmes (réplication PostgreSQL, Raft Redpanda) — voir [ADR 0001](docs/adr/0001-compose-plutot-que-kubernetes.md).
3. **Une instance PostgreSQL**, une base et un utilisateur par service, moindre
   privilège — voir [ADR 0013](docs/adr/0013-instance-postgresql-unique.md).
4. **Un `compose.yml` par service**, assemblés par `include` — voir [ADR 0014](docs/adr/0014-compose-include-par-service.md).
5. **Zéro secret versionné** : `.env` généré localement, bientôt chiffré avec sops/age.
6. **Tout est vérifiable** : healthchecks Docker, `make sante`, flow de vérification, CI.

## Structure du dépôt

```
terradata/
├── docker-compose.yml        # racine : include des services + réseau partagé
├── Makefile                  # demo-light, demo-donnees, demo-rls, demo-lac, demo-stream, demo-cdc, …
├── .env.example              # toutes les variables, aucune valeur secrète
├── services/
│   ├── traefik/compose.yml
│   ├── postgresql/{compose.yml, init/01_creer_bases.sh}
│   ├── prefect/{compose.yml, Dockerfile, requirements.txt}   # worker = Polars + dbt
│   ├── superset/{compose.yml, Dockerfile, config/superset_config.py}
│   ├── dbt-docs/{compose.yml, default.conf}                   # nginx pour dbt docs
│   ├── rustfs/compose.yml                                     # zone brute S3
│   ├── redpanda/{compose.yml, config/, initialiser.sh}        # bus, topics, comptes, ACL
│   ├── debezium/{compose.yml, connecteur-interventions.json}  # CDC PostgreSQL → Redpanda
│   └── streaming/{compose.yml, Dockerfile, requirements.txt}  # image Bytewax + simulateur
├── dbt/                      # projet dbt : models/{staging,marts,rls}, seeds, macros
├── flows/                    # flows Prefect + prefect.yaml (déploiements)
│   ├── outils/               # téléchargement avec cache, PostgreSQL, zone brute S3, Kafka
│   ├── ingestion/            # communes, adresses, hydrométrie, complète
│   ├── cdc/                  # simulation d'interventions, consommation des événements Debezium
│   └── transformation/       # dbt build + docs, rapport en artefact Prefect
├── streaming/                # simulateur IoT et dataflow Bytewax (detection.py testé sans Bytewax)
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
make demo-lac      # zone brute S3 : listing + requête DuckDB sur les Parquet
make demo-stream   # profil streaming : Redpanda, Debezium, Bytewax, simulateur
make demo-cdc      # scénario CDC : modifications → Debezium → Prefect → brut
make sante PROFILS="core streaming"
make dbt ARGS=...  # commande dbt dans le worker
make ps            # état et santé des conteneurs
make logs SERVICE=prefect-server
make down          # arrêt, volumes conservés
make clean         # arrêt + suppression des volumes (confirmation demandée)
make lint          # ruff + validation Compose
make test          # pytest
```

## Sécurité (ce qui est déjà en place)

- Secrets générés aléatoirement, jamais versionnés (`.gitignore`, `.gitattributes`).
- Un utilisateur PostgreSQL par service ; `superset_ro` ne voit que `marts` et `rls`.
- Ports internes non exposés sauf PostgreSQL, S3 et Kafka sur `127.0.0.1` pour les outils du poste.
- Redpanda : authentification SASL/SCRAM obligatoire, ACL par préfixe de topic et de groupe
  (`debezium` n'écrit que `cdc.*`, `applicatif` ne lit `cdc.*` qu'en lecture), pas de
  création automatique de topics.
- Debezium se connecte avec un rôle PostgreSQL dédié (`REPLICATION` + `SELECT` sur la
  seule table publiée).
- Socket Docker monté en lecture seule dans Traefik.
- Limites mémoire et CPU sur chaque conteneur.

## Licence

MIT — voir [LICENSE](LICENSE).
