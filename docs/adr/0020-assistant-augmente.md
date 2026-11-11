# ADR 0020 — Assistant augmenté : catalogue, observabilité et accès en lecture

- **Statut** : accepté
- **Date** : 2026-11-08

## Contexte

L'assistant de l'[ADR 0017](0017-agent-mcp-chainlit.md) lit la base, dbt, Prefect et
Superset. Deux questions quotidiennes restent hors de sa portée :

- **l'impact** — « si je modifie `marts.dim_commune`, quels tableaux de bord bougent et
  qui faut-il prévenir ? » : la réponse est dispersée entre Marquez (lignage), Superset
  (jeux de données, règles RLS) et Keycloak (groupes) ;
- **l'incident** — « pourquoi le flow a échoué cette nuit ? » : il faut ouvrir Alertmanager,
  Prometheus, Grafana/Loki et Prefect, dans cet ordre.

Les agents de construction ([ADR 0019](0019-agents-de-construction.md)) proposent par
ailleurs des pipelines sans vérifier qu'une table du même nom n'existe pas déjà.

## Décision

### Trois serveurs MCP de lecture, montés à côté des existants

| Serveur | Sources | Outils |
|---|---|---|
| `catalogue` | OpenMetadata (si `OPENMETADATA_URL`), repli Marquez | `chercher_jeu_de_donnees`, `decrire_table`, `lignage_amont`, `lignage_aval`, `glossaire` |
| `observabilite` | Alertmanager, Prometheus, Loki | `alertes_actives`, `etat_cibles`, `metrique(promql, depuis)`, `logs(service, depuis, filtre)` |
| `acces` | Keycloak (API admin), Superset | `groupes_utilisateur`, `membres_groupe`, `qui_voit(dashboard)` |

Tous les outils portent l'annotation `LECTURE_SEULE` : aucune confirmation, aucun effet de
bord. Les échecs réseau remontent en `ToolError` explicite (« Loki injoignable … Le profil
correspondant est-il démarré ? ») : l'assistant fonctionne avec le seul profil `core`, il
gagne des capacités quand `gouvernance`, `catalogue` ou `observabilite` tournent.

Le serveur `superset` gagne `dashboards_utilisant(table)`, pièce manquante du parcours
d'impact (table → tableaux de bord).

### Un compte de service Keycloak au périmètre minimal

Le client `assistant-lecture` (`serviceAccountsEnabled`, flux interactifs désactivés)
reçoit le seul rôle `realm-management/view-users`. Il ne lit que login, état actif et
groupes ; e-mail et nom complet ne sont jamais exposés au modèle. Le même jeton sert à
interroger OpenMetadata : le one-shot `openmetadata-ingestion` déclare l'utilisateur
`service-account-assistant-lecture` dans le catalogue (rôle lecteur par défaut), car
OpenMetadata n'accepte un jeton Keycloak que pour un utilisateur qu'il connaît.

### Deux parcours déterministes, reproductibles sans modèle

`assistant/impact.py` et `assistant/incident.py` enchaînent les outils MCP dans l'ordre
qu'un humain suivrait — lignage aval → `dashboards_utilisant` → `qui_voit` ; alertes →
cibles → dernier échec Prefect → logs du service. Ils tournent dans le conteneur `mcp`
(`make demo-impact TABLE=…`, `make demo-incident DIAGNOSTIC=1`) et servent de **référence**
pour juger la réponse du modèle à la même question en langage naturel. Le prompt système
de l'agent décrit ces deux parcours.

### Le catalogue est consulté par un outil, pas par le modèle

La feuille de route prévoyait que l'agent ingestion « consulte le catalogue avant de créer
une source ». Confier cette vérification à un modèle de 4 Md est fragile ; elle est faite
de façon déterministe dans `inspecter_source`, qui ajoute un avertissement « existe déjà »
si `brut.<sujet>` ou un mart contenant le sujet existe dans PostgreSQL, ou si Marquez
connaît un dataset du même nom. L'avertissement remonte dans le rapport de proposition.

## Conséquences

- 8 serveurs MCP (`/sante`), 7 visibles de l'assistant (`construction` reste réservé à
  `/construire`). Depuis l'[ADR 0024](0024-mlflow-profil-ml.md), un neuvième serveur `modeles`
  (registre MLflow, lecture seule) suit le même patron et porte le total visible à 8.
- Nouvelle variable `KEYCLOAK_ASSISTANT_LECTURE_SECRET` (générée par `make secrets`) ; sur
  un environnement existant, le realm n'étant pas réimporté, créer le client à la main
  (console Keycloak) ou réinitialiser le volume `terradata-keycloak-donnees`.
- `ASSISTANT_ROLES_GROUPES` reproduit `AUTH_ROLES_MAPPING` de Superset ; les deux doivent
  évoluer ensemble.
- Les URL internes des cinq services sont des variables du conteneur `mcp`
  (`services/assistant/compose.yml`).

## Écarts par rapport à la feuille de route

- `metrique` renvoie un résumé (min, max, dernière valeur, 10 séries max) et non la série
  brute : un modèle local ne sait pas lire 240 points.
- `decrire_table` passe par OpenMetadata quand il est là et retombe sur Marquez sinon ;
  Marquez n'a ni propriétaires ni descriptions de colonnes, la fiche est alors plus pauvre.
- `qui_voit` déduit les groupes Keycloak des rôles Superset par la table de correspondance,
  pas en interrogeant Superset sur chaque utilisateur (l'API Superset ne l'expose pas
  simplement et les comptes n'existent qu'après une première connexion).

## Alternatives écartées

- **Un serveur MCP par outil externe (Prometheus, Loki, Keycloak…) pris sur étagère** :
  disponibles mais hétérogènes, trop larges (écriture incluse) et en anglais ; nos outils
  font 200 lignes et encodent les conventions du projet (labels Loki, namespaces Marquez).
- **Donner à l'assistant le compte admin Keycloak** : inutile pour lire des groupes,
  dangereux si le modèle se trompe d'outil.
