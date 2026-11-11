"""Serveur MCP modèles : registre et entraînements MLflow, en lecture seule.

Répond à « quel modèle est en production, avec quel score, depuis quand, et
qu'est-ce qui a changé entre deux versions ? ». Tout vient de l'API REST du
serveur MLflow (profil `ml`, ADR 0024). Aucun outil n'entraîne, ne promeut ni
ne supprime : ces gestes restent aux flows Prefect `entrainer-*`.
"""

import os
import re
from datetime import UTC, datetime

from mcp.server.fastmcp.exceptions import ToolError

from assistant.serveurs_mcp.commun import (
    LECTURE_SEULE,
    creer_serveur,
    envoyer_json,
    lire_json,
    tronquer,
    url_publique,
)

serveur = creer_serveur(
    "modeles",
    "Modèles d'apprentissage automatique : registre MLflow, versions, scores, comparaison d'entraînements.",
)

VERSIONS_MAX = 10
ENTRAINEMENTS_MAX = 20
NOM_VALIDE = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")
IDENTIFIANT_RUN = re.compile(r"^[0-9a-f]{32}$")


def url_mlflow() -> str:
    """URL de l'API MLflow (`MLFLOW_URL`, défaut http://mlflow:5000)."""
    return os.environ.get("MLFLOW_URL", "http://mlflow:5000").rstrip("/") + "/api/2.0/mlflow"


def valider_nom(nom: str, quoi: str) -> str:
    """Accepte un nom de modèle ou d'expérience simple (il est injecté dans un filtre MLflow).

    Raises:
        ToolError: si le nom contient autre chose que lettres, chiffres, `_`, `.`, `-`.
    """
    nom = nom.strip()
    if not NOM_VALIDE.match(nom):
        raise ToolError(f"Nom de {quoi} invalide « {nom} » : lettres, chiffres, _ . - seulement")
    return nom


def valider_version(version: str | int) -> str:
    """Une version MLflow est un entier positif écrit en texte."""
    texte = str(version).strip()
    if not texte.isdigit() or int(texte) < 1:
        raise ToolError(f"Version invalide « {version} » : attendu un entier ≥ 1")
    return texte


def valider_run(run_id: str) -> str:
    """Un identifiant de run MLflow fait 32 caractères hexadécimaux."""
    run_id = run_id.strip().lower()
    if not IDENTIFIANT_RUN.match(run_id):
        raise ToolError(f"Identifiant de run invalide « {run_id} » (32 caractères hexadécimaux)")
    return run_id


def horodatage(millisecondes: int | None) -> str | None:
    """Convertit un horodatage MLflow (ms depuis l'époque) en ISO 8601 UTC."""
    if not millisecondes:
        return None
    return datetime.fromtimestamp(millisecondes / 1000, tz=UTC).isoformat(timespec="seconds")


def resumer_run(run: dict) -> dict:
    """Garde l'essentiel d'un run MLflow : identité, durée, métriques, paramètres, tags métier.

    Les tags techniques `mlflow.*` sont écartés ; `promu` et `raison_promotion` sont
    posés par les flows d'entraînement du projet.
    """
    info = run.get("info", {})
    donnees = run.get("data", {})
    debut, fin = info.get("start_time"), info.get("end_time")
    return {
        "run_id": info.get("run_id"),
        "experience_id": info.get("experiment_id"),
        "nom": info.get("run_name"),
        "statut": info.get("status"),
        "debut": horodatage(debut),
        "duree_s": round((fin - debut) / 1000, 1) if debut and fin else None,
        "metriques": {m["key"]: round(m["value"], 4) for m in donnees.get("metrics", [])},
        "parametres": {p["key"]: p["value"] for p in donnees.get("params", [])},
        "tags": {
            t["key"]: tronquer(t["value"], 200)
            for t in donnees.get("tags", [])
            if not t["key"].startswith("mlflow.")
        },
    }


def comparer_resumes(a: dict, b: dict) -> dict:
    """Met côte à côte deux runs résumés : métriques avec écart, paramètres qui diffèrent."""
    cles_metriques = sorted(set(a["metriques"]) | set(b["metriques"]))
    metriques = {}
    for cle in cles_metriques:
        va, vb = a["metriques"].get(cle), b["metriques"].get(cle)
        ecart = round(vb - va, 4) if va is not None and vb is not None else None
        metriques[cle] = {"a": va, "b": vb, "ecart_b_moins_a": ecart}
    parametres = {
        cle: {"a": a["parametres"].get(cle), "b": b["parametres"].get(cle)}
        for cle in sorted(set(a["parametres"]) | set(b["parametres"]))
        if a["parametres"].get(cle) != b["parametres"].get(cle)
    }
    return {"metriques": metriques, "parametres_differents": parametres}


def resumer_modele(modele: dict) -> dict:
    """Résumé d'un modèle enregistré : alias, dernière version, dates."""
    versions = [int(v["version"]) for v in modele.get("latest_versions", [])]
    return {
        "nom": modele["name"],
        "description": tronquer(modele.get("description") or "", 200),
        "alias": {a["alias"]: a["version"] for a in modele.get("aliases", [])},
        "derniere_version": str(max(versions)) if versions else None,
        "cree_le": horodatage(modele.get("creation_timestamp")),
        "modifie_le": horodatage(modele.get("last_updated_timestamp")),
        "url": f"{url_publique('mlflow')}/#/models/{modele['name']}",
    }


