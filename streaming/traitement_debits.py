"""Dataflow Bytewax : moyenne glissante et détection d'anomalies sur les débits.

Entrée  : topic `mesures.debit` (messages JSON du simulateur, clé = code station).
Sorties : - Timescale `brut.mesures_debit_temps_reel` (chaque mesure enrichie),
          - Timescale `brut.anomalies_debit` + topic `anomalies.debit` (écarts anormaux).

La règle de détection vit dans `detection.py` (testable sans Bytewax) ; ce
module ne fait que brancher Kafka, l'état par station et les sorties.

Lancement : python -m bytewax.run traitement_debits:flux
"""

import json
from dataclasses import asdict

import bytewax.operators as op
import psycopg
from bytewax.connectors.kafka import KafkaSink, KafkaSinkMessage, KafkaSource, KafkaSourceMessage
from bytewax.dataflow import Dataflow
from bytewax.outputs import DynamicSink, StatelessSinkPartition
from confluent_kafka import OFFSET_END

from commun import configuration_kafka, signaler_activite, url_analytic
from detection import Mesure, MesureEnrichie, decoder_mesure, mettre_a_jour_fenetre

TOPIC_MESURES = "mesures.debit"
TOPIC_ANOMALIES = "anomalies.debit"


def decoder_message(message: KafkaSourceMessage) -> Mesure | None:
    """Adapte le message Kafka au décodeur métier."""
    return decoder_mesure(message.value)


SQL_CREATION = """
    create table if not exists brut.mesures_debit_temps_reel (
        horodatage         timestamptz not null,
        code_station       text        not null,
        libelle_station    text,
        debit_ls           double precision not null,
        moyenne_15min_ls   double precision,
        ecart_relatif      double precision,
        nb_points_fenetre  integer     not null,
        est_anomalie       boolean     not null
    );
    select create_hypertable('brut.mesures_debit_temps_reel', by_range('horodatage'), if_not_exists => true);
    create table if not exists brut.anomalies_debit (
        horodatage        timestamptz not null,
        code_station      text        not null,
        libelle_station   text,
        debit_ls          double precision not null,
        moyenne_15min_ls  double precision not null,
        ecart_relatif     double precision not null,
        detecte_le        timestamptz not null default now()
    );
"""
SQL_MESURE = """
    insert into brut.mesures_debit_temps_reel
        (horodatage, code_station, libelle_station, debit_ls, moyenne_15min_ls,
         ecart_relatif, nb_points_fenetre, est_anomalie)
    values (%(horodatage)s, %(code_station)s, %(libelle_station)s, %(debit_ls)s, %(moyenne_15min_ls)s,
            %(ecart_relatif)s, %(nb_points_fenetre)s, %(est_anomalie)s)
"""
SQL_ANOMALIE = """
    insert into brut.anomalies_debit
        (horodatage, code_station, libelle_station, debit_ls, moyenne_15min_ls, ecart_relatif)
    values (%(horodatage)s, %(code_station)s, %(libelle_station)s, %(debit_ls)s,
            %(moyenne_15min_ls)s, %(ecart_relatif)s)
"""


class PartitionPostgres(StatelessSinkPartition):
    """Écrit chaque lot de mesures enrichies dans Timescale (une transaction par lot)."""

    def __init__(self) -> None:
        self.connexion = psycopg.connect(url_analytic(), autocommit=False)
        with self.connexion.transaction():
            self.connexion.execute(SQL_CREATION)

    def write_batch(self, items: list[MesureEnrichie]) -> None:
        lignes = [asdict(item) for item in items]
        anomalies = [ligne for ligne in lignes if ligne["est_anomalie"]]
        with self.connexion.transaction(), self.connexion.cursor() as curseur:
            curseur.executemany(SQL_MESURE, lignes)
            if anomalies:
                curseur.executemany(SQL_ANOMALIE, anomalies)
        for anomalie in anomalies:
            print(
                f"ANOMALIE {anomalie['code_station']} : {anomalie['debit_ls']:.0f} l/s "
                f"vs moyenne {anomalie['moyenne_15min_ls']:.0f} l/s (écart {anomalie['ecart_relatif']:+.0%})"
            )
        signaler_activite("dernier_traitement")

    def close(self) -> None:
        self.connexion.close()


class SinkPostgres(DynamicSink):
    """Sortie Bytewax vers PostgreSQL : une connexion par worker."""

    def build(self, step_id: str, worker_index: int, worker_count: int) -> PartitionPostgres:
        return PartitionPostgres()


def en_message_kafka(mesure: MesureEnrichie) -> KafkaSinkMessage:
    """Sérialise une anomalie pour le topic `anomalies.debit` (clé = station)."""
    contenu = asdict(mesure)
    contenu["horodatage"] = mesure.horodatage.isoformat()
    return KafkaSinkMessage(
        key=mesure.code_station.encode(), value=json.dumps(contenu, ensure_ascii=False).encode()
    )


def construire_flux() -> Dataflow:
    """Assemble le dataflow : Kafka → décodage → fenêtre par station → sorties."""
    config = configuration_kafka()
    brokers = config.pop("bootstrap.servers").split(",")
    # Bytewax assigne les partitions lui-même mais librdkafka contacte quand même le
    # coordinateur de groupe : le nom doit entrer dans l'ACL (préfixe « terradata »).
    config_source = {**config, "group.id": "terradata.bytewax-debits"}

    flux = Dataflow("debits-temps-reel")
    entree = op.input(
        "mesures",
        flux,
        KafkaSource(brokers, [TOPIC_MESURES], starting_offset=OFFSET_END, add_config=config_source),
    )
    mesures = op.filter_map("decoder", entree, decoder_message)
    par_station = op.key_on("par_station", mesures, lambda mesure: mesure.code_station)
    enrichies_avec_cle = op.stateful_map("fenetre_glissante", par_station, mettre_a_jour_fenetre)
    enrichies = op.map("sans_cle", enrichies_avec_cle, lambda couple: couple[1])

    op.output("timescale", enrichies, SinkPostgres())

    anomalies = op.filter("anomalies", enrichies, lambda mesure: mesure.est_anomalie)
    messages = op.map("serialiser", anomalies, en_message_kafka)
    op.output("kafka_anomalies", messages, KafkaSink(brokers, TOPIC_ANOMALIES, add_config=config))
    return flux


flux = construire_flux()
