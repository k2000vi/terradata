"""Tests de l'assistant augmenté (ADR 0020) : catalogue, observabilité, accès — fonctions pures."""

import pytest
from mcp.server.fastmcp.exceptions import ToolError

from assistant import impact
from assistant.serveurs_mcp import acces, catalogue, observabilite

# --- Catalogue -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("entree", "attendu"),
    [
        ("marts.dim_commune", "marts.dim_commune"),
        ("dim_commune", "marts.dim_commune"),
        (" Brut.Communes ", "brut.communes"),
    ],
)
def test_normaliser_table(entree: str, attendu: str) -> None:
    assert catalogue.normaliser_table(entree) == attendu


@pytest.mark.parametrize("entree", ["", "marts.dim;drop", "a.b.c"])
def test_normaliser_table_refuse(entree: str) -> None:
    with pytest.raises(ToolError):
        catalogue.normaliser_table(entree)


def test_identifiant_marquez() -> None:
    assert catalogue.identifiant_marquez("marts.dim_commune") == (
        "dataset:postgres://postgresql:5432:analytic.marts.dim_commune"
    )


def test_nom_lisible() -> None:
    assert catalogue.nom_lisible("dataset:postgres://postgresql:5432:analytic.marts.dim_commune") == {
        "type": "table",
        "nom": "marts.dim_commune",
    }
    assert catalogue.nom_lisible("job:terradata:dbt-run-terradata.analytic.marts.dim_commune") == {
        "type": "job",
        "nom": "analytic.marts.dim_commune",
    }
    assert catalogue.nom_lisible("dataset:s3://brut:communes.parquet")["nom"] == "s3://brut communes.parquet"


def noeud(identifiant: str, amont: list[str] = (), aval: list[str] = ()) -> dict:
    return {
        "id": identifiant,
        "inEdges": [{"origin": o, "destination": identifiant} for o in amont],
        "outEdges": [{"origin": identifiant, "destination": d} for d in aval],
    }


GRAPHE = [
    noeud(
        "dataset:postgres://postgresql:5432:analytic.brut.communes",
        aval=["job:terradata:dbt-run-terradata.stg"],
    ),
    noeud(
        "job:terradata:dbt-run-terradata.stg",
        amont=["dataset:postgres://postgresql:5432:analytic.brut.communes"],
        aval=["dataset:postgres://postgresql:5432:analytic.staging.stg_communes"],
    ),
    noeud(
        "dataset:postgres://postgresql:5432:analytic.staging.stg_communes",
        amont=["job:terradata:dbt-run-terradata.stg"],
        aval=["job:terradata:dbt-run-terradata.dim"],
    ),
    noeud(
        "job:terradata:dbt-run-terradata.dim",
        amont=["dataset:postgres://postgresql:5432:analytic.staging.stg_communes"],
        aval=["dataset:postgres://postgresql:5432:analytic.marts.dim_commune"],
    ),
    noeud(
        "dataset:postgres://postgresql:5432:analytic.marts.dim_commune",
        amont=["job:terradata:dbt-run-terradata.dim"],
    ),
]


def test_parcourir_graphe_aval_profondeur() -> None:
    resultat = catalogue.parcourir_graphe(
        GRAPHE, "dataset:postgres://postgresql:5432:analytic.brut.communes", "aval"
    )
    tables = {r["nom"]: r["profondeur"] for r in resultat if r["type"] == "table"}
    assert tables == {"staging.stg_communes": 1, "marts.dim_commune": 2}
    assert [r["nom"] for r in resultat if r["type"] == "job"] == ["stg", "dim"]


def test_parcourir_graphe_amont_sans_boucle() -> None:
    # Boucle artificielle : le job stg prétend aussi lire dim_commune ; le parcours ne doit pas tourner.
    graphe = [dict(n) for n in GRAPHE]
    graphe[1]["inEdges"] = graphe[1]["inEdges"] + [
        {
            "origin": "dataset:postgres://postgresql:5432:analytic.marts.dim_commune",
            "destination": graphe[1]["id"],
        }
    ]
    resultat = catalogue.parcourir_graphe(
        graphe, "dataset:postgres://postgresql:5432:analytic.marts.dim_commune", "amont"
    )
    assert {r["nom"] for r in resultat if r["type"] == "table"} == {"staging.stg_communes", "brut.communes"}


