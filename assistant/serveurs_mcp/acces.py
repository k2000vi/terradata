"""Serveur MCP accès : qui est dans quel groupe, qui voit quel tableau de bord.

Lecture seule sur l'API d'administration Keycloak (compte de service
`assistant-lecture`, rôle `view-users` uniquement) et sur Superset. Seuls le
login et les groupes sont exposés : ni e-mail, ni nom complet, ni identifiants.
`qui_voit` croise trois sources : rôles Superset du tableau de bord, correspondance
groupes Keycloak → rôles Superset (la même que `AUTH_ROLES_MAPPING`), règles RLS.
"""

import os

from mcp.server.fastmcp.exceptions import ToolError

from assistant.serveurs_mcp import superset
from assistant.serveurs_mcp.commun import (
    LECTURE_SEULE,
    creer_serveur,
    jeton_assistant_lecture,
    lire_json,
    tronquer,
    url_keycloak,
    url_publique,
)

serveur = creer_serveur(
    "acces",
    "Droits d'accès : groupes d'un utilisateur, membres d'un groupe, qui peut voir un tableau de bord.",
)

REALM = "terradata"
MEMBRES_MAX = 100
ROLE_ADMIN = "Admin"


def correspondance_groupes_roles() -> dict[str, str]:
    """Groupe Keycloak → rôle Superset, via `ASSISTANT_ROLES_GROUPES` (ex. administrateurs=Admin)."""
    brut = os.environ.get("ASSISTANT_ROLES_GROUPES", "administrateurs=Admin,territoires=Territoire")
    paires = (p.partition("=") for p in brut.split(",") if "=" in p)
    return {groupe.strip(): role.strip() for groupe, _, role in paires}


def groupes_pour_role(role: str) -> list[str]:
    """Groupes Keycloak dont les membres reçoivent ce rôle Superset."""
    return [groupe for groupe, r in correspondance_groupes_roles().items() if r == role]


async def lire_admin(chemin: str, parametres: dict | None = None) -> object:
    """`GET` authentifié sur l'API d'administration du realm."""
    entetes = {"Authorization": f"Bearer {await jeton_assistant_lecture()}"}
    return await lire_json("Keycloak", f"{url_keycloak()}/admin/realms/{REALM}{chemin}", parametres, entetes)


def valider_identifiant(valeur: str, quoi: str) -> str:
    """Refuse les identifiants vides ou exotiques (défense en profondeur, l'API est paramétrée)."""
    valeur = valeur.strip()
    if not valeur or len(valeur) > 100:
        raise ToolError(f"{quoi} vide ou trop long")
    return valeur


async def trouver_groupe(nom: str) -> dict:
    """Retrouve un groupe du realm par son nom exact (insensible à la casse)."""
    groupes = await lire_admin("/groups", {"search": nom, "max": 20})
    for groupe in groupes:
        if groupe["name"].lower() == nom.lower():
            return groupe
    noms = ", ".join(g["name"] for g in groupes) or "aucun"
    raise ToolError(f"Groupe « {nom} » introuvable ; groupes proches : {noms}")


async def membres(groupe: dict) -> list[str]:
    """Logins des membres d'un groupe (jamais e-mail ni nom)."""
    utilisateurs = await lire_admin(
        f"/groups/{groupe['id']}/members", {"max": MEMBRES_MAX, "briefRepresentation": "true"}
    )
    return sorted(u["username"] for u in utilisateurs if u.get("enabled", True))


def resumer_regle_rls(regle: dict) -> dict:
    """Garde l'essentiel d'une règle de sécurité au niveau ligne Superset."""
    return {
        "nom": regle.get("name"),
        "type": regle.get("filter_type"),
        "roles": [r.get("name") for r in regle.get("roles", [])],
        "tables": [t.get("table_name") for t in regle.get("tables", [])],
        "clause": tronquer(regle.get("clause") or "", 200),
    }


