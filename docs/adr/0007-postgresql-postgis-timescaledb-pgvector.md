# ADR 0007 : Extensions PostGIS, TimescaleDB et pgvector dans PostgreSQL

- **Statut** : accepté
- **Date** : 2026-10-31

## Contexte

Les cas d'usage couverts par la plateforme manipulent quatre natures de données :

1. des tables relationnelles et analytiques classiques (référentiels, agrégats dbt, métadonnées) ;
2. des données géographiques (centroïdes communaux, stations de mesure, rattachement spatial aux territoires) ;
3. des séries temporelles (chroniques de débits journaliers et mesures capteurs temps réel issues de Bytewax) ;
4. des vecteurs d'embeddings de 1 024 dimensions pour la recherche documentaire (RAG).

Déployer une base spécialisée par usage (une base spatiale, InfluxDB pour les séries temporelles, Qdrant ou Milvus pour les vecteurs) multiplierait les conteneurs, les sauvegardes, les connecteurs d'authentification et la consommation mémoire.

## Décision

L'instance PostgreSQL 16 unique ([ADR 0013](0013-instance-postgresql-unique.md)) s'appuie sur l'image `timescale/timescaledb-ha`, qui intègre nativement trois extensions activées au démarrage sur la base `analytic` (`services/postgresql/init/01_creer_bases.sh`) :

- **`postgis`** : construction de points géographiques typés avec SRID explicite (`ST_SetSRID(ST_MakePoint(longitude, latitude), 4326)::geography` dans `stg_communes` et `dim_territoire`) et calculs de distance géodésique (`ST_Distance` dans `dim_commune`) ;
- **`timescaledb`** : conversion idempotente des tables chronologiques (`brut.hydrometrie_observations`, `brut.mesures_debit_temps_reel`) en hypertables partitionnées par temps via `create_hypertable(..., migrate_data => TRUE)` ;
- **`vector` (`pgvector`)** : stockage des embeddings `bge-m3` en colonnes `vector(1024)` dans `rag.documents`, indexées en HNSW (`vector_cosine_ops`) pour les recherches de similarité du RAG ([ADR 0009](0009-ia-locale-cpu.md)).

## Raisons

| Besoin | Service dédié externe | Extension PostgreSQL retenue | Gain |
|---|---|---|---|
| Spatial | Serveur SIG externe | `postgis` | jointures spatiales directement dans les modèles SQL dbt |
| Séries temporelles | InfluxDB / QuestDB | `timescaledb` | SQL standard conservé, transparente pour dbt et Superset |
| Recherche vectorielle | Qdrant / Chroma / Milvus | `pgvector` | un seul client `psycopg`, transactions ACID, ~0 Mo de RAM fixe |

## Conséquences

- Une seule requête SQL ou un seul modèle dbt peut croiser attributs métier, géométrie PostGIS et agrégations temporelles sans transfert inter-bases.
- `shared_preload_libraries=timescaledb` est configuré dès le lancement du conteneur PostgreSQL pour éviter tout redémarrage ultérieur.
- Limites d'échelle connues : au-delà de plusieurs dizaines de millions de vecteurs ou d'un flux haute fréquence massif, un moteur dédié deviendrait pertinent. Pour l'échelle d'une collectivité ou d'une PME, l'instance PostgreSQL plafonnée à 2 Go de RAM couvre l'ensemble des besoins.
