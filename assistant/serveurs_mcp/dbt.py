"""Serveur MCP dbt : lit les artefacts du projet (manifest, run_results, catalog).

Aucune exécution de dbt ici : les artefacts sont produits par le flow Prefect
`transformation-dbt` (et relancer dbt passe par le serveur Prefect, qui est le
chemin orchestré). Les fonctions de lecture sont pures (dict → dict) pour être
testables sans dbt ni conteneur.
"""

import json
import os
from pathlib import Path

from mcp.server.fastmcp.exceptions import ToolError

from assistant.serveurs_mcp.commun import LECTURE_SEULE, creer_serveur, tronquer, url_publique

serveur = creer_serveur(
    "dbt",
    "Projet dbt : modèles (staging, marts, rls), colonnes, tests, dépendances et résultats du dernier build.",
)


def dossier_cible() -> Path:
    """Dossier `target/` du projet dbt (`DBT_PROJECT_DIR`, défaut /opt/dbt)."""
    return Path(os.environ.get("DBT_PROJECT_DIR", "/opt/dbt")) / "target"


def charger_artefact(nom: str) -> dict:
    """Charge un artefact JSON de dbt ou explique comment le produire."""
    chemin = dossier_cible() / nom
    if not chemin.is_file():
        raise ToolError(
            f"Artefact dbt {nom} introuvable ({chemin}) : lancez d'abord le déploiement Prefect "
            "transformation-dbt/demo (ou `make demo-donnees`)."
        )
    try:
        return json.loads(chemin.read_text(encoding="utf-8"))
    except json.JSONDecodeError as erreur:
        raise ToolError(f"Artefact dbt {nom} illisible : {erreur}") from None


def modeles_du_manifest(manifest: dict) -> dict[str, dict]:
    """Nœuds de type modèle ou seed, indexés par nom court."""
    return {
        noeud["name"]: noeud
        for noeud in manifest.get("nodes", {}).values()
        if noeud.get("resource_type") in {"model", "seed", "snapshot"}
    }


def tests_du_modele(manifest: dict, unique_id: str) -> list[dict]:
    """Tests rattachés à un modèle : nom du test générique, colonne, sévérité en cas d'échec.

    Le statut (réussi ou non) n'est pas ici : il vient de `dernier_build`.
    """
    tests = []
    for noeud in manifest.get("nodes", {}).values():
        if noeud.get("resource_type") != "test" or noeud.get("attached_node") != unique_id:
            continue
        tests.append(
            {
                "test": (noeud.get("test_metadata") or {}).get("name") or noeud["name"],
                "colonne": noeud.get("column_name") or "",
                "severite_si_echec": (noeud.get("config") or {}).get("severity", "error"),
            }
        )
    return sorted(tests, key=lambda t: (t["colonne"], t["test"]))


def resumer_modele(noeud: dict) -> dict:
    """Ligne de synthèse d'un modèle pour une liste."""
    return {
        "nom": noeud["name"],
        "type": noeud.get("resource_type"),
        "schema": noeud.get("schema"),
        "materialisation": (noeud.get("config") or {}).get("materialized", ""),
        "description": tronquer(noeud.get("description") or "", 160),
        "tags": noeud.get("tags") or [],
    }


def decrire_modele_depuis(manifest: dict, catalog: dict | None, nom: str) -> dict:
    """Fiche complète d'un modèle : colonnes, tests, parents et enfants."""
    modeles = modeles_du_manifest(manifest)
    if nom not in modeles:
        proches = [m for m in modeles if nom.lower() in m.lower()][:5]
        indice = f" Noms proches : {', '.join(proches)}." if proches else ""
        raise ToolError(f"Modèle dbt « {nom} » introuvable.{indice}")
    noeud = modeles[nom]
    unique_id = noeud["unique_id"]
    types_catalog = {}
    if catalog:
        types_catalog = {
            c["name"].lower(): c.get("type", "")
            for c in (catalog.get("nodes", {}).get(unique_id, {}).get("columns", {}).values())
        }

    def nom_court(identifiant: str) -> str:
        return identifiant.split(".")[-1]

    fiche = resumer_modele(noeud)
    fiche["description"] = tronquer(noeud.get("description") or "", 600)
    fiche["table_physique"] = f"{noeud.get('schema')}.{noeud.get('alias') or noeud['name']}"
    fiche["colonnes"] = [
        {
            "colonne": c["name"],
            "type": c.get("data_type") or types_catalog.get(c["name"].lower(), ""),
            "description": tronquer(c.get("description") or "", 160),
        }
        for c in (noeud.get("columns") or {}).values()
    ]
    fiche["tests"] = tests_du_modele(manifest, unique_id)
    fiche["parents"] = [nom_court(p) for p in manifest.get("parent_map", {}).get(unique_id, [])]
    fiche["enfants"] = [
        nom_court(e) for e in manifest.get("child_map", {}).get(unique_id, []) if not e.startswith("test.")
    ]
    fiche["documentation"] = f"{url_publique('docs')}/#!/{noeud.get('resource_type')}/{unique_id}"
    return fiche


