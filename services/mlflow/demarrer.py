"""Démarre le serveur MLflow après avoir garanti le bucket d'artefacts.

Le serveur sert lui-même les artefacts (`--serve-artifacts`) : les clients
(worker Prefect, JupyterLab) n'ont besoin que de MLFLOW_TRACKING_URI, jamais des
clés S3. Le bucket est créé ici, de façon idempotente, car RustFS ne crée rien
tout seul au premier démarrage.

Variables : MLFLOW_BACKEND_STORE_URI, MLFLOW_S3_ENDPOINT_URL, AWS_ACCESS_KEY_ID,
AWS_SECRET_ACCESS_KEY, S3_BUCKET_MLFLOW.
"""

import os
import sys

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError, EndpointConnectionError


def lire_variable(nom: str) -> str:
    """Lit une variable d'environnement obligatoire.

    Raises:
        RuntimeError: si la variable est absente ou vide.
    """
    valeur = os.environ.get(nom)
    if not valeur:
        raise RuntimeError(f"Variable {nom} manquante (voir services/mlflow/compose.yml).")
    return valeur


def garantir_bucket(bucket: str) -> None:
    """Crée le bucket d'artefacts s'il n'existe pas encore (idempotent).

    Raises:
        RuntimeError: si RustFS est injoignable ou refuse l'accès.
    """
    s3 = boto3.client(
        "s3",
        endpoint_url=lire_variable("MLFLOW_S3_ENDPOINT_URL"),
        aws_access_key_id=lire_variable("AWS_ACCESS_KEY_ID"),
        aws_secret_access_key=lire_variable("AWS_SECRET_ACCESS_KEY"),
        region_name="us-east-1",
        config=Config(s3={"addressing_style": "path"}, retries={"max_attempts": 5}),
    )
    try:
        s3.head_bucket(Bucket=bucket)
        print(f"mlflow : bucket {bucket} présent")
    except EndpointConnectionError as erreur:
        raise RuntimeError(f"RustFS injoignable pour créer le bucket {bucket} : {erreur}") from erreur
    except ClientError as erreur:
        if erreur.response["Error"]["Code"] not in ("404", "NoSuchBucket"):
            raise RuntimeError(f"Accès refusé au bucket {bucket} : {erreur}") from erreur
        s3.create_bucket(Bucket=bucket)
        print(f"mlflow : bucket {bucket} créé")


def main() -> None:
    """Prépare le stockage puis remplace ce processus par `mlflow server`."""
    bucket = lire_variable("S3_BUCKET_MLFLOW")
    garantir_bucket(bucket)
    commande = [
        "mlflow",
        "server",
        "--host",
        "0.0.0.0",
        "--port",
        "5000",
        "--backend-store-uri",
        lire_variable("MLFLOW_BACKEND_STORE_URI"),
        "--artifacts-destination",
        f"s3://{bucket}",
        "--serve-artifacts",
        # Un seul worker : MLflow en lance 4 par défaut, ce qui dépasse la
        # limite mémoire du conteneur et fait mourir les processus en boucle.
        "--workers",
        "1",
        # Sans cette liste, MLflow 3 refuse l'en-tête Host des clients internes
        # (« possible DNS rebinding attack ») : worker Prefect, Jupyter, Traefik.
        "--allowed-hosts",
        lire_variable("MLFLOW_HOTES_AUTORISES"),
        "--cors-allowed-origins",
        lire_variable("MLFLOW_ORIGINES_CORS"),
    ]
    os.execvp(commande[0], commande)


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as erreur:
        print(f"mlflow : démarrage impossible — {erreur}", file=sys.stderr)
        sys.exit(1)
