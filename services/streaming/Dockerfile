FROM python:3.12-slim

# Image partagée par le simulateur IoT, le dataflow Bytewax et l'enregistrement
# du connecteur Debezium : un seul build, trois commandes différentes.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

RUN groupadd --gid 10002 streaming && useradd --uid 10002 --gid streaming --create-home streaming

COPY services/streaming/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && rm /tmp/requirements.txt

WORKDIR /opt/streaming
USER streaming
