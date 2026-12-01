# ADR 0003 : Structuration en couches (`brut`, `staging`, `marts`) avec dbt et lecture du lac via DuckDB

- **Statut** : accepté
- **Date** : 2026-10-31

## Contexte

La plateforme ingère des jeux de données hétérogènes (API GeoJSON/JSON, fichiers CSV compressés, flux CDC, prévisions ML) pour les exposer à Superset, Grafana et à l'assistant MCP. Sans séparation claire des responsabilités dans la base analytique, les règles de typage, de dédoublonnage et de calcul métier se retrouvent dispersées entre les scripts d'ingestion et les requêtes des tableaux de bord. Par ailleurs, il faut pouvoir inspecter ou rejouer l'historique des fichiers bruts archivés sur S3 sans déployer un moteur distribué lourd comme Apache Spark.

## Décision

Les transformations suivent une architecture ELT à trois niveaux dans la base `analytic`, complétée par DuckDB pour l'interrogation directe du stockage objet :

1. **Zone brute S3 (`s3://brut/`) et schéma `brut`** :
   - chaque flow d'ingestion archive d'abord la donnée telle que reçue en Parquet compressé (`zstd`) dans RustFS sous un partitionnement Hive `annee=AAAA/mois=MM/` ([ADR 0015](0015-rustfs-plutot-que-minio.md)), puis alimente `brut.<source>` dans PostgreSQL ;
   - seuls les rôles `prefect_worker` et `streaming` peuvent écrire dans `brut`.
2. **Schéma `staging` (vues dbt)** :
   - un modèle `stg_<source>.sql` par table brute, matérialisé en vue pour éviter de dupliquer le stockage ;
   - renommage homogène en français, typage strict, filtrage des clés nulles, dédoublonnage et construction des géométries PostGIS (`stg_communes`).
3. **Schéma `marts` et `rls` (tables dbt)** :
   - tables en étoile (`dim_territoire`, `dim_commune`, `fct_adresses_commune`, `fct_debit_journalier`, `prevision_debit_journalier`) et table de contrôle d'accès `rls.perimetre_utilisateur` ;
   - seul le rôle `dbt` est propriétaire et autorisé à écrire dans `staging`, `marts` et `rls` ; Superset (`superset_ro`), Grafana et l'assistant MCP ne lisent que ces couches validées.
4. **DuckDB pour l'exploration du lac** :
   - l'extension `httpfs` permet d'interroger directement les fichiers Parquet partitionnés sur RustFS (`flows/outils/lac.py` et carnets de l'atelier) sans serveur supplémentaire.

## Raisons

| Approche | Empreinte mémoire | Maintenance | Adéquation aux volumes territoriaux |
|---|---|---|---|
| Spark / PySpark | élevée (JVM, plusieurs Go) | cluster et connecteurs à gérer | surdimensionné sous plusieurs dizaines de Go |
| Transformations Python ad hoc | faible | logique dispersée, pas de tests déclaratifs ni de lignage natif | fragile dès que les tables se multiplient |
| dbt Core sur PostgreSQL + DuckDB sur S3 | ~150 Mo lors du build | SQL versionné, tests intégrés, documentation statique | adapté de quelques milliers à plusieurs millions de lignes |

Séparer le stockage d'historique (Parquet S3 lu à la demande par DuckDB) de l'état courant exposé aux utilisateurs (`marts` PostgreSQL construit par dbt) garde la base analytique légère tout en conservant la capacité de rejeu complet.

## Conséquences

- Aucun processus applicatif (y compris les flows ML de l'[ADR 0024](0024-mlflow-profil-ml.md)) n'écrit directement dans `marts` : toute donnée produite entre par `brut` afin de bénéficier du typage et des tests dbt.
- Les modèles `staging` étant des vues sur `brut`, le rechargement d'une table brute utilise `TRUNCATE` + insertion (`flows/outils/chargement.py`) plutôt qu'un `DROP TABLE` qui échouerait sur les dépendances PostgreSQL.
- Chaque exécution du flow `transformation-dbt` lance `dbt build` (seeds, modèles et tests en une passe) puis régénère la documentation statique servie sur `docs.<domaine>`.
