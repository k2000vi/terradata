"""Affiche les comptes de démonstration de la sécurité au niveau ligne (RLS) de Superset.

Le dashboard « Mon territoire » est le même pour tous ; seules les données changent,
selon la table `rls.perimetre_utilisateur` construite par dbt. Les comptes sont
ceux du realm Keycloak `terradata` : la connexion passe par le SSO.
"""

from commun import COMPTES_DEMO, lire_env, url_service_simple


def main() -> None:
    """Imprime l'URL du dashboard RLS et les identifiants des trois territoires."""
    env = lire_env()
    url = url_service_simple("superset", env) + "/superset/dashboard/mon-territoire/"
    mot_de_passe = env.get("KEYCLOAK_DEMO_MDP", "(KEYCLOAK_DEMO_MDP absent du .env)")

    print("\nDémonstration RLS — un dashboard, trois territoires\n")
    print(f"  Dashboard : {url}\n")
    for utilisateur, (_, territoire) in COMPTES_DEMO.items():
        print(f"  {utilisateur.ljust(16)} {territoire.ljust(18)} mot de passe : {mot_de_passe}")
    print(
        "\n  Connectez-vous successivement avec chaque compte (bouton « Keycloak ») :\n"
        "  population, communes et débits changent, sans dupliquer ni le dashboard ni les données.\n"
        "  Le périmètre vient de dbt (seed perimetres_utilisateurs -> rls.perimetre_utilisateur),\n"
        f"  l'identité de Keycloak ({url_service_simple('auth', env)}), le rôle Superset du groupe.\n"
        "  Pensez à vous déconnecter de Keycloak entre deux comptes (menu utilisateur > Déconnexion).\n"
    )


if __name__ == "__main__":
    main()
