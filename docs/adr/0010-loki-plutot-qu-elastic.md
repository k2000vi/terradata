# ADR 0010 : Loki et Alloy plutôt qu'Elasticsearch pour les logs

- **Statut** : accepté
- **Date** : 2026-11-01

## Contexte

Avec une vingtaine de conteneurs répartis sur l'ensemble des profils, le suivi d'un incident à coups de `docker logs` devient vite fastidieux. Il faut centraliser les journaux et pouvoir les corréler aux métriques Prometheus déjà affichées dans Grafana, tout en restant dans une enveloppe mémoire de quelques centaines de mégaoctets.

## Décision

- **Loki** assure le stockage centralisé des journaux en mode monolithique sur système de fichiers local, avec une rétention de 7 jours.
- **Alloy** découvre automatiquement les conteneurs du projet via le socket Docker (filtre sur le label Compose `terradata`), attache les étiquettes `service`, `conteneur` et `projet`, applique des règles de masquage sur les motifs sensibles (mots de passe, jetons, URL de connexion) et expédie les flux à Loki.
- **Grafana** centralise la consultation via un tableau de bord dédié aux journaux et la navigation croisée entre courbes Prometheus et lignes LogQL.

## Raisons

| Solution | RAM constatée | Mode d'indexation | Interface | Observation |
|---|---|---|---|---|
| Elasticsearch + Kibana | 2 à 4 Go | indexation plein texte intégrale | Kibana | empreinte JVM lourde |
| OpenSearch + Dashboards | 2 à 4 Go | indexation plein texte intégrale | Dashboards | empreinte similaire à Elasticsearch |
| Loki + Alloy | 200 à 400 Mo | indexation des étiquettes uniquement, filtrage à la lecture | Grafana (déjà déployé) | intégration native avec l'écosystème Prometheus |
| VictoriaLogs | ~200 Mo | indexation légère | plugin Grafana | moins répandu dans l'outillage standard |

N'indexer que des étiquettes stables et peu nombreuses (`service`, `conteneur`) correspond bien au besoin d'exploitation d'une plateforme de cette taille : sélection du service en cause puis recherche plein texte sur la fenêtre temporelle de l'incident. Grafana Alloy est retenu à la place de Promtail, désormais en fin de vie.

## Conséquences

- L'image officielle Loki 3.x étant construite en mode *distroless* (sans shell ni utilitaire HTTP), elle n'embarque pas de `healthcheck` Docker ; sa disponibilité est contrôlée par le scraping Prometheus (`up`).
- La rétention locale de 7 jours maîtrise l'occupation disque. Pour un archivage longue durée, `storage_config` peut être redirigé vers un bucket RustFS sans changer la collecte.
- Le caviardage effectué dans Alloy agit en défense en profondeur, en complément de la consigne de ne jamais journaliser de secret côté code.
- Le déclenchement des alertes reste concentré dans Prometheus et Alertmanager afin de ne pas dupliquer le routage vers `ntfy`.
