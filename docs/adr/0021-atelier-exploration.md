# ADR 0021 : Atelier d'exploration : JupyterLab derrière SSO en lecture seule

- **Statut** : accepté
- **Date** : 2026-11-09

## Contexte

Avant d'écrire un nouveau flow d'ingestion ou un contrat de données ([ADR 0019](0019-agents-de-construction.md)), il est utile d'inspecter interactivement la source : structure JSON ou CSV, taux de valeurs manquantes, clés candidates et volumétrie. Le même besoin d'exploration ponctuelle se présente pour auditer les fichiers Parquet de la zone brute S3 ou ajuster un prompt RAG.

Si les notebooks répondent bien à cet usage exploratoire, leur utilisation non encadrée dérive fréquemment en dette technique : exécution planifiée de carnets en guise de pipelines de production, secrets copiés dans des cellules ou validation dans Git de sorties contenant des données sensibles.

## Décision

### Instance JupyterLab mono-utilisateur sous SSO

Le service `jupyter` (construit sur `quay.io/jupyter/minimal-notebook` avec DuckDB, Polars, PyArrow, SQLAlchemy, `psycopg`, `httpx`, `boto3`, PyYAML et `nbstripout`) est fourni dans le profil optionnel `atelier`, désactivé par défaut. Il est publié sur `jupyter.<domaine>` derrière `oauth2-proxy` (`sso@docker`, restreint au groupe `administrateurs`) ; le port du conteneur n'étant pas exposé sur l'hôte, l'authentification interne par jeton Jupyter est désactivée au profit du SSO.

### Accès PostgreSQL strictement en lecture seule

Le script d'initialisation `services/postgresql/init/01_creer_bases.sh` crée un rôle dédié `atelier` disposant uniquement de `CONNECT` sur `analytic`, de `USAGE` sur les schémas `brut`, `staging`, `marts`, `rls` et `rag`, et de `SELECT` accordé via `ALTER DEFAULT PRIVILEGES` sur les tables produites par `dbt`, `prefect_worker` et `streaming`. Toute tentative d'`INSERT`, `UPDATE` ou `CREATE TABLE` depuis un carnet est ainsi bloquée directement par PostgreSQL.

### Cloisonnement strict vis-à-vis de la production et hygiène Git

- Aucun carnet n'est orchestré ni importé par la chaîne de production. La suite `tests/test_atelier.py` échoue en CI si un fichier `.ipynb` se trouve hors de `notebooks/` ou si l'un des répertoires applicatifs (`flows/`, `dbt/`, `streaming/`, `assistant/`, `scripts/`, `services/` hors `services/jupyter/`) référence `notebooks/`, `nbconvert` ou `papermill`.
- Le nettoyage automatique des sorties à l'indexation Git passe par un filtre déclaré dans `.gitattributes` (`*.ipynb filter=nbstripout`), activé localement via `make atelier-hook`. En filet de sécurité, `tests/test_atelier.py` vérifie qu'aucune cellule versionnée ne conserve de sortie, de compteur d'exécution ni de secret en clair.

### Trois carnets d'exploitation testés en intégration continue

| Carnet | Objectif opérationnel | Résultat produit |
|---|---|---|
| `01_explorer_une_source` | Profiler une source open data (schéma Polars, valeurs nulles, clés candidates, code INSEE, coordonnées) | Ébauche de contrat enregistrée dans `notebooks/brouillons/` (exclu de Git) |
| `02_zone_brute_duckdb` | Inventorier le bucket `s3://brut` via `read_blob` et `read_parquet` (`hive_partitioning=true`) | Contrôle de cohérence des volumes et des agrégats entre les Parquet S3 et `brut.*` |
| `03_prompt_rag` | Tester la recherche vectorielle `pgvector` et le comportement des prompts RAG | Mesure du `rappel@3` sur un jeu de questions et vérification du refus hors contexte (sauté proprement si le profil `ia` est inactif) |

Ces trois carnets sont analysés par `ruff` et exécutés de bout en bout en CI via `make atelier-executer` (`jupyter nbconvert --execute` vers `/tmp`).

## Alternatives écartées

- **JupyterHub** : gestion multi-conteneurs (~2 Go de RAM supplémentaires) inutile à l'échelle visée alors que `oauth2-proxy` assure déjà le contrôle d'accès.
- **Papermill ou exécution planifiée de notebooks** : brouille la frontière entre brouillon interactif et traitement industrialisé, rôle assuré par Prefect et dbt ([ADR 0005](0005-prefect-orchestration.md), [ADR 0016](0016-nifi-reporte.md)).
- **Exécution locale dans l'IDE uniquement** : dépendante du poste client et dépourvue des garanties réseau et lecture seule du conteneur `atelier`.
- **Framework `pre-commit`** : ajouter l'outil pour un seul hook est superflu alors que le filtre natif `.gitattributes` couvre le besoin sans dépendance externe.

## Conséquences

- Environnement d'exploration prêt à l'emploi (~1 Go de RAM et ~1,5 Go disque lorsque le profil `atelier` est démarré) sans risque d'altération des schémas analytiques.
- Après un clonage neuf du dépôt, un contributeur qui modifie un carnet doit exécuter une fois `make atelier-hook` pour enregistrer le filtre dans `.git/config` ; en cas d'oubli, le test CI bloque immédiatement toute sortie non nettoyée.
