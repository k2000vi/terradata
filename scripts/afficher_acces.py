"""Affiche les URL et identifiants de démonstration après `make demo-light` ou `make demo-stream`.

Exemple :
    python scripts/afficher_acces.py
    python scripts/afficher_acces.py --profils core streaming
    python scripts/afficher_acces.py --sso
"""

import argparse

from commun import COMPTES_DEMO, lire_env, services_web, url_service, url_service_simple


def afficher_sso(env: dict[str, str]) -> None:
    """Explique le fonctionnement du SSO et liste les comptes du realm Keycloak."""
    mdp = env.get("KEYCLOAK_DEMO_MDP", "<KEYCLOAK_DEMO_MDP>")
    print(
        "\nSSO Keycloak (realm « terradata ») :",
        url_service_simple("auth", env) + "/realms/terradata/account",
    )
    print("\n  Compte            Groupe            Accès")
    acces_admin = "tout : Prefect, Redpanda, Debezium, docs dbt, Superset (Admin)"
    print(f"  {'admin'.ljust(18)}{'administrateurs'.ljust(18)}{acces_admin}")
    for compte, (_, territoire) in COMPTES_DEMO.items():
        acces = f"Superset uniquement, données limitées à « {territoire} »"
        print(f"  {compte.ljust(18)}{'territoires'.ljust(18)}{acces}")
    print(f"\n  Mot de passe commun : {mdp}")
    print("  Les outils techniques sont protégés par oauth2-proxy (groupe administrateurs requis) ;")
    print("  Superset délègue sa connexion à Keycloak (OIDC) et mappe les groupes sur ses rôles.\n")


def main() -> None:
    """Imprime un tableau lisible des accès aux services web des profils demandés."""
    analyseur = argparse.ArgumentParser(description=__doc__)
    analyseur.add_argument("--profils", nargs="+", default=["core"], help="profils Compose démarrés")
    analyseur.add_argument("--sso", action="store_true", help="détaille les comptes SSO Keycloak")
    arguments = analyseur.parse_args()
    profils = tuple(arguments.profils)

    env = lire_env()
    if arguments.sso:
        afficher_sso(env)
        return
    print("\nterradata est démarré. Accès :\n")
    for service in services_web(env, profils):
        ligne = f"  {service.nom.ljust(28)} {url_service(service, env)}"
        if service.identifiants:
            ligne += f"   identifiants : {service.identifiants}"
        print(ligne)
    print("\n  Les mots de passe sont dans le fichier .env (jamais versionné).\n")


if __name__ == "__main__":
    main()
