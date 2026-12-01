# ADR 0019 : Agents de construction : contrat de données, gabarits et validation humaine

- **Statut** : accepté
- **Date** : 2026-11-01

## Contexte

Intégrer une nouvelle source open data tabulaire dans la plateforme suit systématiquement la même séquence : inspecter le format source, écrire un flow Prefect d'archivage S3 et de chargement dans `brut`, créer la vue `staging` et la table `marts` dans dbt avec leurs tests `schema.yml`, puis configurer le tableau de bord Superset et sa règle RLS éventuelle. Ce travail répétitif se prête à l'automatisation, mais dans le cadre strict fixé par l'[ADR 0009](0009-ia-locale-cpu.md) et l'[ADR 0017](0017-agent-mcp-chainlit.md) : petit modèle local sur CPU, isolation réseau et interdiction d'appliquer du code généré sans relecture humaine.

## Décision

### Séparation entre contrat de données et génération de code

Demander à un modèle de 4 milliards de paramètres de rédiger librement plusieurs fichiers Python et SQL cohérents produit régulièrement des erreurs de syntaxe ou d'intégration. Le rôle du LLM est donc limité à l'analyse sémantique :

1. L'outil déterministe `inspecter_source` télécharge un échantillon (jusqu'à 512 Ko), détecte le format (CSV, JSON, GeoJSON, API Hub'Eau), infère les types, vérifie dans PostgreSQL et Marquez si un jeu de données similaire existe déjà, et enregistre une ébauche (`inspection.yml`).
2. Le modèle affine cette ébauche (descriptions métiers en français, validation de la clé primaire, choix des colonnes de mesure) via `proposer_contrat`, qui fusionne ses ajouts avec `inspection.yml` afin d'éviter tout champ oublié et valide l'ensemble contre le schéma Pydantic `ContratDonnees` (`contrat.yml`).
3. Des gabarits déterministes (`assistant/construction/gabarits.py`) génèrent ensuite le flow Prefect, l'entrée `deploiement.yml`, les modèles SQL `stg_` et `fct_`/`dim_`, le fichier `schema.yml` et la spécification `dashboard.json`.

Ce découpage garantit un code conforme aux conventions du projet, empêche l'injection d'imports non prévus et permet d'exécuter toute la chaîne sans LLM (`--sans-modele`) pour les tests et l'évaluation de référence.

### Coordination Python de trois agents spécialisés

| Agent | Outils autorisés (serveur MCP `construction`) | Fichiers produits |
|---|---|---|
| `ingestion` | `inspecter_source`, `exemple_contrat`, `proposer_contrat`, `generer_flow` | `contrat.yml`, `<sujet>.py`, `deploiement.yml` |
| `modelisation` | `lire_contrat`, `generer_modeles_dbt`, `valider_proposition`, `ecrire_fichier_proposition` | `stg_<sujet>.sql`, `fct_`/`dim_<sujet>.sql`, `schema.yml` |
| `restitution` | `lire_contrat`, `generer_dashboard` | `dashboard.json` |

Le coordinateur (`assistant/construction/chef_de_projet.py`) est écrit en Python pur : il exécute chaque agent à tour de rôle, contrôle de manière déterministe la présence et la validité des livrables, relance l'agent avec le détail des erreurs en cas d'échec (jusqu'à 3 essais), puis assemble `RAPPORT.md`. Si des retouches SQL sont demandées à l'agent `modelisation`, un modèle spécialisé peut lui être affecté via `OLLAMA_MODELE_CODE` (par exemple `qwen2.5-coder:7b`).

### Validation statique à blanc

Chaque écriture dans une proposition déclenche immédiatement une vérification sans exécution :

- **Flow Python** : analyse `ast`, liste blanche stricte de modules autorisés (`polars`, `prefect`, `flows.outils`), rejet de `eval`, `exec`, `subprocess` ou `os.system`, présence d'un unique décorateur `@flow`.
- **Modèles SQL dbt** : substitution Jinja simulée (`ref` et `source` contrôlés contre les modèles existants du dépôt), puis parsing SQL en dialecte PostgreSQL via **`sqlglot`** (choisi plutôt que `dbt parse` pour ne pas alourdir l'image `mcp` de 300 Mo, le vrai `dbt build` intervenant lors de l'application).
- **Contrat, `schema.yml` et `dashboard.json`** : cohérence des colonnes référencées, des types de graphiques et de la présence de `code_territoire` lorsque la RLS est activée.

### Confinement des écritures et application côté hôte

Le conteneur `mcp` n'a accès ni à Git, ni au socket Docker, ni à l'arborescence du dépôt : l'écriture est restreinte au seul volume `propositions/<sujet>/` (noms de fichiers simples vérifiés après résolution de chemin). L'examen et la mise en service passent exclusivement par des commandes lancées par un humain sur le poste hôte :

```bash
make construire SUJET=... URL=... [PARAMS="k=v"] [DESCRIPTION="..."]
make construire-revoir SUJET=...       # affiche le rapport et les fichiers proposés
make construire-appliquer SUJET=...    # crée la branche agent/<sujet> et déploie la chaîne
make construire-rejeter SUJET=...      # supprime le dossier de proposition
```

Dans Chainlit, la commande `/construire` exécute les trois agents et présente les étapes, puis rappelle aux membres du groupe `administrateurs` les commandes `make` à lancer côté hôte (aucun bouton d'application directe n'est exposé dans le conteneur web). Lors de l'application, `scripts/construire_appliquer.py` exige un arbre Git propre, crée la branche `agent/<sujet>`, enregistre le déploiement Prefect, lance l'ingestion et `transformation-dbt`, puis ajoute le nouveau dataset et sa règle RLS dédiée au rôle `Territoire` sans écraser les règles existantes, en laissant le commit final à l'opérateur après revue du `git diff`.

### Évaluation reproductible

Le fichier `evaluation/sources.yml` définit trois sources open data variées (stations géolocalisées Hub'Eau, chroniques datées Hub'Eau, fichier CSV national). La cible `make construire-evaluer` rejoue ces trois cas avec et sans modèle et consigne les durées et verdicts dans `evaluation/resultats.json` afin de détecter toute régression.

## Conséquences

- Intégration rapide des sources tabulaires standards (éventuellement datées et géolocalisées) avec tests, lignage et RLS homogènes, couverte hors ligne par `tests/test_construction.py`.
- Périmètre volontairement borné des gabarits : les API nécessitant une pagination par curseur complexe, les schémas multi-tables imbriqués ou le choix de convertir une table volumineuse en hypertable TimescaleDB restent du ressort d'une implémentation ou d'une retouche manuelle.
- L'heuristique d'inspection pouvant classer à tort un identifiant numérique ou une altitude parmi les mesures, `RAPPORT.md` liste explicitement les points que le relecteur humain doit valider avant application.
