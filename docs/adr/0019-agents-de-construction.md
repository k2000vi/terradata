# ADR 0019 — Agents de construction : une phrase → flow, modèles dbt, dashboard

- **Statut** : accepté
- **Date** : 2026-11-01

## Contexte

Ajouter une source open data à la plateforme demande toujours les mêmes gestes : lire la
source, écrire un flow Prefect qui la charge dans `brut`, un modèle `staging` qui type et
renomme, un `mart` qui joint le référentiel communal, un `schema.yml` avec les tests, puis
un dashboard Superset filtré par la RLS. Une demi-journée de travail répétitif, et autant
d'occasions d'oublier une convention (noms snake_case, `code_territoire` pour la RLS,
lineage OpenLineage, tests `not_null`/`unique`).

L'assistant de l'[ADR 0017](0017-agent-mcp-chainlit.md) sait *lire* la plateforme. On veut
maintenant qu'il *propose* du code, avec les mêmes contraintes : modèle local CPU de 4 Md
de paramètres, rien ne sort du réseau Docker, et **un humain décide** avant que quoi que
ce soit ne touche le dépôt ou la base.

## Décision

### Le modèle écrit le contrat, pas le code

Un modèle de 4 Md génère mal du Python ou du SQL long et cohérent sur trois fichiers.
On ne lui demande donc **pas** d'écrire le code : il produit un **contrat de données**
(`contrat.yml`, Pydantic `ContratDonnees`) — sujet, source, colonnes typées, clé, colonne
temporelle, colonne INSEE, mesures — à partir d'une **inspection automatique** de la source
(`inspecter_source` : 512 Ko téléchargés, format détecté, types inférés). Le code est ensuite
**instancié depuis des gabarits déterministes** (`assistant/construction/gabarits.py`) qui
encodent nos conventions : flow Prefect avec cache, zone brute S3 et lineage ; `stg_` qui
caste ; `fct_`/`dim_` qui joint `dim_commune` ; tests dbt ; spécification de dashboard.

Conséquences : le résultat est le même à chaque exécution pour un contrat donné, il est
testable sans modèle (`--sans-modele`), et le modèle ne peut pas introduire d'import
exotique ni d'appel réseau caché — il n'écrit pas de code.

### Trois agents spécialisés, un chef de projet en Python

| Agent | Outils (serveur MCP `construction`) | Livrables |
|---|---|---|
| ingestion | `inspecter_source`, `exemple_contrat`, `proposer_contrat`, `generer_flow` | `contrat.yml`, `<sujet>.py`, `deploiement.yml` |
| modélisation | `lire_contrat`, `generer_modeles_dbt`, `valider_proposition`, `ecrire_fichier_proposition` | `stg_<sujet>.sql`, `fct_/dim_<sujet>.sql`, `schema.yml` |
| restitution | `lire_contrat`, `generer_dashboard` | `dashboard.json` |

Chaque agent est la boucle `agent.repondre` de l'ADR 0017 avec un prompt système dédié et
ses seuls outils. Le **chef de projet** (`chef_de_projet.py`) n'est pas un modèle : c'est
du Python qui enchaîne les agents, **vérifie** après chacun que les livrables attendus
existent et passent la validation, relance l'agent avec les erreurs (3 essais), puis rédige
`RAPPORT.md`. L'agent modélisation peut utiliser un modèle différent
(`OLLAMA_MODELE_CODE`, par exemple `qwen2.5-coder:7b`) s'il doit retoucher du SQL.

### Validation statique avant toute exécution

Tout fichier écrit dans la proposition est validé **sans l'exécuter** :

- flow : analyse `ast`, liste blanche de modules (`polars`, `prefect`, `flows.outils`…),
  interdiction de `eval`, `exec`, `subprocess`, `os.system`, un seul `@flow` ;
- SQL dbt : Jinja rendu avec de faux `ref`/`source` (réfs limitées aux modèles existants du
  projet), puis **sqlglot** en dialecte PostgreSQL, un seul `SELECT` ;
- `schema.yml` : chargé, colonnes cohérentes avec le contrat ;
- dashboard : types de graphiques connus, colonnes existantes, `code_territoire` présent
  si RLS.

On a préféré sqlglot à `dbt parse` : l'image `mcp` n'embarque pas dbt (300 Mo de plus) et
le vrai `dbt build` a lieu de toute façon à l'application.

### Propositions confinées, application par l'humain

