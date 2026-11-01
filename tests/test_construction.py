"""Tests des agents de construction : contrat, inspection hors ligne, confinement, gabarits, chef."""

import asyncio
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from assistant import construire as construire_cli
from assistant.client_mcp import Outil
from assistant.construction import gabarits, inspection, validations
from assistant.construction.agents import AGENT_INGESTION, AGENT_MODELISATION
from assistant.construction.chef_de_projet import Demande, construire
from assistant.construction.contrat import EXEMPLE_CONTRAT, ContratDonnees, depuis_yaml, vers_yaml
from assistant.construction.propositions import Proposition
from assistant.modele import ReponseModele
from assistant.serveurs_mcp import construction as serveur_construction

CSV_ECHANTILLON = (
    "id_station;Code INSEE;nom;date_mesure;niveau_m;longitude;latitude\n"
    "A1;24001;Abjat;2024-01-02;3,5;0.75;45.6\n"
    "A2;24002;Agonac;2024-01-03;4;0.76;45.7\n"
    "A3;24003;Ajat;2024-01-04;2,25;0.77;45.8\n"
    "ligne tronq"
)


@pytest.fixture
def dossier_propositions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("PROPOSITIONS_DIR", str(tmp_path / "propositions"))
    monkeypatch.setenv("DBT_PROJECT_DIR", str(Path(__file__).resolve().parents[1] / "dbt"))
    return tmp_path / "propositions"


def contrat_exemple() -> ContratDonnees:
    return ContratDonnees.model_validate(EXEMPLE_CONTRAT)


# --- Contrat -------------------------------------------------------------------------------
def test_contrat_exemple_valide_et_aller_retour_yaml() -> None:
    contrat = contrat_exemple()
    assert contrat.est_geographique and not contrat.est_temporel
    assert depuis_yaml(vers_yaml(contrat)) == contrat


@pytest.mark.parametrize(
    ("modification", "motif"),
    [
        ({"sujet": "Piezo-Stations"}, "sujet invalide"),
        ({"cle": ["inexistante"]}, "cle référence"),
        ({"colonne_temps": "nom_commune"}, "date ou horodatage"),
        ({"colonnes_mesure": ["nom_commune"]}, "non numériques"),
        ({"colonne_latitude": None}, "vont ensemble"),
        ({"source": {**EXEMPLE_CONTRAT["source"], "url": "ftp://x"}}, "http"),
    ],
)
def test_contrat_incoherent_refuse(modification: dict, motif: str) -> None:
    with pytest.raises(ValidationError, match=motif):
        ContratDonnees.model_validate({**EXEMPLE_CONTRAT, **modification})


# --- Inspection hors ligne -----------------------------------------------------------------
def test_nom_snake_et_inference_de_types() -> None:
    assert inspection.nom_snake("Code INSEE (commune)") == "code_insee_commune"
    assert inspection.nom_snake("2e colonne") == "c_2e_colonne"
    assert inspection.inferer_type(["24001", "24002"], "code_insee") == "texte"
    assert inspection.inferer_type(["1", "2", ""]) == "entier"
    assert inspection.inferer_type(["1,5", "2"]) == "decimal"
    assert inspection.inferer_type(["2024-01-02", None]) == "date"
    assert inspection.inferer_type(["2024-01-02T10:00:00Z"]) == "horodatage"


def test_csv_echantillon_donne_un_contrat_proposé_coherent() -> None:
    lignes, separateur = inspection.lire_csv(CSV_ECHANTILLON)
    assert separateur == ";" and len(lignes) == 3
    contrat = inspection.proposer_contrat(
        "niveaux", "https://exemple.fr/n.csv", "csv", lignes, separateur=";"
    )
    valide = ContratDonnees.model_validate(contrat)
    assert valide.cle == ["id_station"]
    assert valide.colonne_insee == "code_insee"
    assert valide.colonne_temps == "date_mesure"
    assert valide.colonne_longitude == "longitude"
    assert valide.colonnes_mesure == ["niveau_m"]