def croiser_acces(
    dashboard: dict, jeux: list[dict], regles: list[dict], membres_par_groupe: dict[str, list[str]]
) -> dict:
    """Assemble la réponse de `qui_voit` à partir des données Superset et Keycloak.

    Args:
        dashboard: Détail Superset (`roles`, `dashboard_title`, `slug`).
        jeux: Jeux de données du tableau de bord (`table_name`).
        regles: Toutes les règles RLS de Superset.
        membres_par_groupe: Logins par groupe Keycloak concerné.
    """
    tables = {j.get("table_name") for j in jeux}
    roles_dashboard = [r["name"] for r in dashboard.get("roles", [])]
    regles_concernees = [
        resumer_regle_rls(r)
        for r in regles
        if tables.intersection(t.get("table_name") for t in r.get("tables", []))
    ]
    roles = set(roles_dashboard) | {role for r in regles_concernees for role in r["roles"]} | {ROLE_ADMIN}
    groupes = {role: groupes_pour_role(role) for role in sorted(roles)}
    return {
        "dashboard": dashboard.get("dashboard_title"),
        "slug": dashboard.get("slug"),
        "tables": sorted(t for t in tables if t),
        "roles_superset": sorted(roles),
        "acces_restreint_aux_roles": bool(roles_dashboard),
        "groupes_keycloak_par_role": groupes,
        "membres_par_groupe": membres_par_groupe,
        "regles_rls": regles_concernees,
        "lecture": (
            f"Le rôle {ROLE_ADMIN} voit toutes les lignes ; les autres rôles ne voient que les lignes "
            "autorisées par les règles RLS listées (filtre par territoire)."
        ),
    }


@serveur.tool(annotations=LECTURE_SEULE)
async def groupes_utilisateur(login: str) -> dict:
    """Groupes Keycloak d'un utilisateur et rôle Superset qui en découle.

    Args:
        login: Identifiant de connexion, ex. demo_perigueux.
    """
    login = valider_identifiant(login, "Login")
    utilisateurs = await lire_admin(
        "/users", {"username": login, "exact": "true", "briefRepresentation": "true"}
    )
    if not utilisateurs:
        raise ToolError(f"Utilisateur « {login} » inconnu du realm {REALM}")
    utilisateur = utilisateurs[0]
    groupes = await lire_admin(f"/users/{utilisateur['id']}/groups", {"briefRepresentation": "true"})
    noms = sorted(g["name"] for g in groupes)
    roles = correspondance_groupes_roles()
    return {
        "login": utilisateur["username"],
        "actif": utilisateur.get("enabled", True),
        "groupes": noms,
        "roles_superset": sorted({roles[g] for g in noms if g in roles}),
    }


@serveur.tool(annotations=LECTURE_SEULE)
async def membres_groupe(groupe: str) -> dict:
    """Logins des membres d'un groupe Keycloak.

    Args:
        groupe: Nom du groupe, ex. territoires ou administrateurs.
    """
    groupe = valider_identifiant(groupe, "Groupe")
    detail = await trouver_groupe(groupe)
    logins = await membres(detail)
    return {
        "groupe": detail["name"],
        "nombre": len(logins),
        "membres": logins,
        "role_superset": correspondance_groupes_roles().get(detail["name"]),
    }


@serveur.tool(annotations=LECTURE_SEULE)
async def qui_voit(dashboard: str) -> dict:
    """Qui peut ouvrir un tableau de bord Superset et avec quel filtre RLS.

    Args:
        dashboard: Slug ou titre, ex. mon-territoire.
    """
    dashboard = valider_identifiant(dashboard, "Tableau de bord")
    liste = await superset.lire("dashboard/", "(page_size:100,columns:!(id,slug,dashboard_title))")
    cible = next(
        (
            d
            for d in liste.get("result", [])
            if dashboard.lower() in {(d.get("slug") or "").lower(), (d.get("dashboard_title") or "").lower()}
        ),
        None,
    )
    if cible is None:
        titres = ", ".join(d.get("slug") or d.get("dashboard_title", "?") for d in liste.get("result", []))
        raise ToolError(f"Tableau de bord « {dashboard} » introuvable ; disponibles : {titres or 'aucun'}")
    detail = (await superset.lire(f"dashboard/{cible['id']}")).get("result", {})
    jeux = (await superset.lire(f"dashboard/{cible['id']}/datasets")).get("result", [])
    regles = (await superset.lire("rowlevelsecurity/", "(page_size:100)")).get("result", [])

    roles = {r["name"] for r in detail.get("roles", [])} | {ROLE_ADMIN}
    tables = {j.get("table_name") for j in jeux}
    for regle in regles:
        if tables.intersection(t.get("table_name") for t in regle.get("tables", [])):
            roles.update(r.get("name") for r in regle.get("roles", []))
    membres_par_groupe: dict[str, list[str]] = {}
    for role in roles:
        for groupe in groupes_pour_role(role):
            try:
                membres_par_groupe[groupe] = await membres(await trouver_groupe(groupe))
            except ToolError as erreur:
                membres_par_groupe[groupe] = [f"(Keycloak : {erreur})"]
    reponse = croiser_acces(detail, jeux, regles, membres_par_groupe)
    reponse["url"] = url_publique("superset") + f"/superset/dashboard/{cible.get('slug') or cible['id']}/"
    return reponse
