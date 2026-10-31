# ADR 0015 — RustFS plutôt que MinIO pour la zone brute S3

- **Statut** : accepté
- **Date** : 2026-10-31

## Contexte

Le plan initial prévoyait MinIO comme stockage objet compatible S3 pour la zone brute
(archivage Parquet des sources telles que téléchargées). Au moment de l'implémenter, les
images `minio/minio` ne sont plus publiées sur Docker Hub ni sur quay.io (l'éditeur a
cessé la distribution communautaire). Dépendre d'un miroir non officiel (`bitnamilegacy`)
ou d'une image figée contredit l'objectif « clonable et reproductible ».

## Décision

**RustFS** (`rustfs/rustfs`, Apache 2.0) remplace MinIO : serveur objet compatible S3 en
Rust, une image, une console web, variables d'environnement équivalentes
(`RUSTFS_ACCESS_KEY`, `RUSTFS_SECRET_KEY`, `RUSTFS_VOLUMES`).

Le reste de la plateforme ne connaît que le protocole S3 : `boto3` côté Prefect, extension
`httpfs` côté DuckDB, variables `S3_*` dans `.env`. Changer de fournisseur S3 se limite à
`services/rustfs/compose.yml`.

## Raisons

| Option | Image maintenue | Licence | Console | Remarque |
|---|---|---|---|---|
| MinIO | non (retirée) | AGPL | oui | plus distribuée |
| Garage | oui | AGPL | non | orienté géo-réplication, config plus lourde |
| SeaweedFS | oui | Apache 2.0 | oui | plusieurs processus (master, volume, filer) |
| RustFS | oui | Apache 2.0 | oui | un binaire, API MinIO-like, jeune projet |

## Conséquences

- Organisation du bucket `brut` : `s3://brut/<source>/annee=AAAA/mois=MM/<source>_<horodatage>.parquet`
  (partitions Hive, lues par DuckDB avec `hive_partitioning = true`).
- L'archivage précède l'écriture PostgreSQL : si la base est perdue, le lac permet de
  rejouer sans retélécharger ; si RustFS est indisponible, l'ingestion échoue (la zone brute
  est obligatoire, pas optionnelle).
- RustFS est jeune : la version est épinglée (`VERSION_RUSTFS`) et l'API utilisée se limite
  au sous-ensemble S3 de base (bucket, put, list, get).
- Si RustFS disparaissait à son tour, Garage ou SeaweedFS se substituent sans toucher aux
  flows.
