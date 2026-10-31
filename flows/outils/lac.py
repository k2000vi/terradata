"""Zone brute du lac : dépôt des sources en Parquet dans RustFS (S3).

Chaque ingestion archive une copie fidèle de ce qu'elle a téléchargé, avant
toute écriture en base. Organisation : `s3://brut/<source>/annee=AAAA/mois=MM/
<source>_<horodatage>.parquet`. Le partitionnement Hive (`annee=`, `mois=`)
est compris nativement par DuckDB, Polars et dbt-duckdb.

Variables : S3_ENDPOINT, S3_CLE_ACCES, S3_CLE_SECRETE, S3_BUCKET_BRUT.

Exemple (depuis le worker) :
    python -m outils.lac            # liste le lac et interroge les Parquet avec DuckDB
"""

import io
import os
from datetime import UTC, datetime

import boto3
import polars as pl
from botocore.config import Config
from botocore.exceptions import ClientError


def parametres_s3() -> dict[str, str]:
    """Lit les paramètres S3 dans l'environnement.

    Raises:
        RuntimeError: si une variable manque.
    """
    noms = ("S3_ENDPOINT", "S3_CLE_ACCES", "S3_CLE_SECRETE", "S3_BUCKET_BRUT")
    manquantes = [nom for nom in noms if not os.environ.get(nom)]
    if manquantes:
        raise RuntimeError(
            f"Variables S3 manquantes : {', '.join(manquantes)} (voir services/prefect/compose.yml)."
        )
    return {nom: os.environ[nom] for nom in noms}


def client_s3():
    """Client boto3 pointé sur RustFS (adressage par chemin, pas de région)."""
    p = parametres_s3()
    return boto3.client(
        "s3",
        endpoint_url=p["S3_ENDPOINT"],
        aws_access_key_id=p["S3_CLE_ACCES"],
        aws_secret_access_key=p["S3_CLE_SECRETE"],
        region_name="us-east-1",
        config=Config(s3={"addressing_style": "path"}, retries={"max_attempts": 3}),
    )


def garantir_bucket(s3, bucket: str) -> None:
    """Crée le bucket s'il n'existe pas (idempotent)."""
    try:
        s3.head_bucket(Bucket=bucket)
    except ClientError as erreur:
        if erreur.response["Error"]["Code"] not in ("404", "NoSuchBucket"):
            raise RuntimeError(f"Impossible d'accéder au bucket {bucket} : {erreur}") from erreur
        s3.create_bucket(Bucket=bucket)


def archiver_parquet(df: pl.DataFrame, source: str, horodatage: datetime | None = None) -> str:
    """Dépose un DataFrame en Parquet dans la zone brute, partitionné par mois d'ingestion.

    Args:
        df: Données telles que téléchargées (sans transformation).
        source: Nom de la source, ex. `communes`, `hydrometrie_observations`.
        horodatage: Date d'ingestion (défaut : maintenant, UTC).

    Returns:
        L'URI S3 de l'objet écrit.
    """
    horodatage = horodatage or datetime.now(UTC)
    bucket = parametres_s3()["S3_BUCKET_BRUT"]
    cle = f"{source}/annee={horodatage:%Y}/mois={horodatage:%m}/{source}_{horodatage:%Y-%m-%dT%H%M%S}.parquet"
    tampon = io.BytesIO()
    df.write_parquet(tampon, compression="zstd")

    s3 = client_s3()
    garantir_bucket(s3, bucket)
    s3.put_object(
        Bucket=bucket, Key=cle, Body=tampon.getvalue(), ContentType="application/vnd.apache.parquet"
    )
    return f"s3://{bucket}/{cle}"


def lister_lac() -> list[dict]:
    """Retourne les objets du bucket brut (clé, taille en octets, date)."""
    bucket = parametres_s3()["S3_BUCKET_BRUT"]
    s3 = client_s3()
    garantir_bucket(s3, bucket)
    objets: list[dict] = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket):
        for objet in page.get("Contents", []):
            objets.append({"cle": objet["Key"], "octets": objet["Size"], "modifie_le": objet["LastModified"]})
    return objets


def interroger_duckdb(requete: str):
    """Exécute une requête DuckDB sur le lac (extension httpfs, secret S3 vers RustFS).

    DuckDB lit les Parquet directement depuis S3 : pas de serveur, pas de copie.
    """
    import duckdb

    p = parametres_s3()
    hote = p["S3_ENDPOINT"].removeprefix("http://").removeprefix("https://")
    connexion = duckdb.connect()
    connexion.execute("install httpfs; load httpfs;")
    # CREATE SECRET n'accepte pas de paramètres liés : on échappe les quotes.
    cle, secret, hote = (
        valeur.replace("'", "''") for valeur in (p["S3_CLE_ACCES"], p["S3_CLE_SECRETE"], hote)
    )
    connexion.execute(
        f"create secret lac (type s3, key_id '{cle}', secret '{secret}', endpoint '{hote}', "
        "url_style 'path', use_ssl false)"
    )
    return connexion.execute(requete).pl()


def main() -> None:
    """Affiche le contenu du lac puis un comptage DuckDB par source."""
    objets = lister_lac()
    if not objets:
        print("Le lac est vide : lancez d'abord `make demo-donnees`.")
        return
    print(f"\nZone brute s3://{parametres_s3()['S3_BUCKET_BRUT']} : {len(objets)} fichier(s) Parquet\n")
    for objet in objets:
        print(f"  {objet['octets'] / 1024:8.0f} Kio  {objet['cle']}")

    sources = sorted({objet["cle"].split("/")[0] for objet in objets})
    bucket = parametres_s3()["S3_BUCKET_BRUT"]
    print("\nComptage DuckDB directement sur les Parquet (partitions Hive annee=/mois=) :\n")
    for source in sources:
        chemin = f"s3://{bucket}/{source}/*/*/*.parquet"
        resultat = interroger_duckdb(
            "select count(*) as lignes, count(distinct filename) as fichiers "
            f"from read_parquet('{chemin}', hive_partitioning = true, filename = true)"
        )
        lignes, fichiers = resultat["lignes"][0], resultat["fichiers"][0]
        print(f"  {source.ljust(28)} {lignes:>10,} lignes dans {fichiers} fichier(s)")
    print()


if __name__ == "__main__":
    main()
