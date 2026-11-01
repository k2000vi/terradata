FROM python:3.12-slim

# Image partagée par les serveurs MCP (uvicorn) et l'interface Chainlit : un seul
# build, deux commandes différentes (voir services/assistant/compose.yml).
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

RUN groupadd --gid 10003 assistant && useradd --uid 10003 --gid assistant --create-home assistant

COPY services/assistant/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && rm /tmp/requirements.txt

WORKDIR /opt/assistant
COPY --chown=assistant:assistant assistant/ /opt/assistant/assistant/
# Les permissions copiées depuis un poste Windows peuvent être en lecture seule :
# Chainlit doit pouvoir écrire ses traductions dans `.chainlit/`.
RUN chmod -R u+w /opt/assistant/assistant && rm -rf /opt/assistant/assistant/__pycache__

# Chainlit écrit ses traductions dans le dossier racine de l'application au démarrage
# et charge `application.py` hors du chemin Python : PYTHONPATH rend `assistant` importable.
ENV CHAINLIT_APP_ROOT=/opt/assistant/assistant \
    PYTHONPATH=/opt/assistant
USER assistant
