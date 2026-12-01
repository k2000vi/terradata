"""Tests de l'assistant augmenté (ADR 0020) : catalogue, observabilité, accès (fonctions pures)."""

import pytest
from mcp.server.fastmcp.exceptions import ToolError

from assistant import impact
from assistant.serveurs_mcp import acces, catalogue, modeles, observabilite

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


# --- modeles (MLflow) -------------------------------------------------------

RUN_A = {
    "info": {
        "run_id": "a" * 32,
        "experiment_id": "2",
        "run_name": "entrainement-2026-11-11",
        "status": "FINISHED",
        "start_time": 1_794_428_791_280,
        "end_time": 1_794_428_798_136,
    },
    "data": {
        "metrics": [
            {"key": "mae_validation_m3s", "value": 0.819676},
            {"key": "mae_naif_m3s", "value": 0.86467},
        ],
        "params": [{"key": "max_iter", "value": "100"}, {"key": "learning_rate", "value": "0.05"}],
        "tags": [
            {"key": "mlflow.user", "value": "root"},
            {"key": "promu", "value": "true"},
            {"key": "raison_promotion", "value": "premier modèle, meilleur que la persistance"},
        ],
    },
}


def test_resumer_run_ecarte_tags_techniques_et_calcule_la_duree() -> None:
    resume = modeles.resumer_run(RUN_A)
    assert resume["run_id"] == "a" * 32
    assert resume["experience_id"] == "2"
    assert resume["debut"] == "2026-11-11T20:26:31+00:00"
    assert resume["duree_s"] == 6.9
    assert resume["metriques"] == {"mae_validation_m3s": 0.8197, "mae_naif_m3s": 0.8647}
    assert resume["parametres"]["max_iter"] == "100"
    assert set(resume["tags"]) == {"promu", "raison_promotion"}


def test_comparer_resumes_donne_ecart_et_parametres_differents() -> None:
    a = modeles.resumer_run(RUN_A)
    b = {
        "metriques": {"mae_validation_m3s": 0.75, "mae_production_m3s": 0.82},
        "parametres": {"max_iter": "200", "learning_rate": "0.05"},
    }
    comparaison = modeles.comparer_resumes(a, b)
    assert comparaison["metriques"]["mae_validation_m3s"]["ecart_b_moins_a"] == pytest.approx(-0.0697)
    assert comparaison["metriques"]["mae_naif_m3s"] == {"a": 0.8647, "b": None, "ecart_b_moins_a": None}
    assert comparaison["metriques"]["mae_production_m3s"]["a"] is None
    assert comparaison["parametres_differents"] == {"max_iter": {"a": "100", "b": "200"}}


def test_resumer_modele_alias_et_derniere_version(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOMAINE", "terradata.localhost")
    monkeypatch.delenv("SUFFIXE_PORT", raising=False)
    modele = {
        "name": "prevision-debit",
        "creation_timestamp": 1_794_428_797_794,
        "latest_versions": [{"version": "3"}, {"version": "12"}],
        "aliases": [{"alias": "production", "version": "12"}],
    }
    resume = modeles.resumer_modele(modele)
    assert resume["alias"] == {"production": "12"}
    assert resume["derniere_version"] == "12"
    assert resume["url"] == "http://mlflow.terradata.localhost/#/models/prevision-debit"


@pytest.mark.parametrize("nom", ["", "prevision debit", "x' OR name='y", "a" * 101])
def test_valider_nom_refuse(nom: str) -> None:
    with pytest.raises(ToolError):
        modeles.valider_nom(nom, "modèle")


@pytest.mark.parametrize("version", ["0", "-1", "1.5", "abc"])
def test_valider_version_refuse(version: str) -> None:
    with pytest.raises(ToolError):
        modeles.valider_version(version)


def test_valider_version_accepte_entier() -> None:
    assert modeles.valider_version(" 7 ") == "7"
    assert modeles.valider_version(3) == "3"


def test_valider_run_refuse_identifiant_court() -> None:
    with pytest.raises(ToolError):
        modeles.valider_run("abc123")
    assert modeles.valider_run(" " + "A" * 32) == "a" * 32
