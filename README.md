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

## Architecture

```
                         ┌──────────────── Traefik (:80) ────────────────┐
                         │   superset.*        prefect.*       traefik.*  │
                         └──────┬─────────────────┬──────────────────────┘
                                │                 │
     ┌──────────┐        ┌──────▼──────┐   ┌──────▼──────┐   ┌───────────────┐
     │  Redis   │◄───────┤  Superset   │   │   Prefect   │──►│ Prefect worker│
     │  cache   │        │  dataviz    │   │   server    │   │  flows/       │
     └──────────┘        └──────┬──────┘   └──────┬──────┘   └───────┬───────┘
                                │ superset_ro     │ prefect          │ prefect_worker
                         ┌──────▼─────────────────▼──────────────────▼───────┐
                         │  PostgreSQL 16 · TimescaleDB · PostGIS · pgvector  │
                         │  bases : analytic · prefect · superset · keycloak  │
                         │          marquez · nifi_registry                   │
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
├── Makefile                  # demo-light, up, down, ps, logs, sante, clean, lint, test
├── .env.example              # toutes les variables, aucune valeur secrète
├── services/
│   ├── traefik/compose.yml
│   ├── postgresql/{compose.yml, init/01_creer_bases.sh}
│   ├── prefect/{compose.yml, Dockerfile, requirements.txt}
│   └── superset/{compose.yml, Dockerfile, config/superset_config.py}
├── flows/                    # flows Prefect + prefect.yaml (déploiements)
├── scripts/                  # outillage Python du Makefile (stdlib uniquement)
├── docs/adr/                 # Architecture Decision Records
├── tests/                    # tests pytest des scripts et des flows
└── .github/workflows/ci.yml
```

## Commandes utiles

```bash
make aide          # liste des cibles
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
