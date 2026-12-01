# ADR 0023 : RGPD : droits d'accès et d'effacement par registre dbt, clé pivot et pseudonymisation

- **Statut** : proposé (les sources actuellement intégrées ne contiennent aucune donnée personnelle)
- **Date** : 2026-11-06

## Contexte

Les jeux de données chargés aujourd'hui dans `terradata` (communes, adresses BAN, hydrométrie) ne portent sur aucune personne physique. Si la plateforme est amenée à traiter des données nominatives (usagers, agents, demandes d'intervention rattachées à un individu), elle devra pouvoir répondre dans le délai légal d'un mois aux demandes d'exercice de droits prévues par le RGPD :

- **droit d'accès** (article 15) : extraire l'ensemble des informations détenues sur la personne ;
- **droit à l'effacement** (article 17) : supprimer ou rendre irréversiblement anonymes les données la concernant.

Dans une architecture analytique, la difficulté principale tient à la dispersion des copies : fichiers Parquet de la zone brute S3, tables `brut`, vues `staging`, tables `marts`, caches de visualisation, journaux applicatifs et sauvegardes. Cette ADR tranche l'organisation cible sans recourir à une base orientée graphe supplémentaire.

## Décision

### 1. Clé pivot pseudonymisée unique

Toute table comportant des données rattachées à un individu utilise une clé technique **`id_personne`**, calculée par hachage SHA-256 d'un identifiant métier stable salé avec un secret dédié (`RGPD_SEL_PSEUDONYMISATION` dans `.env`). Les couches `brut` et `marts` ainsi que les fichiers Parquet S3 ne stockent ni nom, ni adresse e-mail, ni identifiant direct en clair : seul `id_personne` y circule. Un test générique dbt `cle_pivot_presente` vérifie la présence de cette colonne sur tout modèle déclaré comme contenant des données personnelles.

### 2. Registre dérivé automatiquement des métadonnées dbt

Les colonnes concernées sont qualifiées directement dans les fichiers `schema.yml` :

```yaml
columns:
  - name: email
    meta:
      donnee_personnelle: true
      categorie: contact        # identite | contact | localisation | sante | autre
      base_legale: mission_service_public
      duree_conservation: 3 ans
```

Un utilitaire `scripts/rgpd_registre.py` parcourt `manifest.json`, recoupe le lignage et génère `docs/rgpd/registre.md` (tables, colonnes, catégories, durées de conservation et flows producteurs). Ce document constitue une base technique synchronisée avec le code pour le registre des activités de traitement (article 30), et ses tags sont repris lors de l'ingestion dans OpenMetadata ([ADR 0018](0018-openmetadata-profil-catalogue.md)). Toute colonne non déclarée dans `schema.yml` ne pouvant être ciblée automatiquement, la revue des schémas dbt devient le point de contrôle obligatoire.

### 3. Isolation de la table de correspondance

Les identités en clair sont confinées dans un schéma dédié `rgpd`, accessible au seul rôle PostgreSQL `rgpd_operateur` :

| Table | Rôle |
|---|---|
| `rgpd.identites` | Correspondance entre `id_personne` et les attributs identifiants en clair |
| `rgpd.demandes` | Journal d'audit des demandes traitées (horodatage, type accès/effacement, tables parcourues, empreinte de l'archive remise, opérateur) |

La pseudonymisation intervient dans le flow d'ingestion avant l'archivage S3 et l'écriture dans `brut`.

### 4. Flows Prefect déterministes d'accès et d'effacement

