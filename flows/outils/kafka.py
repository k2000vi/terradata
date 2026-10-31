"""Accès à Redpanda depuis les flows Prefect (compte SASL `applicatif`).

Variables : KAFKA_BROKERS, KAFKA_UTILISATEUR, KAFKA_MDP (services/prefect/compose.yml).
"""

import json
import os
import time
from collections.abc import Callable

from confluent_kafka import Consumer, KafkaException


def configuration_kafka() -> dict[str, str]:
    """Paramètres librdkafka communs : brokers et authentification SASL/SCRAM.

    Raises:
        RuntimeError: si une variable manque.
    """
    noms = ("KAFKA_BROKERS", "KAFKA_UTILISATEUR", "KAFKA_MDP")
    manquantes = [nom for nom in noms if not os.environ.get(nom)]
    if manquantes:
        raise RuntimeError(
            f"Variables Kafka manquantes : {', '.join(manquantes)} ; le profil streaming est-il démarré ?"
        )
    return {
        "bootstrap.servers": os.environ["KAFKA_BROKERS"],
        "security.protocol": "SASL_PLAINTEXT",
        "sasl.mechanism": "SCRAM-SHA-256",
        "sasl.username": os.environ["KAFKA_UTILISATEUR"],
        "sasl.password": os.environ["KAFKA_MDP"],
    }


def consommer_jusqua_silence(
    topic: str,
    groupe: str,
    traiter: Callable[[list[dict]], None] | None = None,
    silence_secondes: int = 10,
    duree_max_secondes: int = 120,
) -> list[dict]:
    """Lit un topic depuis le dernier offset validé jusqu'à `silence_secondes` sans message.

    Adapté à un flow batch qui « rattrape » un topic : on s'arrête quand le
    topic est épuisé, ou au bout de `duree_max_secondes`. Si `traiter` est
    fourni, il est appelé avec les messages **avant** la validation des offsets :
    une écriture qui échoue laisse les messages en attente pour le prochain run
    (livraison « au moins une fois »).

    Args:
        topic: Topic à lire.
        groupe: Groupe de consommateurs (préfixe `terradata.` imposé par les ACL).
        traiter: Fonction appliquée aux messages avant le commit (écriture en base…).
        silence_secondes: Durée sans message qui déclenche l'arrêt.
        duree_max_secondes: Garde-fou de durée totale.

    Returns:
        Les valeurs JSON décodées, dans l'ordre de lecture (les tombstones sont ignorés).

    Raises:
        RuntimeError: en cas d'erreur Kafka (authentification, topic inconnu…).
    """
    configuration = configuration_kafka() | {
        "group.id": groupe,
        "auto.offset.reset": "earliest",
        "enable.auto.commit": False,
    }
    consommateur = Consumer(configuration)
    consommateur.subscribe([topic])
    messages: list[dict] = []
    debut = time.monotonic()
    dernier_message = debut
    try:
        while (
            time.monotonic() - dernier_message < silence_secondes
            and time.monotonic() - debut < duree_max_secondes
        ):
            message = consommateur.poll(timeout=1.0)
            if message is None:
                continue
            if message.error():
                raise RuntimeError(f"Erreur Kafka sur {topic} : {message.error()}")
            dernier_message = time.monotonic()
            if message.value() is not None:
                messages.append(json.loads(message.value()))
        if messages:
            if traiter is not None:
                traiter(messages)
            consommateur.commit(asynchronous=False)
    except KafkaException as erreur:
        raise RuntimeError(f"Lecture du topic {topic} impossible : {erreur}") from erreur
    finally:
        consommateur.close()
    return messages
