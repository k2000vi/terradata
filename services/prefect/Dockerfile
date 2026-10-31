ARG VERSION_PREFECT=3.6.17-python3.12
FROM prefecthq/prefect:${VERSION_PREFECT}

# Dépendances des flows : accès PostgreSQL, S3, Redpanda et traitement de données.
COPY services/prefect/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && rm /tmp/requirements.txt

# Extension DuckDB httpfs préinstallée : `make demo-lac` fonctionne hors ligne.
RUN python -c "import duckdb; duckdb.connect().execute('install httpfs')"
