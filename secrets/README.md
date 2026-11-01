# Secrets chiffrés (sops + age)

Ce dossier ne contient **jamais de secret en clair**. Il accueille :

| Fichier | Versionné ? | Rôle |
|---|---|---|
| `env.enc.env` | oui | copie chiffrée du `.env` (valeurs chiffrées, clés lisibles) |
| `age.key` | **non** (`.gitignore`) | clé privée age du détenteur, à sauvegarder hors du dépôt |

## Utilisation

```bash
make secrets-cles        # génère secrets/age.key une seule fois
make secrets-chiffrer    # .env -> secrets/env.enc.env (à commiter)
make secrets-dechiffrer  # secrets/env.enc.env -> .env (sur un nouveau poste, avec la même clé)
```

Sur un autre poste : copier `age.key` dans `secrets/` (ou exporter `SOPS_AGE_KEY_FILE`), puis
`make secrets-dechiffrer`.

## Pourquoi sops + age plutôt que Vault ?

Un coffre-fort (Vault, OpenBao) est un service supplémentaire à héberger, sauvegarder et
dérouler : disproportionné pour une plateforme mono-machine. sops chiffre les valeurs d'un
fichier dotenv/YAML en gardant les clés lisibles (diff Git exploitable) ; age est un format de
chiffrement moderne sans configuration. Voir `docs/adr/0012-secrets-sops-age.md`.
