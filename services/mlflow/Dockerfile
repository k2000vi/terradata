# ------------------------------------------------------------------------------
# MLflow — suivi des entraînements et registre de modèles (profil ml, ADR 0024).
# Construit depuis l'image Python officielle (Docker Hub) plutôt que depuis
# ghcr.io/mlflow/mlflow : même résultat, et ce registre n'est pas toujours
# joignable derrière un proxy d'entreprise. psycopg2 pour la base `mlflow`
# de l'instance PostgreSQL, boto3 pour les artefacts dans RustFS.
# ------------------------------------------------------------------------------
ARG VERSION_PYTHON_SLIM=3.12-slim
FROM python:${VERSION_PYTHON_SLIM}

ARG VERSION_MLFLOW=3.18.0
RUN pip install --no-cache-dir \
      "mlflow==${VERSION_MLFLOW}" \
      "psycopg2-binary>=2.9,<3" \
      "boto3>=1.35,<2" \
    && useradd --uid 10002 --user-group --no-create-home mlflow

COPY services/mlflow/demarrer.py /app/demarrer.py

USER mlflow
WORKDIR /app
ENV PYTHONUNBUFFERED=1
CMD ["python", "/app/demarrer.py"]
