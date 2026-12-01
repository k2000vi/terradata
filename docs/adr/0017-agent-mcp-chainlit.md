# ADR 0017 : Assistant conversationnel : serveurs MCP internes et Chainlit

- **Statut** : accepté
- **Date** : 2026-11-01

## Contexte

Au-delà de la recherche documentaire par RAG ([ADR 0009](0009-ia-locale-cpu.md)), un opérateur ou un lecteur métier a besoin d'interroger l'état réel de la plateforme en langage naturel : consulter un indicateur dans `marts`, vérifier le résultat du dernier `dbt build`, contrôler les dernières exécutions Prefect ou lister les tableaux de bord disponibles. Ces informations sont réparties entre PostgreSQL, les artefacts dbt, l'API Prefect et l'API Superset.

Trois contraintes encadrent ce composant : l'exécution repose sur un petit modèle local de 4 milliards de paramètres sur CPU (fenêtre de contexte réduite), aucune donnée ne quitte le réseau Docker, et toute action modifiant l'état de la plateforme doit exiger une validation humaine.

## Décision

### Regroupement de serveurs FastMCP dans un service ASGI unique

Le protocole [Model Context Protocol (MCP)](https://modelcontextprotocol.io) normalise la découverte et l'appel d'outils par un modèle. Plutôt que de multiplier les conteneurs, chaque brique expose un serveur FastMCP (SDK Python `mcp`) monté sous son propre chemin au sein d'une même application Starlette (`assistant/serveurs_mcp/serveur.py`, service interne `mcp` sur le port 8000).

Les quatre serveurs du socle conversationnel couvrent les opérations courantes (complétés par les serveurs d'analyse d'impact, de gouvernance ML et de construction décrits dans les [ADR 0019](0019-agents-de-construction.md), [0020](0020-assistant-augmente.md) et [0024](0024-mlflow-profil-ml.md)) :

| Chemin MCP | Outils exposés | Périmètre |
|---|---|---|
| `/postgresql` | `lister_tables`, `decrire_table`, `executer_requete_lecture` | Rôle PostgreSQL `assistant`, requêtes `SELECT` sur `marts` |
| `/dbt` | `lister_modeles`, `decrire_modele`, `dernier_build`, `rechercher_modele` | Lecture seule des artefacts `target/` (`manifest.json`, `run_results.json`, `catalog.json`) |
| `/prefect` | `lister_deploiements`, `lister_executions`, `detail_execution`, `lancer_deploiement` | API REST Prefect interne |
| `/superset` | `lister_dashboards`, `lister_jeux_de_donnees`, `dashboards_utilisant`, `detail_dashboard` | API REST Superset en consultation |

Le transport utilise **Streamable HTTP sans état** (`stateless_http=True`), avec une sonde globale sur `/sante`. Le conteneur `mcp` n'est pas publié sur Traefik : seuls l'application Chainlit (ou un environnement de développement raccordé au réseau Docker) peuvent l'atteindre.

### Lecture seule par défaut et défense en profondeur

- Chaque outil déclare explicitement son annotation MCP `readOnlyHint`. Sur l'ensemble des outils ouverts à la discussion, seul `prefect__lancer_deploiement` effectue une action : il vérifie que la cible figure dans la liste blanche `ASSISTANT_DEPLOIEMENTS_AUTORISES` et déclenche une demande de confirmation dans l'interface (ou requiert `--oui` en CLI). En cas de refus, l'agent reçoit l'annulation comme résultat et n'effectue pas de nouvelle tentative.
- L'accès SQL empile trois verrous indépendants : un rôle PostgreSQL `assistant` dépourvu de tout droit d'écriture, une session ouverte avec `default_transaction_read_only=on` et `statement_timeout=15000`, et un validateur syntaxique (`verifier_requete_lecture`) qui rejette les instructions multiples, les mots-clés d'écriture et les fonctions système sensibles (`pg_sleep`, `pg_read_file`, etc.). Les réponses sont limitées à 100 lignes.

### Boucle d'agent légère et interface Chainlit sous OIDC

Le module `assistant/agent.py` (~180 lignes, sans dépendance à LangChain ou LlamaIndex) orchestre les appels par injection de dépendances afin de rester testable hors ligne avec un modèle simulé (`tests/test_assistant.py`). Il préfixe les outils sous la forme `serveur__outil`, tronque les sorties volumineuses à 3 000 caractères et borne chaque question à `ASSISTANT_MAX_ITERATIONS` tours (6 par défaut).

L'interface web repose sur **Chainlit** : connexion OIDC directe sur Keycloak, restriction aux groupes `administrateurs` et `territoires`, affichage repliable de chaque appel d'outil et boutons de confirmation. L'enregistrement de serveurs MCP externes par l'utilisateur final est désactivé.

## Raisons

### Développement de serveurs MCP dédiés plutôt que serveurs tiers génériques

| Brique | État des serveurs MCP tiers | Limite pour `terradata` |
|---|---|---|
| dbt | `dbt-mcp` (dbt Labs) | Orienté dbt Cloud ou exécution CLI `dbt run/build` en écriture, nécessitant d'embarquer dbt et les identifiants base dans le conteneur MCP |
| Prefect | Projets communautaires | Maintenance hétérogène, surface d'action trop large (suppression, pause) sans mécanisme de liste blanche |
| Superset | Projets communautaires | Passent souvent par l'exécution SQL libre de SQL Lab, susceptible de contourner le cadre prévu |
| PostgreSQL | Implémentations Node/Python génériques | Exposent l'ensemble des schémas sans filtrage applicatif ni formatage adapté à un petit contexte |

Écrire des connecteurs internes concis permet de maîtriser strictement la surface exposée, de regrouper tous les serveurs dans une seule image Python légère et de renvoyer des réponses synthétiques adaptées à la fenêtre de contexte d'un modèle 4B. Le protocole restant standard, le remplacement futur d'un sous-serveur se résumerait à modifier un point de montage dans `serveur.py`.

### Choix de l'interface

Open WebUI impose un proxy intermédiaire (`mcpo`) pour consommer du MCP et pèse plus lourd ; Streamlit ne fournit ni gestion native des étapes d'outils ni authentification OIDC clé en main ; LibreChat ajoute une pile Node.js et MongoDB inutile ici. Chainlit couvre nativement ces trois besoins en Python.

## Conséquences

- Le profil `ia` ajoute deux conteneurs légers (`mcp` limité à 256 Mo, `assistant` à 512 Mo) partageant la même image `terradata/assistant`, ainsi que trois secrets générés automatiquement (`PG_MDP_ASSISTANT`, `KEYCLOAK_ASSISTANT_SECRET`, `ASSISTANT_SECRET_KEY`).
- Sur CPU, une question nécessitant plusieurs appels d'outils prend entre 10 et 40 secondes (le cache de préfixe d'Ollama réutilisant le prompt système d'un tour à l'autre).
- Le serveur MCP PostgreSQL utilisant un compte de service unique, la RLS Superset ne s'applique pas aux requêtes SQL de l'assistant : les membres du groupe `territoires` autorisés sur Chainlit interrogent l'ensemble du schéma `marts`. Si un cloisonnement par territoire devenait requis dans le chat, le filtre `code_territoire` devrait être injecté côté serveur MCP à partir du jeton utilisateur.
