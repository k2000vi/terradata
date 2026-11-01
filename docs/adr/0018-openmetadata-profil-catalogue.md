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
| Accès web | `catalogue.<domaine>` en **OIDC natif** sur Keycloak (client confidentiel `openmetadata`, flux code), sans oauth2-proxy devant | une seule connexion, comme Superset, Grafana et Chainlit ; `admin` du realm est administrateur (`AUTHORIZER_ADMIN_PRINCIPALS`), les autres comptes sont créés à la première connexion en simples lecteurs |
| Compte technique | aucun mot de passe propre à OpenMetadata : le conteneur d'ingestion obtient un jeton `admin` auprès de Keycloak (flux « mot de passe », activé sur ce seul client) puis lit le JWT du bot `ingestion-bot` | un secret de moins ; OpenMetadata accepte les jetons Keycloak via `AUTHENTICATION_PUBLIC_KEYS` |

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
  lecture seule) et un secret de client OIDC (`KEYCLOAK_OPENMETADATA_SECRET`).
- `make demo-catalogue` = démarrage, ingestion PostgreSQL puis dbt, résumé des tables et du
  lineage, URL d'accès. Rejouable : l'ingestion est idempotente.
- Le healthcheck utilise `wget` (image Alpine sans curl) sur le port d'administration 8586.
- OpenMetadata expose ses métriques Prometheus sur `/prometheus` (port 8586) : cible à ajouter au
  profil `observabilite` si les deux profils tournent ensemble (hors poste 16 Go).
- **Piège** : OpenMetadata copie sa configuration de sécurité en base au premier démarrage
  (`openmetadata_settings`, lignes `authenticationConfiguration` et `authorizerConfiguration`)
  et l'y relit ensuite, en ignorant les variables d'environnement. Un clone neuf part donc
  bien en OIDC ; pour changer d'avis sur une instance existante, supprimer ces deux lignes
  puis redémarrer le serveur (ou passer par *Settings → Security* dans l'interface).
- Première version (J8) : `basic` derrière oauth2-proxy, d'où une double connexion. Remplacée
  par l'OIDC natif ci-dessus dès la validation : la découverte OIDC et l'échange de jetons
  côté serveur passent par l'alias réseau `auth.<domaine>` ([ADR 0008](0008-keycloak-identite.md)),
  ce qui n'a demandé aucune configuration supplémentaire.
