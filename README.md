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
| Traefik | http://traefik.terradata.localhost | Point d'entrée HTTP, dashboard |
| PostgreSQL | `127.0.0.1:5432` | Base analytique et métadonnées |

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

## Architecture

```
                         ┌──────────────── Traefik (:80) ────────────────┐
                         │   superset.*        prefect.*       traefik.*  │
                         └──────┬─────────────────┬──────────────────────┘
                                │                 │
     ┌──────────┐        ┌──────▼──────┐   ┌──────▼──────┐   ┌───────────────┐   ┌──────────┐
     │  Redis   │◄───────┤  Superset   │   │   Prefect   │──►│ Prefect worker│──►│ dbt docs │
     │  cache   │        │ dataviz+RLS │   │   server    │   │ flows/ + dbt/ │   │  nginx   │
     └──────────┘        └──────┬──────┘   └──────┬──────┘   └───────┬───────┘   └──────────┘
                                │ superset_ro     │ prefect          │ prefect_worker · dbt
                         ┌──────▼─────────────────▼──────────────────▼───────┐
                         │  PostgreSQL 16 · TimescaleDB · PostGIS · pgvector  │
                         │  analytic : brut → staging → marts · rls · rag     │
                         │  + bases prefect · superset · keycloak · marquez…  │
                         └────────────────────────────────────────────────────┘
```

Le socle ci-dessus est le profil `core`. Les profils suivants (ingestion NiFi, bus
Redpanda, dbt, IA locale Ollama, observabilité, gouvernance) sont décrits dans la
[feuille de route](docs/feuille-de-route.md) et arrivent jalon par jalon.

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
├── Makefile                  # demo-light, demo-donnees, demo-rls, dbt, up, down, ps, logs, sante, …
├── .env.example              # toutes les variables, aucune valeur secrète
├── services/
│   ├── traefik/compose.yml
│   ├── postgresql/{compose.yml, init/01_creer_bases.sh}
│   ├── prefect/{compose.yml, Dockerfile, requirements.txt}   # worker = Polars + dbt
│   ├── superset/{compose.yml, Dockerfile, config/superset_config.py}
│   └── dbt-docs/{compose.yml, default.conf}                   # nginx pour dbt docs
├── dbt/                      # projet dbt : models/{staging,marts,rls}, seeds, macros
├── flows/                    # flows Prefect + prefect.yaml (déploiements)
│   ├── outils/               # téléchargement avec cache, écriture PostgreSQL, hypertables
│   ├── ingestion/            # communes, adresses, hydrométrie, complète
│   └── transformation/       # dbt build + docs, rapport en artefact Prefect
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
- Ports internes non exposés sauf PostgreSQL sur `127.0.0.1` pour les outils du poste.
- Socket Docker monté en lecture seule dans Traefik.
- Limites mémoire et CPU sur chaque conteneur.

## Licence

MIT — voir [LICENSE](LICENSE).
