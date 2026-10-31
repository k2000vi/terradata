ARG VERSION_PREFECT=3.6.17-python3.12
FROM prefecthq/prefect:${VERSION_PREFECT}

# Dépendances des flows : accès PostgreSQL et traitement de données.
COPY services/prefect/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && rm /tmp/requirements.txt
