# ADR 0004 : Polars et ADBC plutôt que pandas ou Dask pour l'ingestion

- **Statut** : accepté
- **Date** : 2026-10-31

## Contexte

Le worker Prefect est plafonné à 1 Go de RAM (`services/prefect/compose.yml`). Il doit pourtant télécharger, décoder, mettre à plat et charger dans S3 et PostgreSQL des sources de taille significative, comme le fichier départemental de la Base Adresse Nationale (~273 000 lignes en CSV gzip) ou les chroniques hydrométriques paginées d'Hub'Eau, sans saturer la mémoire du conteneur.

## Décision

Les flows d'ingestion utilisent **Polars** pour la lecture et la mise en forme en mémoire, associé au pilote **ADBC** (`adbc-driver-postgresql`) pour les échanges avec PostgreSQL :

- lecture directe des CSV compressés et normalisation des réponses JSON (`pl.read_csv`, `pl.from_dicts`, `pl.json_normalize`) avec typage explicite des colonnes sensibles comme les codes INSEE ;
- écriture Parquet native compressée en `zstd` vers RustFS (`df.write_parquet`) ;
- chargement en base via `df.write_database(..., engine="adbc")` et lecture via `pl.read_database_uri(..., engine="adbc")`, sans passer par SQLAlchemy pour les transferts de volumes.

## Raisons

| Critère | pandas + SQLAlchemy | Dask | Polars + ADBC |
|---|---|---|---|
| Empreinte mémoire | élevée (copies fréquentes, types objets coûteux sur les chaînes) | modérée mais surcoût d'ordonnancement | faible (format colonnaire Apache Arrow) |
| Vitesse d'écriture PostgreSQL | lente avec `to_sql` standard | dépend du connecteur | élevée (protocole binaire `COPY` via ADBC) |
| Typage des valeurs manquantes | conversions implicites (`int` vers `float` en présence de `NaN`) | hérite des limites de pandas | types nullables stricts par colonne |
| Complexité | faible | scheduler inutile sur un seul conteneur | bibliothèque Python autonome |

## Conséquences

- Un conteneur worker limité à 1 Go de RAM absorbe les 273 000 adresses BAN et produit le fichier Parquet correspondant en quelques secondes.
- Particularité d'ADBC prise en compte dans `flows/outils/chargement.py` : le mode `append` ne crée pas automatiquement une table absente. La fonction `ecrire_table` teste donc l'existence de la cible avec `to_regclass` pour utiliser `replace` au premier passage, puis `TRUNCATE` + `append` aux passages suivants.
- Les opérations DDL ou requêtes ponctuelles paramétrées (`CREATE TABLE`, `TRUNCATE`, `create_hypertable`) passent directement par `psycopg` 3.
