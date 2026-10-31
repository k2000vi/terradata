"""Provisionne Superset par son API : connexion, datasets, dashboards, comptes de démo et RLS.

Deux dashboards sont créés :
- « Territoire — vue d'ensemble » (slug `territoire`) sur le schéma `brut`, réservé aux admins ;
- « Mon territoire » (slug `mon-territoire`) sur les marts dbt, visible par le rôle
  `Territoire` et filtré par la règle RLS `code_territoire IN (périmètre de l'utilisateur)`.

Idempotent : chaque objet est recherché par son nom avant d'être créé ou mis à jour.

Exemple :
    python scripts/superset_provisionner.py
"""

import json
import sys

from commun import lire_env
from superset_client import ClientSuperset

ROLE_TERRITOIRE = "Territoire"
COMPTES_DEMO = {
    "demo_perigueux": ("Démo", "Grand Périgueux"),
    "demo_bergerac": ("Démo", "Bergeracois"),
    "demo_sarlat": ("Démo", "Périgord Noir"),
}
CLAUSE_RLS = (
    "code_territoire IN (SELECT code_territoire FROM rls.perimetre_utilisateur "
    "WHERE utilisateur = '{{ current_username() }}')"
)


# --- Aides de construction ---------------------------------------------------------
def metrique(colonne: str, agregat: str, libelle: str) -> dict:
    """Décrit une métrique Superset simple (agrégat sur une colonne)."""
    return {
        "expressionType": "SIMPLE",
        "column": {"column_name": colonne},
        "aggregate": agregat,
        "label": libelle,
    }


def axe_temporel(colonne: str, grain: str = "P1D") -> dict:
    """Colonne d'axe X temporel telle que l'attend `query_context` pour les courbes."""
    return {
        "columnType": "BASE_AXIS",
        "expressionType": "SQL",
        "label": colonne,
        "sqlExpression": colonne,
        "timeGrain": grain,
    }


def definition_graphique(nom: str, id_dataset: int, id_dashboard: int, params: dict, requete: dict) -> dict:
    """Assemble le corps d'un graphique avec `params` (éditeur) et `query_context` (exécution).

    L'UI génère les deux ensemble ; par API il faut les fournir explicitement sinon
    l'endpoint `/data/` et les caches ne fonctionnent pas.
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


def graphique_tableau(
    nom: str, id_dataset: int, id_dashboard: int, colonnes: list[str], tri: str, limite: int
) -> dict:
    """Tableau brut trié décroissant sur `tri`."""
    params = {
        "viz_type": "table",
        "query_mode": "raw",
        "all_columns": colonnes,
        "order_by_cols": [json.dumps([tri, False])],
        "row_limit": limite,
    }
    requete = {"columns": colonnes, "metrics": [], "orderby": [[tri, False]], "row_limit": limite}
    return definition_graphique(nom, id_dataset, id_dashboard, params, requete)


def graphique_courbe(nom: str, id_dataset: int, id_dashboard: int, colonne_temps: str, mesure: dict) -> dict:
    """Courbe temporelle journalière d'une métrique."""
    params = {
        "viz_type": "echarts_timeseries_line",
        "x_axis": colonne_temps,
        "time_grain_sqla": "P1D",
        "metrics": [mesure],
        "groupby": [],
        "row_limit": 10000,
        "rich_tooltip": True,
    }
    requete = {
        "columns": [axe_temporel(colonne_temps)],
        "metrics": [mesure],
        "orderby": [[mesure, True]],
        "row_limit": 10000,
        "extras": {"time_grain_sqla": "P1D"},
    }
    return definition_graphique(nom, id_dataset, id_dashboard, params, requete)


def graphique_total(nom: str, id_dataset: int, id_dashboard: int, mesure: dict, sous_titre: str) -> dict:
    """Grand nombre (total d'une métrique)."""
    params = {
        "viz_type": "big_number_total",
        "metric": mesure,
        "subheader": sous_titre,
        "y_axis_format": ",d",
    }
    requete = {"columns": [], "metrics": [mesure], "row_limit": 1}
    return definition_graphique(nom, id_dataset, id_dashboard, params, requete)


