# Feuille de route

Chaque jalon laisse la plateforme dans un état démarrable et testé.

| Jalon | Contenu | État |
|---|---|---|
| J1 — Socle | Traefik, PostgreSQL (6 bases), Prefect, Superset, `make demo-light`, `make sante`, ADR 1/13/14, CI | ✅ |
| J2 — Données | Open data sans clé (geo.api.gouv.fr, BAN, Hub'Eau v2), flows d'ingestion Polars → `brut` avec cache et hypertable, dashboard Superset provisionné par API, `make demo-donnees` | ✅ |
| J3 — Transformation | dbt (`staging`, `marts` en étoile, `rls`), 57 tests, docs dbt publiées sur `docs.<domaine>`, flow `transformation-dbt`, RLS Superset par territoire (3 comptes), ADR 0006, `make demo-rls` | ✅ |
| J4 — Zone brute & flux | RustFS (zone brute S3 : Parquet partitionné, lu par DuckDB), Redpanda (SASL + ACL), Debezium CDC sur `operationnel.interventions`, Bytewax (fenêtre glissante, anomalies → Timescale + topic), simulateur IoT, ADR 0002/0015/0016, `make demo-lac`, `make demo-stream`, `make demo-cdc` | ✅ |
| J5 — Sécurité & gouvernance | Keycloak (realm importé, groupes `administrateurs`/`territoires`), oauth2-proxy devant Prefect, Redpanda Console, Debezium, dbt docs, Marquez et Traefik ; Superset en OIDC avec rôles mappés sur les groupes ; Marquez + OpenLineage (flows Prefect et `dbt-ol`) ; dbt-expectations ; sops/age ; ADR 0008/0011/0012 ; `make demo-sso`, `make demo-lineage`, `make secrets-*` | ✅ |
| J6 — Observabilité & IA | Prometheus (11 cibles, règles d'alerte), Alertmanager → ntfy, Loki + Alloy (logs de tous les conteneurs, secrets masqués), Grafana en OIDC (tableaux de bord provisionnés) ; Ollama CPU (ge-m3, qwen3:4b-instruct), RAG pgvector sur la documentation, flow diagnostic-incident déclenché à l'échec d'un flow (artefact + alerte) ; ADR 0009/0010 ; make demo-observabilite, make demo-ia, make demo-incident | ✅ |
| J7 — Agent conversationnel MCP | Quatre serveurs MCP maison (PostgreSQL lecture seule, dbt, Prefect, Superset ; 14 outils) montés dans un seul service `mcp` ; boucle d'agent testable sans modèle (Ollama qwen3:4b-instruct, appel d'outils natif) ; interface Chainlit en OIDC Keycloak (groupes `administrateurs`/`territoires`), étapes d'outils visibles, confirmation obligatoire pour la seule action (`lancer_deploiement`, liste blanche) ; CLI `python -m assistant.cli` ; ADR 0017 ; make demo-assistant | ✅ |
| J8 — Catalogue (optionnel) | OpenMetadata 2.0 + OpenSearch en profil `catalogue` (≈ 3,5 Go, désactivé par défaut) ; base `openmetadata` sur l'instance PostgreSQL partagée ; ingestion **sans Airflow** (conteneur one-shot : PostgreSQL puis artefacts dbt → descriptions, tests, lineage) ; UI derrière le SSO ; Marquez conservé pour le lineage d'exécution ([ADR 0018](adr/0018-openmetadata-profil-catalogue.md)) ; `make demo-catalogue` | ✅ |
| J9 — Agents de construction | Trois agents spécialisés (**ingestion**, **modélisation**, **restitution**) enchaînés par un chef de projet en Python ; le modèle inspecte la source et corrige un **contrat de données** (`contrat.yml`), le code (flow Prefect, `stg_`/`fct_` dbt + `schema.yml`, dashboard Superset avec RLS) est instancié depuis des gabarits puis validé à blanc (AST, sqlglot) ; sortie = **proposition** dans `propositions/<sujet>/` + `RAPPORT.md`, appliquée par un humain (`make construire-appliquer` : branche `agent/<sujet>`, prefect deploy, ingestion, dbt build, Superset) ; `/construire` dans Chainlit ; jeu d'évaluation 3 sources (`make construire-evaluer`) ; [ADR 0019](adr/0019-agents-de-construction.md) ; `make demo-construire` | ✅ |
| J10 — Assistant augmenté : impact et incident | Trois serveurs MCP de lecture supplémentaires : **catalogue** (Marquez + OpenMetadata : recherche, lignage amont/aval, propriétaires, glossaire), **observabilité** (Prometheus, Alertmanager, Loki : alertes actives, métrique PromQL, logs d'un service), **accès** (Keycloak lecture seule : groupes, qui voit quel dashboard) ; deux parcours guidés `demo-impact` (« si je change cette colonne, qui casse ? ») et `demo-incident` enrichi (cause racine métriques + logs) ; l'agent ingestion de J9 consulte le catalogue avant de créer une source ; [ADR 0020](adr/0020-assistant-augmente.md) ; `make demo-impact` | ✅ (voir écarts dans le détail) |
| J11 — Atelier d'exploration | JupyterLab en profil `atelier` derrière oauth2-proxy (groupe `administrateurs`) : DuckDB sur la zone brute S3, Polars, SQLAlchemy vers `analytic`, client Ollama ; dossier `notebooks/` versionné avec sorties nettoyées (`nbstripout`) ; trois notebooks de référence (explorer une source avant le contrat, lire la zone brute, tester un prompt RAG) ; règle « le notebook est un brouillon, jamais un pipeline » ; [ADR 0021](adr/0021-atelier-exploration.md) ; `make atelier` | ✅ (voir écarts dans le détail) |
| J12 — Déploiement 3 VM | Même code, deuxième cible : trois VM VirtualBox créées par Vagrant et configurées par Ansible (voir détail ci-dessous) ; Redpanda en cluster 3 nœuds ; exemple Terraform Proxmox non testé ; ADR 0022 ; `make vm-up`, `make vm-detruire` | à faire |
| J13 — Apprentissage automatique | MLflow en profil `ml` (`make ml`, SSO `administrateurs`, base `mlflow` sur l'instance PostgreSQL, artefacts dans le bucket S3 `mlflow` servis par le serveur, [ADR 0024](adr/0024-mlflow-profil-ml.md)) ; flows Prefect `entrainer-debit` / `predire-debit` (`flows/ml/`, promotion par alias `production` sur critère écrit : battre la production ou la persistance), `brut.prevision_debit` → `marts.prevision_debit_journalier` testée par dbt, `mlflow` + `scikit-learn` dans les images worker et JupyterLab, lineage OpenLineage vers Marquez ; modèles MLflow catalogués dans OpenMetadata par `make demo-catalogue` quand le profil `ml` tourne ; tableau de bord Grafana « Prévisions de débit (ML) » (MAE glissante 30 j, biais par horizon, prévu/observé par station, version en production, lu dans `marts.prevision_debit_journalier`) ; serveur MCP `modeles` en lecture seule pour l'assistant (modèle en production, versions, scores, comparaison de deux entraînements) | ✅ |

## Détail du jalon J9 — Agents de construction

> **Réalisé** : les écarts entre ce plan et l'implémentation (gabarits + contrat plutôt que
> code libre, branche git créée à l'application, sqlglot plutôt que `dbt parse`, pas de
> bouton « Appliquer » dans Chainlit) sont consignés dans l'[ADR 0019](adr/0019-agents-de-construction.md).

Objectif : passer d'un assistant qui **répond** (J7 : 13 outils de lecture, 1 action) à des
agents qui **produisent** un pipeline complet — flow d'ingestion, modèles dbt, dashboard — à
partir d'une simple description (« ingère les stations de qualité de l'air d'Hub'Eau et montre
la concentration moyenne par commune »). Le résultat est une **proposition** que l'humain
relit, jamais une exécution directe.

### Principes

| Principe | Traduction concrète |
|---|---|
| Humain dans la boucle | Les agents écrivent dans une branche `agent/<sujet>` du dépôt monté dans le conteneur, plus un rapport Markdown. Rien ne tourne (`prefect deploy`, `dbt run`, API Superset) tant que l'humain n'a pas lancé `make construire-appliquer`. |
| Un agent = un périmètre | Chaque agent n'a que **ses** outils d'écriture ; aucun ne voit le système de fichiers entier. Même liste blanche et annotations `readOnlyHint=false` que `lancer_deploiement` (ADR 0017). |
| Contrat de données explicite | Un fichier `contrat.yml` (source, schéma typé, clé, fréquence, licence) produit par l'agent ingestion, lu par l'agent dbt, lui-même produisant un `schema.yml` lu par l'agent Superset. Les agents ne se parlent **que** par ces fichiers. |
| Réutiliser, pas réinventer | Les agents instancient les patrons existants : `flows/ingestion/hydrometrie.py` comme gabarit de flow, `stg_*.sql` / `fct_*.sql` comme gabarits dbt, `scripts/superset_provisionner.py` comme bibliothèque de graphiques. |
| Mesurable | Un jeu d'évaluation de 3 sources open data (hors de celles déjà ingérées) ; critère de succès = `dbt build` vert + dashboard rendu + rapport cohérent. Score affiché par `make construire-evaluer`. |

### Étapes

| # | Étape | Touche l'existant ? | Validation |
|---|---|---|---|
| 1 | **Contrat de données** : schéma Pydantic `ContratDonnees` (source, colonnes typées, clé, grain temporel, territoire), sérialisé en `contrat.yml` ; tests unitaires | Non (nouveau module `assistant/construction/`) | pytest |
| 2 | **Outils d'écriture MCP** sous liste blanche : `ecrire_fichier_proposition` (uniquement sous `propositions/<sujet>/`), `creer_branche_proposition`, `valider_sql_dbt` (`dbt parse` + `dbt compile` à blanc), `valider_flow` (import Python + `prefect deployment build --dry`), `previsualiser_dashboard` (rendu JSON sans création) | `assistant/serveurs_mcp/` : nouveaux outils, aucun existant modifié | pytest sans modèle (comme J7) |
| 3 | **Agent ingestion** : URL ou description → inspection de la source (HEAD, échantillon, détection CSV/JSON/GeoJSON/API paginée) → `contrat.yml` + `flows/ingestion/<source>.py` sur le patron Polars → `brut` + Parquet S3 + enregistrement du déploiement | Non | flow généré pour les 3 sources d'évaluation passe `valider_flow` |
| 4 | **Agent modélisation** : `contrat.yml` → `stg_<source>.sql`, `fct_`/`dim_` adapté au grain, `schema.yml` avec tests génériques (`not_null`, `unique`, `accepted_values`, `relationships` vers `dim_commune` si un code INSEE est détecté) et descriptions en français | Non | `valider_sql_dbt` vert ; après application humaine, `dbt build` vert |
| 5 | **Agent restitution** : `schema.yml` + `contrat.yml` → dataset Superset, 3 graphiques (total, courbe si grain temporel, tableau ou carte si géo), dashboard, règle RLS si colonne territoire | Non | `previsualiser_dashboard` ; après application, dashboard visible pour `demo_perigueux` filtré |
| 6 | **Chef de projet** : agent d'orchestration qui enchaîne les trois, gère les reprises (un agent échoue → relance avec le message d'erreur, 3 essais max), produit `propositions/<sujet>/RAPPORT.md` (ce qui a été généré, tests prévus, ce qui reste à décider) | `assistant/agent.py` : généralisation de la boucle en classe réutilisable | parcours complet sur une source en CLI |
| 7 | **Application humaine** : `make construire SUJET="…"` (génère), `make construire-revoir` (affiche le diff et le rapport), `make construire-appliquer` (merge dans la branche courante, `prefect deploy`, `dbt build`, provisionnement Superset), `make construire-rejeter` | Makefile | parcours complet |
| 8 | **Modèle** : `qwen3:4b-instruct` suffit pour le chef de projet et la restitution ; la génération SQL/Python passe sur `qwen2.5-coder:7b` (≈ 5 Go, CPU acceptable) sélectionné par agent via `.env` ; option `MODELE_FOURNISSEUR=openai-compatible` pour une API externe **sans jamais envoyer de données**, seulement le contrat | `services/ollama/` : second modèle téléchargé au premier `make demo-construire` | comparaison des scores d'évaluation entre modèles, consignée dans l'ADR |
| 9 | **Évaluation** : `evaluation/sources.yml` (3 sources open data sans clé : qualité de l'air, stations de recharge IRVE, résultats d'élections par commune, à confirmer) ; `make construire-evaluer` rejoue les 3 et affiche un tableau (flow valide, dbt vert, dashboard rendu, durée, tokens) | Non | les 3 passent avec `qwen2.5-coder:7b` |
| 10 | Interface Chainlit : onglet « Construire » avec les étapes de chaque agent visibles et le bouton **Appliquer** réservé au groupe `administrateurs` ; ADR 0019 ; README (section « Construire un pipeline en une phrase ») ; module 20 bis du cours | `services/assistant/` | parcours navigateur, pytest, ruff, CI |

