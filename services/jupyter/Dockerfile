# ------------------------------------------------------------------------------
# Atelier d'exploration (profil atelier, ADR 0021) : JupyterLab + les six
# bibliothèques de l'atelier. Image officielle Jupyter Docker Stacks, noyau
# Python unique, utilisateur non root `jovyan`.
# ------------------------------------------------------------------------------
ARG VERSION_JUPYTER=python-3.12
FROM quay.io/jupyter/minimal-notebook:${VERSION_JUPYTER}

# Bibliothèques de l'atelier : lire (DuckDB, Polars, SQLAlchemy/psycopg, boto3),
# appeler une API ou Ollama (httpx), nettoyer les sorties avant commit (nbstripout),
# essayer un modèle et le journaliser dans MLflow (scikit-learn, mlflow — ADR 0024).
RUN pip install --no-cache-dir \
      "duckdb>=1.1,<2" \
      "polars>=1.10,<2" \
      "pyarrow>=17,<22" \
      "sqlalchemy>=2.0,<3" \
      "psycopg[binary]>=3.2,<4" \
      "httpx>=0.27,<1" \
      "boto3>=1.35,<2" \
      "pyyaml>=6,<7" \
      "nbstripout>=0.8,<1" \
      "scikit-learn>=1.6,<2" \
      "mlflow>=3.18,<4" \
    && fix-permissions "${CONDA_DIR}" \
    && fix-permissions "/home/${NB_USER}"

# Les notebooks du dépôt sont montés ici (voir compose.yml).
WORKDIR /home/jovyan/work