# --- Étapes de provisionnement ---------------------------------------------------
def creer_base(client: ClientSuperset, mdp_superset_ro: str) -> int:
    """Connexion `analytic` en lecture seule (rôle PostgreSQL `superset_ro`)."""
    print("Connexion à la base analytic")
    return client.creer_si_absent(
        "database",
        "database_name",
        "analytic",
        {
            "database_name": "analytic",
            "sqlalchemy_uri": f"postgresql+psycopg2://superset_ro:{mdp_superset_ro}@postgresql:5432/analytic",
            "expose_in_sqllab": True,
        },
    )


def creer_dataset(client: ClientSuperset, id_base: int, schema: str, table: str) -> int:
    """Dataset physique sur une table existante (recherché par nom de table)."""
    return client.creer_si_absent(
        "dataset", "table_name", table, {"database": id_base, "schema": schema, "table_name": table}
    )


def dashboard_brut(client: ClientSuperset, id_base: int) -> None:
    """Dashboard admin sur le schéma `brut` : montre la donnée telle qu'ingérée."""
    print("Dashboard « Territoire — vue d'ensemble » (brut)")
    id_communes = creer_dataset(client, id_base, "brut", "communes")
    id_hydro = creer_dataset(client, id_base, "brut", "hydrometrie_observations")
    id_dashboard = client.creer_si_absent(
        "dashboard",
        "slug",
        "territoire",
        {"dashboard_title": "Territoire — vue d'ensemble", "slug": "territoire", "published": True},
    )
    client.creer_ou_mettre_a_jour(
        "chart",
        "slice_name",
        "Communes les plus peuplées",
        graphique_tableau(
            "Communes les plus peuplées",
            id_communes,
            id_dashboard,
            ["nom", "code_insee", "population", "surface_ha"],
            "population",
            20,
        ),
    )
    client.creer_ou_mettre_a_jour(
        "chart",
        "slice_name",
        "Débit moyen journalier des rivières",
        graphique_courbe(
            "Débit moyen journalier des rivières",
            id_hydro,
            id_dashboard,
            "date_obs",
            metrique("debit_moyen_ls", "AVG", "Débit moyen (l/s)"),
        ),
    )


def creer_role_territoire(client: ClientSuperset, ids_datasets: list[int]) -> int:
    """Rôle `Territoire` = permissions de Gamma + accès aux datasets des marts.

    Gamma est le rôle « lecteur » livré par Superset ; on en copie les permissions
    pour que nos utilisateurs puissent ouvrir les dashboards sans rien administrer.
    """
    print(f"Rôle {ROLE_TERRITOIRE}")
    id_gamma = client.trouver("security/roles", "name", "Gamma")
    if id_gamma is None:
        raise RuntimeError("Le rôle Gamma de Superset est introuvable : initialisation incomplète ?")
    id_role = client.creer_si_absent("security/roles", "name", ROLE_TERRITOIRE, {"name": ROLE_TERRITOIRE})

    permissions_gamma = client.appeler("GET", f"/api/v1/security/roles/{id_gamma}/permissions/")["result"]
    ids_permissions = {p["id"] for p in permissions_gamma}

    noms_datasets = {f"(id:{id_dataset})" for id_dataset in ids_datasets}
    for permission in client.lister("security/permissions-resources", taille=2000):
        est_datasource = permission["permission"]["name"] == "datasource_access"
        if est_datasource and any(permission["view_menu"]["name"].endswith(nom) for nom in noms_datasets):
            ids_permissions.add(permission["id"])

    client.appeler(
        "POST",
        f"/api/v1/security/roles/{id_role}/permissions",
        {"permission_view_menu_ids": sorted(ids_permissions)},
    )
    print(f"  ~ {len(ids_permissions)} permissions appliquées")
    return id_role


def creer_comptes_demo(client: ClientSuperset, id_role: int, mot_de_passe: str) -> None:
    """Trois comptes, un par territoire, rattachés au seul rôle `Territoire`."""
    print("Comptes de démonstration")
    for nom_utilisateur, (prenom, nom) in COMPTES_DEMO.items():
        client.creer_si_absent(
            "security/users",
            "username",
            nom_utilisateur,
            {
                "username": nom_utilisateur,
                "first_name": prenom,
                "last_name": nom,
                "email": f"{nom_utilisateur}@terradata.localhost",
                "active": True,
                "password": mot_de_passe,
                "roles": [id_role],
            },
        )


