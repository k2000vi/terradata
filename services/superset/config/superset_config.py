"""Configuration Superset pour terradata.

Tout ce qui est secret vient des variables d'environnement (fichier `.env`).
Ce module est chargé par Superset via `SUPERSET_CONFIG_PATH`.
"""

import os


def variable_obligatoire(nom: str) -> str:
    """Lit une variable d'environnement et échoue clairement si elle manque.

    Args:
        nom: Nom de la variable.

    Returns:
        La valeur de la variable.

    Raises:
        RuntimeError: si la variable est absente ou vide.
    """
    valeur = os.environ.get(nom, "")
    if not valeur:
        raise RuntimeError(f"Variable d'environnement manquante pour Superset : {nom}")
    return valeur


# --- Base de métadonnées (base `superset` de l'instance PostgreSQL partagée) ---
SQLALCHEMY_DATABASE_URI = (
    f"postgresql+psycopg2://superset:{variable_obligatoire('PG_MDP_SUPERSET')}"
    "@postgresql:5432/superset"
)
SECRET_KEY = variable_obligatoire("SUPERSET_SECRET_KEY")

# --- Cache Redis (résultats de requêtes et état des filtres) --------------------
URL_REDIS = "redis://redis:6379/0"
CACHE_CONFIG = {
    "CACHE_TYPE": "RedisCache",
    "CACHE_DEFAULT_TIMEOUT": 300,
    "CACHE_KEY_PREFIX": "terradata_",
    "CACHE_REDIS_URL": URL_REDIS,
}
DATA_CACHE_CONFIG = CACHE_CONFIG
FILTER_STATE_CACHE_CONFIG = CACHE_CONFIG
EXPLORE_FORM_DATA_CACHE_CONFIG = CACHE_CONFIG

# --- Langue et fuseau ---------------------------------------------------------
BABEL_DEFAULT_LOCALE = "fr"
LANGUAGES = {
    "fr": {"flag": "fr", "name": "Français"},
    "en": {"flag": "us", "name": "English"},
}

# --- Fonctionnalités -----------------------------------------------------------
FEATURE_FLAGS = {
    # La règle RLS utilise `{{ current_username() }}` : nécessite le moteur de templates.
    "ENABLE_TEMPLATE_PROCESSING": True,
    "ROW_LEVEL_SECURITY": True,
    "DASHBOARD_RBAC": True,
    "ALERT_REPORTS": False,
}

# --- Sécurité : derrière Traefik, on fait confiance aux en-têtes X-Forwarded ---
ENABLE_PROXY_FIX = True
WTF_CSRF_ENABLED = True
TALISMAN_ENABLED = False  # pas de TLS en démo locale ; activé avec le profil `securite`

ROW_LIMIT = 50_000
SQLLAB_TIMEOUT = 120
