# ADR 0012 — sops + age plutôt que Vault pour les secrets

- **Statut** : accepté
- **Date** : 2026-11-01

## Contexte

Tous les secrets de la plateforme (mots de passe PostgreSQL, clés S3, secret OIDC, cookie
oauth2-proxy, comptes de démo) vivent dans un unique fichier `.env` généré par
`scripts/generer_env.py` et ignoré par git. C'est suffisant pour un clone jetable, mais pas
pour une équipe : comment partager la configuration d'un environnement, la faire relire,
la restaurer sur un nouveau poste, sans la poster dans une messagerie ?

## Décision

- **sops** chiffre le `.env` en `secrets/env.enc.env`, fichier **versionné** : les clés
  restent lisibles, seules les valeurs sont chiffrées. Les revues et l'historique Git
  montrent *quelles* variables changent sans révéler leur contenu.
- **age** fournit les clés (`secrets/age.key`, jamais versionnée ; destinataires publics dans
  `.sops.yaml`). Ajouter un collègue consiste à ajouter sa clé publique et re-chiffrer.
- Le script `scripts/secrets_sops.py` (et les cibles `make secrets-cles|chiffrer|dechiffrer`)
  encapsule les trois opérations avec des messages d'erreur explicites si les binaires
  manquent.
- Au démarrage, **rien ne change** : Docker Compose lit toujours `.env` en clair. Le
  chiffrement couvre le transport et le stockage, pas l'exécution.

## Raisons

| Option | Service à héberger | Diff Git lisible | Intégration Compose | Charge opérationnelle |
|---|---|---|---|---|
| HashiCorp Vault / OpenBao | oui (+ déverrouillage, sauvegarde, politiques) | non | agent ou templating | élevée |
| Docker secrets (Swarm) | non | non | Swarm uniquement | hors périmètre (ADR 0001) |
| git-crypt | non | non (fichier entier opaque) | manuel | moyenne |
| sops + age | non | **oui** (par valeur) | manuel (`make`) | faible |

Un coffre-fort est pertinent quand des services récupèrent des secrets dynamiques à chaud ou
qu'il faut une rotation automatique. Ici, la cible est une machine unique et une petite
équipe : sops couvre le besoin réel (partage et traçabilité) sans service de plus.

## Conséquences

- `sops` et `age` sont des prérequis **optionnels** sur le poste de développement ; les
  commandes expliquent quoi installer si elles manquent. La CI n'en a pas besoin : elle
  génère son propre `.env`.
- `.gitignore` exclut tout `secrets/*` sauf `README.md` et `*.enc.*`.
- La clé privée `age.key` est le point unique de défaillance : sa sauvegarde (gestionnaire
  de mots de passe, clé matérielle) relève de la procédure d'exploitation, documentée dans
  `secrets/README.md`.
- Si le projet devait un jour tourner sur plusieurs machines avec rotation de secrets,
  OpenBao s'ajouterait **en plus** : sops resterait l'outil de bootstrap de sa configuration.
