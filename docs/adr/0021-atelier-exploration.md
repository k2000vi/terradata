# ADR 0021 — Atelier d'exploration : JupyterLab en brouillon, jamais en pipeline

- **Statut** : accepté
- **Date** : 2026-11-09

## Contexte

Avant d'écrire un flow Prefect ou un contrat de données ([ADR 0019](0019-agents-de-construction.md)),
il faut regarder la source : types, valeurs manquantes, clé candidate, volume. Aujourd'hui cela
passe par un script jetable ou DuckDB en ligne de commande, sans trace ni partage. Même
besoin pour la zone brute S3 (« les Parquet sont-ils cohérents avec `brut.*` ? ») et pour les
prompts RAG (« quel rappel sur cinq questions ? »).

Un notebook répond vite à ces questions, mais il est aussi la porte d'entrée classique de la
dette : notebooks planifiés en production, sorties avec données personnelles commitées,
identifiants en dur, droits d'écriture sur la base.

## Décision

### Un JupyterLab mono-utilisateur, même identité que le reste

Service `jupyter` (image `quay.io/jupyter/minimal-notebook` + duckdb, polars, pyarrow,
sqlalchemy, psycopg, httpx, boto3, pyyaml, nbstripout) en profil **`atelier`**, désactivé par
défaut. Il est exposé sur `jupyter.<domaine>` derrière oauth2-proxy (middleware `sso@docker`,
groupe `administrateurs`) ; l'authentification interne de Jupyter (token, mot de passe) est
désactivée car le port n'est jamais publié. Pas de JupyterHub : un seul utilisateur, un noyau
Python.

### Un rôle PostgreSQL `atelier` en lecture seule

Quatrième rôle applicatif, créé par `services/postgresql/init/01_creer_bases.sh` :
`CONNECT` sur `analytic`, `USAGE` sur `brut`, `staging`, `marts`, `rls`, `rag`, et `SELECT`
accordé par `ALTER DEFAULT PRIVILEGES` pour chaque rôle producteur (`dbt`, `prefect_worker`,
`streaming`). Un `INSERT` depuis un notebook est refusé par PostgreSQL, pas par une
convention.

### Le notebook est un brouillon, jamais un pipeline

- Aucun notebook n'est planifié ni appelé par Prefect. `tests/test_atelier.py` échoue si un
  fichier `.ipynb` apparaît hors de `notebooks/` ou si `flows/`, `dbt/`, `streaming/`,
  `assistant/`, `scripts/` ou `services/` mentionnent `notebooks/` ou `nbconvert`.
- Le résultat attendu d'un notebook est un **artefact pour l'industrialisation** : un
  `contrat.yml` (carnet 01) à soumettre aux agents de construction, un constat sur la zone
  brute (02), une mesure de rappel (03) — pas une table.
- Pas de papermill ni d'exécution planifiée : c'est le rôle de Prefect.

### Versionné propre : sorties nettoyées par un filtre git

`.gitattributes` déclare `*.ipynb filter=nbstripout` ; `make atelier-hook` (ou
`nbstripout --install`) active le filtre dans `.git/config`. Les sorties, compteurs
d'exécution et métadonnées volatiles ne sont jamais indexés. `tests/test_atelier.py`
vérifie que les carnets de référence sont sans sortie et sans identifiant en dur (ils lisent
`ATELIER_PG_URL`, `S3_*`, `OLLAMA_*` depuis l'environnement du conteneur).

### Trois carnets de référence, exécutés en CI

| Carnet | Question | Sortie attendue |
|---|---|---|
| `01_explorer_une_source` | « À quoi ressemble cette source open data ? » | Profil (types, manquants, clé candidate) et brouillon de contrat dans `notebooks/brouillons/` (ignoré par git) |
| `02_zone_brute_duckdb` | « La zone brute S3 et `brut.*` racontent-ils la même chose ? » | Inventaire des Parquet (`read_blob`), comparaison de volumes et de top-N avec PostgreSQL |
| `03_prompt_rag` | « Le RAG retrouve-t-il le bon passage ? » | Rappel@3 sur un jeu de questions, réponse citée, question piège refusée ; ignoré proprement si le profil `ia` est absent |

La CI exécute les trois carnets (`make atelier-executer`, `nbconvert --execute` dans le
conteneur) : un carnet cassé est détecté comme un test cassé.

## Alternatives écartées

- **JupyterHub** : multi-utilisateurs, spawner Docker, ≈ 2 Go de plus — hors échelle d'une
  démo ; l'identité est déjà portée par oauth2-proxy.
- **Papermill / notebooks planifiés** : réintroduit le notebook comme pipeline ; Prefect +
  Polars couvrent déjà ce rôle ([ADR 0016](0016-nifi-reporte.md)).
- **Notebooks dans VS Code uniquement** : pas de reproductibilité (dépend du poste), pas de
  démonstration via le navigateur, pas de rôle lecture seule imposé.
- **Hook pre-commit (`.pre-commit-config.yaml`)** : le dépôt n'utilise pas `pre-commit` ;
  ajouter l'outil pour un seul hook est disproportionné. Le filtre git fait le même travail
  au moment de l'indexation, sans dépendance supplémentaire.

## Conséquences

- Un endroit officiel pour explorer, avec les mêmes garde-fous (SSO, lecture seule) que les
  autres services : plus de scripts jetables hors dépôt.
- Le profil coûte ≈ 1 Go de RAM et ≈ 1,5 Go de disque ; il reste optionnel.
- Les contributeurs doivent lancer une fois `make atelier-hook` après le clone : git ignore
  silencieusement un filtre non configuré. Le test CI « sans sortie » rattrape l'oubli.
- Ruff analyse aussi les `.ipynb` : les carnets respectent les mêmes règles que le code.

## Écarts par rapport à la feuille de route

- `nbstripout` par filtre git plutôt que par hook pre-commit (voir alternatives).
- Carnet 02 : la jointure DuckDB entre `read_blob` et `read_parquet` n'est pas nécessaire ;
  `read_blob` seul donne nom et taille des objets, `read_parquet(hive_partitioning=true)` le
  contenu.
- Le rôle `atelier` reçoit aussi `USAGE` sur `rls` et `rag` (nécessaires aux carnets 02 et 03).