def test_json_tronque_est_repare_et_geojson_aplati() -> None:
    texte = '{"count": 3, "data": [{"a": 1, "geometry": {"type": "Point", "coordinates": [0.7, 45.6]}}, '
    texte += '{"a": 2, "ge'
    lignes, chemin = inspection.lire_json(texte, "json", "")
    assert chemin == "data" and lignes == [{"a": 1, "longitude": 0.7, "latitude": 45.6}]
    entites = [
        {
            "properties": {"nom": "x"},
            "geometry": {"type": "Polygon", "coordinates": [[[1.0, 2.0], [3.0, 4.0]]]},
        }
    ]
    assert inspection.aplatir_geojson(entites) == [{"nom": "x", "longitude": 1.0, "latitude": 2.0}]


# --- Confinement des écritures -------------------------------------------------------------
@pytest.mark.parametrize("chemin", ["../flows/x.py", "sous/dossier.sql", "script.sh", "", "/etc/passwd.md"])
def test_proposition_refuse_les_chemins_hors_perimetre(dossier_propositions: Path, chemin: str) -> None:
    with pytest.raises(ValueError, match="refus"):
        Proposition("sujet_test").chemin(chemin)


def test_proposition_ecrit_dans_son_dossier(dossier_propositions: Path) -> None:
    proposition = Proposition("sujet_test")
    proposition.ecrire("note.md", "bonjour")
    assert (dossier_propositions / "sujet_test" / "note.md").read_text(encoding="utf-8") == "bonjour"
    assert proposition.lister() == ["note.md"]
    with pytest.raises(ValueError, match="sujet invalide"):
        Proposition("Mauvais Sujet")


# --- Gabarits et validations ---------------------------------------------------------------
def test_gabarits_produisent_du_code_valide(dossier_propositions: Path) -> None:
    contrat = contrat_exemple()
    assert validations.valider_flow(gabarits.generer_flow(contrat)).ok
    connus = {gabarits.nom_staging(contrat), "dim_commune"}
    sources = {"brut.piezometrie_stations"}
    assert validations.valider_sql_dbt(gabarits.generer_staging_sql(contrat), connus, sources).ok
    mart = gabarits.generer_mart_sql(contrat)
    assert validations.valider_sql_dbt(mart, connus, sources).ok
    assert "ref('dim_commune')" in mart and "nom_commune_ref" in mart
    schema = validations.charger_schema(gabarits.generer_schema_yml(contrat))
    dashboard = gabarits.generer_dashboard(contrat)
    assert validations.valider_dashboard(dashboard, schema).ok
    assert dashboard["rls"] and dashboard["dataset"]["table"] == "fct_piezometrie_stations"


def test_sans_insee_ni_mesure_donne_une_dimension_sans_jointure() -> None:
    contrat = ContratDonnees.model_validate(
        {
            **EXEMPLE_CONTRAT,
            "colonne_insee": None,
            "colonnes_mesure": [],
            "colonnes": [
                c
                for c in EXEMPLE_CONTRAT["colonnes"]
                if c["nom"] not in ("altitude_station", "nb_mesures_piezo")
            ],
        }
    )
    assert gabarits.nom_mart(contrat) == "dim_piezometrie_stations"
    assert "join" not in gabarits.generer_mart_sql(contrat)
    assert gabarits.generer_dashboard(contrat)["rls"] is False


def test_validations_refusent_ce_qui_doit_l_etre() -> None:
    assert "import non autorisé : os" in validations.valider_flow("import os\n").erreurs
    assert validations.valider_flow("def f(:\n").erreurs[0].startswith("erreur de syntaxe")
    verdict = validations.valider_sql_dbt("select 1 from {{ ref('inconnu') }}", set(), set())
    assert "ref('inconnu') inconnu" in verdict.erreurs
    assert (
        "une seule instruction" in validations.valider_sql_dbt("select 1; select 2", set(), set()).erreurs[0]
    )
    assert "SELECT" in validations.valider_sql_dbt("delete from t", set(), set()).erreurs[0]


# --- Chef de projet ------------------------------------------------------------------------
def outils_construction() -> list[Outil]:
    definitions = asyncio.run(serveur_construction.serveur.list_tools())
    return [
        Outil(
            "construction",
            d.name,
            d.description or "",
            d.inputSchema,
            bool(d.annotations and d.annotations.readOnlyHint),
        )
        for d in definitions
    ]


async def executer_local(outil: Outil, arguments: dict) -> str:
    """Appelle directement la fonction Python de l'outil (sans transport HTTP)."""
    fonction = getattr(serveur_construction, outil.nom)
    try:
        resultat = fonction(**arguments)
    except (ValueError, FileNotFoundError) as erreur:
        return f"Erreur : {erreur}"
    return resultat if isinstance(resultat, str) else json.dumps(resultat, ensure_ascii=False)


