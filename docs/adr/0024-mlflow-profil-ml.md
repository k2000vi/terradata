# ADR 0024 : Apprentissage automatique : MLflow en profil `ml`, entraînement et prédiction via Prefect

- **Statut** : accepté
- **Date** : 2026-11-11

## Contexte

En complément du décisionnel dbt et de l'IA générative locale, la plateforme doit encadrer des modèles d'apprentissage supervisé tabulaire (prévision de séries hydrométriques, détection de comportements atypiques, estimation de valeurs manquantes) entraînés sur les tables `marts` avec `scikit-learn` et restitués dans Superset et Grafana.

Gérer ces modèles sous forme de fichiers `pickle` isolés fait rapidement perdre le lien entre une prédiction, le jeu de données d'entraînement, les hyperparamètres retenus et l'évolution de la performance dans le temps. Par ailleurs, l'[ADR 0021](0021-atelier-exploration.md) interdisant d'exécuter des notebooks en production, il faut définir le circuit complet entre les essais exploratoires et la mise en production automatisée.

## Décision

### Service MLflow allégé dans un profil `ml` dédié

Le service `mlflow` (image construite sur `python:3.12-slim` avec `mlflow`, `psycopg2-binary` et `boto3`, exécutée sous un compte non-root afin de ne pas dépendre de `ghcr.io` derrière certains proxys) est isolé dans un profil Compose optionnel `ml`, exposé sur `mlflow.<domaine>` derrière `oauth2-proxy` (groupe `administrateurs`).

