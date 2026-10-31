"""Configuration partagée du simulateur et du dataflow Bytewax.

Tout vient de variables d'environnement (compose.yml) : brokers Redpanda,
compte SASL `applicatif`, URL PostgreSQL du rôle `streaming`.
"""

import os
from pathlib import Path


def variable_obligatoire(nom: str) -> str:
    """Retourne la variable d'environnement `nom` ou lève une erreur explicite.

    Raises:
        RuntimeError: si la variable est absente ou vide.
    """
    valeur = os.environ.get(nom)
    if not valeur:
        raise RuntimeError(
            f"Variable d'environnement {nom} manquante : vérifiez services/streaming/compose.yml."
        )
    return valeur


def configuration_kafka() -> dict[str, str]:
    """Paramètres librdkafka communs (brokers + authentification SASL/SCRAM)."""
    return {
        "bootstrap.servers": variable_obligatoire("KAFKA_BROKERS"),
        "security.protocol": "SASL_PLAINTEXT",
        "sasl.mechanism": "SCRAM-SHA-256",
        "sasl.username": variable_obligatoire("KAFKA_UTILISATEUR"),
        "sasl.password": variable_obligatoire("KAFKA_MDP"),
    }


def url_analytic() -> str:
    """URL de connexion PostgreSQL du rôle `streaming`."""
    return variable_obligatoire("ANALYTIC_URL")


def signaler_activite(nom: str) -> None:
    """Met à jour la date d'un fichier témoin lu par le healthcheck Docker.

    Un service de flux ne répond pas en HTTP : on prouve qu'il est vivant en
    touchant un fichier à chaque traitement réussi.
    """
    Path(f"/tmp/{nom}").touch()
