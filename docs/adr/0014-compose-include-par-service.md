# ADR 0014 : Un fichier `compose.yml` par service, assemblés par `include`

- **Statut** : accepté
- **Date** : 2026-10-30

## Contexte

La plateforme rassemble une vingtaine de services répartis en huit profils fonctionnels. Regrouper toutes les définitions dans un unique `docker-compose.yml` produit rapidement un fichier de près d'un millier de lignes difficile à relire ; à l'inverse, lancer des piles Compose totalement séparées oblige à gérer manuellement l'ordre de démarrage et un réseau Docker externe.

## Décision

Le fichier racine `docker-compose.yml` ne contient que le réseau partagé `terradata-net` et la directive `include` (introduite par Docker Compose 2.20) vers chaque sous-dossier de `services/` :

```yaml
include:
  - path: services/postgresql/compose.yml
    project_directory: .
```

- Chaque service regroupe dans `services/<nom>/` son `compose.yml`, son éventuel `Dockerfile` et ses fichiers de configuration.
- L'option `project_directory: .` résout les chemins de volumes et le fichier `.env` depuis la racine du dépôt, évitant toute duplication de variables.
- Chaque service déclare le ou les profils auxquels il appartient (`core`, `streaming`, `gouvernance`, `observabilite`, `ia`, `catalogue`, `atelier`, `ml`).

## Raisons

| Organisation | Démarrage unifié | Lisibilité des revues | Dépendances `depends_on` inter-services | Gestion réseau |
|---|---|---|---|---|
| Fichier monolithique | oui | faible (fichier très long) | oui | unique |
| Projets Compose séparés | non (plusieurs commandes) | bonne | impossible entre fichiers | réseau externe à créer à part |
| Assemblage par `include` | oui | bonne (un dossier autonome par brique) | oui | réseau déclaré une seule fois à la racine |

## Conséquences

- Une seule commande (`docker compose --profile core up -d --wait`) résout le graphe complet des dépendances et sondes de santé.
- Lorsque deux conteneurs partagent une même image locale construite par `Dockerfile` (par exemple `mcp` et `assistant`), un seul service porte la section `build` et le second référence `image:` avec `depends_on` afin d'éviter des constructions concurrentes.
- Les ancres YAML (`&` / `*`) restent locales à chaque fichier inclus, ce qui garantit que chaque `services/<nom>/compose.yml` se lit sans dépendance cachée.
