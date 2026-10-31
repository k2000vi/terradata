"""Écriture de DataFrames Polars dans PostgreSQL et exécution de SQL.

L'URL de connexion vient de `ANALYTIC_URL` (rôle `prefect_worker`, droits limités
aux schémas `brut` et `rag`). Polars écrit via ADBC : rapide, sans SQLAlchemy.
"""

import os

import polars as pl
import psycopg


def url_analytic() -> str:
    """Retourne l'URL de connexion à la base analytique.

    Raises:
        RuntimeError: si la variable `ANALYTIC_URL` est absente.
    """
    url = os.environ.get("ANALYTIC_URL")
    if not url:
        raise RuntimeError("ANALYTIC_URL manquante : le worker n'a pas reçu l'accès à la base analytic.")
    return url


def ecrire_table(df: pl.DataFrame, schema: str, table: str) -> int:
    """Remplace une table PostgreSQL par le contenu d'un DataFrame.

    `replace` est volontaire pour la couche `brut` : on recharge la source
    entière, c'est dbt qui gère l'historisation en aval.

    Args:
        df: Données à écrire.
        schema: Schéma cible (`brut` en pratique).
        table: Nom de la table.

    Returns:
        Nombre de lignes écrites.
    """
    df.write_database(
        f"{schema}.{table}", connection=url_analytic(), if_table_exists="replace", engine="adbc"
    )
    return df.height


def executer_sql(requete: str, parametres: tuple = ()) -> None:
    """Exécute une requête SQL paramétrée (DDL ou maintenance) et valide.

    Args:
        requete: SQL avec marqueurs `%s`.
        parametres: Valeurs des marqueurs.
    """
    with psycopg.connect(url_analytic()) as connexion:
        connexion.execute(requete, parametres)


def convertir_en_hypertable(schema: str, table: str, colonne_temps: str) -> None:
    """Transforme une table existante en hypertable TimescaleDB (idempotent).

    `migrate_data` déplace les lignes déjà présentes dans les chunks ; la table
    reste interrogeable comme une table PostgreSQL ordinaire.

    Args:
        schema: Schéma de la table.
        table: Nom de la table.
        colonne_temps: Colonne de type date ou timestamp qui partitionne.
    """
    requete = "SELECT create_hypertable(%s, by_range(%s), if_not_exists => TRUE, migrate_data => TRUE)"
    executer_sql(requete, (f"{schema}.{table}", colonne_temps))
