"""Logique métier de la détection d'anomalies, sans dépendance à Bytewax ni Kafka.

Isolée pour être testée sur n'importe quel poste (`pytest`), y compris là où
Bytewax n'est pas installable (Windows).

Règle : pour chaque station, on conserve les mesures des `FENETRE_MINUTES`
dernières minutes. Une mesure est une anomalie si la fenêtre contient au moins
`MIN_POINTS_FENETRE` points et que l'écart relatif à la moyenne de ces points
dépasse `SEUIL_ANOMALIE` (0,5 = ±50 %).
"""

import json
import os
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta

FENETRE = timedelta(minutes=int(os.environ.get("FENETRE_MINUTES", 15)))
SEUIL_ANOMALIE = float(os.environ.get("SEUIL_ANOMALIE", 0.5))
MIN_POINTS_FENETRE = int(os.environ.get("MIN_POINTS_FENETRE", 5))


@dataclass(frozen=True)
class Mesure:
    """Mesure brute reçue du capteur (ou du simulateur)."""

    code_station: str
    libelle_station: str
    horodatage: datetime
    debit_ls: float


@dataclass(frozen=True)
class MesureEnrichie:
    """Mesure complétée par la statistique glissante et le verdict d'anomalie."""

    code_station: str
    libelle_station: str
    horodatage: datetime
    debit_ls: float
    moyenne_15min_ls: float | None
    ecart_relatif: float | None
    nb_points_fenetre: int
    est_anomalie: bool


@dataclass
class Fenetre:
    """État par station : les mesures des `FENETRE` dernières minutes."""

    points: deque = field(default_factory=deque)

    def purger(self, maintenant: datetime) -> None:
        """Retire les points plus vieux que la fenêtre."""
        limite = maintenant - FENETRE
        while self.points and self.points[0][0] < limite:
            self.points.popleft()

    def moyenne(self) -> float | None:
        """Moyenne des débits présents dans la fenêtre, None si vide."""
        if not self.points:
            return None
        return sum(debit for _, debit in self.points) / len(self.points)


def decoder_mesure(valeur: bytes | str) -> Mesure | None:
    """Transforme le JSON d'un message en `Mesure` ; retourne None si le contenu est invalide.

    Un message malformé ne doit pas arrêter le flux : il est journalisé et ignoré.
    """
    try:
        contenu = json.loads(valeur)
        return Mesure(
            code_station=contenu["code_station"],
            libelle_station=contenu.get("libelle_station", ""),
            horodatage=datetime.fromisoformat(contenu["horodatage"]),
            debit_ls=float(contenu["debit_ls"]),
        )
    except (KeyError, ValueError, TypeError) as erreur:
        print(f"Message ignoré (format invalide : {erreur}) : {valeur!r}")
        return None


def mettre_a_jour_fenetre(fenetre: Fenetre | None, mesure: Mesure) -> tuple[Fenetre, MesureEnrichie]:
    """Compare la mesure à la moyenne des points précédents, puis l'ajoute à la fenêtre.

    La mesure courante n'entre pas dans la moyenne de référence : un pic ne
    doit pas se « diluer » lui-même.
    """
    fenetre = fenetre or Fenetre()
    fenetre.purger(mesure.horodatage)
    moyenne = fenetre.moyenne()
    nb_points = len(fenetre.points)

    ecart = None
    est_anomalie = False
    if moyenne and nb_points >= MIN_POINTS_FENETRE:
        ecart = (mesure.debit_ls - moyenne) / moyenne
        est_anomalie = abs(ecart) > SEUIL_ANOMALIE

    # Une anomalie n'alimente pas la référence : sinon la moyenne suivrait le pic.
    if not est_anomalie:
        fenetre.points.append((mesure.horodatage, mesure.debit_ls))

    enrichie = MesureEnrichie(
        code_station=mesure.code_station,
        libelle_station=mesure.libelle_station,
        horodatage=mesure.horodatage,
        debit_ls=mesure.debit_ls,
        moyenne_15min_ls=round(moyenne, 1) if moyenne is not None else None,
        ecart_relatif=round(ecart, 3) if ecart is not None else None,
        nb_points_fenetre=nb_points,
        est_anomalie=est_anomalie,
    )
    return fenetre, enrichie
