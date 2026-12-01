# ADR 0012 : sops et age plutôt que Vault pour le partage des secrets

- **Statut** : accepté
- **Date** : 2026-11-01

## Contexte

L'ensemble des mots de passe et jetons techniques (rôles PostgreSQL, clés RustFS, secrets clients OIDC Keycloak, cookie `oauth2-proxy`, clé de session Superset et Chainlit) est regroupé dans le fichier `.env`, généré localement par `scripts/generer_env.py` et exclu de Git. Si ce fonctionnement suffit sur un poste isolé, il faut aussi pouvoir sauvegarder, transmettre ou restaurer la configuration exacte d'un environnement partagé sans échanger de secrets en clair.

## Décision

- **sops** chiffre les valeurs du fichier `.env` dans `secrets/env.enc.env` tout en laissant les noms des variables en clair, ce qui préserve la lisibilité des revues de code et des comparaisons Git.
- **age** génère la paire de clés asymétriques (`secrets/age.key`, exclue de Git). Pour ne laisser aucune clé figée dans `.sops.yaml`, `scripts/secrets_sops.py` extrait la clé publique depuis `age.key` et la passe à `sops` via `SOPS_AGE_RECIPIENTS`.
- Les cibles `make secrets-cles`, `make secrets-chiffrer` et `make secrets-dechiffrer` encapsulent ces opérations et affichent la procédure d'installation si les binaires `sops` ou `age` sont absents du poste.
- Le fonctionnement d'exécution reste inchangé : Docker Compose lit uniquement le fichier `.env` déchiffré localement.

## Raisons

| Solution | Service à administrer | Diff Git granulaire | Intégration Compose | Charge d'exploitation |
|---|---|---|---|---|
| HashiCorp Vault / OpenBao | oui (déverrouillage, stockage, politiques) | non | agent tiers ou injection | élevée |
| Docker secrets | non | non | réservé au mode Swarm ([ADR 0001](0001-compose-plutot-que-kubernetes.md)) | non applicable |
| `git-crypt` | non | non (fichier binaire opaque) | transparente après déverrouillage | moyenne |
| `sops` + `age` | non | oui (clé par clé) | explicite via `make` | faible |

Un gestionnaire de secrets serveur se justifie lorsqu'il faut délivrer des identifiants éphémères ou assurer une rotation automatique à chaud. Pour une pile Docker Compose administrée par une petite équipe, le chiffrement de fichier couvre le besoin de stockage et de partage sans composant résident supplémentaire.

## Conséquences

- `sops` et `age` restent optionnels pour un simple test local (la CI et `make demo-light` génèrent leur propre `.env` aléatoire sans en dépendre).
- Le fichier `.gitignore` bloque tout le contenu de `secrets/` à l'exception de `secrets/README.md` et des fichiers `*.enc.*`.
- La perte de `secrets/age.key` empêche tout déchiffrement de l'archive correspondante : sa conservation dans un coffre de mots de passe d'équipe fait partie des consignes d'exploitation décrites dans [`secrets/README.md`](../../secrets/README.md).