def creer_regle_rls(client: ClientSuperset, id_role: int, ids_datasets: list[int]) -> None:
    """Une seule règle RLS pour le rôle : le périmètre vient de la table dbt `rls.perimetre_utilisateur`."""
    print("Règle RLS")
    client.creer_ou_mettre_a_jour(
        "rowlevelsecurity",
        "name",
        "Périmètre territorial",
        {
            "name": "Périmètre territorial",
            "description": "Chaque utilisateur ne voit que ses territoires (rls.perimetre_utilisateur, dbt).",
            "filter_type": "Regular",
            "roles": [id_role],
            "tables": ids_datasets,
            "clause": CLAUSE_RLS,
            "group_key": "territoire",
        },
    )


def dashboard_mon_territoire(client: ClientSuperset, id_base: int, mdp_demo: str) -> None:
    """Dashboard RLS sur les marts dbt, rôle `Territoire`, trois comptes de démonstration."""
    print("Dashboard « Mon territoire » (marts dbt)")
    id_communes = creer_dataset(client, id_base, "marts", "dim_commune")
    id_adresses = creer_dataset(client, id_base, "marts", "fct_adresses_commune")
    id_debits = creer_dataset(client, id_base, "marts", "fct_debit_journalier")
    ids_datasets = [id_communes, id_adresses, id_debits]

    id_role = creer_role_territoire(client, ids_datasets)
    creer_comptes_demo(client, id_role, mdp_demo)
    creer_regle_rls(client, id_role, ids_datasets)

    id_dashboard = client.creer_ou_mettre_a_jour(
        "dashboard",
        "slug",
        "mon-territoire",
        {
            "dashboard_title": "Mon territoire",
            "slug": "mon-territoire",
            "published": True,
            "roles": [id_role],
        },
    )
    graphiques = [
        graphique_total(
            "Population du territoire",
            id_communes,
            id_dashboard,
            metrique("population", "SUM", "Population"),
            "habitants (communes rattachées)",
        ),
        graphique_total(
            "Adresses du territoire",
            id_adresses,
            id_dashboard,
            metrique("nb_adresses", "SUM", "Adresses"),
            "adresses BAN",
        ),
        graphique_tableau(
            "Communes du territoire",
            id_communes,
            id_dashboard,
            ["nom", "population", "densite_hab_km2", "distance_chef_lieu_km"],
            "population",
            25,
        ),
        graphique_courbe(
            "Débit moyen des rivières du territoire",
            id_debits,
            id_dashboard,
            "date_obs",
            metrique("debit_moyen_m3s", "AVG", "Débit moyen (m³/s)"),
        ),
    ]
    for graphique in graphiques:
        client.creer_ou_mettre_a_jour("chart", "slice_name", graphique["slice_name"], graphique)


def main() -> None:
    """Lit `.env`, se connecte en admin et provisionne les deux dashboards."""
    env = lire_env()
    obligatoires = ("SUPERSET_ADMIN_MDP", "PG_MDP_SUPERSET_RO", "SUPERSET_DEMO_MDP")
    manquantes = [cle for cle in obligatoires if not env.get(cle)]
    if manquantes:
        print(
            f"Variables absentes du .env : {', '.join(manquantes)} "
            "(ajoutez la clé depuis .env.example puis relancez `make secrets`)"
        )
        sys.exit(1)

    hote = f"superset.{env.get('DOMAINE', 'terradata.localhost')}"
    client = ClientSuperset(
        hote,
        env.get("SUPERSET_ADMIN_UTILISATEUR", "admin"),
        env["SUPERSET_ADMIN_MDP"],
        env.get("PORT_HTTP", "80"),
    )
    id_base = creer_base(client, env["PG_MDP_SUPERSET_RO"])
    dashboard_brut(client, id_base)
    dashboard_mon_territoire(client, id_base, env["SUPERSET_DEMO_MDP"])

    print(f"\nDashboards :\n  admin : http://{hote}/superset/dashboard/territoire/")
    print(
        f"  RLS   : http://{hote}/superset/dashboard/mon-territoire/  (comptes : {', '.join(COMPTES_DEMO)})\n"
    )


if __name__ == "__main__":
    main()
