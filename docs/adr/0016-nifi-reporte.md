# ADR 0016 — NiFi reporté : Prefect + Polars couvrent l'ingestion

- **Statut** : accepté
- **Date** : 2026-10-31

## Contexte

Le plan prévoyait Apache NiFi au jalon 4 pour l'ingestion « visuelle » des sources
externes (API, fichiers, FTP). Au moment de ce jalon, l'ingestion est déjà assurée par
des flows Prefect en Polars : trois sources open data, cache local, archivage Parquet dans
la zone brute, écriture PostgreSQL, hypertables Timescale, le tout testé et planifié.

NiFi apporterait une interface graphique de flux et un large catalogue de processeurs,
au prix de 2 à 3 Go de RAM (JVM), d'un second modèle de déploiement (templates ou NiFi
Registry) et d'une deuxième façon de faire la même chose.

## Décision

NiFi est **reporté au jalon 7** (gouvernance), et n'y sera ajouté que si un besoin concret
le justifie : source nécessitant un protocole non trivial (SFTP avec reprise, MQTT, écoute
de répertoire) ou démonstration explicite d'un outil low-code auprès d'un public non
développeur.

D'ici là, toute nouvelle source entre par un flow Prefect dans `flows/ingestion/`.

## Raisons

- Principe 1 du projet : **un rôle par outil, pas de doublon**. Deux ingestions, c'est
  deux endroits où chercher une panne.
- Budget RAM : 16 Go au total ; le profil `streaming` ajouté à ce jalon (Redpanda, Debezium,
  Bytewax) consomme déjà ≈ 2,5 Go. NiFi ferait basculer la plateforme hors du poste cible.
- Les flows Prefect sont versionnés, testés avec `pytest`, et leur lineage sera capté par
  Marquez (jalon 7) ; un flux NiFi se versionne mal et se teste mal.

## Conséquences

- Les variables et bases préparées pour NiFi (`nifi`, `nifi_registry` dans
  `services/postgresql/init/01_creer_bases.sh`) sont conservées : elles ne coûtent rien et
  évitent une réinitialisation du volume si NiFi arrive plus tard.
- Le README et la feuille de route ne listent plus NiFi dans le jalon 4.
- Cette décision est réversible : NiFi s'ajoute comme n'importe quel service, par un
  `services/nifi/compose.yml` sous un profil dédié.
