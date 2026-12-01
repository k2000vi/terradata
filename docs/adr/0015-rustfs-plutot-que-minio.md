# ADR 0015 : RustFS plutôt que MinIO pour la zone brute S3

- **Statut** : accepté
- **Date** : 2026-10-31

## Contexte

L'architecture prévoit un stockage objet compatible S3 pour archiver les sources en Parquet avant chargement en base (zone brute) et héberger les artefacts MLflow. MinIO constituait historiquement le choix habituel en auto-hébergement, mais l'arrêt de la publication officielle des images communautaires `minio/minio` sur Docker Hub et Quay rendait un déploiement neuf dépendant de miroirs tiers non officiels ou d'anciennes versions figées.

## Décision

**RustFS** (`rustfs/rustfs`, sous licence Apache 2.0) assure le stockage objet compatible S3 dans le profil `core` : binaire léger écrit en Rust, console d'administration web intégrée et paramétrage direct par variables d'environnement (`RUSTFS_ACCESS_KEY`, `RUSTFS_SECRET_KEY`).

Tous les clients internes communiquent exclusivement via le protocole standard S3 (`boto3` côté worker Prefect et MLflow, extension `httpfs` côté DuckDB) alimenté par les variables génériques `S3_*` du fichier `.env`. Le choix de l'implémentation serveur reste ainsi confiné à `services/rustfs/compose.yml`.

## Raisons

| Solution | Image officielle maintenue | Licence | Console web | Observation |
|---|---|---|---|---|
| MinIO | non (distribution communautaire interrompue) | AGPLv3 | oui | impose un build maison ou un miroir tiers |
| Garage | oui | AGPLv3 | non native | pensé pour la réplication géo-distribuée, mise en route plus verbeuse |
| SeaweedFS | oui | Apache 2.0 | oui | architecture multi-rôles (master, volume, filer) |
| RustFS | oui | Apache 2.0 | oui | conteneur unique léger, compatible API S3 |

## Conséquences

- Les fichiers bruts sont rangés dans `s3://brut/<source>/annee=AAAA/mois=MM/<source>_<horodatage>.parquet`, arborescence Hive reconnue nativement par DuckDB et Polars.
- L'écriture dans RustFS précède systématiquement le chargement dans PostgreSQL (`flows/outils/chargement.py`) : en cas d'indisponibilité du stockage S3, la tâche échoue après relances afin de garantir que toute table `brut` possède son archive correspondante.
- Le projet RustFS étant récent, la version d'image est figée dans `.env.example` (`VERSION_RUSTFS`) et l'utilisation se limite aux opérations S3 fondamentales (`HeadBucket`, `CreateBucket`, `PutObject`, `ListObjectsV2`, `GetObject`), ce qui permettrait de basculer vers Garage ou SeaweedFS sans retoucher le code Python.