Les agents n'écrivent que dans `propositions/<sujet>/` (volume dédié, noms de fichiers
seuls, extensions autorisées, chemin résolu puis vérifié). Rien n'est touché dans le dépôt,
Prefect, PostgreSQL ou Superset. L'application est un script hôte explicite :

```
make construire SUJET=… URL=… [PARAMS="k=v"] [DESCRIPTION=…]   # les agents proposent
make construire-revoir SUJET=…       # rapport, destinations, code, dashboard
make construire-appliquer SUJET=…    # branche agent/<sujet>, copie, prefect deploy, ingestion, dbt build, Superset
make construire-rejeter SUJET=…      # supprime la proposition
```

`construire_appliquer.py` crée la branche `agent/<sujet>` (arbre propre exigé), refuse
d'écraser un fichier existant sans `--forcer`, ajoute le déploiement à `flows/prefect.yaml`,
puis lance ingestion et `transformation-dbt` dans le worker et provisionne le dashboard en
**ajoutant** au rôle `Territoire` l'accès au nouveau dataset et une règle RLS propre au sujet
(la règle générale n'est jamais réécrite). Rien n'est commité : l'humain relit le `diff`.

### Évaluation rejouable

`evaluation/sources.yml` liste trois sources de nature différente (API Hub'Eau de
stations géolocalisées, API Hub'Eau de mesures datées, CSV national data.gouv).
`make construire-evaluer` les rejoue avec et sans modèle et écrit `evaluation/resultats.json`
(état, essais, durée par agent). Le mode sans modèle sert de référence : si les agents font
moins bien que les gabarits seuls, le prompt ou l'outil est à corriger.

Mesure de référence au moment de la décision (poste 6 vCPU, `qwen3:4b-instruct`, source
`qualite_eau_potable`) : les trois agents réussissent en un essai chacun, en 412 s
(ingestion, inspection comprise), 78 s (modélisation) et 80 s (restitution). Sans modèle,
la même proposition est produite en quelques secondes : le modèle apporte les
descriptions en français et le choix des colonnes de mesure, pas le code.

## Conséquences

**Positives**

- Une source ajoutée en quelques minutes, dans les conventions du projet, avec tests dbt,
  lineage, RLS et dashboard, et une trace écrite (`RAPPORT.md`, branche git).
- Zéro exécution de code généré avant relecture ; les validations sont des tests unitaires
  (`tests/test_construction.py`, 22 tests, sans réseau ni modèle).
- Le serveur `construction` est un serveur MCP ordinaire : un IDE peut l'utiliser.

**Négatives / limites**

- Les gabarits couvrent le cas « une table plate, éventuellement datée et géolocalisée ».
  Une source relationnelle (plusieurs entités) ou une API paginée par curseur demande une
  écriture manuelle. C'est assumé : mieux vaut un générateur fiable sur 80 % des cas.
- Le contrat proposé par inspection est parfois naïf (une altitude classée « mesure »,
  une clé non unique). Le modèle corrige une partie de ces cas ; le `RAPPORT.md` liste ce
  que l'humain doit vérifier.
- L'hypertable TimescaleDB n'est pas créée par le flow généré : c'est une décision de
  volumétrie laissée à l'humain.

## Écarts avec la feuille de route initiale

- Génération par **gabarits + contrat** plutôt que code écrit librement par le modèle
  (fiabilité d'un 4 Md).
- La branche git est créée **côté hôte à l'application**, pas par les agents (le conteneur
  `mcp` n'a ni git ni accès au dépôt).
- Validation SQL par **sqlglot** plutôt que `dbt parse` (voir ci-dessus).
- Dans Chainlit, la commande `/construire` lance les agents et montre leurs étapes, mais le
  bouton « Appliquer » prévu n'existe pas : l'application a besoin de git, de `docker exec`
  et du dépôt, que le conteneur n'a pas. Les administrateurs voient les commandes `make` à
  lancer sur le poste hôte ; les autres groupes voient seulement le compte rendu.
- Pas de `MODELE_FOURNISSEUR=openai-compatible` : hors périmètre tant que le modèle local
  suffit ; `OLLAMA_MODELE_CODE` permet déjà de changer de modèle pour l'agent modélisation.
- Un petit modèle oublie des champs du contrat : `proposer_contrat` complète ce qui manque
  depuis l'ébauche de l'inspection (`inspection.yml`), et fusionne les colonnes par nom.
