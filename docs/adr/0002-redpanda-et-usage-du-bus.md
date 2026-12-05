# ADR 0002 : Redpanda plutôt que Kafka, et périmètre d'usage du bus

- **Statut** : accepté
- **Date** : 2026-10-31

## Contexte

Deux cas d'usage de la plateforme ne relèvent pas d'un traitement par lots Prefect :

1. la réception continue de relevés capteurs (débits hydrométriques émis toutes les quelques secondes par station) à analyser sur fenêtre glissante ;
2. la capture au fil de l'eau des modifications d'une table opérationnelle (CDC), sans interroger la base source à intervalle fixe.

Un bus d'événements permet de découpler producteurs et consommateurs tout en conservant un journal rejouable, à condition de contenir son empreinte mémoire pour rester compatible avec une machine de 16 Go.

## Décision

- **Redpanda** (binaire unique compatible avec le protocole Kafka, consensus Raft intégré, API d'administration native) assure le rôle de broker dans le profil `streaming`, plafonné à 1 Go de RAM et un cœur (`--smp=1`).
- **Bytewax** (bibliothèque Python appuyée sur un moteur Rust) traite les relevés en continu : calcul sur fenêtre glissante par station, détection d'écarts, écriture dans TimescaleDB et republication des alertes.
- **Debezium** (Kafka Connect) lit la réplication logique PostgreSQL (`pgoutput`) et publie chaque événement sur le bus ; un flow Prefect les consolide ensuite dans `brut`.
- L'usage du bus est circonscrit à ces deux flux. Les sources open data périodiques (API ou fichiers CSV) restent ingérées directement en batch par Prefect et Polars.

## Raisons

| Critère | Apache Kafka (KRaft) | Redpanda |
|---|---|---|
| Architecture | broker JVM et scripts d'administration séparés | binaire C++ unique |
| Empreinte mémoire minimale | ~2 Go | ~1 Go (`--memory=1G`) |
| Administration CLI | jeu de scripts shell `kafka-*.sh` | outil unifié `rpk` (topics, comptes SASL, ACL, cluster) |
| Compatibilité outils Kafka | implémentation de référence | protocole Kafka natif (Debezium, Bytewax et `librdkafka` fonctionnent sans adaptation) |
| Haute disponibilité | oui | oui (cluster Raft à 3 nœuds) |

Côté traitement de flux, Bytewax évite de déployer un cluster JVM (Flink ou Spark Structured Streaming) tout en laissant la logique métier (`streaming/detection.py`) testable par `pytest` hors infrastructure.

## Conséquences

- Authentification SASL/SCRAM et contrôle d'accès par ACL activés dès l'environnement local : trois comptes (`admin`, `debezium`, `applicatif`) et permissions restreintes par préfixe de topic et de groupe dans `services/redpanda/initialiser.sh`. Chaque client doit renseigner un `group.id` autorisé, y compris Bytewax.
- Création automatique des topics désactivée : les topics sont créés explicitement à l'initialisation, à l'exception du préfixe `cdc.` ouvert en création au compte `debezium`.
- Particularité de la CLI `rpk` à garder en tête : l'option `--password` de `rpk security user create` désigne le mot de passe de l'administrateur connecté ; celui du compte à créer se passe via `--new-password`.
- L'ensemble Redpanda, Debezium et Bytewax consommant environ 2,5 Go de RAM, le profil `streaming` reste optionnel.
