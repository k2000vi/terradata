# ADR 0018 — OpenMetadata en profil optionnel `catalogue`, complémentaire de Marquez

- **Statut** : accepté
- **Date** : 2026-11-01

## Contexte

L'[ADR 0011](0011-dbt-docs-et-marquez.md) a écarté OpenMetadata du socle pour son empreinte
(serveur Java, moteur de recherche, Airflow). Le besoin demeure pourtant pour une collectivité :
un **catalogue consultable par des non-développeurs** (recherche plein texte, glossaire,
propriétaires, tags, résultats des tests de qualité) que dbt docs ne couvre pas et que Marquez
(graphe d'exécution) ne vise pas.

La question était donc : peut-on l'offrir **en option**, sans alourdir `core`, sans Airflow,
et sans casser `make demo-lineage` ?

## Décision

OpenMetadata est ajouté dans un **profil Compose `catalogue`**, désactivé par défaut :

| Composant | Choix | Pourquoi |
|---|---|---|
| Serveur | `openmetadata/server:2.0.7`, heap 1 Go, limite 2 Go | la plus petite configuration documentée qui tienne en charge |
| Recherche | OpenSearch 2.19 (plugin sécurité désactivé, heap 512 Mo) | licence Apache-2.0, réseau Docker interne uniquement |
| Base de métadonnées | base `openmetadata` sur l'instance PostgreSQL partagée | [ADR 0013](0013-instance-postgresql-unique.md) : une instance, une base par service |
| Ingestion | **pas d'Airflow** : conteneur one-shot `openmetadata-ingestion` (`docker compose run`) qui exécute `services/openmetadata/catalogue/ingerer.py` | Airflow coûte ≈ 1,5 Go et un scheduler de plus ; la plateforme a déjà Prefect |
| Sources | PostgreSQL (`analytic`, schémas `brut`, `staging`, `marts`, `rls`, rôle `catalogue` en lecture seule) puis dbt (`manifest.json`, `catalog.json`, `run_results.json`) | descriptions, tags, tests et lineage modèle → modèle arrivent **gratuitement** des artefacts déjà produits par `make demo-donnees` |
| Accès web | `catalogue.<domaine>` derrière oauth2-proxy (Keycloak), puis compte `admin` local d'OpenMetadata | [ADR 0008](0008-keycloak-identite.md) : les outils techniques passent par le SSO ; le mot de passe par défaut `admin` est remplacé au premier lancement par `OPENMETADATA_ADMIN_MDP` |

### Marquez n'est pas remplacé

La feuille de route envisageait qu'OpenMetadata **remplace** Marquez quand il est activé.
Ce n'est pas retenu : OpenMetadata ne consomme OpenLineage **que depuis un topic Kafka**
(connecteur « OpenLineage »), pas en HTTP comme Marquez. Les deux outils sont donc
**complémentaires** :

- **Marquez** = lineage **d'exécution** : chaque run (flow Prefect, `dbt-ol`) avec ses entrées/sorties
  réelles, y compris les objets S3 ;
- **OpenMetadata** = **catalogue** : recherche, descriptions, tests, lineage **déclaratif** issu du
  manifest dbt.

Une évolution possible (non codée) : publier les événements OpenLineage sur un topic Redpanda
(profil `streaming`) et brancher le connecteur OpenLineage d'OpenMetadata dessus, ce qui
fusionnerait les deux vues.

## Conséquences

- Empreinte ≈ 3,5 Go au repos (OpenMetadata 1,1 Go + OpenSearch 0,9 Go + ingestion ponctuelle) :
  sur un poste à 16 Go, `core + catalogue` ≈ 10 Go ; **ne pas** cumuler avec `ia` ou `streaming`.
  L'image `ingestion-base` pèse 6,5 Go sur disque (tous les connecteurs) : premier `pull` long.
- Deux rôles PostgreSQL supplémentaires (`openmetadata` propriétaire de sa base, `catalogue`
  lecture seule) et la variable `OPENMETADATA_ADMIN_MDP` (OpenMetadata exige un caractère
  spécial : `make secrets` ajoute un `!`).
- `make demo-catalogue` = démarrage, ingestion PostgreSQL puis dbt, résumé des tables et du
  lineage, URL d'accès. Rejouable : l'ingestion est idempotente.
- Le healthcheck utilise `wget` (image Alpine sans curl) sur le port d'administration 8586.
- OpenMetadata expose ses métriques Prometheus sur `/prometheus` (port 8586) : cible à ajouter au
  profil `observabilite` si les deux profils tournent ensemble (hors poste 16 Go).
- Authentification OIDC native Keycloak (custom-oidc) possible mais non retenue : double
  configuration (navigateur + découverte côté serveur) pour un gain limité, le SSO étant déjà
  assuré par oauth2-proxy. Documentée comme évolution.
