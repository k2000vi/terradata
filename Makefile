# ------------------------------------------------------------------------------
# terradata — commandes d'exploitation
# `make` ou `make aide` liste les cibles. Fonctionne sous Linux, macOS et Windows
# (GNU make + Docker Desktop) : les recettes n'utilisent que docker et python.
# ------------------------------------------------------------------------------
COMPOSE := docker compose
PYTHON  := python -X utf8

.DEFAULT_GOAL := aide

.PHONY: aide secrets secrets-cles secrets-chiffrer secrets-dechiffrer config demo-light demo-donnees demo-rls demo-sso demo-lac demo-stream demo-cdc demo-lineage demo-observabilite demo-ia demo-assistant demo-catalogue demo-incident demo-impact demo-construire construire construire-revoir construire-appliquer construire-rejeter construire-evaluer atelier atelier-executer atelier-hook dbt up down ps logs sante clean lint test

PROFILS_TOUS := --profile core --profile streaming --profile gouvernance --profile observabilite --profile ia --profile catalogue --profile atelier --profile ml

aide: ## Affiche cette aide
	@$(PYTHON) scripts/afficher_aide.py Makefile

secrets: ## Génère le fichier .env avec des mots de passe aléatoires (ne l'écrase pas)
	@$(PYTHON) scripts/generer_env.py

secrets-cles: ## Génère la clé age (secrets/age.key, hors git) pour chiffrer le .env
	@$(PYTHON) scripts/secrets_sops.py cles

secrets-chiffrer: ## Chiffre .env -> secrets/env.enc.env avec sops + age (commitable)
	@$(PYTHON) scripts/secrets_sops.py chiffrer

secrets-dechiffrer: ## Déchiffre secrets/env.enc.env -> .env (FORCER=1 pour écraser)
	@$(PYTHON) scripts/secrets_sops.py dechiffrer $(if $(FORCER),--forcer)

config: ## Vérifie et affiche la configuration Compose assemblée
	@$(COMPOSE) $(PROFILS_TOUS) config --quiet && echo "Configuration Compose valide."

demo-light: secrets ## Démarre le socle (Traefik, Keycloak SSO, PostgreSQL, RustFS, Prefect, Superset) et attend qu'il soit sain
	$(COMPOSE) --profile core up -d --build --wait
	@$(PYTHON) scripts/afficher_acces.py

demo-donnees: ## Ingestion open data -> dbt build (tests, docs) -> dashboards Superset (admin + RLS)
	docker exec terradata-prefect-worker prefect deployment run ingestion-complete/demo --watch
	docker exec terradata-prefect-worker prefect deployment run transformation-dbt/demo --watch
	@$(PYTHON) scripts/superset_provisionner.py

demo-rls: ## Affiche les comptes de démonstration : même dashboard, données différentes selon le territoire
	@$(PYTHON) scripts/afficher_rls.py

demo-sso: ## Affiche les comptes SSO Keycloak et les URL protégées (Prefect, Superset, Redpanda…)
	@$(PYTHON) scripts/afficher_acces.py --sso

demo-lac: ## Liste la zone brute S3 (Parquet) et l'interroge avec DuckDB, sans passer par PostgreSQL
	docker exec terradata-prefect-worker python -X utf8 -m outils.lac

demo-stream: ## Démarre Redpanda, Debezium, Bytewax et le simulateur IoT ; affiche les anomalies détectées
	$(COMPOSE) --profile core --profile streaming up -d --build --wait
	@$(PYTHON) scripts/afficher_acces.py --profils core streaming
	@$(PYTHON) scripts/afficher_stream.py

demo-cdc: ## Modifie des interventions -> Debezium -> Redpanda -> flow Prefect -> brut.interventions_evenements
	docker exec terradata-prefect-worker prefect deployment run cdc-simuler-interventions/demo --watch
	docker exec terradata-prefect-worker prefect deployment run cdc-consommer-interventions/demo --watch
	@$(PYTHON) scripts/afficher_stream.py --cdc

demo-lineage: ## Démarre Marquez (profil gouvernance), rejoue dbt avec OpenLineage et affiche le lineage
	$(COMPOSE) --profile core --profile gouvernance up -d --build --wait
	docker exec terradata-prefect-worker prefect deployment run transformation-dbt/demo --watch
	@$(PYTHON) scripts/afficher_lineage.py