### Ce que le jalon ne fait pas

- Pas d'exécution autonome : aucun agent ne modifie PostgreSQL, Prefect ou Superset sans
  `make construire-appliquer` lancé par un humain. C'est une position assumée et documentée.
- Pas de sources authentifiées ni de scraping : open data avec licence explicite uniquement.
- Pas de fine-tuning : les gabarits et le contrat remplacent l'entraînement.
- Pas de garantie de qualité métier : l'agent produit des tests techniques, l'humain ajoute
  les règles métier.

### Prérequis

Profil `ia` fonctionnel (J6/J7), ≈ 5 Go de disque pour le second modèle, 16 Go de RAM Docker
(le profil `catalogue` doit être éteint pendant `make demo-construire`).

## Détail du jalon J10 — Assistant augmenté : impact et incident

Objectif : l'assistant de J7 lit la base, dbt, Prefect et Superset ; les agents de J9
construisent. Il manque les deux questions qu'une équipe data se pose tous les jours :
**« si je change ça, qui casse ? »** (impact) et **« pourquoi ça a cassé ? »** (incident).
Y répondre demande de croiser des informations que seul l'assistant peut réunir : le lignage
du catalogue, les métriques et les logs de l'observabilité, les droits de Keycloak.

### Principes

| Principe | Traduction concrète |
|---|---|
| Lecture seule | Aucun nouvel outil d'écriture. Les trois serveurs n'ont que des `GET` ; les clés d'API utilisées (bot OpenMetadata, client Keycloak) n'ont que des rôles de lecture. |
| Même mécanique que J7 | Un serveur = un fichier dans `assistant/serveurs_mcp/`, monté par `serveur.py`, testé sans modèle. Pas de nouveau conteneur : le conteneur `mcp` appelle les API internes existantes. |
| Dégradation propre | Catalogue et observabilité sont des profils optionnels : si OpenMetadata ou Loki n'est pas démarré, l'outil répond « service indisponible » et l'assistant le dit, au lieu d'échouer. |
| Croiser, pas lister | La valeur n'est pas dans `lister_alertes` mais dans le parcours : alerte → flow Prefect concerné → logs du conteneur à l'heure de l'alerte → tables dbt en aval. Les parcours sont écrits dans le prompt système, pas codés. |