def test_resumer_fiche_openmetadata() -> None:
    fiche = {
        "fullyQualifiedName": "postgresql-terradata.analytic.marts.dim_commune",
        "description": "Communes",
        "owners": [{"name": "admin"}],
        "tags": [{"tagFQN": "PII.None"}],
        "columns": [{"name": "code_insee", "dataType": "VARCHAR", "description": "Code INSEE"}],
    }
    resume = catalogue.resumer_fiche_openmetadata(fiche)
    assert resume["table"] == "marts.dim_commune"
    assert resume["proprietaires"] == ["admin"]
    assert resume["colonnes"][0]["colonne"] == "code_insee"


# --- Observabilité ---------------------------------------------------------------


@pytest.mark.parametrize(("duree", "secondes"), [("15m", 900), ("2h", 7200), ("1d", 86400), (" 30M ", 1800)])
def test_duree_en_secondes(duree: str, secondes: int) -> None:
    assert observabilite.duree_en_secondes(duree) == secondes


@pytest.mark.parametrize("duree", ["", "1w", "12", "1000h", "2 h"])
def test_duree_en_secondes_refuse(duree: str) -> None:
    with pytest.raises(ToolError):
        observabilite.duree_en_secondes(duree)


def test_resumer_alerte() -> None:
    alerte = {
        "labels": {"alertname": "ServiceIndisponible", "severity": "critical", "job": "prefect"},
        "annotations": {"summary": "prefect-server ne répond plus"},
        "startsAt": "2026-01-01T00:00:00Z",
    }
    assert observabilite.resumer_alerte(alerte) == {
        "nom": "ServiceIndisponible",
        "severite": "critical",
        "service": "prefect",
        "instance": None,
        "depuis": "2026-01-01T00:00:00Z",
        "resume": "prefect-server ne répond plus",
    }


def test_resumer_serie_ignore_nan() -> None:
    serie = {"metric": {"__name__": "up", "job": "x"}, "values": [[1, "1"], [2, "NaN"], [3, "0"]]}
    assert observabilite.resumer_serie(serie) == {
        "etiquettes": {"job": "x"},
        "points": 2,
        "min": 0.0,
        "max": 1.0,
        "derniere": 0.0,
    }


def test_formater_lignes_loki_trie_par_temps() -> None:
    reponse = {
        "data": {
            "result": [
                {"stream": {"service": "a"}, "values": [["2000000000000000000", "second"]]},
                {"stream": {"service": "b"}, "values": [["1000000000000000000", "premier"]]},
            ]
        }
    }
    lignes = observabilite.formater_lignes_loki(reponse)
    assert [ligne.split(" : ")[1] for ligne in lignes] == ["premier", "second"]
    assert lignes[0].endswith("b : premier")


# --- Accès -----------------------------------------------------------------------


def test_correspondance_groupes_roles(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ASSISTANT_ROLES_GROUPES", "elus=Lecteur, agents=Territoire,invalide")
    assert acces.correspondance_groupes_roles() == {"elus": "Lecteur", "agents": "Territoire"}
    assert acces.groupes_pour_role("Territoire") == ["agents"]


def test_croiser_acces(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ASSISTANT_ROLES_GROUPES", raising=False)
    dashboard = {"dashboard_title": "Mon territoire", "slug": "mon-territoire", "roles": []}
    jeux = [{"table_name": "fait_intervention"}]
    regles = [
        {
            "name": "perimetre",
            "filter_type": "Regular",
            "roles": [{"name": "Territoire"}],
            "tables": [{"table_name": "fait_intervention"}],
            "clause": "code_epci IN (...)",
        },
        {
            "name": "autre",
            "roles": [{"name": "Lecteur"}],
            "tables": [{"table_name": "autre_table"}],
            "clause": "1=1",
        },
    ]
    membres = {"territoires": ["demo_perigueux"], "administrateurs": ["admin"]}
    resultat = acces.croiser_acces(dashboard, jeux, regles, membres)
    assert resultat["roles_superset"] == ["Admin", "Territoire"]
    assert resultat["acces_restreint_aux_roles"] is False
    assert resultat["groupes_keycloak_par_role"] == {
        "Admin": ["administrateurs"],
        "Territoire": ["territoires"],
    }
    assert [r["nom"] for r in resultat["regles_rls"]] == ["perimetre"]


def test_valider_identifiant_refuse_vide() -> None:
    with pytest.raises(ToolError, match="vide"):
        acces.valider_identifiant("  ", "Login")


# --- Parcours d'impact -----------------------------------------------------------


def test_tables_finales_sans_doublon() -> None:
    lignage = {
        "table": "marts.dim_commune",
        "tables": [{"nom": "marts.b"}, {"nom": "marts.a"}, {"nom": "marts.b"}],
    }
    assert impact.tables_finales(lignage) == ["marts.dim_commune", "marts.a", "marts.b"]
