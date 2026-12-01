# Gestion des secrets chiffrés (`sops` + `age`)

Ce répertoire ne stocke aucun secret en clair. Il est prévu pour contenir deux fichiers :

| Fichier | Suivi par Git | Rôle |
|---|---|---|
| `env.enc.env` | oui | Copie du fichier `.env` dont seules les valeurs sont chiffrées (les noms de variables restent lisibles dans les diffs Git) |
| `age.key` | non (`.gitignore`) | Clé privée `age` locale, à conserver hors du dépôt (gestionnaire de mots de passe ou support sécurisé) |

## Commandes courantes

```bash
make secrets-cles        # génère secrets/age.key une seule fois
make secrets-chiffrer    # chiffre .env vers secrets/env.enc.env
make secrets-dechiffrer  # restaure .env depuis secrets/env.enc.env sur un autre poste
```

Pour restaurer la configuration sur une nouvelle machine, déposer `age.key` dans `secrets/` (ou définir la variable `SOPS_AGE_KEY_FILE`), puis exécuter `make secrets-dechiffrer`.

## Choix technique

Déployer et maintenir un coffre-fort dédié (HashiCorp Vault ou OpenBao : démon résident, déverrouillage, sauvegardes) est surdimensionné tant qu'il n'y a pas de rotation dynamique de secrets à chaud. Le couple `sops` + `age` chiffre les fichiers d'environnement statiques sans service additionnel tout en gardant l'historique des clés vérifiable dans Git. Voir l'[ADR 0012](../docs/adr/0012-secrets-sops-age.md) pour le détail.