### Étapes

| # | Étape | Touche l'existant ? | Validation |
|---|---|---|---|
| 1 | **Serveur `catalogue`** : `chercher_jeu_de_donnees(texte)` (OpenMetadata search), `decrire_table(nom)` (colonnes, description, propriétaire, tags), `lignage_amont(table)` / `lignage_aval(table)` (Marquez, profondeur limitée à 3), `glossaire(terme)` ; chaque réponse indique sa source (Marquez ou OpenMetadata) | Non (nouveau fichier) | pytest avec réponses HTTP enregistrées ; profil `gouvernance` seul puis `gouvernance` + `catalogue` |
| 2 | **Serveur `observabilite`** : `alertes_actives()`, `metrique(promql, depuis="1h")` (résultat résumé : min/max/dernière valeur, jamais la série brute), `logs(service, depuis, filtre)` (LogQL sur Loki, 50 lignes max, secrets déjà masqués par Alloy), `etat_cibles()` (cibles Prometheus down) | Non | pytest ; `make demo-observabilite` déclenche une alerte et l'outil la voit |
| 3 | **Serveur `acces`** : `groupes_utilisateur(login)`, `membres_groupe(groupe)`, `qui_voit(dashboard)` (croise groupes Keycloak × rôles Superset × règles RLS) ; client Keycloak dédié `assistant-lecture` avec le seul rôle `view-users` | `services/keycloak/realm` : un client en plus | pytest ; `qui_voit("hydrometrie")` liste `demo_perigueux` et son filtre |
| 4 | **Liste blanche et prompt système** : `NOMS_SERVEURS` passe à 7 ; le prompt décrit les deux parcours (impact, incident) en français et impose de citer l'outil utilisé | `assistant/application.py`, `assistant/agent.py` | les tests de J7 restent verts |
| 5 | **`demo-impact`** : scénario guidé — « je veux renommer `code_commune` dans `stg_hydrometrie` » → lignage aval (Marquez) → modèles dbt touchés → dashboards Superset qui les lisent → qui les consulte (Keycloak) → rapport en 10 lignes | Makefile, `scripts/demo_impact.py` | parcours CLI sans modèle + navigateur avec modèle |
| 6 | **`demo-incident` enrichi** : le scénario de J7 (flow en échec) continue par l'alerte Prometheus, la métrique PostgreSQL au moment de l'échec et les 20 dernières lignes de logs du worker ; conclusion « cause probable » | `scripts/demo_incident.py` | idem |
| 7 | **Agent ingestion plus sobre** : avant `inspecter_source`, l'agent appelle `chercher_jeu_de_donnees(sujet)` ; si une table existe déjà, il le signale dans le rapport au lieu de la recréer | `assistant/construction/agents.py` (étape 1 du prompt) | test `evaluer` sur une source déjà ingérée → « existe déjà » |
| 8 | **Documentation** : ADR 0020, README (schéma MCP à 7 serveurs, commandes `demo-impact`), module 20 ter du cours | docs | revue, ruff, pytest, CI |

