# ADR 0014 — Un `compose.yml` par service, assemblés par `include`

- **Statut** : accepté
- **Date** : 2026-10-30

## Contexte

Vingt services à terme. Trois façons de les décrire : un fichier monolithique, vingt
composes indépendants (un réseau externe partagé par convention), ou un fichier racine
qui inclut un fichier par service (`include`, Compose ≥ 2.20).

## Décision

```yaml
# docker-compose.yml
include:
  - path: services/postgresql/compose.yml
    project_directory: .
```

- Chaque service vit dans `services/<nom>/compose.yml` avec son `Dockerfile`, sa
  configuration et sa documentation.
- `project_directory: .` force la résolution des chemins relatifs et du `.env` depuis
  la racine : un seul `.env`, pas de duplication de variables.
- Les profils (`core`, `ingestion`, `ia`…) sont déclarés dans chaque service.

## Raisons

| Option | Démarrage global | Lisibilité | `depends_on` inter-services | Réseau |
|---|---|---|---|---|
| Monolithique | oui | mauvaise (~800 lignes) | oui | implicite |
| Composes indépendants | non (N commandes) | bonne | non | externe, fragile |
| `include` | oui | bonne | oui | déclaré une fois |

## Conséquences

- `docker compose --profile core up` démarre tout ; `docker compose -f
  services/prefect/compose.yml` reste utilisable pour développer un service seul.
- Un service qui construit une image ne doit le faire **qu'à un seul endroit** : deux
  services partageant une image avec `build` déclenchent des builds concurrents qui
  échouent (« image already exists »). Convention : le service d'initialisation construit,
  les autres consomment l'image.
- Les `extends` et ancres YAML ne traversent pas les fichiers inclus : chaque fichier est
  autonome.