```text
rgpd-acces (id_personne)
  1. lecture du registre -> SELECT paramétré WHERE id_personne = %s sur chaque table recensée
  2. requête DuckDB filtrée sur s3://brut pour les partitions Parquet correspondantes
  3. export JSON/CSV horodaté dans rgpd/sorties/<id>/ (exclu de Git, chiffré sops + age)
  4. journalisation dans rgpd.demandes

rgpd-effacement (id_personne, --oui)
  1. inscription préalable dans rgpd.demandes (conserve la trace en cas d'interruption)
  2. DELETE FROM rgpd.identites WHERE id_personne = %s (rupture du lien d'identification)
  3. mise à NULL des éventuels champs texte libre tagués dans brut
  4. réécriture des partitions Parquet touchées via DuckDB (WHERE id_personne <> %s)
  5. exécution de dbt build pour mettre à jour les marts
  6. suppression éventuelle du compte associé dans Keycloak via l'API d'administration
```

Rompre la table de passage à l'étape 2 rend les enregistrements analytiques non ré-identifiables tout en préservant l'exactitude des agrégats statistiques historiques (comptages et volumes par territoire). Le flow `rgpd-effacement` exige une confirmation interactive ou l'option `--oui` et demeure exclu de la liste blanche de l'assistant MCP ([ADR 0017](0017-agent-mcp-chainlit.md)).

### 5. Traitement des copies secondaires

| Emplacement | Mesure appliquée |
|---|---|
| Journaux Loki | Masquage des données sensibles en amont dans Alloy ([ADR 0010](0010-loki-plutot-qu-elastic.md)), rétention bornée et interdiction de journaliser `id_personne` |
| Cache Superset | Désactivation du cache sur les datasets porteurs de données personnelles ; export CSV restreint |
| Sauvegardes PostgreSQL et S3 | Rétention maximale documentée (par exemple 90 jours), l'effacement effectif intervenant par expiration naturelle des sauvegardes conformément aux recommandations de la CNIL |
| Cache local `donnees/cache/` | Purge des fichiers bruts concernés lors de l'exécution de `rgpd-effacement` |
| Archives `rgpd/sorties/` | Chiffrement `sops` + `age` ([ADR 0012](0012-secrets-sops-age.md)) et purge automatique 30 jours après remise au demandeur |

## Alternatives écartées

- **Base graphe dédiée (Neo4j)** : utile pour explorer des relations multi-sauts complexes, mais superflue lorsqu'une clé pivot uniforme et un registre issu de `manifest.json` suffisent à lister toutes les tables concernées sans ajouter un nouveau moteur à sécuriser et purger.
- **`DELETE ... CASCADE` sur les tables de faits** : fausse les séries statistiques agrégées et laisse intactes les partitions Parquet S3.
- **Registre maintenu séparément dans un wiki ou un tableur** : se désynchronise rapidement des évolutions réelles des schémas SQL.
- **Données nominatives en clair protégées uniquement par la RLS Superset** : la RLS ([ADR 0006](0006-rls-superset-alimentee-par-dbt.md)) filtre l'affichage mais ne protège ni le stockage sous-jacent ni les sauvegardes.

## Limites et points hors périmètre

- La qualification juridique (base légale, durée de conservation) relève du responsable de traitement et du délégué à la protection des données (DPO) ; l'outillage technique se limite à l'appliquer et à la tracer.
- Le droit à la portabilité (article 20) est couvert par l'archive structurée produite par `rgpd-acces` ; le droit de rectification (article 16) doit s'exercer dans l'application métier source, répercutée ensuite au prochain rechargement.
- Le chiffrement individuel par clé dédiée (*crypto-shredding*, rendant instantanément illisibles même les sauvegardes froides par destruction de la clé de la personne) reste une évolution possible si des volumes sensibles importants le justifient.

## Conséquences lors d'une future implémentation

- Génération et sauvegarde obligatoire de `RGPD_SEL_PSEUDONYMISATION` dans `secrets/env.enc.env` (sa perte empêchant de retrouver `id_personne` lors d'une demande).
- Extension du contrat de données ([ADR 0019](0019-agents-de-construction.md)) avec un champ explicite `donnees_personnelles` afin d'imposer la pseudonymisation et le balisage `schema.yml` dès la génération d'un pipeline.