Afin de contenir l'empreinte mémoire autour de 360 Mo au repos (plafond fixé à 768 Mo), le serveur est lancé avec un unique worker Uvicorn (`--workers 1` au lieu de 4 par défaut) et désactive l'exécuteur interne de tâches Huey (`MLFLOW_SERVER_ENABLE_JOB_EXECUTION=false`, utile uniquement aux fonctions d'évaluation GenAI de MLflow 3). Ce profil reste distinct du profil `ia` pour permettre d'utiliser le ML tabulaire léger sans démarrer Ollama.

### Mutualisation PostgreSQL et proxy d'artefacts S3

- Les métadonnées (expériences, runs, métriques, registre de modèles) sont stockées dans la base dédiée `mlflow` sur l'instance PostgreSQL unique ([ADR 0013](0013-instance-postgresql-unique.md)).
- Les artefacts (modèles sérialisés, courbes) sont déposés dans le bucket S3 `mlflow` sur RustFS ([ADR 0015](0015-rustfs-plutot-que-minio.md)), initialisé de façon idempotente au démarrage par `services/mlflow/demarrer.py`.
- Le serveur MLflow fonctionne avec `--serve-artifacts` : il sert d'intermédiaire vers RustFS, de sorte que le worker Prefect et JupyterLab n'ont besoin que de `MLFLOW_TRACKING_URI=http://mlflow:5000`, sans détenir les clés S3 de ce bucket.

### Répartition des rôles entre exploration, entraînement et prédiction

| Étape | Environnement | Responsabilité |
|---|---|---|
| Exploration | JupyterLab (profil `atelier`) | Essais libres enregistrés dans une expérience `brouillons`, sans droit de promotion au registre de production |
| Entraînement | Flow Prefect `entrainer-<domaine>` | Lecture de `marts`, calcul des variables, journalisation MLflow, évaluation sur jeu de validation temporel et affectation conditionnelle de l'alias `production` |
| Prédiction | Flow Prefect `predire-<domaine>` | Chargement de `models:/<nom>@production`, écriture dans `brut.prevision_<domaine>`, puis typage et tests dbt vers `marts.prevision_<domaine>_journalier` |

Conformément à l'[ADR 0003](0003-couches-brut-staging-marts.md), le worker Prefect n'écrit jamais directement dans `marts` : faire transiter les prévisions par `brut` leur applique le même cycle de typage, de documentation et de tests dbt (`not_null`, bornes de vraisemblance) que n'importe quelle autre source.

### Premier cas implémenté : prévision de débit à J+7 (`flows/ml/`)

Le modèle `prevision-debit` (`HistGradientBoostingRegressor` de `scikit-learn`) prévoit le débit journalier par station à horizon 7 jours à partir de `marts.fct_debit_journalier` :

- les variables explicatives et la cible sont exprimées en variations relatives au débit du jour (différences de `log1p` sur J-1, J-7, moyenne glissante 7 jours et saisonnalité), ce qui équilibre le poids des crues et des étiages et évite les limites d'extrapolation des arbres en valeur absolue ;
- la fonction `decider_promotion` compare la MAE en m³/s sur une découpe temporelle stricte : une nouvelle version ne reçoit l'alias `production` que si elle améliore le score du modèle en place (ou bat la prévision naïve par persistance lors du premier run), en consignant le motif dans le tag `raison_promotion` ;
- la sérialisation utilise `cloudpickle` (le format `skops` activé par défaut dans MLflow 3 bloquant le rechargement de `HistGradientBoostingRegressor` via `load_model` faute d'option de liste de types approuvés) ;
- le conteneur worker fixe `OMP_NUM_THREADS=1` et `OPENBLAS_NUM_THREADS=1` pour éviter que `scikit-learn` et NumPy ne saturent tous les cœurs de l'hôte en ignorant la limite CPU Docker.

### Intégration au lignage, au catalogue, à Grafana et au MCP

- **Marquez** ([ADR 0011](0011-dbt-docs-et-marquez.md)) reçoit les événements OpenLineage reliant `marts.fct_debit_journalier`, le job `entrainer-debit`, le dataset `mlflow://prevision-debit`, le job `predire-debit`, `brut.prevision_debit` et `marts.prevision_debit_journalier`.
- **OpenMetadata** ([ADR 0018](0018-openmetadata-profil-catalogue.md)) catalogue automatiquement les modèles MLflow (algorithme, hyperparamètres, versions) lors de `make demo-catalogue` lorsque le serveur MLflow répond.
- **Grafana** ([ADR 0010](0010-loki-plutot-qu-elastic.md)) expose le tableau de bord « Prévisions de débit (ML) » branché sur `marts.prevision_debit_journalier` : confrontation automatique prévu/observé dès réception des mesures réelles, MAE glissante sur 30 jours et biais par horizon afin de repérer toute dérive.
- **Assistant MCP** ([ADR 0020](0020-assistant-augmente.md)) : un serveur en lecture seule `modeles` expose cinq outils (`lister_modeles`, `decrire_modele`, `detail_entrainement`, `comparer_versions`, `derniers_entrainements`) avec validation stricte des identifiants par expression régulière et sans aucune action d'entraînement ou de promotion.

## Alternatives écartées

- **Stockage ad hoc de fichiers `pickle` sur S3 avec table SQL maison** : oblige à redévelopper le suivi de versions et la comparaison d'expériences que MLflow fournit pour moins de 800 Mo de RAM.
- **Kubeflow, Metaflow ou ZenML** : introduisent un second orchestrateur redondant avec Prefect ([ADR 0005](0005-prefect-orchestration.md)).
- **API d'inférence temps réel (FastAPI, `mlflow models serve`, Seldon)** : sans objet tant que les prédictions sont consommées en lot dans les tableaux de bord analytiques.
- **Feature store dédié (Feast)** : les variables agrégées sont déjà versionnées, testées et documentées dans les modèles dbt.

## Conséquences

- Le profil `ml` reste optionnel (`make ml`) et ajoute les bibliothèques `mlflow` et `scikit-learn` aux images du worker Prefect et de JupyterLab.
- Sur un volume PostgreSQL initialisé avant l'ajout de cette brique, la base et le rôle `mlflow` doivent être créés manuellement ou par réinitialisation (`make clean`).
