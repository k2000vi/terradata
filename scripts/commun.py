"""Fonctions partagées par les scripts : lecture du `.env` et liste des services web.

Volontairement sans dépendance externe pour fonctionner avec le Python du poste.
"""

from dataclasses import dataclass
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent


def lire_env(chemin: Path = RACINE / ".env") -> dict[str, str]:
    """Lit un fichier `.env` simple (CLE=valeur, commentaires avec #).

    Args:
        chemin: Fichier à lire.

    Returns:
        Dictionnaire des variables. Vide si le fichier n'existe pas.
    """
    if not chemin.exists():
        return {}
    variables: dict[str, str] = {}
    for ligne in chemin.read_text(encoding="utf-8").splitlines():
        ligne = ligne.strip()
        if not ligne or ligne.startswith("#") or "=" not in ligne:
            continue
        cle, valeur = ligne.split("=", 1)
        variables[cle.strip()] = valeur.strip()
    return variables


@dataclass(frozen=True)
class ServiceWeb:
    """Un service accessible par le navigateur via Traefik."""

    nom: str
    sous_domaine: str
    chemin_sante: str
    identifiants: str = ""
    profil: str = "core"


def services_web(env: dict[str, str], profils: tuple[str, ...] = ("core",)) -> list[ServiceWeb]:
    """Retourne les services web des profils demandés avec leurs identifiants de démo.

    Args:
        env: Variables lues dans `.env`.
        profils: Profils Compose démarrés (`core`, `streaming`…).

    Returns:
        Liste des services, dans l'ordre d'affichage souhaité.
    """
    admin = env.get("SUPERSET_ADMIN_UTILISATEUR", "admin")
    mdp = env.get("SUPERSET_ADMIN_MDP", "(voir .env)")
    s3 = f"{env.get('S3_CLE_ACCES', 'terradata')} / {env.get('S3_CLE_SECRETE', '(voir .env)')}"
    tous = [
        ServiceWeb("Traefik (dashboard)", "traefik", "/api/overview"),
        ServiceWeb("Prefect (orchestration)", "prefect", "/api/health"),
        ServiceWeb("Superset (dataviz)", "superset", "/health", f"{admin} / {mdp}"),
        ServiceWeb("dbt docs (catalogue)", "docs", "/sante"),
        ServiceWeb("RustFS (console S3)", "rustfs", "/rustfs/console/health", s3),
        ServiceWeb("RustFS (API S3)", "s3", "/health"),
        ServiceWeb("Redpanda Console (topics)", "redpanda", "/admin/health", profil="streaming"),
        ServiceWeb("Debezium (API Connect)", "debezium", "/connectors", profil="streaming"),
    ]
    return [service for service in tous if service.profil in profils]


def url_service(service: ServiceWeb, env: dict[str, str]) -> str:
    """Construit l'URL publique d'un service à partir du domaine et du port configurés."""
    domaine = env.get("DOMAINE", "terradata.localhost")
    port = env.get("PORT_HTTP", "80")
    suffixe_port = "" if port == "80" else f":{port}"
    return f"http://{service.sous_domaine}.{domaine}{suffixe_port}"
