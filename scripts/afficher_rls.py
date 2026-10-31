"""Affiche les comptes de démonstration de la sécurité au niveau ligne (RLS) de Superset.

Le dashboard « Mon territoire » est le même pour tous ; seules les données changent,
selon la table `rls.perimetre_utilisateur` construite par dbt.
"""

from commun import lire_env
from superset_provisionner import COMPTES_DEMO


def main() -> None:
    """Imprime l'URL du dashboard RLS et les identifiants des trois territoires."""
    env = lire_env()
    domaine = env.get("DOMAINE", "terradata.localhost")
    port = env.get("PORT_HTTP", "80")
    url = f"http://superset.{domaine}{'' if port == '80' else ':' + port}/superset/dashboard/mon-territoire/"
    mot_de_passe = env.get("SUPERSET_DEMO_MDP", "(SUPERSET_DEMO_MDP absent du .env)")

    print("\nDémonstration RLS — un dashboard, trois territoires\n")
    print(f"  Dashboard : {url}\n")
    for utilisateur, (_, territoire) in COMPTES_DEMO.items():
        print(f"  {utilisateur.ljust(16)} {territoire.ljust(18)} mot de passe : {mot_de_passe}")
    print(
        "\n  Connectez-vous successivement avec chaque compte : population, communes et débits\n"
        "  changent, sans dupliquer ni le dashboard ni les données.\n"
        "  Le périmètre vient de dbt (seed perimetres_utilisateurs -> rls.perimetre_utilisateur).\n"
    )


if __name__ == "__main__":
    main()
