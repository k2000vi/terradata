"""Garde-fous de l'atelier JupyterLab (ADR 0021).

Deux règles vérifiées sans démarrer la plateforme :
1. les notebooks versionnés n'ont aucune sortie (nbstripout a joué, pas de secret ni de
   donnée commités par accident) ;
2. « le notebook est un brouillon, jamais un pipeline » : rien dans le code de production
   n'importe `notebooks/`, n'exécute un `.ipynb` ni ne l'orchestre.
"""

import json
import re
import subprocess
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[1]
DOSSIER_NOTEBOOKS = RACINE / "notebooks"
DOSSIERS_PRODUCTION = ("flows", "dbt", "streaming", "assistant", "scripts", "services")
MOTIF_USAGE_NOTEBOOK = re.compile(r"\bimport notebooks\b|\bfrom notebooks\b|\.ipynb\b|nbconvert|papermill")
NOTEBOOKS = sorted(DOSSIER_NOTEBOOKS.glob("*.ipynb"))


def cellules_code(chemin: Path) -> list[dict]:
    """Cellules de code d'un notebook (format nbformat 4)."""
    carnet = json.loads(chemin.read_text(encoding="utf-8"))
    return [c for c in carnet["cells"] if c["cell_type"] == "code"]


def test_trois_notebooks_de_reference_presents():
    noms = [c.name for c in NOTEBOOKS]
    assert noms == ["01_explorer_une_source.ipynb", "02_zone_brute_duckdb.ipynb", "03_prompt_rag.ipynb"]


@pytest.mark.parametrize("chemin", NOTEBOOKS, ids=lambda c: c.name)
def test_notebook_sans_sortie(chemin: Path):
    for index, cellule in enumerate(cellules_code(chemin)):
        assert cellule["outputs"] == [], f"{chemin.name} cellule {index} : sorties présentes (nbstripout ?)"
        assert cellule["execution_count"] is None, f"{chemin.name} cellule {index} : compteur d'exécution"


@pytest.mark.parametrize("chemin", NOTEBOOKS, ids=lambda c: c.name)
def test_notebook_sans_identifiant_en_dur(chemin: Path):
    """Les accès (PostgreSQL, S3, Ollama) passent par les variables du conteneur, jamais en clair."""
    code = "\n".join("".join(c["source"]) for c in cellules_code(chemin))
    assert not re.search(r"(password|mot_de_passe|secret)\s*=\s*['\"][^'\"]{4,}", code, re.IGNORECASE)
    assert not re.search(r"postgresql(\+\w+)?://\w+:[^@\s{$]+@", code), (
        "URL PostgreSQL avec mot de passe en clair"
    )


def test_aucun_notebook_hors_du_dossier_notebooks():
    egares = [
        c.relative_to(RACINE)
        for c in RACINE.rglob("*.ipynb")
        if ".venv" not in c.parts and ".ipynb_checkpoints" not in c.parts and c.parent != DOSSIER_NOTEBOOKS
    ]
    assert egares == [], f"notebooks hors de notebooks/ : {egares}"


def test_code_de_production_n_utilise_pas_les_notebooks():
    """Seuls les fichiers suivis par git comptent (dbt/target, caches… sont ignorés)."""
    suivis = subprocess.run(
        ["git", "ls-files", *DOSSIERS_PRODUCTION], cwd=RACINE, capture_output=True, text=True, check=True
    ).stdout.split()
    fautifs = []
    for relatif in suivis:
        fichier = RACINE / relatif
        if fichier.suffix not in (".py", ".yml", ".yaml", ".sql", ".sh"):
            continue
        if relatif.startswith("services/jupyter/"):
            continue  # le service lui-même parle évidemment de notebooks
        if MOTIF_USAGE_NOTEBOOK.search(fichier.read_text(encoding="utf-8", errors="ignore")):
            fautifs.append(relatif)
    assert fautifs == [], f"un notebook est appelé depuis le code de production : {fautifs}"