demo-observabilite: ## Démarre Prometheus, Grafana, Loki, Alloy, Alertmanager, ntfy ; affiche cibles, alertes et accès
	$(COMPOSE) --profile core --profile observabilite up -d --build --wait
	@$(PYTHON) scripts/afficher_acces.py --profils core observabilite
	@$(PYTHON) scripts/afficher_observabilite.py

demo-ia: ## Démarre Ollama (téléchargement des modèles au 1er lancement), indexe la documentation et pose une question
	$(COMPOSE) --profile core --profile ia up -d --build --wait
	docker exec terradata-prefect-worker prefect deployment run indexer-documentation/demo --watch
	docker exec terradata-prefect-worker python -X utf8 -m ia.repondre "$(or $(QUESTION),Comment la RLS Superset est-elle configurée ?)"

demo-assistant: ## Démarre l'assistant conversationnel (serveurs MCP + Chainlit) et pose une question en CLI
	$(COMPOSE) --profile core --profile ia up -d --build --wait
	docker exec terradata-assistant python -X utf8 -m assistant.cli "$(or $(QUESTION),Quelles sont les 5 communes les plus peuplées et dans quelle intercommunalité ?)"
	@$(PYTHON) scripts/afficher_acces.py --profils core ia

demo-catalogue: ## Démarre OpenMetadata (profil catalogue, ≈ 3,5 Go) et catalogue PostgreSQL + dbt (+ modèles MLflow si le profil ml tourne)
	$(COMPOSE) --profile core --profile catalogue up -d --build --wait
	$(COMPOSE) --profile core --profile catalogue run --rm openmetadata-ingestion
	@$(PYTHON) scripts/afficher_acces.py --profils core catalogue

demo-incident: ## Provoque un échec dbt (donnée invalide) -> diagnostic IA -> alerte ntfy ; puis répare
	@$(PYTHON) scripts/afficher_incident.py --provoquer
	-docker exec terradata-prefect-worker prefect deployment run transformation-dbt/demo --watch
	@$(PYTHON) scripts/afficher_incident.py $(if $(DIAGNOSTIC),--diagnostic)
	docker exec terradata-prefect-worker prefect deployment run ingestion-communes/demo --watch
	docker exec terradata-prefect-worker prefect deployment run transformation-dbt/demo --watch

demo-impact: ## Démarre gouvernance + ia puis répond sans modèle : « si je change TABLE, quels dashboards et qui ? » (ADR 0020)
	$(COMPOSE) --profile core --profile gouvernance --profile ia up -d --build --wait
	@$(PYTHON) scripts/afficher_impact.py $(or $(TABLE),marts.dim_commune)

# --- Atelier d'exploration (ADR 0021) : JupyterLab, brouillons jamais pipelines
atelier: ## Démarre JupyterLab (profil atelier, SSO administrateurs) avec DuckDB, Polars, SQLAlchemy, Ollama
	$(COMPOSE) --profile core --profile atelier up -d --build --wait
	@$(PYTHON) scripts/afficher_acces.py --profils core atelier

atelier-executer: ## Exécute les trois notebooks de référence dans le conteneur (sorties dans /tmp, jamais dans git)
	docker exec terradata-jupyter jupyter nbconvert --to notebook --execute --ExecutePreprocessor.timeout=900 --output /tmp/01.ipynb /home/jovyan/work/01_explorer_une_source.ipynb
	docker exec terradata-jupyter jupyter nbconvert --to notebook --execute --ExecutePreprocessor.timeout=900 --output /tmp/02.ipynb /home/jovyan/work/02_zone_brute_duckdb.ipynb
	docker exec terradata-jupyter jupyter nbconvert --to notebook --execute --ExecutePreprocessor.timeout=900 --output /tmp/03.ipynb /home/jovyan/work/03_prompt_rag.ipynb

atelier-hook: ## Installe le filtre git nbstripout (une fois par clone) : les sorties ne sont jamais commitées
	@$(PYTHON) -m nbstripout --install
	@echo "Filtre nbstripout installé dans .git/config (attributs : .gitattributes)."
