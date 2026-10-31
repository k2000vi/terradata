#!/usr/bin/env bash
# ------------------------------------------------------------------------------
# Initialisation Redpanda : topics, comptes SASL et ACL.
# Relançable : chaque création est précédée d'un test d'existence.
# Les identifiants admin viennent des variables RPK_* (compose.yml).
# ------------------------------------------------------------------------------
set -euo pipefail

creer_topic() {
  local nom="$1" retention_ms="$2"
  if rpk topic list | awk 'NR > 1 { print $1 }' | grep -qx "$nom"; then
    echo "topic ${nom} : déjà présent"
  else
    rpk topic create "$nom" --partitions 1 --replicas 1 --topic-config "retention.ms=${retention_ms}"
  fi
}

creer_compte() {
  local nom="$1" mdp="$2"
  if rpk security user list | grep -qx "$nom"; then
    echo "compte ${nom} : déjà présent"
  else
    # --new-password : --password serait pris pour le mot de passe admin de rpk lui-même.
    rpk security user create "$nom" --new-password "$mdp" --mechanism SCRAM-SHA-256
  fi
}

# rpk ignore une ACL déjà existante : pas de test préalable nécessaire.
acl() {
  rpk security acl create --allow-principal "User:$1" "${@:2}" > /dev/null
}

echo ">> Topics"
creer_topic mesures.debit      86400000     # 1 jour : flux IoT rejoué, volumineux
creer_topic anomalies.debit    604800000    # 7 jours : anomalies détectées par Bytewax

echo ">> Comptes"
creer_compte debezium   "$REDPANDA_DEBEZIUM_MDP"
creer_compte applicatif "$REDPANDA_APPLICATIF_MDP"

echo ">> ACL debezium (Kafka Connect)"
acl debezium --operation all --topic cdc.     --resource-pattern-type prefixed
acl debezium --operation all --topic connect. --resource-pattern-type prefixed
acl debezium --operation all --group debezium --resource-pattern-type prefixed
acl debezium --operation describe,idempotent-write --cluster

echo ">> ACL applicatif (Prefect, Bytewax, simulateur)"
acl applicatif --operation all           --topic mesures.   --resource-pattern-type prefixed
acl applicatif --operation all           --topic anomalies. --resource-pattern-type prefixed
acl applicatif --operation read,describe --topic cdc.       --resource-pattern-type prefixed
acl applicatif --operation all           --group terradata  --resource-pattern-type prefixed
acl applicatif --operation describe,idempotent-write --cluster

echo ">> État"
rpk topic list
rpk security acl list
echo "redpanda-init : terminé"