### Ce que le jalon ne fait pas

- Pas d'action corrective automatique (redémarrer un conteneur, relancer un flow) : l'assistant
  diagnostique, l'humain agit. `lancer_deploiement` (J7) reste la seule action possible.
- Pas d'accès aux données personnelles de Keycloak (e-mail, nom complet) : seuls login et
  groupes sont exposés.
- Pas de Redpanda/Debezium en MCP : leur diagnostic passe déjà par Prometheus (`etat_cibles`,
  métriques de lag). À reconsidérer si un besoin métier apparaît.

### Prérequis

Profils `core`, `gouvernance`, `observabilite`, `ia` démarrés ; `catalogue` optionnel
(≈ 3,5 Go). Les tests sans modèle fonctionnent avec `core` + `gouvernance` seulement.

### Écarts constatés à la livraison

- Étape 5 et 6 : les parcours sont dans `assistant/impact.py` et `assistant/incident.py`
  (exécutés dans le conteneur `mcp`), appelés par `scripts/afficher_impact.py` et
  `afficher_incident.py --diagnostic` ; `demo-impact` part de `marts.dim_commune` (le
  scénario `stg_hydrometrie` n'existe pas dans la démo).
- Étape 7 : la vérification du catalogue est faite par `inspecter_source` (outil déterministe :
  PostgreSQL + Marquez) et non par le modèle ; même résultat dans le rapport, plus fiable.
- Le serveur `superset` gagne `dashboards_utilisant(table)`, nécessaire au parcours d'impact.
- OpenMetadata exige un utilisateur connu pour accepter un jeton Keycloak : le one-shot
  `openmetadata-ingestion` déclare `service-account-assistant-lecture`.

## Détail du jalon J11 — Atelier d'exploration

Objectif : donner un endroit pour **explorer avant d'industrialiser**. Aujourd'hui, pour
regarder une source, il faut écrire un flow ou lancer DuckDB en ligne de commande. Un notebook
sert à répondre vite à « à quoi ressemble cette donnée ? », à préparer un contrat de données
(J9) ou à tester un prompt — puis à disparaître au profit d'un flow Prefect ou d'un modèle dbt.

### Principes

| Principe | Traduction concrète |
|---|---|
| Brouillon, jamais pipeline | Aucun notebook n'est planifié ni appelé par Prefect. Un test CI échoue si `notebooks/` est importé depuis `flows/` ou `dbt/`. |
| Même identité, mêmes droits | JupyterLab derrière oauth2-proxy, groupe `administrateurs` uniquement ; connexion à `analytic` avec un rôle `atelier` en lecture seule sur `brut`, `staging`, `marts`. |
| Versionné propre | `nbstripout` en hook pre-commit : les sorties (tableaux, images, secrets accidentels) ne sont jamais commitées. |
| Léger | Image `jupyter/minimal-notebook` + 6 bibliothèques ; profil `atelier` désactivé par défaut (≈ 1 Go de RAM). |

### Étapes

| # | Étape | Touche l'existant ? | Validation |
|---|---|---|---|
| 1 | `services/jupyter/` : `compose.yml` (profil `atelier`, Traefik `jupyter.<domaine>`, oauth2-proxy, volume `./notebooks`), `Dockerfile` (duckdb, polars, sqlalchemy, psycopg, httpx, boto3, nbstripout), healthcheck `/api` | `services/oauth2-proxy` : une route en plus | `compose config`, `make sante` |
| 2 | Rôle PostgreSQL `atelier` (lecture seule) créé par le script d'initialisation ; variables `.env.example` | `services/postgresql/init` | `psql` : `INSERT` refusé, `SELECT marts.*` accepté |
| 3 | `notebooks/01_explorer_une_source.ipynb` : URL open data → échantillon Polars → types, valeurs manquantes, clé candidate → brouillon de `contrat.yml` à coller dans `propositions/` | Non | exécution `jupyter nbconvert --execute` en CI |
| 4 | `notebooks/02_zone_brute_duckdb.ipynb` : lire les Parquet S3 de RustFS avec DuckDB (`httpfs`), comparer avec `brut.*` dans PostgreSQL | Non | idem |
| 5 | `notebooks/03_prompt_rag.ipynb` : interroger Ollama, calculer un embedding, chercher dans `pgvector`, mesurer la pertinence sur 5 questions | Non | idem (profil `ia` requis, ignoré sinon) |
| 6 | Hook `nbstripout` (`.pre-commit-config.yaml`), test CI « pas d'import de notebooks hors `notebooks/` », cible `make atelier` | `.pre-commit-config.yaml`, Makefile, CI | hook joue, CI verte |
| 7 | Documentation : ADR 0021, README (section « Explorer avant d'industrialiser »), module 05 bis du cours | docs | revue |

### Ce que le jalon ne fait pas

- Pas de JupyterHub multi-utilisateurs ni de noyaux Spark : un seul JupyterLab, un noyau Python.
- Pas d'écriture dans PostgreSQL ou S3 depuis un notebook : le rôle `atelier` l'interdit.
- Pas de papermill ni d'exécution planifiée : c'est le rôle de Prefect.

### Prérequis

Profil `core` démarré ; `ia` pour le troisième notebook ; ≈ 1 Go de RAM et 1,5 Go de disque
pour l'image.

### Écarts constatés à la livraison

- Étape 6 : `nbstripout` est activé par un **filtre git** (`.gitattributes` + `make atelier-hook`)
  et non par `.pre-commit-config.yaml` : le dépôt n'utilise pas `pre-commit`.
- Étape 2 : le rôle `atelier` reçoit aussi `USAGE` sur `rls` et `rag` (carnets 02 et 03).
- Étape 4 : `read_blob` seul suffit pour inventorier les Parquet (pas de jointure DuckDB).
- Les trois carnets sont exécutés en CI via `make atelier-executer` (dans le conteneur) ; le
  carnet 03 s'arrête proprement si Ollama ou `rag.documents` est absent.
- Ruff vérifie aussi les `.ipynb` : les carnets suivent les mêmes règles que le code.

## Détail du jalon J12 — Déploiement 3 VM

Objectif : prouver que la plateforme n'est pas liée au poste de développement. Le dépôt reste
unique ; `make demo` sur Docker Desktop continue de fonctionner à l'identique.

### Étapes

| # | Étape | Touche l'existant ? | Validation |
|---|---|---|---|
| 1 | Rendre la stack répartissable : les noms de conteneurs utilisés entre services (`postgresql`, `keycloak`, `minio`, `redpanda`…) deviennent des variables `.env` avec la valeur actuelle par défaut (`${PG_HOTE:-postgresql}`) | Oui, sans changement de comportement | `make demo` + `verifier_sante.py` sur tous les profils + pytest, avant commit |
| 2 | `deploiement/Vagrantfile` : trois VM Ubuntu 22.04 (box déjà présente), réseau host-only `192.168.56.0/24`, IP fixes, ~6 Go chacune | Non | `vagrant validate`, `vagrant up` |
| 3 | `deploiement/ansible/` : rôles `docker` (installation), `terradata` (clone, `.env` propre à chaque VM avec les IP voisines, domaine `terradata.local`), `demarrer` (profils de la VM, puis `verifier_sante.py`) | Non | `ansible-lint`, exécution réelle via Vagrant |
| 4 | Redpanda en cluster : un broker par VM, facteur de réplication 3 ; Debezium et Bytewax pointent vers les trois | `services/redpanda/compose.yml` (variables de seed) | arrêt d'une VM pendant `make demo-stream` : le flux continue |
| 5 | Accès depuis le poste : ligne `hosts` pour `*.terradata.local` → VM 1 (ou `curl -H Host:`), SSO Keycloak, Superset, Grafana | Non | parcours navigateur |
| 6 | `deploiement/terraform-proxmox/` : exemple documenté **non testé** (pas d'hyperviseur disponible) | Non | `terraform validate` |
| 7 | Doc `docs/deploiement.md` (schéma, prérequis, commandes, périmètre assumé : pas de durcissement OS, pare-feu, sauvegarde, HA), ADR 0022, Makefile, CI (`vagrant validate`, `ansible-lint`) | Non | revue |

### Répartition cible

| VM | IP | Rôle | Services |
|---|---|---|---|
| `terradata-1` | 192.168.56.11 | données + exposition | PostgreSQL, MinIO, Traefik, Keycloak, oauth2-proxy, Superset, Redpanda broker 1 |
| `terradata-2` | 192.168.56.12 | traitement | Prefect, dbt docs, Marquez, Debezium, Bytewax, MCP, Chainlit, Redpanda broker 2 |
| `terradata-3` | 192.168.56.13 | observabilité + catalogue | Prometheus, Alertmanager, Loki, Alloy, Grafana, OpenMetadata, OpenSearch, Redpanda broker 3 |

Ollama (profil `ia`) reste sur le poste ou sur la VM 2 selon la RAM disponible ; il est optionnel.

### Prérequis poste

VirtualBox ≥ 7.1 et Vagrant ≥ 2.4 (aucun droit administrateur requis), 20 Go de RAM libres,
30 Go de disque. Docker Desktop peut rester démarré : les VM ont leur propre Docker, leurs
propres volumes et leur propre domaine, sans interaction avec la stack locale.

### Hors périmètre

NiFi reste reporté ([ADR 0016](adr/0016-nifi-reporte.md)). Le durcissement système, le
réseau et la sauvegarde relèvent d'une équipe infrastructure et ne sont que documentés.
