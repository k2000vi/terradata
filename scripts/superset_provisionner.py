"""Provisionne Superset par son API REST : connexion `analytic`, datasets, graphiques, dashboard.

Idempotent : chaque objet est recherché par son nom avant d'être créé, le script
peut donc être relancé sans doublon. Utilise uniquement la bibliothèque standard.

Exemple :
    python scripts/superset_provisionner.py
"""

import http.cookiejar
import json
import sys
import urllib.error
import urllib.parse
import urllib.request

from commun import lire_env

DELAI_SECONDES = 60


class ClientSuperset:
    """Client minimal de l'API Superset (jeton JWT + CSRF + cookie de session)."""

    def __init__(self, hote: str, utilisateur: str, mot_de_passe: str) -> None:
        self.hote = hote
        self.base = "http://127.0.0.1"
        bocal = http.cookiejar.CookieJar()
        self.ouvreur = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(bocal))
        self.entetes = {"Host": hote, "Content-Type": "application/json", "Referer": f"http://{hote}/"}

        jeton = self.appeler(
            "POST",
            "/api/v1/security/login",
            {"username": utilisateur, "password": mot_de_passe, "provider": "db"},
        )
        self.entetes["Authorization"] = f"Bearer {jeton['access_token']}"
        self.entetes["X-CSRFToken"] = self.appeler("GET", "/api/v1/security/csrf_token/")["result"]

    def appeler(self, methode: str, chemin: str, corps: dict | None = None) -> dict:
        """Envoie une requête JSON et retourne la réponse décodée.

        Raises:
            RuntimeError: avec le détail renvoyé par Superset en cas d'erreur HTTP.
        """
        donnees = json.dumps(corps).encode() if corps is not None else None
        requete = urllib.request.Request(
            self.base + chemin, data=donnees, method=methode, headers=self.entetes
        )
        try:
            with self.ouvreur.open(requete, timeout=DELAI_SECONDES) as reponse:
                return json.loads(reponse.read() or b"{}")
        except urllib.error.HTTPError as erreur:
            raise RuntimeError(
                f"Superset {methode} {chemin} a échoué ({erreur.code}) : {erreur.read().decode()}"
            ) from None

    def trouver(self, ressource: str, colonne: str, valeur: str) -> int | None:
        """Retourne l'id du premier objet dont `colonne` vaut `valeur`, ou None."""
        filtre = urllib.parse.quote(f"(filters:!((col:{colonne},opr:eq,value:'{valeur}')))")
        resultats = self.appeler("GET", f"/api/v1/{ressource}/?q={filtre}")["result"]
        return resultats[0]["id"] if resultats else None

    def creer_si_absent(self, ressource: str, colonne: str, valeur: str, corps: dict) -> int:
        """Crée l'objet s'il n'existe pas et retourne son id dans tous les cas."""
        identifiant = self.trouver(ressource, colonne, valeur)
        if identifiant is not None:
            print(f"  = {ressource} « {valeur} » existe déjà (id {identifiant})")
            return identifiant
        identifiant = self.appeler("POST", f"/api/v1/{ressource}/", corps)["id"]
        print(f"  + {ressource} « {valeur} » créé (id {identifiant})")
        return identifiant

    def creer_ou_mettre_a_jour(self, ressource: str, colonne: str, valeur: str, corps: dict) -> int:
        """Crée l'objet ou remplace sa définition s'il existe (utile pour les graphiques)."""
        identifiant = self.trouver(ressource, colonne, valeur)
        if identifiant is None:
            return self.creer_si_absent(ressource, colonne, valeur, corps)
        self.appeler("PUT", f"/api/v1/{ressource}/{identifiant}", corps)
        print(f"  ~ {ressource} « {valeur} » mis à jour (id {identifiant})")
        return identifiant


def metrique(colonne: str, agregat: str, libelle: str) -> dict:
    """Décrit une métrique Superset simple (agrégat sur une colonne)."""
    return {
        "expressionType": "SIMPLE",
        "column": {"column_name": colonne},
        "aggregate": agregat,
        "label": libelle,
    }


