# ADR 0006 : RLS côté Superset alimentée par dbt

- **Statut** : accepté
- **Date** : 2026-10-31

## Contexte

Plusieurs territoires (intercommunalités, services métiers) consultent les mêmes indicateurs tout en ne devant accéder qu'à leur propre périmètre géographique. Trois approches classiques existent :

1. isoler une base ou un schéma par structure, ce qui multiplie d'autant les connexions et les tableaux de bord ;
2. dupliquer les tableaux de bord avec des filtres statiques par entité ;
3. appliquer une règle de filtrage au niveau ligne (Row Level Security, RLS) dans l'outil de restitution.

## Décision

Un unique tableau de bord (`Mon territoire`) et un seul jeu de datasets sont partagés, associés à une règle RLS Superset appliquée au rôle `Territoire` :

```sql
code_territoire IN (SELECT code_territoire FROM rls.perimetre_utilisateur
                    WHERE utilisateur = '{{ current_username() }}')
```

La table `rls.perimetre_utilisateur` est matérialisée par dbt à partir du seed `perimetres_utilisateurs`, couverte par des tests d'intégrité (`unique`, `not_null`, `relationships` vers `dim_territoire`) et documentée dans `dbt docs`. Tous les modèles du schéma `marts` concernés exposent la colonne `code_territoire`.

## Raisons

- **Maintenance centralisée** : accorder ou retirer un accès territorial revient à modifier le seed versionné (ou une future table issue d'un annuaire) puis à relancer `dbt build`, sans action manuelle dans l'interface Superset.
- **Traçabilité** : les affectations d'accès sont suivies dans Git, testées à chaque build et appliquées dans Superset par un script idempotent (`scripts/superset_provisionner.py`).
- **Couverture homogène** : Superset injecte le prédicat SQL sur toutes les requêtes du rôle concerné (tableaux de bord, exploration de graphiques et exports).
- **Intégration OIDC directe** : `current_username()` correspond à l'identifiant Keycloak transmis lors de la connexion SSO ([ADR 0008](0008-keycloak-identite.md)).

## Conséquences

- L'option `ENABLE_TEMPLATE_PROCESSING` doit être active dans la configuration Superset pour évaluer la macro Jinja `current_username()`.
- Le rôle `Territoire` reprend les droits de consultation standards sur les datasets `marts`, sans accès à SQL Lab afin d'interdire le requêtage libre hors datasets gouvernés.
- Ce mécanisme protège la couche de visualisation mais pas un accès SQL direct à PostgreSQL : seul le compte technique `superset_ro` (lecture seule sur `marts` et `rls`) détient les identifiants de connexion.
- Alternative écartée : politiques RLS natives PostgreSQL (`CREATE POLICY`). Superset ouvrant un pool de connexions sous un compte technique unique, PostgreSQL ne connaît pas l'utilisateur final sans propagation spécifique par `SET LOCAL`.
