ARG VERSION_SUPERSET=6.1.0
FROM apache/superset:${VERSION_SUPERSET}

USER root

# Pilote PostgreSQL pour la base de métadonnées et la base analytique.
# L'image officielle fournit un venv sans pip : on le réactive avec ensurepip.
RUN /app/.venv/bin/python -m ensurepip --upgrade \
 && /app/.venv/bin/python -m pip install --no-cache-dir psycopg2-binary

USER superset
