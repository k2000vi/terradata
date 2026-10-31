# ------------------------------------------------------------------------------
# terradata — commandes d'exploitation
# `make` ou `make aide` liste les cibles. Fonctionne sous Linux, macOS et Windows
# (GNU make + Docker Desktop) : les recettes n'utilisent que docker et python.
# ------------------------------------------------------------------------------
COMPOSE := docker compose
PYTHON  := python -X utf8

.DEFAULT_GOAL := aide

.PHONY: aide secrets config demo-light demo-donnees demo-rls demo-lac demo-stream demo-cdc dbt up down ps logs sante clean lint test

aide: ## Affiche cette aide
	@$(PYTHON) scripts/afficher_aide.py Makefile

secrets: ## Génère le fichier .env avec des mots de passe aléatoires (ne l'écrase pas)
	@$(PYTHON) scripts/generer_env.py

config: ## Vérifie et affiche la configuration Compose assemblée
	@$(COMPOSE) --profile core config --quiet && echo "Configuration Compose valide."

demo-light: secrets ## Démarre le socle (Traefik, PostgreSQL, RustFS, Prefect, Superset) et attend qu'il soit sain
	$(COMPOSE) --profile core up -d --build --wait
	@$(PYTHON) scripts/afficher_acces.py

demo-donnees: ## Ingestion open data -> dbt build (tests, docs) -> dashboards Superset (admin + RLS)
	docker exec terradata-prefect-worker prefect deployment run ingestion-complete/demo --watch
	docker exec terradata-prefect-worker prefect deployment run transformation-dbt/demo --watch
	@$(PYTHON) scripts/superset_provisionner.py

demo-rls: ## Affiche les comptes de démonstration : même dashboard, données différentes selon le territoire
	@$(PYTHON) scripts/afficher_rls.py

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

dbt: ## Lance dbt dans le worker, ex. make dbt ARGS="test --select marts" (défaut : build)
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
	ruff check scripts flows streaming services/debezium tests
	ruff format --check scripts flows streaming services/debezium tests
	@$(COMPOSE) --profile core --profile streaming config --quiet

test: ## Lance les tests Python
	pytest -q
