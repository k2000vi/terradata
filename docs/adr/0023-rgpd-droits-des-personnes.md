# ADR 0023 — RGPD : droits d'accès et d'effacement par registre, clé pivot et pseudonymisation

- **Statut** : proposé (aucune donnée personnelle dans terradata aujourd'hui)
- **Date** : 2026-11-06

## Contexte

Les sources actuelles (communes, adresses, débits hydrométriques) ne concernent aucune
personne physique. Dès qu'une source en contiendra (usagers, agents, abonnés, comptes
Keycloak), la plateforme devra répondre en moins d'un mois à deux demandes légales :

- **droit d'accès** (art. 15) — « donnez-moi tout ce que vous détenez sur moi » ;
- **droit d'effacement** (art. 17) — « supprimez-moi ».

Le risque n'est pas technique mais d'**inventaire** : une plateforme data copie les données
à chaque étape (lac S3, schéma `brut`, staging, marts, cache Superset, logs, sauvegardes).
Une demande échoue quand on oublie une copie. La question posée était : faut-il une base
graphe (Neo4j) pour relier une personne à toutes ses données ?

## Décision

### 1. Une clé pivot unique, partout

Toute table contenant une donnée personnelle porte une colonne **`id_personne`**
(hash SHA-256 d'un identifiant stable, salé par une clé dans `.env`). Les marts ne portent
**jamais** nom, e-mail ou identifiant en clair : seulement `id_personne`. Un test dbt
maison `cle_pivot_presente` échoue si une table taguée (voir § 2) n'a pas la colonne.

### 2. Un registre généré depuis dbt, pas rédigé à la main

Les colonnes personnelles sont taguées dans `schema.yml` :

```yaml
columns:
  - name: email
    meta:
      donnee_personnelle: true
      categorie: contact        # identite | contact | localisation | sante | …
      base_legale: mission_service_public
      duree_conservation: 3 ans
```

`scripts/rgpd_registre.py` lit `manifest.json`, croise avec le lignage et produit
`docs/rgpd/registre.md` : tables, colonnes, catégories, durées, flows producteurs. Ce
registre **est** le registre des traitements au sens de l'article 30 — il ne peut pas
diverger du code puisqu'il en est dérivé. OpenMetadata affiche les mêmes tags
([ADR 0018](0018-openmetadata-profil-catalogue.md)).

Ce qui n'est pas tagué ne peut pas être extrait ni effacé : la revue de `schema.yml`
devient le point de contrôle, comme pour les tests.

### 3. Les identités dans un schéma isolé

Schéma `rgpd`, accessible au seul rôle `rgpd_operateur` :

| Table | Rôle |
|---|---|
| `rgpd.identites` | `id_personne` ↔ identifiants en clair (nom, e-mail…), **seul endroit** où ils existent |
| `rgpd.demandes` | journal : date, type (accès/effacement), demandeur, tables touchées, hash du dossier produit, opérateur |

Les flows d'ingestion remplacent les identifiants par `id_personne` **avant** d'écrire dans
`brut` ou dans le lac. Le lac et les marts ne contiennent donc que des pseudonymes.

### 4. Deux flows Prefect, déterministes, avec confirmation

```
rgpd-acces (id_personne)
  registre → pour chaque table : SELECT paramétré WHERE id_personne = %s
           → DuckDB sur s3://brut : même filtre sur les Parquet
           → dossier JSON + CSV horodaté dans rgpd/sorties/<id>/ (hors git)
           → ligne dans rgpd.demandes

rgpd-effacement (id_personne, --oui)
  1. ligne dans rgpd.demandes (avant d'agir : trace même en cas d'échec)
  2. DELETE rgpd.identites WHERE id_personne = %s   ← la personne devient non identifiable
  3. champs libres tagués → NULL dans brut (texte saisi, commentaires)
  4. réécriture des partitions Parquet concernées (DuckDB COPY … WHERE id_personne <> %s)
  5. dbt build : les marts se régénèrent sans la ligne
  6. Keycloak : suppression du compte si la personne en a un (API admin)
```

Effacer = **casser le lien** (étape 2) puis nettoyer. Les faits agrégés (débits par
territoire, comptages) restent vrais ; ils ne concernent plus personne. C'est la
pseudonymisation irréversible recommandée par la CNIL, pas un `DELETE` en cascade qui
casserait l'historique.

Comme `prefect__lancer_deploiement` ([ADR 0017](0017-agent-mcp-chainlit.md)),
`rgpd-effacement` exige `--oui` ou une confirmation interactive ; il n'est **pas** dans la
liste blanche de l'assistant.

### 5. Les copies qu'on oublie, traitées une par une

| Copie | Traitement |
|---|---|
| Logs Loki | masquage Alloy des PII déjà en place ([ADR 0010](0010-loki-plutot-qu-elastic.md)), rétention 30 j, règle : **jamais d'`id_personne` dans un log** |
| Cache Superset | désactivé sur les jeux de données tagués ; export CSV interdit au rôle Territoire |
| Sauvegardes PostgreSQL / S3 | rétention 90 j documentée dans le registre ; la demande est considérée satisfaite à l'expiration (position CNIL) |
| `donnees/cache/` du worker | purgé par `rgpd-effacement` (fichiers source bruts) |
| Dossiers `rgpd/sorties/` | chiffrés sops + age ([ADR 0012](0012-secrets-sops-age.md)), supprimés 30 j après remise |

### 6. Pas de base graphe

Neo4j répond à « quelles entités sont liées à 3 sauts » ; la question RGPD est « dans
quelles tables cette clé apparaît ». Avec une clé pivot unique c'est une boucle sur le
registre ; le lignage table → table existe déjà dans Marquez/OpenMetadata. Un graphe
ajouterait un service à sauvegarder, sécuriser… et à purger lui aussi.

## Conséquences

- Nouvelle variable `RGPD_SEL_PSEUDONYMISATION` (générée par `make secrets`) ; la perdre
  rend impossible le rapprochement entre une demande et ses données : à chiffrer dans
  `secrets/env.enc.env`.
- Tout nouveau contrat de données ([ADR 0019](0019-agents-de-construction.md)) déclare
  `donnees_personnelles: []` ; si la liste n'est pas vide, l'agent ingestion doit produire
  la pseudonymisation et les tags, sinon la validation refuse la proposition.
- Le registre est régénéré par le flow `transformation-dbt` après `dbt docs generate`.
- Le délai légal est d'un mois : les deux flows doivent tourner en minutes, pas nécessiter
  un développement.

## Ce que la décision ne couvre pas

- La **base légale** et la **durée de conservation** sont des décisions du responsable de
  traitement et du DPO ; la plateforme les enregistre, elle ne les choisit pas.
- Le droit à la **portabilité** (art. 20) est couvert par le dossier JSON/CSV de
  `rgpd-acces` ; le droit de **rectification** (art. 16) relève de la source, pas de la
  plateforme analytique, qui se réaligne au prochain run.
- Le **crypto-shredding** (une clé de chiffrement par personne, effacer la clé rend toutes
  les copies illisibles, sauvegardes comprises) est la version forte du § 4 ; il est différé
  tant que le volume de données personnelles ne le justifie pas.

## Alternatives écartées

- **Neo4j comme index des données personnelles** : voir § 6.
- **`DELETE … CASCADE` sur les tables de faits** : détruit l'historique agrégé, ne touche ni
  le lac ni les sauvegardes, et laisse une incohérence entre marts et Parquet.
- **Registre rédigé dans BookStack ou un tableur** : diverge du code dès la deuxième source ;
  le registre dérivé de `schema.yml` ne peut pas mentir.
- **Noms en clair dans les marts avec RLS** : la RLS ([ADR 0006](0006-rls-superset-alimentee-par-dbt.md))
  protège l'affichage, pas les copies ; elle ne remplace pas la pseudonymisation.
