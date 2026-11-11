# ADR 0024 — Apprentissage automatique : MLflow en profil `ml`, entraîné et servi par Prefect

- **Statut** : accepté
- **Date** : 2026-11-11

## Contexte

La plateforme couvre l'ingestion, la transformation, la restitution, le lineage, l'IA
générative locale et l'exploration. Il lui manque le **ML classique** : prévoir une
consommation d'eau par commune à partir des séries IoT, repérer des communes atypiques, estimer
une valeur manquante. Ce sont des modèles scikit-learn ou LightGBM, entraînés sur des tables
`marts`, dont les prédictions reviennent dans `marts` pour être testées par dbt et affichées
dans Superset.

Sans outil dédié, le ML suit le chemin classique de la dette : un modèle `pickle` dans un coin,
aucune trace de la donnée ni des paramètres qui l'ont produit, impossible de dire quel modèle a
produit quelle prédiction, ni s'il s'est dégradé. Le profil `atelier`
([ADR 0021](0021-atelier-exploration.md)) a volontairement interdit aux notebooks de devenir
des pipelines : il faut maintenant une **sortie** aux essais qu'ils produisent.

## Décision

### Un service MLflow, un profil `ml`

Service `mlflow` (image construite sur `python:3.12-slim` + `mlflow`, `psycopg2-binary`, `boto3`,
utilisateur non root ; l'image officielle sur `ghcr.io` n'est pas joignable derrière certains
proxys d'entreprise) en profil **`ml`**, désactivé par défaut, exposé sur `mlflow.<domaine>`
derrière oauth2-proxy (groupe `administrateurs`). En interne, `http://mlflow:5000`.

Empreinte maîtrisée : un seul worker uvicorn (`--workers 1`, MLflow en lance quatre par
défaut) et exécuteur de jobs désactivé (`MLFLOW_SERVER_ENABLE_JOB_EXECUTION=false` : cinq
processus Huey d'environ 200 Mo réservés à l'évaluation GenAI). Mesuré : ~360 Mo au repos,
limite fixée à 768 Mo. Sans ces deux réglages, les processus dépassaient la limite et
mouraient en boucle.

Pourquoi un nouveau profil plutôt que `ia` ou `atelier` : `ia` est le LLM local (Ollama, MCP,
assistant) — un autre cycle de vie, d'autres ressources ; `atelier` est l'exploration jetable.
Le ML a besoin de **traçabilité** (quelle donnée, quels paramètres, quel score) et de
**livraison** (un modèle versionné qu'un flow réutilise), ce qu'aucun des deux ne porte.

### Stockage conforme aux patrons existants

- Métadonnées (expériences, runs, métriques, registre) dans la base **`mlflow`** de l'instance
  PostgreSQL unique, rôle `mlflow` propriétaire de sa seule base
  ([ADR 0013](0013-instance-postgresql-unique.md)), créés par `01_creer_bases.sh`.
- Artefacts (modèles sérialisés, graphiques) dans le bucket S3 **`mlflow`** de RustFS
  ([ADR 0015](0015-rustfs-plutot-que-minio.md)), créé de façon idempotente par
  `services/mlflow/demarrer.py` au démarrage du serveur.
- Le serveur tourne avec `--serve-artifacts` : il fait **proxy** vers S3. Les clients (worker
  Prefect, JupyterLab) ne reçoivent que `MLFLOW_TRACKING_URI`, jamais les clés S3.

### L'entraînement est un flow Prefect, jamais un notebook

| Rôle | Où | Ce qu'il fait |
|---|---|---|
| Explorer | JupyterLab (profil `atelier`) | Essais, `mlflow.log_*` vers une expérience `brouillons` ; **ne promeut jamais** un modèle |
| Entraîner | flow Prefect `entrainer-modele` | Lit `marts`, entraîne, journalise paramètres/métriques/artefact, compare au modèle courant, pose l'alias `production` si le score est meilleur |
| Prédire | flow Prefect `predire-<domaine>` | Charge `models:/<nom>@production`, écrit `marts.prevision_*` ; dbt teste (`not_null`, plage de valeurs), Superset affiche |

Les bibliothèques ML (`mlflow`, `scikit-learn`, `lightgbm`) vont dans l'image du worker Prefect
et dans celle de JupyterLab. La promotion d'un modèle est une **décision prise par le flow sur
un critère écrit** (score sur jeu de validation), relue dans l'interface MLflow ; aucun
automate externe ne promeut.

### Lignage et catalogue, sans nouveau code

- Le flow d'entraînement émet des événements OpenLineage vers Marquez (profil `gouvernance`,
  [ADR 0011](0011-dbt-docs-et-marquez.md)) : `marts.x` → job `entrainer-modele` → artefact
  `modele:<nom>@<version>` → `marts.prevision_*`.
- OpenMetadata (profil `catalogue`, [ADR 0018](0018-openmetadata-profil-catalogue.md)) possède
  un connecteur MLflow natif : les modèles apparaissent à côté des tables. Configuration seule.
- L'assistant ([ADR 0020](0020-assistant-augmente.md)) reçoit, plus tard, un serveur MCP
  MLflow **en lecture seule** : lister les modèles, versions, scores, comparer deux runs. Ni
  entraînement ni promotion depuis le LLM.

## Alternatives écartées

- **Pas d'outil, modèles `pickle` dans S3 + table de suivi maison** : réinvente le registre
  sans l'interface de comparaison des runs ; MLflow coûte 0,8 Go et une base.
- **Kubeflow, Metaflow, ZenML** : orchestrateur de plus alors que Prefect existe déjà
  ([ADR 0001](0001-compose-plutot-que-kubernetes.md)) ; Kubeflow suppose Kubernetes.
- **API d'inférence dédiée (FastAPI, MLflow `models serve`, Seldon)** : rien dans la plateforme
  ne demande une prédiction à la volée ; les prédictions sont des tables, produites en lot,
  testées par dbt. Un endpoint ne se justifiera que pour une application externe en temps réel.
- **Feature store (Feast)** : les features sont des modèles dbt dans `marts`, versionnés par
  git et documentés par dbt docs ; un second catalogue de features serait redondant.
- **Profil `ia` élargi** : mélangerait LLM (plusieurs Go de modèles, CPU saturé) et ML tabulaire
  (léger) dans le même interrupteur ; on veut pouvoir lancer `ml` sans Ollama.

## Conséquences

- Un endroit officiel pour tracer et versionner les modèles, avec les mêmes garde-fous (SSO,
  base dédiée, S3 dédié) que les autres services.
- Le profil coûte ≈ 0,8 Go de RAM et une base PostgreSQL supplémentaire ; il reste optionnel,
  `make ml` le démarre avec `core`.
- Un volume PostgreSQL créé avant cette ADR n'a pas la base `mlflow` : `make clean` puis
  redémarrage, ou création manuelle du rôle et de la base (même limite que pour les profils
  précédents).
- Les étapes suivantes (flows `entrainer-modele` / `predire-*`, image du worker, JupyterLab,
  Marquez, OpenMetadata, Grafana, MCP) sont décrites dans la feuille de route ; cette ADR ne
  livre que le service et ses règles.