# --- Apprentissage automatique (ADR 0024) : MLflow, entraînement et prédiction par Prefect
ml: ## Démarre MLflow (profil ml, SSO administrateurs) : suivi des entraînements, registre de modèles
	$(COMPOSE) --profile core --profile ml up -d --build --wait
	@$(PYTHON) scripts/afficher_acces.py --profils core ml

# --- Agents de construction (ADR 0019) : une phrase -> flow + modèles dbt + dashboard, relus par un humain
CONSTRUIRE_PARAMS := $(foreach p,$(PARAMS),--param $(p))

demo-construire: ## Démarre le profil ia puis fait proposer par les agents un pipeline Hub'Eau (stations piézométriques)
	$(COMPOSE) --profile core --profile ia up -d --build --wait
	$(MAKE) construire SUJET=piezometrie_stations URL=https://hubeau.eaufrance.fr/api/v1/niveaux_nappes/stations PARAMS=code_departement=24 DESCRIPTION="Stations de mesure du niveau des nappes"
	$(MAKE) construire-revoir SUJET=piezometrie_stations

construire: ## Les agents proposent un pipeline : make construire SUJET=x URL=https://… [PARAMS="k=v k2=v2"] [DESCRIPTION=…] [SANS_MODELE=1]
	docker exec terradata-mcp python -X utf8 -m assistant.construire --sujet $(SUJET) --url "$(URL)" $(CONSTRUIRE_PARAMS) $(if $(DESCRIPTION),--description "$(DESCRIPTION)") $(if $(SANS_MODELE),--sans-modele)

construire-revoir: ## Affiche une proposition (rapport, fichiers, destinations, dashboard) : make construire-revoir SUJET=x
	@$(PYTHON) scripts/construire_revoir.py $(SUJET)

construire-appliquer: ## Applique une proposition : branche agent/<sujet>, copie, ingestion, dbt, dashboard Superset
	@$(PYTHON) scripts/confirmer.py "Appliquer la proposition $(SUJET) dans le dépôt et l'exécuter ?"
	$(PYTHON) scripts/construire_appliquer.py $(SUJET) $(if $(FORCER),--forcer)

construire-rejeter: ## Supprime une proposition refusée : make construire-rejeter SUJET=x
	@$(PYTHON) scripts/construire_rejeter.py $(SUJET)

construire-evaluer: ## Rejoue les agents sur evaluation/sources.yml et écrit evaluation/resultats.json [SANS_MODELE=1]
	docker exec terradata-mcp python -X utf8 -m assistant.evaluer $(if $(SANS_MODELE),--sans-modele)

dbt: ## Lance dbt dans le worker, ex. make dbt ARGS="test --select marts" (défaut : build)
	docker exec -w /opt/prefect/dbt terradata-prefect-worker dbt deps --quiet
	docker exec -w /opt/prefect/dbt terradata-prefect-worker dbt $(or $(ARGS),build)

up: ## Démarre les profils passés en PROFILS="core ia" (défaut : core)
	$(COMPOSE) $(foreach p,$(or $(PROFILS),core),--profile $(p)) up -d --build

down: ## Arrête tous les services (les volumes sont conservés)
	$(COMPOSE) --profile "*" down

ps: ## Liste les conteneurs et leur état de santé
	@$(COMPOSE) --profile "*" ps --format "table {{.Name}}\t{{.Status}}"

logs: ## Suit les logs (SERVICE=nom pour un seul service)
	$(COMPOSE) --profile "*" logs -f --tail=100 $(SERVICE)

sante: ## Vérifie que chaque service web répond, PROFILS="core streaming" pour inclure le flux (défaut : core)
	@$(PYTHON) scripts/verifier_sante.py --profils $(or $(PROFILS),core)

clean: ## Arrête tout ET supprime les volumes (destructif, demande confirmation)
	@$(PYTHON) scripts/confirmer.py "Supprimer tous les conteneurs ET les volumes de terradata ?"
	$(COMPOSE) --profile "*" down -v --remove-orphans

lint: ## Vérifie le code Python (ruff) et la configuration Compose
	ruff check scripts flows streaming assistant services/debezium services/keycloak/realm services/openmetadata/catalogue services/mlflow tests
	ruff format --check scripts flows streaming assistant services/debezium services/keycloak/realm services/openmetadata/catalogue services/mlflow tests
	@$(COMPOSE) $(PROFILS_TOUS) config --quiet

test: ## Lance les tests Python
	pytest -q