def definition_graphique(nom: str, id_dataset: int, id_dashboard: int, params: dict, requete: dict) -> dict:
    """Assemble le corps d'un graphique avec `params` (UI) et `query_context` (exécution).

    Superset stocke les deux : `params` pilote l'éditeur, `query_context` sert à
    l'endpoint `/data/` et aux caches. L'UI les génère ensemble ; par API il faut
    les fournir explicitement.
    """
    contexte = {
        "datasource": {"id": id_dataset, "type": "table"},
        "force": False,
        "queries": [requete],
        "form_data": {**params, "datasource": f"{id_dataset}__table"},
        "result_format": "json",
        "result_type": "full",
    }
    return {
        "slice_name": nom,
        "viz_type": params["viz_type"],
        "datasource_id": id_dataset,
        "datasource_type": "table",
        "dashboards": [id_dashboard],
        "params": json.dumps(params),
        "query_context": json.dumps(contexte),
    }


def provisionner(client: ClientSuperset, mdp_superset_ro: str) -> None:
    """Crée la connexion, deux datasets, deux graphiques et le dashboard de démonstration."""
    print("Connexion à la base analytic")
    id_base = client.creer_si_absent(
        "database",
        "database_name",
        "analytic",
        {
            "database_name": "analytic",
            "sqlalchemy_uri": f"postgresql+psycopg2://superset_ro:{mdp_superset_ro}@postgresql:5432/analytic",
            "expose_in_sqllab": True,
        },
    )

    print("Datasets")
    id_communes = client.creer_si_absent(
        "dataset", "table_name", "communes", {"database": id_base, "schema": "brut", "table_name": "communes"}
    )
    id_hydro = client.creer_si_absent(
        "dataset",
        "table_name",
        "hydrometrie_observations",
        {"database": id_base, "schema": "brut", "table_name": "hydrometrie_observations"},
    )

    print("Dashboard")
    id_dashboard = client.creer_si_absent(
        "dashboard",
        "slug",
        "territoire",
        {"dashboard_title": "Territoire — vue d'ensemble", "slug": "territoire", "published": True},
    )

    print("Graphiques")
    params_communes = {
        "viz_type": "table",
        "query_mode": "raw",
        "all_columns": ["nom", "code_insee", "population", "surface_ha"],
        "order_by_cols": ['["population", false]'],
        "row_limit": 20,
    }
    requete_communes = {
        "columns": ["nom", "code_insee", "population", "surface_ha"],
        "metrics": [],
        "orderby": [["population", False]],
        "row_limit": 20,
    }
    client.creer_ou_mettre_a_jour(
        "chart",
        "slice_name",
        "Communes les plus peuplées",
        definition_graphique(
            "Communes les plus peuplées", id_communes, id_dashboard, params_communes, requete_communes
        ),
    )

    debit = metrique("debit_moyen_ls", "AVG", "Débit moyen (l/s)")
    params_debit = {
        "viz_type": "echarts_timeseries_line",
        "x_axis": "date_obs",
        "time_grain_sqla": "P1D",
        "metrics": [debit],
        "groupby": [],
        "row_limit": 10000,
        "rich_tooltip": True,
    }
    requete_debit = {
        "columns": [
            {
                "columnType": "BASE_AXIS",
                "expressionType": "SQL",
                "label": "date_obs",
                "sqlExpression": "date_obs",
                "timeGrain": "P1D",
            }
        ],
        "metrics": [debit],
        "orderby": [[debit, True]],
        "row_limit": 10000,
        "extras": {"time_grain_sqla": "P1D"},
    }
    client.creer_ou_mettre_a_jour(
        "chart",
        "slice_name",
        "Débit moyen journalier des rivières",
        definition_graphique(
            "Débit moyen journalier des rivières", id_hydro, id_dashboard, params_debit, requete_debit
        ),
    )


def main() -> None:
    """Lit `.env`, se connecte en admin et provisionne les objets de démonstration."""
    env = lire_env()
    manquantes = [cle for cle in ("SUPERSET_ADMIN_MDP", "PG_MDP_SUPERSET_RO") if not env.get(cle)]
    if manquantes:
        print(f"Variables absentes du .env : {', '.join(manquantes)}")
        sys.exit(1)

    hote = f"superset.{env.get('DOMAINE', 'terradata.localhost')}"
    client = ClientSuperset(hote, env.get("SUPERSET_ADMIN_UTILISATEUR", "admin"), env["SUPERSET_ADMIN_MDP"])
    provisionner(client, env["PG_MDP_SUPERSET_RO"])
    print(f"\nDashboard : http://{hote}/superset/dashboard/territoire/\n")


if __name__ == "__main__":
    main()
