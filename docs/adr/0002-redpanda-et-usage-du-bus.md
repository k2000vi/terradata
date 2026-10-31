# ADR 0002 — Redpanda plutôt que Kafka, et quand un bus est justifié

- **Statut** : accepté
- **Date** : 2026-10-31

## Contexte

La plateforme couvre deux besoins que le batch Prefect ne sait pas servir :

1. des **mesures capteur** (débits de rivière, un point toutes les quelques secondes par
   station) à analyser au fil de l'eau ;
2. la **capture des changements** (CDC) d'une table opérationnelle, sans interroger la
   base source en boucle.

Un bus de messages est la pièce commune : il découple producteurs et consommateurs et
garde un historique rejouable. Mais un bus coûte cher en RAM et en exploitation ; le
poste cible a 16 Go pour l'ensemble de la plateforme.

## Décision

- **Redpanda** (un seul binaire, protocole Kafka, Raft intégré, Admin API) remplace
  Apache Kafka. Profil `streaming`, 1 Go de RAM, `--smp=1`.
- **Bytewax** (Python, moteur Rust) consomme le bus pour le temps réel : fenêtre glissante
  par station, détection d'anomalie, écriture dans TimescaleDB et republication.
- **Debezium** (Kafka Connect) publie les changements PostgreSQL (`pgoutput`) sur le bus ;
  un flow Prefect les historise dans `brut`.
- Le bus n'est utilisé **que** pour ces deux cas. L'ingestion open data reste en batch
  Prefect → PostgreSQL : un fichier CSV mensuel ne justifie pas un topic.

## Raisons

| Critère | Kafka (KRaft) | Redpanda |
|---|---|---|
| Composants | broker JVM + outils | un binaire C++ |
| RAM minimale réaliste | ≈ 2 Go | ≈ 1 Go (`--memory=1G`) |
| Administration | scripts shell Kafka | `rpk` (topics, comptes SASL, ACL, config cluster) |
| Compatibilité | référence | protocole Kafka : Debezium, Bytewax, librdkafka inchangés |
| Haute disponibilité | oui | oui (Raft, 3 nœuds) |

Bytewax plutôt que Flink ou Spark Structured Streaming : une bibliothèque Python de
quelques dizaines de Mo, pas de cluster JVM, et la logique métier (`streaming/detection.py`)
reste testable avec `pytest` sans aucun service.

## Conséquences

- Authentification SASL/SCRAM et autorisation par ACL dès le poste de développement :
  trois comptes (`admin`, `debezium`, `applicatif`), droits par préfixe de topic et de
  groupe (`services/redpanda/initialiser.sh`). Tout client doit déclarer un `group.id`
  dans le préfixe autorisé, y compris Bytewax qui n'utilise pourtant pas la coordination
  de groupe.
- Pas de création automatique de topics : ils sont déclarés par `redpanda-init` ou par
  Debezium (droit `CREATE` sur le préfixe `cdc.`).
- Un piège `rpk` à connaître : `rpk security user create --password` est lu comme le mot
  de passe **de connexion** de rpk ; le mot de passe du nouveau compte se donne avec
  `--new-password`.
- Redpanda, Debezium et Bytewax consomment ≈ 2,5 Go : le profil `streaming` est optionnel
  et le socle `core` reste utilisable seul.