async def lire_run(run_id: str) -> dict:
    """Charge un run MLflow par identifiant et le résume."""
    reponse = await lire_json("MLflow", f"{url_mlflow()}/runs/get", {"run_id": run_id})
    return resumer_run(reponse.get("run", {}))


async def lire_version(nom: str, version: str) -> dict:
    """Charge une version de modèle (pour connaître son run)."""
    reponse = await lire_json(
        "MLflow", f"{url_mlflow()}/model-versions/get", {"name": nom, "version": version}
    )
    if "model_version" not in reponse:
        raise ToolError(f"Version {version} du modèle « {nom} » introuvable dans MLflow")
    return reponse["model_version"]


@serveur.tool(annotations=LECTURE_SEULE)
async def lister_modeles() -> list[dict]:
    """Liste les modèles du registre MLflow avec leurs alias (ex. production) et dernière version."""
    reponse = await lire_json("MLflow", f"{url_mlflow()}/registered-models/search", {"max_results": 100})
    return [resumer_modele(m) for m in reponse.get("registered_models", [])]


@serveur.tool(annotations=LECTURE_SEULE)
async def decrire_modele(nom: str) -> dict:
    """Détaille un modèle : ses versions (10 dernières) avec alias, score et raison de promotion.

    Args:
        nom: Nom du modèle enregistré, ex. prevision-debit.
    """
    nom = valider_nom(nom, "modèle")
    modeles = await lire_json(
        "MLflow", f"{url_mlflow()}/registered-models/search", {"filter": f"name='{nom}'"}
    )
    trouves = modeles.get("registered_models", [])
    if not trouves:
        raise ToolError(f"Modèle « {nom} » inconnu du registre MLflow (profil ml démarré ? déjà entraîné ?)")
    resume = resumer_modele(trouves[0])
    alias_par_version: dict[str, list[str]] = {}
    for alias, version in resume["alias"].items():
        alias_par_version.setdefault(version, []).append(alias)

    reponse = await lire_json(
        "MLflow",
        f"{url_mlflow()}/model-versions/search",
        {"filter": f"name='{nom}'", "max_results": VERSIONS_MAX, "order_by": "version_number DESC"},
    )
    versions = []
    for v in reponse.get("model_versions", []):
        run = await lire_run(v["run_id"]) if v.get("run_id") else {}
        versions.append(
            {
                "version": v["version"],
                "alias": alias_par_version.get(v["version"], []),
                "creee_le": horodatage(v.get("creation_timestamp")),
                "run_id": v.get("run_id"),
                "entrainement": run.get("nom"),
                "metriques": run.get("metriques", {}),
                "promu": run.get("tags", {}).get("promu"),
                "raison_promotion": run.get("tags", {}).get("raison_promotion"),
            }
        )
    return {**resume, "versions": versions}


@serveur.tool(annotations=LECTURE_SEULE)
async def detail_entrainement(run_id: str) -> dict:
    """Détaille un entraînement (run MLflow) : statut, durée, métriques, paramètres, tags.

    Args:
        run_id: Identifiant du run (32 caractères), tel que renvoyé par decrire_modele.
    """
    run_id = valider_run(run_id)
    resume = await lire_run(run_id)
    url = f"{url_publique('mlflow')}/#/experiments/{resume['experience_id']}/runs/{run_id}"
    return {**resume, "url": url}


@serveur.tool(annotations=LECTURE_SEULE)
async def comparer_versions(nom: str, version_a: str, version_b: str) -> dict:
    """Compare deux versions d'un modèle : écart de chaque métrique et paramètres qui diffèrent.

    Args:
        nom: Nom du modèle enregistré, ex. prevision-debit.
        version_a: Version de référence, ex. 1.
        version_b: Version à comparer, ex. 2 (écart = b − a ; pour une MAE, négatif = mieux).
    """
    nom = valider_nom(nom, "modèle")
    version_a, version_b = valider_version(version_a), valider_version(version_b)
    va, vb = await lire_version(nom, version_a), await lire_version(nom, version_b)
    run_a, run_b = await lire_run(va["run_id"]), await lire_run(vb["run_id"])
    return {
        "modele": nom,
        "a": {"version": version_a, "run_id": run_a["run_id"], "debut": run_a["debut"]},
        "b": {"version": version_b, "run_id": run_b["run_id"], "debut": run_b["debut"]},
        **comparer_resumes(run_a, run_b),
    }


@serveur.tool(annotations=LECTURE_SEULE)
async def derniers_entrainements(experience: str = "prevision-debit", nombre: int = 10) -> list[dict]:
    """Les derniers runs d'une expérience MLflow, du plus récent au plus ancien.

    Args:
        experience: Nom de l'expérience, ex. prevision-debit ou brouillons.
        nombre: Nombre de runs (1 à 20).
    """
    experience = valider_nom(experience, "expérience")
    nombre = max(1, min(int(nombre), ENTRAINEMENTS_MAX))
    reponse = await lire_json(
        "MLflow", f"{url_mlflow()}/experiments/get-by-name", {"experiment_name": experience}
    )
    identifiant = reponse.get("experiment", {}).get("experiment_id")
    if not identifiant:
        raise ToolError(f"Expérience « {experience} » inconnue de MLflow")
    recherche = await envoyer_json(
        "MLflow",
        f"{url_mlflow()}/runs/search",
        {
            "experiment_ids": [identifiant],
            "max_results": nombre,
            "order_by": ["attributes.start_time DESC"],
        },
    )
    return [resumer_run(r) for r in recherche.get("runs", [])]
