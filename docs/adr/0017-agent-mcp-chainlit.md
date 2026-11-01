# ADR 0017 — Assistant conversationnel : serveurs MCP + Chainlit

- **Statut** : accepté
- **Date** : 2026-11-01

## Contexte

Le profil `ia` ([ADR 0009](0009-ia-locale-cpu.md)) répond déjà à des questions sur la
*documentation* (RAG). Il manque un moyen d'interroger la *plateforme elle-même* en langage
naturel : « quelles sont les communes les plus peuplées ? », « le dernier build dbt est-il
passé ? », « que contient le tableau de bord Mon territoire ? », « relance la
transformation ». Ces réponses sont dispersées dans quatre outils (PostgreSQL, dbt, Prefect,
Superset), chacun avec son interface.

Contraintes : modèle local CPU de 4 Md de paramètres (contexte limité, raisonnement
modeste), aucune donnée ne sort du réseau Docker, et un assistant qui *agit* sur la
plateforme doit rester sous contrôle humain.

## Décision

### Quatre serveurs MCP, une seule image, un seul port

Le [Model Context Protocol](https://modelcontextprotocol.io) standardise la façon dont un
modèle découvre et appelle des outils. Chaque brique expose ses outils dans un serveur
FastMCP (SDK Python `mcp` 1.x), montés sous un préfixe d'une même application Starlette
(`assistant/serveurs_mcp/serveur.py`, service `mcp`, port interne 8000) :

| Préfixe | Outils | Portée |
|---|---|---|
| `/postgresql` | `lister_tables`, `decrire_table`, `executer_requete_lecture` | rôle `assistant`, `SELECT` sur `marts` uniquement |
| `/dbt` | `lister_modeles`, `decrire_modele`, `dernier_build`, `rechercher_modele` | artefacts `target/` du worker (manifest, run_results, catalog), montés en lecture seule |
| `/prefect` | `lister_deploiements`, `lister_executions`, `detail_execution`, `lancer_deploiement` | API Prefect interne |
| `/superset` | `lister_dashboards`, `lister_jeux_de_donnees`, `detail_dashboard` | API REST, compte de service |

Transport **Streamable HTTP sans état** : une session par appel, pas de mémoire côté
serveur, donc rien à redémarrer et un seul conteneur à surveiller (`/sante`). Le service
n'est **pas exposé par Traefik** : il n'est joignable que depuis le réseau Docker, par
l'assistant ou par un IDE qu'on y raccorderait.

### Lecture seule par défaut, actions sous confirmation

- Chaque outil porte une annotation MCP `readOnlyHint`. Treize outils sur quatorze sont en
  lecture seule.
- Le seul outil qui agit, `prefect__lancer_deploiement`, est limité à une **liste blanche**
  (`ASSISTANT_DEPLOIEMENTS_AUTORISES`) et déclenche une **demande de confirmation** dans
  l'interface (ou exige `--oui` en ligne de commande). Un refus est renvoyé au modèle comme
  résultat, avec consigne de ne pas réessayer.
- Le serveur PostgreSQL applique une **défense en profondeur** : rôle `assistant` sans
  droit d'écriture, transaction `read only`, `statement_timeout` 15 s, et un filtre
  syntaxique qui n'accepte qu'un unique `SELECT`/`WITH` sans mot-clé d'écriture ni fonction
  dangereuse (`pg_sleep`, `pg_read_file`…). Le résultat est plafonné à 100 lignes.

### Boucle d'agent minimaliste, testable sans modèle

`assistant/agent.py` ne dépend ni de Chainlit ni d'Ollama : le modèle, l'exécuteur
d'outils et la fonction de confirmation sont injectés. La boucle se borne à
`ASSISTANT_MAX_ITERATIONS` tours (6 par défaut) puis force une conclusion sans outils. Les
noms d'outils sont préfixés `serveur__outil` pour le modèle (unicité entre serveurs) et les
résultats sont tronqués à 3 000 caractères pour tenir dans le contexte de 8 k jetons.

Pas de framework d'agent (LangChain, LlamaIndex, smolagents) : la boucle fait 150 lignes,
se lit en entier et se teste avec un faux modèle (`tests/test_assistant.py`).

### Chainlit derrière Keycloak

L'interface est **Chainlit** (Python, open source) : authentification OIDC Keycloak native
(client `assistant`, callback `/auth/oauth/keycloak/callback`), filtrage des groupes
`administrateurs` et `territoires` dans `oauth_callback`, affichage de chaque appel d'outil
comme une étape repliable, confirmation d'action par boutons. L'ajout de serveurs MCP par
l'utilisateur est désactivé dans la configuration : ceux de la plateforme sont fixés.

Alternatives écartées : Open WebUI (riche mais orienté « chat avec un modèle », les outils
MCP passent par un proxy `mcpo` supplémentaire, image lourde) ; Streamlit (pas de notion
d'étapes ni d'authentification OIDC intégrée) ; LibreChat (Node/Mongo, trop lourd pour
16 Go).

## Raisons

### Pourquoi pas les serveurs MCP des éditeurs ?

| Service | MCP existant | Ce qui bloque pour terradata |
|---|---|---|
| dbt | `dbt-mcp` (dbt Labs) | Pensé pour dbt Cloud (Semantic Layer, Discovery API). Le mode dbt Core exécute `dbt run/build/test` **en écriture** via la CLI : il faut dbt, `profiles.yml` et les identifiants dans le conteneur MCP. Pas de notion de lecture seule. |
| Prefect | aucun officiel ; projets communautaires | Maintenance variable, outils très larges (pause, annulation, suppression de déploiements…), aucune liste blanche. |
| Superset | aucun officiel ; projets communautaires | Exposent souvent `execute_sql` via SQL Lab avec le compte configuré : contourne la RLS, écriture possible si le compte le permet. |
| PostgreSQL | `server-postgres` (Anthropic, **archivé**), Postgres MCP Pro, Supabase… | Génériques (toutes bases, tous schémas), runtime Node ou dépendances lourdes ; la lecture seule dépend d'eux, pas de nous. |

Ce que les serveurs maison apportent :

1. **Surface maîtrisée** : 13 outils lecture seule + 1 action sur liste blanche. Avec les
   MCP tiers il faudrait *retirer* des outils dangereux au lieu d'*ajouter* le nécessaire ;
   un modèle 4b face à 40 outils génériques choisit mal.
2. **Défense en profondeur SQL** (rôle dédié + transaction read only + filtre `SELECT`
   unique + `statement_timeout`) : aucun MCP Postgres tiers ne fournit les quatre.
3. **Un seul conteneur, une seule image Python** au lieu de quatre runtimes, sur un poste
   16 Go.
4. **Outils taillés pour un petit modèle** : descriptions courtes, résultats résumés
   (`dernier_build` renvoie des compteurs par statut, pas 62 nœuds bruts), liens vers les
   UI. Les MCP génériques renvoient du JSON brut qui sature un contexte de 8 k jetons.
5. **Sémantique métier** : `lancable_par_assistant`, lien dbt docs, URL du run Prefect.
6. **Testabilité** : fonctions pures testées par pytest, sans Docker.

Coût assumé : ~600 lignes à maintenir et pas de bénéfice des évolutions des MCP officiels.
Le protocole étant standard, remplacer `/dbt` par `dbt-mcp` le jour où il gère dbt Core en
lecture seule se résume à changer un `Mount` dans `serveur.py`.

### Comparaison des approches

| Option | Couplage | Contrôle des actions | Poids | Testabilité |
|---|---|---|---|---|
| Appels directs aux API depuis le chatbot | fort (code du chatbot lié à chaque API) | à réinventer | léger | moyenne |
| Serveurs MCP tiers « sur étagère » | faible | variable, souvent écriture autorisée | un conteneur par serveur | faible |
| **Serveurs MCP maison, montés ensemble** | faible, protocole standard | annotations + liste blanche + confirmation | un conteneur | bonne (fonctions pures) |

Le MCP apporte surtout la **réutilisabilité** : les mêmes serveurs servent à l'assistant
Chainlit, à la CLI de démonstration (`make demo-assistant`) et, demain, à un IDE ou à un
autre modèle, sans changer une ligne.

## Conséquences

- Deux services de plus dans le profil `ia` (`mcp` 256 Mo, `assistant` 512 Mo), une image
  commune `terradata/assistant`. Le profil `ia` reste optionnel.
- Nouveaux secrets : `PG_MDP_ASSISTANT`, `KEYCLOAK_ASSISTANT_SECRET`, `ASSISTANT_SECRET_KEY`
  (générés par `make secrets`). Nouveau rôle PostgreSQL `assistant` et nouveau client
  Keycloak `assistant` (créés à l'initialisation ; sur un environnement déjà initialisé,
  les créer à la main ou réinitialiser les volumes).
- Latence : 10 à 40 s par question sur CPU selon le nombre d'appels d'outils (le cache de
  préfixe d'Ollama amortit le prompt système et les définitions d'outils entre les tours).
- Le modèle 4b se trompe parfois dans l'interprétation d'un résultat (ex. confondre la
  sévérité configurée d'un test dbt avec son statut) : les clés JSON renvoyées par les
  outils sont nommées sans ambiguïté et les descriptions d'outils restent courtes.
- La RLS Superset ne s'applique pas aux requêtes SQL de l'assistant (compte de service) :
  les utilisateurs du groupe `territoires` voient toutes les communes via l'assistant. Si
  cela devient un besoin, passer le `code_territoire` de l'utilisateur en filtre
  obligatoire dans le serveur PostgreSQL.
