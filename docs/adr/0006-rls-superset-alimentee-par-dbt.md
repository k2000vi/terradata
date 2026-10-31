# ADR 0006 — RLS côté Superset, alimentée par dbt

**Statut** : accepté · **Date** : 2026-10-31

## Contexte

Plusieurs territoires (collectivités, services) doivent consulter les mêmes indicateurs
sans voir les données des autres. Trois façons classiques de l'obtenir :

1. une base ou un schéma par client, avec autant de connexions et de dashboards ;
2. des filtres « en dur » dans chaque graphique, par duplication des dashboards ;
3. une règle de sécurité au niveau ligne (RLS) appliquée par l'outil de dataviz.

## Décision

Un seul dashboard, un seul jeu de datasets, et une règle **RLS Superset** sur le rôle
`Territoire` :

```sql
code_territoire IN (SELECT code_territoire FROM rls.perimetre_utilisateur
                    WHERE utilisateur = '{{ current_username() }}')
```

La table `rls.perimetre_utilisateur` est **construite par dbt** (seed
`perimetres_utilisateurs` → modèle `rls/perimetre_utilisateur`), testée (`unique`,
`not_null`, `relationships` vers `dim_territoire`) et documentée comme n'importe quel
modèle. Les marts exposent tous une colonne `code_territoire`.

## Raisons

- **Zéro duplication** : ajouter un territoire ou un droit = ajouter une ligne dans un
  seed et relancer `dbt build`. Rien à cliquer dans Superset.
- **Auditabilité** : les périmètres sont versionnés dans git, testés, visibles dans les
  docs dbt, et la règle Superset est provisionnée par script (idempotent).
- **Même moteur pour tous** : la RLS est injectée dans le SQL généré par Superset, donc
  elle s'applique aux dashboards, à l'exploration et aux exports.
- **Prêt pour le SSO** : quand Keycloak arrivera (J5), `current_username()` sera le
  login OIDC ; la table de périmètre pourra être alimentée depuis l'annuaire plutôt
  que depuis un seed, sans changer la règle.

## Conséquences

- `ENABLE_TEMPLATE_PROCESSING` doit être activé dans Superset (Jinja dans les règles).
- Le rôle `Territoire` reçoit les permissions de Gamma plus l'accès aux datasets des
  marts ; il n'a pas SQL Lab (sinon un utilisateur pourrait interroger `brut`).
- Une RLS protège l'accès via Superset, pas l'accès direct à PostgreSQL : le rôle
  `superset_ro` reste le seul compte de la dataviz, en lecture seule.
- Alternative écartée : RLS PostgreSQL (`CREATE POLICY`). Superset se connecte avec un
  compte technique unique, PostgreSQL ne connaît donc pas l'utilisateur final ; il
  faudrait propager l'identité par `SET LOCAL`, ce que Superset ne fait pas nativement.
