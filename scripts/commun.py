"""Fonctions partagées par les scripts : lecture du `.env` et liste des services web.

Volontairement sans dépendance externe pour fonctionner avec le Python du poste.
"""

from dataclasses import dataclass
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent

# Comptes du realm Keycloak `terradata` (mot de passe commun : KEYCLOAK_DEMO_MDP).
# Les trois `demo_*` ne voient que leur territoire dans Superset (RLS, ADR 0006).
COMPTES_DEMO = {
    "demo_perigueux": ("Démo", "Grand Périgueux"),
    "demo_bergerac": ("Démo", "Bergeracois"),
    "demo_sarlat": ("Démo", "Périgord Noir"),
}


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
    mdp_demo = env.get("KEYCLOAK_DEMO_MDP", "(voir .env)")
    kc_admin = (
        f"{env.get('KEYCLOAK_ADMIN_UTILISATEUR', 'admin')} / {env.get('KEYCLOAK_ADMIN_MDP', '(voir .env)')}"
    )
    s3 = f"{env.get('S3_CLE_ACCES', 'terradata')} / {env.get('S3_CLE_SECRETE', '(voir .env)')}"
    sso = f"SSO Keycloak : {admin} / {mdp_demo}"
    tous = [
        ServiceWeb("Traefik (dashboard)", "traefik", "/api/overview", sso),
        ServiceWeb("Keycloak (console master)", "auth", "/realms/terradata", kc_admin),
        ServiceWeb("oauth2-proxy (SSO)", "sso", "/ping"),
        ServiceWeb("Prefect (orchestration)", "prefect", "/api/health", sso),
        ServiceWeb("Superset (dataviz)", "superset", "/health", sso),
        ServiceWeb("dbt docs (documentation)", "docs", "/sante", sso),
        ServiceWeb("RustFS (console S3)", "rustfs", "/rustfs/console/health", s3),
        ServiceWeb("RustFS (API S3)", "s3", "/health"),
        ServiceWeb("Redpanda Console (topics)", "redpanda", "/admin/health", sso, profil="streaming"),
        ServiceWeb("Debezium (API Connect)", "debezium", "/connectors", sso, profil="streaming"),
        ServiceWeb("Marquez (lineage)", "lineage", "/", profil="gouvernance"),
        ServiceWeb("Grafana (tableaux de bord)", "grafana", "/api/health", sso, profil="observabilite"),
        ServiceWeb("Prometheus (métriques)", "prometheus", "/-/healthy", sso, profil="observabilite"),
        ServiceWeb("Alertmanager (alertes)", "alertes", "/-/healthy", sso, profil="observabilite"),
        ServiceWeb("ntfy (notifications)", "ntfy", "/v1/health", sso, profil="observabilite"),
        ServiceWeb("Ollama (API modèles)", "ollama", "/api/tags", sso, profil="ia"),
        ServiceWeb("Assistant IA (Chainlit)", "assistant", "/", sso, profil="ia"),
        ServiceWeb(
            "OpenMetadata (catalogue)", "catalogue", "/api/v1/system/version", sso, profil="catalogue"
        ),
        ServiceWeb("JupyterLab (atelier)", "jupyter", "/api", sso, profil="atelier"),
        ServiceWeb("MLflow (suivi et registre de modèles)", "mlflow", "/health", sso, profil="ml"),
    ]
    return [service for service in tous if service.profil in profils]


def url_service(service: ServiceWeb, env: dict[str, str]) -> str:
    """Construit l'URL publique d'un service à partir du domaine et du port configurés."""
    return url_service_simple(service.sous_domaine, env)


def url_service_simple(sous_domaine: str, env: dict[str, str]) -> str:
    """URL publique `http://<sous-domaine>.<domaine>[:port]` d'après le `.env`."""
    domaine = env.get("DOMAINE", "terradata.localhost")
    port = env.get("PORT_HTTP", "80")
    suffixe_port = "" if port == "80" else f":{port}"
    return f"http://{sous_domaine}.{domaine}{suffixe_port}"
