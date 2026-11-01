# ADR 0010 — Loki + Alloy plutôt qu'Elastic pour les logs

- **Statut** : accepté
- **Date** : 2026-11-01

## Contexte

Une vingtaine de conteneurs produisent des logs. Sans centralisation, diagnostiquer un
incident revient à enchaîner des `docker logs`. La plateforme vise un poste 16 Go : la pile
de logs doit coûter quelques centaines de Mo de RAM, pas plusieurs Go.

Les métriques sont déjà collectées par Prometheus et visualisées dans Grafana (profil
`observabilite`) ; les logs doivent s'y intégrer sans second outil de visualisation.

## Décision

- **Loki** stocke les logs (monolithe, stockage fichier local, rétention 7 jours).
- **Alloy** les collecte depuis le démon Docker (découverte des conteneurs, filtre sur le
  label Compose `project=terradata`), ajoute les labels `service`, `conteneur`, `projet`
  et **masque les secrets** (mots de passe, tokens, chaînes de connexion) avant envoi.
- **Grafana** est l'unique interface : un tableau de bord « Logs » et la corrélation
  métriques ↔ logs sur la même fenêtre temporelle.

## Raisons

| Option | RAM typique | Indexation | Interface | Remarque |
|---|---|---|---|---|
| Elasticsearch + Kibana | 2–4 Go | plein texte | Kibana | lourd, licence SSPL/Elastic |
| OpenSearch + Dashboards | 2–4 Go | plein texte | Dashboards | même poids qu'Elastic |
| **Loki + Alloy** | 200–400 Mo | labels seulement, grep à la lecture | Grafana (déjà présent) | AGPL, conçu pour Prometheus |
| VictoriaLogs | ~200 Mo | plein texte léger | Grafana (plugin) | jeune, moins d'intégrations |

Loki n'indexe que les labels : il faut des labels peu nombreux et stables (service,
conteneur) et laisser le contenu à LogQL. Ce compromis est exactement celui d'une petite
plateforme : peu de volume, recherche par service puis filtre texte.

Alloy remplace Promtail (déprécié par Grafana) et pourra collecter plus tard métriques ou
traces avec la même configuration.

## Conséquences

- Loki 3.x est distribué en image *distroless* : pas de shell, donc pas de healthcheck
  Docker. Sa disponibilité est surveillée par la cible `up` de Prometheus.
- La rétention de 7 jours borne le disque ; pour un historique long, archiver vers S3
  (RustFS) via la configuration `storage_config` de Loki plutôt qu'allonger la rétention
  locale.
- Le masquage des secrets dans Alloy est une défense en profondeur : la règle reste
  « ne jamais logger un secret » côté applicatif.
- Les règles d'alerte restent côté Prometheus/Alertmanager ; Loki n'a pas de `ruler`
  activé pour ne pas dupliquer la chaîne de notification (ntfy).
