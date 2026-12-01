# ADR 0016 : Report d'Apache NiFi au profit de Prefect et Polars

- **Statut** : accepté
- **Date** : 2026-10-31

## Contexte

Apache NiFi avait été envisagé initialement pour gérer de façon visuelle la collecte des données externes (API REST, fichiers plats, transferts distants). Or les flux d'ingestion de la plateforme sont déjà couverts de bout en bout par des flows Prefect appuyés sur Polars ([ADR 0004](0004-polars-et-adbc.md), [ADR 0005](0005-prefect-orchestration.md)) : mise en cache locale, archivage Parquet sur RustFS, chargement PostgreSQL via ADBC, création d'hypertables TimescaleDB et émission du lignage OpenLineage.

Ajouter NiFi introduirait une interface graphique et un riche catalogue de connecteurs, mais au prix d'une empreinte JVM de 2 à 3 Go de RAM, d'un mode de versionnement séparé (NiFi Registry) et d'une seconde technologie d'ingestion à maintenir.

## Décision

Apache NiFi n'est pas déployé dans la pile actuelle. Toute source batch entre par un flow Python versionné sous `flows/ingestion/`.

NiFi ne sera introduit, dans un profil Compose optionnel dédié, que si un besoin opérationnel précis dépasse le cadre simple de Prefect : collecte multi-protocoles avec gestion fine des reprises (SFTP, MQTT, surveillance continue de répertoires) ou exploitation directe des flux d'acquisition par des profils ne développant pas en Python.

## Raisons

- **Non-recouvrement des outils** : faire cohabiter deux moteurs d'ingestion complique le diagnostic en cas d'incident et disperse la configuration des accès.
- **Budget mémoire** : sur une cible de 16 Go de RAM, les profils `streaming` ou `ia` occupent déjà plusieurs gigaoctets ; économiser la JVM de NiFi préserve la capacité à faire tourner l'essentiel sur un seul poste.
- **Testabilité et lignage** : un flow Python se valide avec `pytest` et `ruff` en intégration continue et émet directement ses événements vers Marquez ([ADR 0011](0011-dbt-docs-et-marquez.md)), là où les graphes NiFi restent plus lourds à tester hors environnement.

## Conséquences

- Le rôle et la base `nifi_registry` déclarés dans `services/postgresql/init/01_creer_bases.sh` sont conservés en réserve : leur coût à vide est nul et leur présence évitera d'avoir à réinitialiser le volume PostgreSQL si un profil `nifi` est ajouté ultérieurement.
- L'ajout futur de NiFi resterait non intrusif, sous la forme d'un dossier autonome `services/nifi/compose.yml`.
