"""Transformation dbt : `dbt deps`, `dbt build` (seeds, modèles, tests) puis `dbt docs generate`.

Le projet dbt est monté dans le worker (`/opt/prefect/dbt`) et sa connexion est
définie par les variables d'environnement `DBT_*` du conteneur. Le flow publie
un artefact Markdown avec le détail des modèles et tests dans l'UI Prefect.
Si `OPENLINEAGE_URL` est défini (profil `gouvernance`), le build passe par `dbt-ol`
qui publie le lineage de chaque modèle dans Marquez.
"""

import json
import os
import subprocess
from pathlib import Path

from prefect import flow, get_run_logger, task
from prefect.artifacts import create_markdown_artifact

from outils.incident import signaler_incident
from outils.lineage import lineage_actif

DOSSIER_PROJET = Path(os.environ.get("DBT_PROJECT_DIR", "/opt/prefect/dbt"))
ETATS_EN_ECHEC = {"error", "fail", "runtime error"}


def executable_dbt(avec_lineage: bool) -> str:
    """Choisit `dbt-ol` (wrapper OpenLineage) quand Marquez est joignable, sinon `dbt`.

    `dbt-ol` lance dbt puis publie vers `OPENLINEAGE_URL` un événement par modèle
    (entrées/sorties, colonnes, tests). Sans Marquez, dbt est utilisé tel quel.
    """
    return "dbt-ol" if avec_lineage and lineage_actif() else "dbt"


@task(retries=0)
def executer_dbt(arguments: list[str], avec_lineage: bool = False) -> int:
    """Lance une commande dbt dans le dossier du projet et relaie sa sortie dans les logs.

    Args:
        arguments: Arguments après `dbt` (ex. ["build", "--select", "marts"]).
        avec_lineage: Utilise `dbt-ol` si `OPENLINEAGE_URL` est défini (build uniquement).

    Returns:
        Code de retour de dbt (0 = succès, 1 = tests ou modèles en échec).

    Raises:
        RuntimeError: si dbt est introuvable ou renvoie un code inattendu (≥ 2).
    """
    journal = get_run_logger()
    executable = executable_dbt(avec_lineage)
    commande = [executable, "--no-use-colors", *arguments]
    journal.info("Commande : %s (dans %s)", " ".join(commande), DOSSIER_PROJET)
    try:
        processus = subprocess.run(commande, cwd=DOSSIER_PROJET, capture_output=True, text=True, check=False)
    except FileNotFoundError:
        raise RuntimeError(
            f"{executable} est introuvable dans l'image du worker (voir services/prefect/requirements.txt)"
        ) from None

    for ligne in processus.stdout.splitlines():
        journal.info(ligne)
    if processus.returncode >= 2:
        raise RuntimeError(f"dbt {arguments[0]} a échoué (code {processus.returncode}) :\n{processus.stderr}")
    return processus.returncode


def resumer_resultats(run_results: dict) -> tuple[list[dict], list[dict]]:
    """Sépare les résultats de `run_results.json` entre modèles/seeds et tests.

    Args:
        run_results: Contenu du fichier `target/run_results.json`.

    Returns:
        Deux listes de dictionnaires {nom, statut, duree_s, message}.
    """
    modeles: list[dict] = []
    tests: list[dict] = []
    for resultat in run_results.get("results", []):
        id_unique: str = resultat["unique_id"]
        ligne = {
            "nom": id_unique.split(".")[-1] if not id_unique.startswith("test.") else id_unique.split(".")[2],
            "statut": resultat["status"],
            "duree_s": round(resultat.get("execution_time", 0.0), 2),
            "message": (resultat.get("message") or "").splitlines()[0] if resultat.get("message") else "",
        }
        (tests if id_unique.startswith("test.") else modeles).append(ligne)
    return modeles, tests


def mettre_en_tableau(titre: str, lignes: list[dict]) -> str:
    """Formate une liste de résultats en tableau Markdown."""
    if not lignes:
        return f"### {titre}\n\n_aucun_\n"
    entete = f"### {titre}\n\n| Nom | Statut | Durée (s) | Message |\n|---|---|---|---|\n"
    corps = []
    for ligne in lignes:
        icone = "OK" if ligne["statut"] in ("success", "pass") else "ECHEC"
        corps.append(
            f"| {ligne['nom']} | {icone} {ligne['statut']} | {ligne['duree_s']} | {ligne['message']} |"
        )
    return entete + "\n".join(corps) + "\n"


@task
def publier_rapport(code_retour: int) -> dict[str, int]:
    """Lit `run_results.json`, publie un artefact Markdown et retourne les compteurs.

    Returns:
        {"modeles_ok", "modeles_ko", "tests_ok", "tests_ko"}.
    """
    chemin = DOSSIER_PROJET / "target" / "run_results.json"
    if not chemin.exists():
        raise RuntimeError(f"Fichier de résultats dbt absent : {chemin}")
    modeles, tests = resumer_resultats(json.loads(chemin.read_text(encoding="utf-8")))
    compteurs = {
        "modeles_ok": sum(m["statut"] == "success" for m in modeles),
        "modeles_ko": sum(m["statut"] in ETATS_EN_ECHEC for m in modeles),
        "tests_ok": sum(t["statut"] == "pass" for t in tests),
        "tests_ko": sum(t["statut"] in ETATS_EN_ECHEC for t in tests),
    }
    resume = (
        f"# Rapport dbt build\n\n"
        f"- Modèles et seeds : **{compteurs['modeles_ok']} OK**, {compteurs['modeles_ko']} en échec\n"
        f"- Tests : **{compteurs['tests_ok']} OK**, {compteurs['tests_ko']} en échec\n"
        f"- Code de retour dbt : {code_retour}\n\n"
    )
    create_markdown_artifact(
        key="rapport-dbt",
        markdown=resume + mettre_en_tableau("Modèles et seeds", modeles) + mettre_en_tableau("Tests", tests),
        description="Résultat détaillé du dernier dbt build",
    )
    return compteurs


@flow(name="transformation-dbt", on_failure=[signaler_incident])
def transformation_dbt(selection: str | None = None, generer_docs: bool = True) -> dict[str, int]:
    """Construit les modèles dbt, exécute les tests, publie le rapport et les docs.

    Args:
        selection: Sélecteur dbt optionnel (ex. "marts", "tag:rls").
        generer_docs: Génère le site `dbt docs` dans `target/` (servi par docs.<domaine>).

    Returns:
        Compteurs de modèles et tests OK/KO.

    Raises:
        RuntimeError: si au moins un modèle ou un test est en échec (le flow passe en Failed).
    """
    journal = get_run_logger()
    if (DOSSIER_PROJET / "packages.yml").exists():
        executer_dbt(["deps"])
    arguments = ["build"] + (["--select", selection] if selection else [])
    code_retour = executer_dbt(arguments, avec_lineage=True)
    compteurs = publier_rapport(code_retour)
    journal.info("dbt : %s", compteurs)

    if generer_docs:
        executer_dbt(["docs", "generate", "--static"])
        journal.info("Documentation dbt générée dans %s/target", DOSSIER_PROJET)

    if compteurs["modeles_ko"] or compteurs["tests_ko"]:
        raise RuntimeError(
            f"dbt build : {compteurs['modeles_ko']} modèle(s) et {compteurs['tests_ko']} test(s) en échec, "
            "voir l'artefact « rapport-dbt »"
        )
    return compteurs


if __name__ == "__main__":
    transformation_dbt()
