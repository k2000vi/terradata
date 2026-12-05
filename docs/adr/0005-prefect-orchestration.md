# ADR 0005 : Prefect 3 plutôt qu'Airflow ou Dagster pour l'orchestration

- **Statut** : accepté
- **Date** : 2026-10-31

## Contexte

La plateforme doit planifier, exécuter, superviser et relancer plusieurs familles de traitements : ingestion d'API open data, consommation CDC, exécution de `dbt build`, indexation RAG, diagnostic d'incident et entraînement MLflow. L'orchestrateur fait partie du profil `core` : il doit démarrer rapidement sur un poste de développement, consommer peu de ressources au repos et permettre de tester les fonctions métier avec `pytest` sans infrastructure démarrée.

## Décision

**Prefect 3** assure l'orchestration en deux conteneurs légers (`services/prefect/compose.yml`) :

- `prefect-server` : API REST, ordonnanceur et interface web (protégée par `oauth2-proxy`), branchés sur la base `prefect` de l'instance PostgreSQL partagée ;
- `prefect-worker` : worker de type `process` rattaché au work pool `demo`, embarquant Python, Polars, ADBC, dbt Core, OpenLineage et scikit-learn/MLflow.

Tous les déploiements sont déclarés dans `flows/prefect.yaml` et enregistrés automatiquement de façon idempotente au démarrage du worker (`prefect --no-prompt deploy --all`).

## Raisons

| Critère | Apache Airflow | Dagster | Prefect 3 |
|---|---|---|---|
| Services requis | webserver, scheduler, triggerer (+ worker/Redis selon exécuteur) | webserver + daemon + code location | serveur + worker (`process`) |
| Mémoire au repos | ~2 à 3 Go | ~1,2 à 1,8 Go | ~700 Mo au total |
| Écriture des pipelines | DAG contraints, couplage fort au scheduler | modèle orienté actifs (`assets`) pertinent mais plus verbeux | simples décorateurs `@flow` et `@task` sur des fonctions Python |
| Tests unitaires hors conteneur | difficiles sans charger l'environnement Airflow | bons | immédiats (les fonctions restent appelables directement) |

## Conséquences

- Les pipelines restent du code Python ordinaire : un flow peut être lancé à la demande par CLI (`python -m ingestion.communes`), via un déploiement (`prefect deployment run`) ou par l'assistant MCP sur liste blanche.
- Les artefacts Markdown Prefect (`create_markdown_artifact`) produisent un compte rendu lisible dans l'interface pour les résultats `dbt build` et les diagnostics d'incident, et les hooks `on_failure` déclenchent automatiquement la chaîne d'alerte.
- Pour ne pas casser `docker compose up --wait` (qui considère tout conteneur one-shot terminé comme une anomalie selon les versions), la création du work pool `demo` et l'enregistrement des déploiements sont exécutés dans la commande de démarrage du `prefect-worker` avant `prefect worker start`.
