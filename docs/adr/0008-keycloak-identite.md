# ADR 0008 : Keycloak pour l'identité, oauth2-proxy devant les outils techniques

- **Statut** : accepté
- **Date** : 2026-11-01

## Contexte

Exposer la plateforme à une équipe impose de centraliser les comptes, les groupes et la révocation des accès au lieu de gérer des identifiants locaux par service (ou de laisser certaines consoles d'exploitation sans authentification derrière le reverse proxy).

Deux cas coexistent dans la pile :

1. les applications qui prennent en charge OpenID Connect nativement (Superset, Grafana, Chainlit, OpenMetadata) et peuvent déduire leurs rôles internes des groupes de l'utilisateur ;
2. les interfaces techniques dépourvues d'OIDC natif dans leur édition open source (Prefect, Redpanda Console, Debezium, `dbt docs`, Marquez, Prometheus, Alertmanager, `ntfy`, JupyterLab, MLflow, tableau de bord Traefik), devant lesquelles l'authentification doit être déléguée au niveau HTTP.

## Décision

- **Keycloak 26** fournit l'identité unique via le realm `terradata`, importé automatiquement au démarrage depuis `services/keycloak/realm/terradata.template.json` après injection des secrets par `preparer_realm.py`. Le realm définit deux groupes (`administrateurs` et `territoires`) ainsi que les comptes de démonstration (`admin`, `demo_perigueux`, `demo_bergerac`, `demo_sarlat`).
- **Superset, Grafana, Chainlit et OpenMetadata** s'authentifient directement en OIDC (avec PKCE) et synchronisent leurs rôles à partir du claim `groups`.
- **oauth2-proxy** protège l'ensemble des interfaces techniques via le middleware Traefik ForwardAuth `sso@docker`, configuré pour n'autoriser que les membres du groupe `administrateurs` (code HTTP 403 sinon).
- Keycloak est résolu sous la même URL (`http://auth.<domaine>[:port]`) depuis le navigateur hôte comme depuis le réseau interne Docker grâce à un alias réseau porté par Traefik, garantissant un émetteur OIDC (`iss`) identique lors de la validation des jetons.

## Raisons

| Solution | Gestion groupes / rôles | Support OIDC complet | Empreinte | Observation |
|---|---|---|---|---|
| Authentik | oui | oui | 2 conteneurs + Redis + PostgreSQL | complet et moderne, mais ajoute davantage de composants |
| Keycloak | oui | oui | 1 conteneur + base dédiée | standard éprouvé, import JSON déclaratif complet au démarrage |
| Authelia | statique (fichiers) | partiel | très léger | pas d'API d'administration ni de gestion fine de realm |
| Comptes locaux par outil | non centralisée | non applicable | nulle | multiplication des secrets et révocation manuelle |

Keycloak s'intègre sans étape manuelle post-déploiement grâce à l'import déclaratif du realm, et `oauth2-proxy` assure la gestion complète de session (redirection OIDC, cookie chiffré, rafraîchissement du jeton et filtrage de groupe) devant Traefik.

## Conséquences

- Le démarrage initial du profil `core` inclut l'initialisation de Keycloak (~40 s). Sa sonde de santé interroge le document de découverte OIDC du realm (`/.well-known/openid-configuration`) plutôt que `/health/ready`, qui répond 503 tant que l'import initial n'est pas achevé.
- Les mots de passe et secrets clients OIDC sont générés aléatoirement dans `.env` par `scripts/generer_env.py` et injectés à la volée dans le realm.
- Les scopes demandés par `oauth2-proxy` sont fixés explicitement à `openid email profile` (le connecteur `keycloak-oidc` demandant sinon un scope `groups` distinct du mapper utilisé ici).
- Le raccordement futur à un annuaire d'entreprise (LDAP / Active Directory ou fédération Entra ID) s'effectue uniquement dans Keycloak, sans modifier la configuration des services avals.
