# ADR 0011 — dbt docs + Marquez (OpenLineage) plutôt qu'OpenMetadata ou DataHub

- **Statut** : accepté
- **Date** : 2026-11-01

## Contexte

Une plateforme data doit pouvoir répondre à deux questions sans ouvrir le code :
« que contient cette table et d'où vient-elle ? » (catalogue) et « si cette source tombe,
quels dashboards sont touchés ? » (lineage). Les catalogues d'entreprise (OpenMetadata,
DataHub, Amundsen) couvrent les deux mais réclament Elasticsearch/OpenSearch, un broker,
plusieurs Go de RAM et un travail de connecteurs. Sur une machine de 32 Go déjà partagée
entre une douzaine de services, c'est disproportionné.

## Décision

Deux outils légers, chacun sur son périmètre :

- **dbt docs** (déjà produit par `dbt docs generate --static`) sert de **catalogue** : colonnes,
  descriptions, tests, graphe des modèles. Exposé par un Nginx minimal sur `docs.<domaine>`.
- **Marquez** (implémentation de référence d'**OpenLineage**) sert de **lineage d'exécution**,
  dans le profil `gouvernance` :
  - les flows Prefect d'ingestion émettent un événement `START`/`COMPLETE` par run
    (`flows/outils/lineage.py`) avec en entrée l'API source et en sorties l'objet Parquet
    du lac et la table `brut` ;
  - le flow de transformation lance `dbt-ol build` (wrapper `openlineage-dbt`), qui publie
    un job par modèle et par test avec les colonnes des datasets ;
  - les namespaces de datasets sont normalisés (`postgres://postgresql:5432`, `s3://brut`,
    `https://geo.api.gouv.fr`) pour que les jobs dbt et Prefect se rejoignent sur les mêmes
    tables.

L'émission est **optionnelle** : si `OPENLINEAGE_URL` est absente ou si Marquez ne répond pas
(test socket de deux secondes), les flows continuent sans lineage et le journal l'indique.

## Raisons

| Option | RAM à vide | Dépendances | Lineage colonne | Standard |
|---|---|---|---|---|
| OpenMetadata | ~4 Go | OpenSearch, MySQL/PG, Airflow | oui | propriétaire + OpenLineage partiel |
| DataHub | ~6 Go | Kafka, Elasticsearch, MySQL/PG | oui | propriétaire |
| Marquez | ~500 Mo | PostgreSQL (base dédiée sur l'instance partagée) | niveau dataset + schémas | OpenLineage natif |
| dbt docs seul | ~10 Mo | aucune | graphe de modèles seulement | — |

OpenLineage est le standard d'échange adopté par Airflow, Dagster, Spark, dbt, Flink :
les événements produits ici seraient relus tels quels par un catalogue d'entreprise si le
projet devait y migrer. Marquez est donc un investissement réversible.

## Conséquences

- Une base `marquez` de plus sur l'instance PostgreSQL unique (ADR 0013).
- Le worker Prefect embarque `openlineage-python` et `openlineage-dbt` ; `dbt-ol` remplace
  `dbt` quand Marquez est joignable, sinon `dbt` nu.
- `dbt deps` est exécuté avant chaque build (le projet dépend désormais de
  `dbt_expectations`), le dossier `dbt_packages/` est ignoré par git.
- `make demo-lineage` démarre le profil `gouvernance`, rejoue ingestion + dbt et affiche jobs
  et datasets via `scripts/afficher_lineage.py` ; l'interface graphique est sur
  `lineage.<domaine>` (SSO administrateurs).
- Le lineage des objets S3 est par **fichier** (un objet par run) : Marquez accumule donc un
  dataset par exécution côté lac. C'est accepté pour une démo ; une normalisation par
  préfixe de source serait la première amélioration.
