"""Provisionne dans Superset le dashboard décrit par `dashboard.json` d'une proposition (ADR 0019).

Réutilise les aides de `superset_provisionner.py` (métriques, graphiques, datasets).
Le rôle `Territoire` et la règle RLS existants ne sont jamais réécrits : on ajoute
seulement l'accès au nouveau dataset et une règle RLS propre au sujet.

Idempotent : chaque objet est recherché par son nom avant d'être créé ou mis à jour.
"""

from superset_client import ClientSuperset
from superset_provisionner import (
    CLAUSE_RLS,
    ROLE_TERRITOIRE,
    creer_dataset,
    graphique_courbe,
    graphique_tableau,
    graphique_total,
    metrique,
)


def construire_graphique(graphique: dict, id_dataset: int, id_dashboard: int) -> dict:
    """Traduit un graphique de la spécification en corps d'API Superset.

    Raises:
        ValueError: type de graphique inconnu (la spécification n'a pas été validée).
    """
    nom = graphique["nom"]
    mesure = graphique.get("mesure")
    if mesure is not None:
        mesure = metrique(mesure["colonne"], mesure["agregat"], mesure["libelle"])
    match graphique["type"]:
        case "total":
            return graphique_total(nom, id_dataset, id_dashboard, mesure, graphique.get("sous_titre", ""))
        case "courbe":
            return graphique_courbe(nom, id_dataset, id_dashboard, graphique["colonne_temps"], mesure)
        case "tableau":
            return graphique_tableau(
                nom, id_dataset, id_dashboard, graphique["colonnes"], graphique["tri"], graphique["limite"]
            )
    raise ValueError(f"type de graphique inconnu : {graphique['type']}")


def trouver_base_analytic(client: ClientSuperset) -> int:
    """Connexion `analytic` créée par `superset_provisionner.py`.

    Raises:
        RuntimeError: si Superset n'a jamais été provisionné (`make demo-rls`).
    """
    id_base = client.trouver("database", "database_name", "analytic")
    if id_base is None:
        raise RuntimeError("connexion Superset « analytic » introuvable : lancez d'abord `make demo-rls`")
    return id_base


def ajouter_dataset_au_role(client: ClientSuperset, nom_role: str, id_dataset: int) -> int:
    """Ajoute l'accès au dataset aux permissions actuelles du rôle (sans en retirer).

    Raises:
        RuntimeError: si le rôle n'existe pas encore.
    """
    id_role = client.trouver("security/roles", "name", nom_role)
    if id_role is None:
        raise RuntimeError(f"rôle Superset « {nom_role} » introuvable : lancez d'abord `make demo-rls`")
    actuelles = client.appeler("GET", f"/api/v1/security/roles/{id_role}/permissions/")["result"]
    ids = {p["id"] for p in actuelles}
    suffixe = f"(id:{id_dataset})"
    for permission in client.lister("security/permissions-resources", taille=2000):
        est_datasource = permission["permission"]["name"] == "datasource_access"
        if est_datasource and permission["view_menu"]["name"].endswith(suffixe):
            ids.add(permission["id"])
    client.appeler(
        "POST", f"/api/v1/security/roles/{id_role}/permissions", {"permission_view_menu_ids": sorted(ids)}
    )
    return id_role


def regle_rls_du_sujet(client: ClientSuperset, sujet: str, id_role: int, id_dataset: int) -> None:
    """Règle RLS dédiée au sujet : même clause que la règle générale, table du sujet seulement."""
    nom = f"Périmètre territorial — {sujet}"
    client.creer_ou_mettre_a_jour(
        "rowlevelsecurity",
        "name",
        nom,
        {
            "name": nom,
            "description": f"Généré par les agents de construction pour {sujet} (rls.perimetre_utilisateur).",
            "filter_type": "Regular",
            "roles": [id_role],
            "tables": [id_dataset],
            "clause": CLAUSE_RLS,
            "group_key": "territoire",
        },
    )


def provisionner_dashboard(client: ClientSuperset, sujet: str, spec: dict) -> str:
    """Crée dataset, dashboard, graphiques, puis rôle et RLS si la spécification le demande.

    Returns:
        Chemin relatif du dashboard dans Superset (`/superset/dashboard/<slug>/`).
    """
    id_base = trouver_base_analytic(client)
    print(f"Dataset {spec['dataset']['schema']}.{spec['dataset']['table']}")
    id_dataset = creer_dataset(client, id_base, spec["dataset"]["schema"], spec["dataset"]["table"])

    corps_dashboard = {"dashboard_title": spec["titre"], "slug": spec["slug"], "published": True}
    if spec.get("rls"):
        id_role = ajouter_dataset_au_role(client, spec.get("role") or ROLE_TERRITOIRE, id_dataset)
        regle_rls_du_sujet(client, sujet, id_role, id_dataset)
        corps_dashboard["roles"] = [id_role]
        print(f"Rôle {spec.get('role') or ROLE_TERRITOIRE} et règle RLS du sujet")

    print(f"Dashboard « {spec['titre']} »")
    id_dashboard = client.creer_ou_mettre_a_jour("dashboard", "slug", spec["slug"], corps_dashboard)
    for graphique in spec.get("graphiques", []):
        corps = construire_graphique(graphique, id_dataset, id_dashboard)
        client.creer_ou_mettre_a_jour("chart", "slice_name", corps["slice_name"], corps)
        print(f"  ~ {graphique['type']} : {graphique['nom']}")
    return f"/superset/dashboard/{spec['slug']}/"
