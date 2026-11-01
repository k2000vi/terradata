"""Agents de construction (J9) : d'une description de source à une proposition de pipeline.

Les agents ne se parlent que par des fichiers déposés sous `propositions/<sujet>/` :
`contrat.yml` (agent ingestion) -> `flow.py`, `stg_*.sql`, `fct_*.sql`, `schema.yml`
(agent modélisation) -> `dashboard.json` (agent restitution) -> `RAPPORT.md` (chef de
projet). Rien n'est exécuté sur la plateforme : l'application est un geste humain
(`make construire-appliquer`).
"""
