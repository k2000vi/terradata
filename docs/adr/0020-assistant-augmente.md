# ADR 0020 : Assistant augmenté : serveurs MCP catalogue, observabilité et accès en lecture seule

- **Statut** : accepté
- **Date** : 2026-11-08

## Contexte

Le premier périmètre de l'assistant ([ADR 0017](0017-agent-mcp-chainlit.md)) couvre l'interrogation de PostgreSQL, dbt, Prefect et Superset, mais ne permet pas de répondre directement à deux besoins courants d'exploitation :

- **l'analyse d'impact** avant modification d'un modèle (`marts.dim_commune` par exemple), qui demande de relier le lignage aval dans Marquez, les tableaux de bord concernés dans Superset et les groupes d'utilisateurs affectés dans Keycloak ;
- **le diagnostic d'incident**, qui demande de croiser les alertes actives d'Alertmanager, l'état des cibles et les métriques Prometheus, les journaux centralisés dans Loki et le dernier run Prefect en échec.

## Décision

### Ajout de trois serveurs MCP de consultation

Trois serveurs FastMCP supplémentaires sont montés dans le conteneur `mcp` existant :

| Serveur | Sources interrogées | Outils exposés |
|---|---|---|
| `catalogue` | OpenMetadata (si `OPENMETADATA_URL` est défini), avec repli transparent sur Marquez | `chercher_jeu_de_donnees`, `decrire_table`, `lignage_amont`, `lignage_aval`, `glossaire` |
| `observabilite` | Alertmanager, Prometheus, Loki | `alertes_actives`, `etat_cibles`, `metrique`, `logs` |
| `acces` | API d'administration Keycloak et API REST Superset | `groupes_utilisateur`, `membres_groupe`, `qui_voit` |

Tous ces outils sont annotés en lecture seule (`LECTURE_SEULE`) et leurs réponses sont condensées pour rester exploitables par un modèle local de 4 milliards de paramètres :

- `metrique` résume chaque série PromQL (minimum, maximum, dernière valeur, nombre de points, limité à 10 séries) plutôt que de renvoyer des centaines de points horodatés bruts ;
- `logs` plafonne la sortie à 50 lignes déjà masquées par Alloy ;
- `decrire_table` restitue les propriétaires et descriptions de colonnes depuis OpenMetadata lorsqu'il est démarré, et retombe sur le schéma Marquez sinon ;
- lorsqu'un profil optionnel (`gouvernance`, `catalogue` ou `observabilite`) est arrêté, l'outil renvoie une `ToolError` explicite sans interrompre le fonctionnement de base de l'assistant.

Le serveur `superset` est complété par l'outil `dashboards_utilisant(table)` pour identifier les tableaux de bord consommant une table donnée.

### Compte de service Keycloak au périmètre minimal

Un client OIDC dédié `assistant-lecture` (`serviceAccountsEnabled: true`, sans flux interactif) dispose uniquement du rôle `realm-management/view-users`. Le serveur `acces` n'expose que l'identifiant de connexion, l'état d'activation et l'appartenance aux groupes, sans jamais transmettre les adresses e-mail ni les noms complets au modèle. Pour `qui_voit`, les groupes Keycloak autorisés sont déduits des rôles Superset via la table de correspondance `ASSISTANT_ROLES_GROUPES` (alignée sur `AUTH_ROLES_MAPPING`), ce qui évite d'interroger Superset compte par compte alors que les profils n'y sont créés qu'à la première connexion.

Ce même jeton de service authentifie les lectures auprès d'OpenMetadata (`service-account-assistant-lecture` déclaré en lecteur lors du conteneur d'ingestion).

### Parcours déterministes de référence

Les modules `assistant/impact.py` et `assistant/incident.py` exécutent en Python la séquence exacte d'appels MCP d'une étude d'impact (`lignage_aval` puis `dashboards_utilisant` puis `qui_voit`) et d'un diagnostic de panne (`alertes_actives`, `etat_cibles`, dernier échec Prefect, `logs`). Accessibles en ligne de commande via `make demo-impact` et `make demo-incident DIAGNOSTIC=1`, ils fournissent un résultat déterministe hors modèle et servent de point de repère pour évaluer les synthèses rédigées dans Chainlit.

## Alternatives écartées

- **Serveurs MCP tiers par brique (Prometheus, Loki, Keycloak)** : implémentations disparates, souvent dotées de capacités d'écriture superflues, rédigées en anglais et nécessitant plusieurs conteneurs supplémentaires là où quelques centaines de lignes Python suffisent à appliquer les conventions exactes du projet.
- **Utilisation du compte administrateur Keycloak** : disproportionné pour une simple lecture de groupes et porteur de risque inutile.

## Conséquences

- En ajoutant également le serveur `modeles` dédié au registre MLflow ([ADR 0024](0024-mlflow-profil-ml.md)), l'application `mcp` regroupe 9 serveurs au total, dont 8 accessibles depuis l'assistant conversationnel (`construction` restant isolé pour `/construire`).
- Ajout du secret `KEYCLOAK_ASSISTANT_LECTURE_SECRET` généré par `make secrets`. Sur un volume Keycloak antérieur, l'import initial du realm ne rejouant pas, il convient de créer le client manuellement ou de réinitialiser le volume `terradata-keycloak-donnees`.
- La table de correspondance `ASSISTANT_ROLES_GROUPES` doit rester synchronisée avec `AUTH_ROLES_MAPPING` dans `services/superset/config/superset_config.py`.
