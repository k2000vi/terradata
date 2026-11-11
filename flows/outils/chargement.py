"""Écriture de DataFrames Polars dans PostgreSQL et exécution de SQL.

L'URL de connexion vient de `ANALYTIC_URL` (rôle `prefect_worker`, droits limités
aux schémas `brut` et `rag`). Polars écrit via ADBC : rapide, sans SQLAlchemy.
"""

import os

import polars as pl
import psycopg
from prefect import get_run_logger, task


def url_analytic() -> str:
    """Retourne l'URL de connexion à la base analytique.

    Raises:
        RuntimeError: si la variable `ANALYTIC_URL` est absente.
    """
    url = os.environ.get("ANALYTIC_URL")
    if not url:
        raise RuntimeError("ANALYTIC_URL manquante : le worker n'a pas reçu l'accès à la base analytic.")
    return url


def table_existe(schema: str, table: str) -> bool:
    """Indique si la table existe déjà dans la base analytique."""
    with psycopg.connect(url_analytic()) as connexion:
        resultat = connexion.execute("SELECT to_regclass(%s) IS NOT NULL", (f"{schema}.{table}",)).fetchone()
    return bool(resultat and resultat[0])


def ecrire_table(df: pl.DataFrame, schema: str, table: str) -> int:
    """Remplace le contenu d'une table PostgreSQL par celui d'un DataFrame.

    La couche `brut` est rechargée en entier à chaque run ; c'est dbt qui gère
    l'historisation en aval. Si la table existe, elle est vidée puis remplie
    (un DROP échouerait : les vues `staging` de dbt en dépendent). Sinon elle
    est créée d'après le schéma du DataFrame.

    Args:
        df: Données à écrire.
        schema: Schéma cible (`brut` en pratique).
        table: Nom de la table.

    Returns:
        Nombre de lignes écrites.
    """
    mode = "append" if table_existe(schema, table) else "replace"
    if mode == "append":
        executer_sql(f'TRUNCATE TABLE "{schema}"."{table}"')
    df.write_database(f"{schema}.{table}", connection=url_analytic(), if_table_exists=mode, engine="adbc")
    return df.height


def ajouter_lignes(df: pl.DataFrame, schema: str, table: str) -> int:
    """Ajoute les lignes d'un DataFrame à une table sans la vider (création si absente).

    Pour les tables qui gardent un historique (ex. prévisions successives), où
    chaque run complète les précédents au lieu de les remplacer.

    Args:
        df: Données à ajouter.
        schema: Schéma cible.
        table: Nom de la table.

    Returns:
        Nombre de lignes ajoutées.
    """
    # ADBC ne crée pas la table en mode append : au premier run elle est créée
    # d'après le schéma du DataFrame (comme dans ecrire_table).
    mode = "append" if table_existe(schema, table) else "replace"
    df.write_database(f"{schema}.{table}", connection=url_analytic(), if_table_exists=mode, engine="adbc")
    return df.height


def lire_requete(requete: str) -> pl.DataFrame:
    """Lit le résultat d'une requête SQL (sans paramètre) dans un DataFrame Polars.

    Args:
        requete: SELECT à exécuter avec le rôle du worker (lecture sur staging, marts).
    """
    return pl.read_database_uri(requete, url_analytic(), engine="adbc")


@task(retries=2, retry_delay_seconds=5)
def deposer_dans_le_lac(df: pl.DataFrame, source: str) -> str:
    """Archive la source telle que téléchargée dans la zone brute S3 (Parquet).

    Appelé avant l'écriture en base : si PostgreSQL est perdu, le lac permet de
    rejouer sans retélécharger. Si RustFS est indisponible, la tâche échoue
    après deux relances et bloque l'ingestion : la zone brute est obligatoire.

    Args:
        df: Données brutes.
        source: Nom de la source (dossier racine dans le bucket).

    Returns:
        URI S3 de l'objet écrit.
    """
    # Import local : boto3 n'est installé que dans le worker, pas sur le poste de dev.
    from outils.lac import archiver_parquet

    uri = archiver_parquet(df, source)
    get_run_logger().info("Zone brute : %s (%d lignes)", uri, df.height)
    return uri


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
