"""Tests du flow de transformation dbt (lecture de run_results, rapport) et des helpers Superset."""

import json

from superset_provisionner import CLAUSE_RLS, graphique_courbe, graphique_tableau
from transformation.dbt_build import mettre_en_tableau, resumer_resultats

RUN_RESULTS = {
    "results": [
        {
            "unique_id": "model.terradata.dim_commune",
            "status": "success",
            "execution_time": 1.234,
            "message": "CREATE TABLE",
        },
        {
            "unique_id": "seed.terradata.territoires",
            "status": "success",
            "execution_time": 0.5,
            "message": None,
        },
        {
            "unique_id": "test.terradata.unique_stg_adresses_id_adresse.abc123",
            "status": "fail",
            "execution_time": 0.26,
            "message": "Got 205 results, configured to fail if != 0\nseconde ligne ignorée",
        },
        {
            "unique_id": "test.terradata.not_null_dim_commune_code_insee.def456",
            "status": "pass",
            "execution_time": 0.1,
        },
    ]
}


def test_resumer_resultats_separe_modeles_et_tests() -> None:
    modeles, tests = resumer_resultats(RUN_RESULTS)

    assert [m["nom"] for m in modeles] == ["dim_commune", "territoires"]
    assert [t["nom"] for t in tests] == ["unique_stg_adresses_id_adresse", "not_null_dim_commune_code_insee"]
    assert tests[0]["statut"] == "fail"
    assert tests[0]["message"] == "Got 205 results, configured to fail if != 0"
    assert modeles[0]["duree_s"] == 1.23


def test_mettre_en_tableau_marque_les_echecs() -> None:
    _, tests = resumer_resultats(RUN_RESULTS)
    tableau = mettre_en_tableau("Tests", tests)

    assert "| unique_stg_adresses_id_adresse | ECHEC fail |" in tableau
    assert "| not_null_dim_commune_code_insee | OK pass |" in tableau
    assert mettre_en_tableau("Vide", []) == "### Vide\n\n_aucun_\n"


def test_graphique_tableau_fournit_params_et_query_context_coherents() -> None:
    graphique = graphique_tableau("Communes", 3, 2, ["nom", "population"], "population", 25)
    params = json.loads(graphique["params"])
    contexte = json.loads(graphique["query_context"])

    assert graphique["dashboards"] == [2]
    assert params["all_columns"] == ["nom", "population"]
    assert contexte["datasource"] == {"id": 3, "type": "table"}
    assert contexte["queries"][0]["orderby"] == [["population", False]]
    assert contexte["form_data"]["datasource"] == "3__table"


def test_graphique_courbe_declare_un_axe_temporel_journalier() -> None:
    mesure = {
        "expressionType": "SIMPLE",
        "column": {"column_name": "debit"},
        "aggregate": "AVG",
        "label": "Débit",
    }
    contexte = json.loads(graphique_courbe("Débit", 5, 2, "date_obs", mesure)["query_context"])
    axe = contexte["queries"][0]["columns"][0]

    assert axe["columnType"] == "BASE_AXIS"
    assert axe["sqlExpression"] == "date_obs"
    assert axe["timeGrain"] == "P1D"


def test_clause_rls_cible_la_table_dbt_et_l_utilisateur_courant() -> None:
    assert "rls.perimetre_utilisateur" in CLAUSE_RLS
    assert "{{ current_username() }}" in CLAUSE_RLS
