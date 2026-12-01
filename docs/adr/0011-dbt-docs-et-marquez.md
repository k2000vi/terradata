# ADR 0011 : dbt docs et Marquez (OpenLineage) pour la documentation et le lignage

- **Statut** : accepté
- **Date** : 2026-11-01

## Contexte

Exploiter la plateforme suppose de pouvoir répondre rapidement à deux questions complémentaires : connaître le schéma, la description et les tests d'une table donnée, et retracer ses dépendances amont et aval entre l'ingestion, les transformations et la restitution. Les portails de gouvernance complets (OpenMetadata, DataHub) demandent un moteur d'indexation et plusieurs gigaoctets de RAM, ce qui est trop lourd pour être imposé dès le socle minimal.

## Décision

La documentation technique et le lignage d'exécution sont couverts par deux briques légères :

- **`dbt docs`** (généré en mode statique par `dbt docs generate --static` et servi par un conteneur Nginx minimal sur `docs.<domaine>`) expose dans le profil `core` le dictionnaire des modèles, les colonnes, les tests et le graphe déclaratif dbt.
- **Marquez** (implémentation de référence du standard **OpenLineage**) assure le suivi du lignage d'exécution au sein du profil `gouvernance` :
  - chaque flow Prefect d'ingestion émet un événement `START` et `COMPLETE` (`flows/outils/lineage.py`) reliant la source HTTP, le fichier Parquet écrit sur S3 et la table `brut` alimentée ;
  - le flow de transformation exécute `dbt-ol build` (`openlineage-dbt`), publiant un job par modèle et par test avec le détail des colonnes ;
  - les espaces de noms sont harmonisés (`postgres://postgresql:5432`, `s3://brut`, domaines HTTP sources) afin que le graphe relie sans rupture les jobs Prefect et les modèles dbt.

Si `OPENLINEAGE_URL` n'est pas joignable (test socket de deux secondes lorsque le profil `gouvernance` est arrêté), les flows s'exécutent normalement via `dbt` standard sans émettre d'événement. Pour les besoins de recherche métier plein texte et de glossaire, OpenMetadata est proposé séparément dans un profil optionnel plus lourd ([ADR 0018](0018-openmetadata-profil-catalogue.md)).

## Raisons

| Solution | RAM au repos | Services requis | Niveau de lignage | Standard |
|---|---|---|---|---|
| DataHub | ~6 Go | Kafka, Elasticsearch, base relationnelle | colonne | format propre |
| OpenMetadata | ~3,5 Go | OpenSearch, PostgreSQL | colonne (déclaratif) | API propre + connecteurs |
| Marquez | ~500 Mo | base dédiée sur l'instance PostgreSQL existante | dataset et schémas observés à chaque run | OpenLineage natif |
| `dbt docs` seul | ~10 Mo | Nginx statique | modèles dbt uniquement (sans les flows amont ni S3) | artefacts JSON dbt |

S'appuyer sur OpenLineage garantit que l'instrumentation intégrée aux flows restera compatible sans réécriture avec d'autres outils compatibles du marché.

## Conséquences

- Ajout d'une base dédiée `marquez` sur l'instance PostgreSQL partagée ([ADR 0013](0013-instance-postgresql-unique.md)) et des paquets `openlineage-python` et `openlineage-dbt` dans l'image du worker Prefect.
- La cible `make demo-lineage` démarre le profil `gouvernance`, relance la transformation tracée et synthétise le graphe via `scripts/afficher_lineage.py` ; l'interface web est accessible sur `lineage.<domaine>` (groupe `administrateurs`).
- Côté stockage objet S3, chaque exécution créant un fichier Parquet horodaté distinct, Marquez enregistre une entrée de dataset par fichier. Un regroupement par préfixe de source constituerait l'évolution naturelle en cas d'historique volumineux.
