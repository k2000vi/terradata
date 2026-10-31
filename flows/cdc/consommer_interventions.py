"""Consomme les événements CDC de `cdc.operationnel.interventions` vers `brut`.

Chaque message Debezium porte une enveloppe `{op, before, after, ts_ms, source}`.
On la met à plat dans `brut.interventions_evenements` (une ligne par événement,
en ajout seulement) : l'historique complet des changements devient requêtable
en SQL et exploitable par dbt.
"""

from datetime import UTC, datetime

import polars as pl
from prefect import flow, get_run_logger, task

from outils.chargement import executer_sql, url_analytic
from outils.kafka import consommer_jusqua_silence

TOPIC = "cdc.operationnel.interventions"
GROUPE = "terradata.cdc-interventions"
OPERATIONS = {"c": "insertion", "r": "snapshot", "u": "mise_a_jour", "d": "suppression"}


def aplatir(evenement: dict) -> dict:
    """Transforme une enveloppe Debezium en ligne plate.

    `after` est vide pour une suppression, `before` pour une insertion : on
    garde les deux états sous forme de colonnes préfixées.
    """
    apres = evenement.get("after") or {}
    avant = evenement.get("before") or {}
    ligne = apres or avant
    return {
        "operation": OPERATIONS.get(evenement.get("op"), evenement.get("op")),
        "horodatage_source": datetime.fromtimestamp(evenement["ts_ms"] / 1000, tz=UTC),
        "lsn": evenement.get("source", {}).get("lsn"),
        "id": ligne.get("id"),
        "code_insee": ligne.get("code_insee"),
        "type": ligne.get("type"),
        "statut_avant": avant.get("statut"),
        "statut_apres": apres.get("statut"),
        "cout_estime_eur": ligne.get("cout_estime_eur"),
        "description": ligne.get("description"),
    }


SQL_CREATION = """
    create table if not exists brut.interventions_evenements (
        operation          text        not null,
        horodatage_source  timestamptz not null,
        lsn                bigint,
        id                 bigint,
        code_insee         text,
        type               text,
        statut_avant       text,
        statut_apres       text,
        cout_estime_eur    double precision,
        description        text,
        charge_le          timestamptz not null default now()
    )
"""


def ajouter_en_base(lignes: list[dict]) -> int:
    """Ajoute les événements à `brut.interventions_evenements` (table créée si absente).

    La table est créée explicitement : l'append adbc sur une table inexistante
    laisse la connexion en erreur sans message clair.
    """
    if not lignes:
        return 0
    executer_sql(SQL_CREATION)
    schema = {
        "operation": pl.Utf8,
        "horodatage_source": pl.Datetime("ms", "UTC"),
        "lsn": pl.Int64,
        "id": pl.Int64,
        "code_insee": pl.Utf8,
        "type": pl.Utf8,
        "statut_avant": pl.Utf8,
        "statut_apres": pl.Utf8,
        "cout_estime_eur": pl.Float64,
        "description": pl.Utf8,
    }
    df = pl.from_dicts(lignes, schema=schema)
    df.write_database(
        "brut.interventions_evenements", connection=url_analytic(), if_table_exists="append", engine="adbc"
    )
    return df.height


@task
def lire_et_historiser(silence_secondes: int, duree_max_secondes: int) -> list[dict]:
    """Lit le topic, aplatit et écrit en base **avant** de valider les offsets.

    Si l'écriture échoue, rien n'est validé côté Kafka : les événements seront
    relus au prochain run (au moins une fois, jamais perdus).
    """
    lignes: list[dict] = []

    def ecrire(evenements: list[dict]) -> None:
        lot = [aplatir(evenement) for evenement in evenements]
        ajouter_en_base(lot)
        lignes.extend(lot)

    consommer_jusqua_silence(TOPIC, GROUPE, ecrire, silence_secondes, duree_max_secondes)
    return lignes


@flow(name="cdc-consommer-interventions")
def consommer_interventions(silence_secondes: int = 10, duree_max_secondes: int = 120) -> dict[str, int]:
    """Rattrape les événements CDC en attente et les historise dans `brut`.

    Args:
        silence_secondes: Arrêt après ce délai sans nouveau message.
        duree_max_secondes: Durée maximale de lecture.

    Returns:
        Nombre d'événements par opération.
    """
    journal = get_run_logger()
    lignes = lire_et_historiser(silence_secondes, duree_max_secondes)
    bilan: dict[str, int] = {}
    for ligne in lignes:
        bilan[ligne["operation"]] = bilan.get(ligne["operation"], 0) + 1
    journal.info(
        "%d événement(s) ajouté(s) à brut.interventions_evenements : %s", len(lignes), bilan or "aucun"
    )
    return bilan


if __name__ == "__main__":
    consommer_interventions()
