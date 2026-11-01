"""Tests de l'assistant conversationnel : garde-fous SQL, boucle d'agent, lecture des artefacts dbt."""

import asyncio

import pytest
from mcp.server.fastmcp.exceptions import ToolError

from assistant import agent
from assistant.client_mcp import Outil
from assistant.modele import AppelOutil, ReponseModele
from assistant.serveurs_mcp import dbt
from assistant.serveurs_mcp.postgresql import verifier_requete_lecture

# --- Garde-fous SQL --------------------------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM marts.communes",
        "  select nom from marts.communes ; ",
        "WITH c AS (SELECT 1) SELECT * FROM c",
        "SELECT * FROM marts.communes WHERE nom = 'Lock' -- update",
        "SELECT * FROM marts.communes /* drop */ LIMIT 5",
    ],
)
def test_requetes_lecture_acceptees(sql: str) -> None:
    assert verifier_requete_lecture(sql).lower().startswith(("select", "with"))


@pytest.mark.parametrize(
    ("sql", "motif"),
    [
        ("DELETE FROM marts.communes", "SELECT"),
        ("SELECT 1; DROP TABLE marts.communes", "point-virgule"),
        ("SELECT pg_sleep(10)", "PG_SLEEP"),
        ("SELECT * FROM t WHERE 1=1 UNION SELECT * FROM pg_read_file('x')", "PG_READ_FILE"),
        ("", "vide"),
    ],
)
def test_requetes_ecriture_refusees(sql: str, motif: str) -> None:
    with pytest.raises(ValueError, match=motif):
        verifier_requete_lecture(sql)


# --- Boucle d'agent --------------------------------------------------------------

OUTIL_LECTURE = Outil("postgresql", "lister_tables", "Liste", {"type": "object"}, lecture_seule=True)
OUTIL_ACTION = Outil("prefect", "lancer_deploiement", "Lance", {"type": "object"}, lecture_seule=False)


def test_nommage_outils_aller_retour() -> None:
    nom = agent.nom_complet(OUTIL_LECTURE)
    assert nom == "postgresql__lister_tables"
    assert agent.decoder_nom(nom, [OUTIL_LECTURE, OUTIL_ACTION]) is OUTIL_LECTURE
    assert agent.decoder_nom("inconnu", [OUTIL_LECTURE]) is None
    assert agent.vers_outils_ollama([OUTIL_ACTION])[0]["function"]["name"] == "prefect__lancer_deploiement"


def faux_modele(*reponses: ReponseModele):
    """Modèle factice qui rejoue des réponses préparées puis conclut."""
    file = list(reponses)

    async def appeler(messages: list[dict], outils: list[dict] | None) -> ReponseModele:
        if file:
            return file.pop(0)
        return ReponseModele(contenu=f"conclusion (outils={'oui' if outils else 'non'})")

    return appeler


async def executer_factice(outil: Outil, arguments: dict) -> str:
    return f"résultat de {outil.nom} {arguments}"


async def toujours_oui(outil: Outil, arguments: dict) -> bool:
    return True


async def toujours_non(outil: Outil, arguments: dict) -> bool:
    return False


def test_agent_enchaine_outil_puis_reponse() -> None:
    messages: list[dict] = [{"role": "user", "content": "Quelles tables ?"}]
    modele = faux_modele(
        ReponseModele(appels=[AppelOutil("postgresql__lister_tables", {"schema": "marts"})]),
        ReponseModele(contenu="Voici les tables."),
    )
    reponse = asyncio.run(agent.repondre(messages, [OUTIL_LECTURE], modele, executer_factice, toujours_oui))
    assert reponse == "Voici les tables."
    assert messages[0]["role"] == "system"
    message_outil = next(m for m in messages if m["role"] == "tool")
    assert "résultat de lister_tables" in message_outil["content"]


def test_agent_action_refusee_n_execute_pas() -> None:
    appels_executes = []

    async def executer(outil: Outil, arguments: dict) -> str:
        appels_executes.append(outil.nom)
        return "lancé"

    modele = faux_modele(ReponseModele(appels=[AppelOutil("prefect__lancer_deploiement", {"nom": "x"})]))
    asyncio.run(
        agent.repondre([{"role": "user", "content": "lance"}], [OUTIL_ACTION], modele, executer, toujours_non)
    )
    assert appels_executes == []


