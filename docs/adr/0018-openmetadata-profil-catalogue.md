# ADR 0018 : OpenMetadata en profil optionnel `catalogue`, en complément de Marquez

- **Statut** : accepté
- **Date** : 2026-11-01

## Contexte

L'[ADR 0011](0011-dbt-docs-et-marquez.md) a retenu `dbt docs` et Marquez pour ne pas alourdir le socle par défaut. Pour des utilisateurs métiers ou un référent données, il manque toutefois un portail offrant recherche plein texte transverse, glossaire métier, affectation de propriétaires et consultation centralisée des tests de qualité, fonctions hors périmètre de Marquez.

L'objectif est donc de proposer OpenMetadata de façon optionnelle, sans imposer Apache Airflow et sans dupliquer ni casser le lignage OpenLineage existant.

## Décision

OpenMetadata 2.0 est intégré dans un profil Compose dédié `catalogue`, désactivé par défaut :

| Composant | Configuration retenue | Justification |
|---|---|---|
| Serveur applicatif | `openmetadata/server:2.0.7` (heap JVM 1 Go, limite 2 Go) | Dimensionnement minimal stable pour une instance mono-poste |
| Moteur d'indexation | OpenSearch 2.19 (heap 512 Mo, isolé sur le réseau interne) | Licence Apache 2.0, requis par OpenMetadata |
| Base de métadonnées | Base `openmetadata` sur l'instance PostgreSQL unique | Mutualisation conforme à l'[ADR 0013](0013-instance-postgresql-unique.md) |
| Collecte des métadonnées | Conteneur ponctuel `openmetadata-ingestion` exécutant `services/openmetadata/catalogue/ingerer.py`, sans Airflow | Évite 1,5 Go de RAM supplémentaires et un second ordonnanceur face à Prefect |
| Périmètre catalogué | Schémas PostgreSQL (`brut`, `staging`, `marts`, `rls` via le rôle lecture seule `catalogue`), artefacts dbt (`manifest.json`, `catalog.json`, `run_results.json`) et registre MLflow si le profil `ml` répond | Réutilisation directe des descriptions, tests et dépendances déjà calculés |
| Authentification web | OIDC natif sur Keycloak (`catalogue.<domaine>`, client `openmetadata`) | Connexion directe sans double portail ; `admin` reçoit les droits d'administration (`AUTHORIZER_ADMIN_PRINCIPALS`), les autres comptes sont créés en lecture seule |
| Authentification d'ingestion | Jeton obtenu auprès de Keycloak permettant de récupérer le JWT interne de `ingestion-bot` | Aucun mot de passe statique propre à OpenMetadata à maintenir |

### Articulation avec Marquez

OpenMetadata ne consommant les événements OpenLineage que depuis un topic Kafka et non par API HTTP directe comme Marquez, les deux briques conservent un rôle distinct :

- **Marquez** (profil `gouvernance`) trace le lignage d'exécution réel run par run, y compris les fichiers Parquet déposés dans S3 et les entraînements ML ;
- **OpenMetadata** (profil `catalogue`) porte la recherche documentaire, le glossaire, les tests dbt et le lignage déclaratif entre tables et modèles.

## Conséquences

- Le profil `catalogue` mobilise environ 3,5 Go de RAM au repos (et télécharge une image d'ingestion volumineuse au premier lancement). Sur une machine de 16 Go, il est recommandé de l'exécuter uniquement avec le profil `core`, sans cumuler `ia` ni `streaming`.
- La cible `make demo-catalogue` démarre le service, lance l'ingestion idempotente et affiche un récapitulatif des actifs catalogués.
- Particularité d'exploitation d'OpenMetadata : au premier démarrage, le serveur persiste sa configuration d'authentification dans la table `openmetadata_settings` (`authenticationConfiguration` et `authorizerConfiguration`) et ignore ensuite les changements de variables d'environnement sur un volume existant. Toute modification ultérieure de la configuration OIDC sur une instance déjà initialisée suppose de purger ces deux entrées en base ou de réinitialiser le volume.
