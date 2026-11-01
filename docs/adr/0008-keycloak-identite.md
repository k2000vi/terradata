# ADR 0008 — Keycloak pour l'identité, oauth2-proxy pour les outils techniques

- **Statut** : accepté
- **Date** : 2026-11-01

## Contexte

Jusqu'au jalon J4, chaque outil gérait ses comptes à sa manière : Superset avec sa base
locale, Prefect sans authentification, les consoles Redpanda, Debezium et dbt docs ouvertes
à quiconque atteint Traefik. Pour une plateforme destinée à être clonée puis exposée à une
équipe, il faut une identité unique, des groupes, et un seul endroit où couper un accès.

Le besoin a deux faces :

1. **Superset** sait parler OIDC nativement (Flask-AppBuilder + authlib) et doit recevoir
   les groupes pour choisir le rôle (Admin ou Territoire, cf. ADR 0006).
2. **Les outils techniques** (Prefect, Redpanda Console, Debezium, dbt docs, Marquez,
   dashboard Traefik) n'ont pas d'authentification exploitable : il faut la poser devant eux.

## Décision

- **Keycloak 26** est le fournisseur d'identité (realm `terradata`, importé au démarrage
  depuis un gabarit `services/keycloak/realm/terradata.template.json` dont les secrets sont
  substitués par `preparer_realm.py`). Deux groupes : `administrateurs` et `territoires`.
  Les comptes de démonstration (`admin`, `demo_perigueux`, `demo_bergerac`, `demo_sarlat`)
  vivent dans Keycloak, plus dans Superset.
- **Superset** se connecte en OIDC (client `superset`, PKCE S256) et mappe le claim
  `groups` sur ses rôles (`AUTH_ROLES_MAPPING`, synchronisation à chaque connexion).
- **oauth2-proxy** protège les outils techniques via le middleware Traefik ForwardAuth
  `sso@docker`. Seul le groupe `administrateurs` passe ; les autres reçoivent un 403.
- Keycloak est joignable sous la **même URL** depuis le navigateur et depuis les conteneurs
  (`http://auth.<domaine>[:port]`) grâce à un alias réseau sur Traefik et à un entrypoint
  interne qui écoute sur `PORT_HTTP`. Cela garantit un émetteur OIDC (`iss`) identique des
  deux côtés, condition de validité des jetons.

## Raisons

| Option | Groupes / rôles | OIDC complet | Poids | Remarque |
|---|---|---|---|---|
| Authentik | oui | oui | 2 conteneurs + Redis + PostgreSQL | interface agréable, plus lourd ; utilisé ailleurs par l'auteur |
| Keycloak | oui | oui | 1 conteneur + base | référence du marché, import de realm déclaratif |
| Authelia | limité (fichiers) | partiel | très léger | pas de console, mapping de groupes pauvre |
| Comptes par outil | non | — | — | statu quo : n accès à couper, pas de traçabilité |

Keycloak gagne sur le **realm importable** (toute la configuration est versionnée, aucun clic
nécessaire après `docker compose up`) et sur la robustesse de son implémentation OIDC.
oauth2-proxy est choisi plutôt que la protection Traefik « ForwardAuth maison » parce qu'il
gère le cycle complet (redirection, cookie signé, rafraîchissement, vérification du groupe).

## Conséquences

- Le profil `core` compte deux services de plus ; Keycloak demande ~40 s avant d'être prêt.
  Son healthcheck interroge la découverte OIDC du realm (`/.well-known/openid-configuration`)
  et non `/health/ready`, qui répond 503 « Bootstrap in progress » après l'import.
- Les flux `make demo-*` affichent les comptes Keycloak ; `superset_provisionner.py` ne crée
  plus d'utilisateur.
- Les mots de passe de démo sont générés par `scripts/generer_env.py` et passés au realm
  par variables d'environnement : rien n'est en dur dans le dépôt.
- Les scopes demandés par oauth2-proxy sont explicites (`openid email profile`) : le
  fournisseur `keycloak-oidc` ajoute `groups` par défaut, scope absent de ce realm.
- Un futur annuaire d'entreprise (LDAP, Entra ID) se branche dans Keycloak comme
  fédération d'identité sans toucher aux applications.