def test_agent_conclut_sans_outils_apres_limite() -> None:
    boucle = ReponseModele(appels=[AppelOutil("postgresql__lister_tables", {})])
    modele = faux_modele(boucle, boucle)
    reponse = asyncio.run(
        agent.repondre(
            [{"role": "user", "content": "?"}],
            [OUTIL_LECTURE],
            modele,
            executer_factice,
            toujours_oui,
            max_iterations=2,
        )
    )
    assert reponse == "conclusion (outils=non)"


def test_agent_signale_outil_inexistant() -> None:
    messages: list[dict] = [{"role": "user", "content": "?"}]
    modele = faux_modele(ReponseModele(appels=[AppelOutil("inventé", {})]))
    asyncio.run(agent.repondre(messages, [OUTIL_LECTURE], modele, executer_factice, toujours_oui))
    message_outil = next(m for m in messages if m["role"] == "tool")
    assert "n'existe pas" in message_outil["content"]


def test_tronquer_resultat() -> None:
    assert agent.tronquer_resultat("abc", 10) == "abc"
    assert "tronqué" in agent.tronquer_resultat("a" * 50, 10)


# --- Artefacts dbt ----------------------------------------------------------------

MANIFEST = {
    "nodes": {
        "model.terradata.communes": {
            "unique_id": "model.terradata.communes",
            "name": "communes",
            "resource_type": "model",
            "schema": "marts",
            "description": "Communes de Dordogne avec population",
            "config": {"materialized": "table"},
            "tags": [],
            "columns": {
                "code_insee": {"name": "code_insee", "description": "Code INSEE"},
                "population": {"name": "population", "description": ""},
            },
        },
        "model.terradata.stg_communes": {
            "unique_id": "model.terradata.stg_communes",
            "name": "stg_communes",
            "resource_type": "model",
            "schema": "staging",
            "description": "",
            "config": {"materialized": "view"},
            "columns": {},
        },
        "test.terradata.unique_communes_code_insee": {
            "unique_id": "test.terradata.unique_communes_code_insee",
            "name": "unique_communes_code_insee",
            "resource_type": "test",
            "attached_node": "model.terradata.communes",
            "column_name": "code_insee",
            "test_metadata": {"name": "unique"},
            "config": {"severity": "error"},
        },
    },
    "parent_map": {"model.terradata.communes": ["model.terradata.stg_communes"]},
    "child_map": {
        "model.terradata.communes": ["test.terradata.unique_communes_code_insee"],
        "model.terradata.stg_communes": ["model.terradata.communes"],
    },
}
CATALOG = {
    "nodes": {
        "model.terradata.communes": {
            "columns": {
                "code_insee": {"name": "code_insee", "type": "text"},
                "population": {"name": "population", "type": "integer"},
            }
        }
    }
}


def test_decrire_modele_assemble_colonnes_tests_et_lignage() -> None:
    fiche = dbt.decrire_modele_depuis(MANIFEST, CATALOG, "communes")
    assert fiche["table_physique"] == "marts.communes"
    assert {c["colonne"]: c["type"] for c in fiche["colonnes"]} == {
        "code_insee": "text",
        "population": "integer",
    }
    assert fiche["tests"] == [{"test": "unique", "colonne": "code_insee", "severite_si_echec": "error"}]
    assert fiche["parents"] == ["stg_communes"]
    assert fiche["enfants"] == []
    assert fiche["documentation"].endswith("/#!/model/model.terradata.communes")


def test_decrire_modele_inconnu_suggere_des_noms() -> None:
    with pytest.raises(ToolError, match="stg_communes"):
        dbt.decrire_modele_depuis(MANIFEST, None, "commun")


def test_resumer_run_results_compte_les_echecs() -> None:
    run_results = {
        "metadata": {"generated_at": "2026-01-01T00:00:00Z"},
        "elapsed_time": 12.34,
        "results": [
            {"unique_id": "model.terradata.communes", "status": "success"},
            {
                "unique_id": "test.terradata.unique_x",
                "status": "fail",
                "message": "Got 3 results",
                "failures": 3,
            },
        ],
    }
    resume = dbt.resumer_run_results(run_results)
    assert resume["par_statut"] == {"success": 1, "fail": 1}
    assert resume["echecs_et_avertissements"][0]["lignes_en_echec"] == 3
    assert resume["duree_totale_s"] == 12.3


def test_rechercher_dans_trouve_par_colonne() -> None:
    trouves = dbt.rechercher_dans(MANIFEST, "insee")
    assert [t["nom"] for t in trouves] == ["communes"]
    assert trouves[0]["colonnes_correspondantes"] == ["code_insee"]
