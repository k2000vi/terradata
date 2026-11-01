"""Fonctions partagées par les scripts `construire_*` : lecture d'une proposition d'agent.

Une proposition est un dossier `propositions/<sujet>/` produit par les agents de
construction (ADR 0019). Ce module sait où chaque fichier doit atterrir dans le
dépôt ; il ne modifie rien lui-même.

Volontairement sans dépendance externe pour fonctionner avec le Python du poste.
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path

from commun import RACINE

DOSSIER_PROPOSITIONS = RACINE / "propositions"
FICHIER_CONTRAT = "contrat.yml"
FICHIER_RAPPORT = "RAPPORT.md"
FICHIER_DASHBOARD = "dashboard.json"
FICHIER_DEPLOIEMENT = "deploiement.yml"
FICHIER_SCHEMA = "schema.yml"
MOTIF_SUJET = re.compile(r"^[a-z][a-z0-9_]{0,62}$")


@dataclass(frozen=True)
class Livrable:
    """Un fichier de la proposition et sa destination dans le dépôt."""

    source: Path
    destination: Path

    @property
    def existe_deja(self) -> bool:
        return self.destination.exists()


def valider_sujet(sujet: str) -> str:
    """Refuse tout sujet qui n'est pas un identifiant snake_case (protège les chemins).

    Raises:
        ValueError: si le sujet contient autre chose que [a-z0-9_].
    """
    if not MOTIF_SUJET.match(sujet):
        raise ValueError(f"sujet invalide « {sujet} » : attendu snake_case, ex. piezometrie_stations")
    return sujet


def dossier_proposition(sujet: str) -> Path:
    """Dossier de la proposition ; erreur claire si les agents n'ont rien produit.

    Raises:
        FileNotFoundError: si `propositions/<sujet>/` n'existe pas.
    """
    dossier = DOSSIER_PROPOSITIONS / valider_sujet(sujet)
    if not dossier.is_dir():
        raise FileNotFoundError(
            f"aucune proposition pour « {sujet} » dans {DOSSIER_PROPOSITIONS} : "
            f"lancez d'abord `make construire SUJET={sujet} URL=...`"
        )
    return dossier


def lister_sujets() -> list[str]:
    """Sujets ayant une proposition (dossiers contenant un contrat)."""
    if not DOSSIER_PROPOSITIONS.is_dir():
        return []
    return sorted(d.name for d in DOSSIER_PROPOSITIONS.iterdir() if (d / FICHIER_CONTRAT).is_file())


def livrables(sujet: str) -> list[Livrable]:
    """Associe chaque fichier de code de la proposition à sa place dans le dépôt.

    - `<sujet>.py`            → `flows/ingestion/<sujet>.py`
    - `stg_*.sql`             → `dbt/models/staging/`
    - `fct_*.sql`, `dim_*.sql` → `dbt/models/marts/`
    - `schema.yml`            → `dbt/models/<sujet>.yml` (sources + modèles du sujet)

    Le déploiement Prefect et le dashboard ne sont pas des copies : ils sont traités
    à part par `construire_appliquer.py`.
    """
    dossier = dossier_proposition(sujet)
    cibles: list[Livrable] = []
    for fichier in sorted(dossier.iterdir()):
        if fichier.name == f"{sujet}.py":
            cibles.append(Livrable(fichier, RACINE / "flows" / "ingestion" / fichier.name))
        elif fichier.suffix == ".sql" and fichier.name.startswith("stg_"):
            cibles.append(Livrable(fichier, RACINE / "dbt" / "models" / "staging" / fichier.name))
        elif fichier.suffix == ".sql" and fichier.name.startswith(("fct_", "dim_")):
            cibles.append(Livrable(fichier, RACINE / "dbt" / "models" / "marts" / fichier.name))
        elif fichier.name == FICHIER_SCHEMA:
            cibles.append(Livrable(fichier, RACINE / "dbt" / "models" / f"{sujet}.yml"))
    return cibles


def lire_dashboard(sujet: str) -> dict:
    """Spécification du dashboard proposée par l'agent restitution.

    Raises:
        FileNotFoundError: si `dashboard.json` est absent de la proposition.
    """
    chemin = dossier_proposition(sujet) / FICHIER_DASHBOARD
    if not chemin.is_file():
        raise FileNotFoundError(f"{chemin.name} absent : l'agent restitution n'a pas terminé")
    return json.loads(chemin.read_text(encoding="utf-8"))


def lire_deploiement(sujet: str) -> str:
    """Bloc YAML (une entrée de `deployments:`) à ajouter dans `flows/prefect.yaml`."""
    chemin = dossier_proposition(sujet) / FICHIER_DEPLOIEMENT
    if not chemin.is_file():
        raise FileNotFoundError(f"{chemin.name} absent : l'agent ingestion n'a pas terminé")
    return chemin.read_text(encoding="utf-8").strip()


def nom_flow(sujet: str) -> str:
    """Nom Prefect du flow généré (`ingestion-<sujet>` avec des tirets)."""
    return "ingestion-" + sujet.replace("_", "-")