def resumer_run_results(run_results: dict) -> dict:
    """Synthèse du dernier build : compteurs par statut et détail des échecs."""
    resultats = run_results.get("results", [])
    compteurs: dict[str, int] = {}
    echecs = []
    for r in resultats:
        statut = r.get("status", "?")
        compteurs[statut] = compteurs.get(statut, 0) + 1
        if statut in {"error", "fail", "warn"}:
            echecs.append(
                {
                    "noeud": r.get("unique_id", "").split(".", 2)[-1],
                    "statut": statut,
                    "message": tronquer(r.get("message") or "", 300),
                    "lignes_en_echec": r.get("failures"),
                }
            )
    return {
        "genere_le": (run_results.get("metadata") or {}).get("generated_at"),
        "duree_totale_s": round(run_results.get("elapsed_time") or 0, 1),
        "nombre_noeuds": len(resultats),
        "par_statut": compteurs,
        "echecs_et_avertissements": echecs,
    }


def rechercher_dans(manifest: dict, texte: str) -> list[dict]:
    """Modèles dont le nom, la description ou une colonne contient le texte."""
    texte = texte.lower().strip()
    if len(texte) < 2:
        raise ToolError("Donnez au moins deux caractères à rechercher")
    trouves = []
    for noeud in modeles_du_manifest(manifest).values():
        colonnes = (noeud.get("columns") or {}).values()
        dans_colonnes = [
            c["name"]
            for c in colonnes
            if texte in c["name"].lower() or texte in (c.get("description") or "").lower()
        ]
        if (
            texte in noeud["name"].lower()
            or texte in (noeud.get("description") or "").lower()
            or dans_colonnes
        ):
            resume = resumer_modele(noeud)
            resume["colonnes_correspondantes"] = dans_colonnes[:10]
            trouves.append(resume)
    return trouves[:20]


@serveur.tool(annotations=LECTURE_SEULE)
def lister_modeles(schema: str = "") -> list[dict]:
    """Liste les modèles et seeds dbt, avec schéma, matérialisation et description.

    Args:
        schema: Filtre optionnel : staging, marts ou rls (vide = tous).
    """
    modeles = modeles_du_manifest(charger_artefact("manifest.json")).values()
    return [resumer_modele(m) for m in modeles if not schema or m.get("schema") == schema]


@serveur.tool(annotations=LECTURE_SEULE)
def decrire_modele(nom: str) -> dict:
    """Fiche d'un modèle dbt : colonnes typées, tests, parents, enfants, lien vers la documentation.

    Args:
        nom: Nom du modèle, ex. `dim_commune` ou `stg_communes`.
    """
    manifest = charger_artefact("manifest.json")
    chemin_catalog = dossier_cible() / "catalog.json"
    catalog = json.loads(chemin_catalog.read_text(encoding="utf-8")) if chemin_catalog.is_file() else None
    return decrire_modele_depuis(manifest, catalog, nom)


@serveur.tool(annotations=LECTURE_SEULE)
def dernier_build() -> dict:
    """Résultat du dernier `dbt build` : compteurs par statut, échecs de tests et erreurs."""
    return resumer_run_results(charger_artefact("run_results.json"))


@serveur.tool(annotations=LECTURE_SEULE)
def rechercher_modele(texte: str) -> list[dict]:
    """Cherche un texte dans les noms, descriptions et colonnes des modèles dbt.

    Args:
        texte: Mot ou fragment, ex. `commune`, `debit`, `population`.
    """
    return rechercher_dans(charger_artefact("manifest.json"), texte)
