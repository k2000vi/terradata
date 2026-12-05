"""Tests des scripts d'outillage (sans Docker)."""

import re
from pathlib import Path

import polars as pl
import pytest
from enregistrer_connecteur import substituer_variables
from preparer_realm import substituer_variables as substituer_variables_realm

from afficher_aide import extraire_cibles
from commun import ServiceWeb, lire_env, services_web, url_service, url_service_simple
from generer_env import MARQUEUR, remplacer_marqueurs
from outils.lineage import dataset_http, dataset_postgres, dataset_s3
from verifier_sante import est_redirection_sso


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


def test_services_web_filtre_par_profil() -> None:
    env = {"DOMAINE": "demo.localhost", "PORT_HTTP": "80"}
    core = services_web(env)
    tous = services_web(env, profils=("core", "streaming"))

    assert {service.profil for service in core} == {"core"}
    assert {service.profil for service in tous} == {"core", "streaming"}
    assert {service.sous_domaine for service in core} <= {service.sous_domaine for service in tous}
    assert "redpanda" in {service.sous_domaine for service in tous}


def test_substituer_variables(monkeypatch) -> None:
    monkeypatch.setenv("PG_MDP_DEBEZIUM", "secret")
    monkeypatch.delenv("ABSENTE", raising=False)

    assert substituer_variables('"password": "${PG_MDP_DEBEZIUM}"') == '"password": "secret"'
    with pytest.raises(RuntimeError, match="ABSENTE"):
        substituer_variables("${ABSENTE}")


def test_services_web_profil_gouvernance_et_url_simple() -> None:
    env = {"DOMAINE": "demo.localhost", "PORT_HTTP": "8080"}
    sous_domaines = {s.sous_domaine for s in services_web(env, profils=("core", "gouvernance"))}

    assert {"auth", "sso", "lineage"} <= sous_domaines
    assert url_service_simple("lineage", env) == "http://lineage.demo.localhost:8080"


def test_substituer_variables_realm_echappe_json_et_tolere_suffixe_port() -> None:
    gabarit = '{"mdp": "${KEYCLOAK_DEMO_MDP}", "url": "http://x${SUFFIXE_PORT}"}'
    rendu = substituer_variables_realm(gabarit, {"KEYCLOAK_DEMO_MDP": 'a"b'})

    assert rendu == '{"mdp": "a\\"b", "url": "http://x"}'
    with pytest.raises(KeyError, match="KEYCLOAK_DEMO_MDP"):
        substituer_variables_realm(gabarit, {})


def test_est_redirection_sso() -> None:
    import email.message
    import urllib.error

    def erreur(code: int, destination: str) -> urllib.error.HTTPError:
        entetes = email.message.Message()
        entetes["Location"] = destination
        return urllib.error.HTTPError("http://x", code, "", entetes, None)

    assert est_redirection_sso(erreur(302, "http://sso.demo.localhost/oauth2/sign_in?rd=x"))
    assert est_redirection_sso(
        erreur(302, "http://auth.demo.localhost/realms/terradata/protocol/openid-connect/auth")
    )
    assert not est_redirection_sso(erreur(302, "http://demo.localhost/login"))
    assert not est_redirection_sso(erreur(404, "http://x/oauth2/"))


def test_datasets_openlineage_suivent_la_convention_dbt() -> None:
    pg = dataset_postgres("brut", "communes", pl.Schema({"code_insee": pl.String, "population": pl.Int64}))
    assert pg["namespace"] == "postgres://postgresql:5432"
    assert pg["name"] == "analytic.brut.communes"
    assert pg["colonnes"] == [("code_insee", "String"), ("population", "Int64")]

    s3 = dataset_s3("s3://terradata-brut/communes/2025/communes.parquet")
    assert s3 == {"namespace": "s3://terradata-brut", "name": "communes/2025/communes.parquet"}

    http = dataset_http("https://geo.api.gouv.fr/departements/24/communes?fields=nom")
    assert http == {"namespace": "https://geo.api.gouv.fr", "name": "/departements/24/communes"}


def test_postgresql_compose_transmet_tous_les_mdp_init() -> None:
    """Chaque mot de passe PG_MDP_* lu par 01_creer_bases.sh doit exister dans compose.yml et .env.example."""
    racine = Path(__file__).resolve().parents[1]
    script_init = (racine / "services/postgresql/init/01_creer_bases.sh").read_text(encoding="utf-8")
    compose_pg = (racine / "services/postgresql/compose.yml").read_text(encoding="utf-8")
    env_exemple = (racine / ".env.example").read_text(encoding="utf-8")

    variables_init = set(re.findall(r"PG_MDP_[A-Z_]+", script_init))
    variables_compose = set(re.findall(r"PG_MDP_[A-Z_]+", compose_pg))
    variables_exemple = set(re.findall(r"^(PG_MDP_[A-Z_]+)=", env_exemple, re.MULTILINE))

    manquantes_compose = sorted(variables_init - variables_compose)
    manquantes_exemple = sorted(variables_init - variables_exemple)
    assert not manquantes_compose, f"Absentes de services/postgresql/compose.yml : {manquantes_compose}"
    assert not manquantes_exemple, f"Absentes de .env.example : {manquantes_exemple}"