@pytest.fixture
def source_hors_ligne(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        inspection,
        "telecharger_echantillon",
        lambda url, parametres=None: ("text/csv", CSV_ECHANTILLON.encode()),
    )


def test_chef_de_projet_sans_modele_produit_tout(dossier_propositions: Path, source_hors_ligne: None) -> None:
    demande = Demande("niveaux", "https://exemple.fr/niveaux.csv", "Niveau des nappes par station")
    rapport = asyncio.run(construire(demande, outils_construction(), executer_local, None, sans_modele=True))
    assert rapport.ok, rapport.etapes
    assert [e.essais for e in rapport.etapes] == [1, 1, 1]
    fichiers = Proposition("niveaux").lister()
    assert {
        "contrat.yml",
        "niveaux.py",
        "stg_niveaux.sql",
        "fct_niveaux.sql",
        "schema.yml",
        "dashboard.json",
        "RAPPORT.md",
    } <= set(fichiers)
    assert "prêt à relire" in Proposition("niveaux").lire("RAPPORT.md")


def test_chef_de_projet_relance_puis_abandonne_un_agent_muet(
    dossier_propositions: Path, source_hors_ligne: None
) -> None:
    async def modele_muet(messages: list[dict], outils: list[dict] | None) -> ReponseModele:
        return ReponseModele(contenu="je ne fais rien")

    demande = Demande("muet", "https://exemple.fr/muet.csv")
    rapport = asyncio.run(
        construire(demande, outils_construction(), executer_local, lambda _: modele_muet, max_essais=2)
    )
    assert not rapport.ok
    assert rapport.etapes[0].agent == "ingestion" and rapport.etapes[0].essais == 2
    assert any("contrat.yml" in e for e in rapport.etapes[0].erreurs)
    assert "incomplet" in Proposition("muet").lire("RAPPORT.md")


def test_perimetre_des_agents_est_disjoint_des_outils_de_lecture_plateforme() -> None:
    outils = outils_construction() + [Outil("postgresql", "executer_sql", "", {}, True)]
    noms_ingestion = {o.nom for o in AGENT_INGESTION.filtrer(outils)}
    assert "inspecter_source" in noms_ingestion and "executer_sql" not in noms_ingestion
    assert "generer_modeles_dbt" not in noms_ingestion
    assert "inspecter_source" not in {o.nom for o in AGENT_MODELISATION.filtrer(outils)}


# --- Commande de discussion /construire ---------------------------------------------
def test_analyser_commande_separe_parametres_et_description() -> None:
    demande = construire_cli.analyser_commande(
        "/construire piezo https://hubeau.eaufrance.fr/api/v1/x code_departement=24 Stations des nappes"
    )
    assert demande.sujet == "piezo" and demande.url.endswith("/x")
    assert demande.parametres == {"code_departement": "24"}
    assert demande.description == "Stations des nappes"


@pytest.mark.parametrize("texte", ["/construire piezo", "/construire piezo ftp://x", "/construire"])
def test_analyser_commande_refuse_une_commande_incomplete(texte: str) -> None:
    with pytest.raises(ValueError, match="usage"):
        construire_cli.analyser_commande(texte)


# --- Contrat partiel complété par l'ébauche d'inspection -----------------------------
def test_completer_contrat_reprend_l_ebauche_et_fusionne_les_colonnes() -> None:
    exemple = ContratDonnees.model_validate(EXEMPLE_CONTRAT)
    ebauche = exemple.model_dump(mode="json")
    corrections = {
        "titre": "Stations des nappes",
        "cle": "code_bss",
        "colonnes": [{"nom": "code_bss", "description": "Identifiant national du point d'eau"}],
        "source": {"licence": "Licence Ouverte 2.0"},
    }
    fusion = serveur_construction.completer_contrat(ebauche, corrections)
    valide = ContratDonnees.model_validate(fusion)
    assert valide.sujet == exemple.sujet and valide.titre == "Stations des nappes"
    assert valide.cle == ["code_bss"] and valide.source.url == exemple.source.url
    assert valide.source.licence == "Licence Ouverte 2.0"
    assert valide.colonne("code_bss").type == exemple.colonne("code_bss").type
    assert valide.colonne("code_bss").description == "Identifiant national du point d'eau"
