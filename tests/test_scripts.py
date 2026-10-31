"""Tests des scripts d'outillage (sans Docker)."""

from pathlib import Path

from afficher_aide import extraire_cibles
from commun import ServiceWeb, lire_env, url_service
from generer_env import MARQUEUR, remplacer_marqueurs


def test_remplacer_marqueurs_remplace_tout_et_differemment() -> None:
    contenu = "A=changez-moi\nB=changez-moi\nSUPERSET_SECRET_KEY=changez-moi\n# commentaire\n"
    resultat = remplacer_marqueurs(contenu)

    assert MARQUEUR not in resultat
    valeurs = dict(ligne.split("=", 1) for ligne in resultat.splitlines() if "=" in ligne)
    assert valeurs["A"] != valeurs["B"]
    assert len(valeurs["A"]) == 32
    assert len(valeurs["SUPERSET_SECRET_KEY"]) == 64
    assert "# commentaire" in resultat


def test_lire_env_ignore_commentaires_et_lignes_vides(tmp_path: Path) -> None:
    fichier = tmp_path / ".env"
    fichier.write_text("# titre\n\nDOMAINE=demo.localhost\nPORT_HTTP=8080\n", encoding="utf-8")

    assert lire_env(fichier) == {"DOMAINE": "demo.localhost", "PORT_HTTP": "8080"}
    assert lire_env(tmp_path / "absent") == {}


def test_url_service_omet_le_port_80() -> None:
    service = ServiceWeb("Prefect", "prefect", "/api/health")

    assert (
        url_service(service, {"DOMAINE": "demo.localhost", "PORT_HTTP": "80"})
        == "http://prefect.demo.localhost"
    )
    assert (
        url_service(service, {"DOMAINE": "demo.localhost", "PORT_HTTP": "8080"})
        == "http://prefect.demo.localhost:8080"
    )


def test_extraire_cibles_lit_les_commentaires_doubles_diese() -> None:
    makefile = "aide: ## Affiche l'aide\n\tcmd\nsans_doc:\n\tcmd\nup: secrets ## Démarre\n"

    assert extraire_cibles(makefile) == [("aide", "Affiche l'aide"), ("up", "Démarre")]
