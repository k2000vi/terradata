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
| Entraîner | flow Prefect `entrainer-<domaine>` | Lit `marts`, entraîne, journalise paramètres/métriques/artefact, compare au modèle courant, pose l'alias `production` si le score est meilleur |
| Prédire | flow Prefect `predire-<domaine>` | Charge `models:/<nom>@production`, écrit `brut.prevision_<domaine>` ; dbt construit et teste `marts.prevision_*` (`not_null`, plage de valeurs), Superset affiche |

Pourquoi les prévisions passent par `brut` : le worker Prefect n'a pas le droit d'écrire dans
`marts` (schéma dont dbt est propriétaire, [ADR 0003](0003-couches-brut-staging-marts.md)).
Une prévision est une donnée produite comme une autre : elle entre par `brut`, est typée en
`staging` et exposée en `marts` avec ses tests — même chemin que l'open data.

Premier domaine livré : **`debit`** (`flows/ml/`). Modèle `prevision-debit`, gradient boosting
scikit-learn sur `marts.fct_debit_journalier` qui prévoit le débit d'une station à J+7. Tout
est **relatif au débit du jour** (différences de `log1p` : variations J-1, J-7, moyenne 7 jours,
saison ; cible = variation à J+7) : une crue à 150 m³/s et un étiage à 4 m³/s pèsent autant, et
le modèle prédit une variation plutôt qu'un niveau qu'un arbre ne sait pas extrapoler. Le
premier essai en niveau absolu faisait trois fois moins bien que la persistance sur l'étiage.
Critère de promotion (`decider_promotion`), toutes erreurs en m³/s : battre le modèle en
production sur le même jeu de validation temporel ou, s'il n'y en a pas, battre la persistance
(« dans 7 jours = aujourd'hui »). Avec un an de données : MAE 0,82 contre 0,87 m³/s. Peu
d'itérations (100) et de feuilles (15) : un modèle plus gros apprend les crues d'hiver par cœur.
`marts.prevision_debit_journalier` confronte chaque prévision au débit réel dès qu'il arrive :
la qualité du modèle se lit dans Superset.

Sérialisation : `cloudpickle`, pas `skops` (défaut de MLflow 3) qui refuse de recharger
`HistGradientBoosting` sans liste de types de confiance, option que `load_model` n'a pas.

Les bibliothèques ML (`mlflow`, `scikit-learn`) vont dans l'image du worker Prefect
et dans celle de JupyterLab ; `lightgbm` sera ajouté si un domaine en a besoin. Le worker fixe
`OMP_NUM_THREADS=1` : sans cela scikit-learn lance un thread par cœur de l'hôte en ignorant le
quota `cpus` du conteneur. La promotion
d'un modèle est une **décision prise par le flow sur
un critère écrit** (score sur jeu de validation), relue dans l'interface MLflow ; aucun
automate externe ne promeut.

### Lignage et catalogue, sans nouveau code

- Les flows émettent des événements OpenLineage vers Marquez (profil `gouvernance`,
  [ADR 0011](0011-dbt-docs-et-marquez.md)) : `marts.fct_debit_journalier` → job
  `entrainer-debit` → dataset `mlflow://prevision-debit` → job `predire-debit` →
  `brut.prevision_debit` → dbt → `marts.prevision_debit_journalier`.
- OpenMetadata (profil `catalogue`, [ADR 0018](0018-openmetadata-profil-catalogue.md)) possède
  un connecteur MLflow natif : le conteneur d'ingestion l'exécute quand le serveur MLflow
  répond (service `mlflow-terradata`, une seule URL : le serveur fait registre et proxy
  d'artefacts). Les modèles apparaissent à côté des tables, avec algorithme et
  hyperparamètres ; un modèle supprimé du registre est marqué supprimé au passage suivant.
- Grafana (profil `observabilite`) porte
  le tableau de bord « Prévisions de débit (ML) », provisionné comme les autres, qui lit
  **uniquement `marts.prevision_debit_journalier`** avec le rôle `grafana` : prévisions
  produites et confrontées, MAE glissante sur 30 jours, biais et MAE par horizon, prévu contre
  observé par station, version en production. La dérive se mesure donc dans le mart testé par
  dbt, pas dans MLflow : MLflow garde la MAE **au moment de l'entraînement**, Grafana montre la
  MAE **réelle, après coup**. Aucun exporteur Prometheus dédié : une table lue à la demande
  suffit pour des prévisions quotidiennes.
- L'assistant ([ADR 0020](0020-assistant-augmente.md)) dispose du serveur MCP `modeles`,
  **en lecture seule** sur l'API REST de MLflow : `lister_modeles`, `decrire_modele` (versions,
  alias, score et raison de promotion), `detail_entrainement`, `comparer_versions` (écart de
  chaque métrique, paramètres qui diffèrent), `derniers_entrainements`. Ni entraînement ni
  promotion depuis le LLM : les noms passés dans les filtres MLflow sont validés par expression
  régulière, et le serveur n'a aucun outil d'écriture.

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
- Étape 1 : le service et ses règles. Étape 2 : flows `entrainer-debit` / `predire-debit`,
  bibliothèques ML dans les images du worker et de JupyterLab, chaîne dbt des prévisions,
  lineage Marquez. Étape 3 : connecteur MLflow d'OpenMetadata. Étape 4 : tableau de bord
  Grafana des prévisions (dérive). Étape 5 : serveur MCP `modeles` pour l'assistant. La
  brique est complète ; les évolutions (second domaine, API d'inférence si un besoin temps réel
  apparaît) passeront par une nouvelle ADR.
