"""Affiche les URL et identifiants de démonstration après `make demo-light` ou `make demo-stream`.

Exemple :
    python scripts/afficher_acces.py
    python scripts/afficher_acces.py --profils core streaming
"""

import argparse

from commun import lire_env, services_web, url_service


def main() -> None:
    """Imprime un tableau lisible des accès aux services web des profils demandés."""
    analyseur = argparse.ArgumentParser(description=__doc__)
    analyseur.add_argument("--profils", nargs="+", default=["core"], help="profils Compose démarrés")
    profils = tuple(analyseur.parse_args().profils)

    env = lire_env()
    print("\nterradata est démarré. Accès :\n")
    for service in services_web(env, profils):
        ligne = f"  {service.nom.ljust(28)} {url_service(service, env)}"
        if service.identifiants:
            ligne += f"   identifiants : {service.identifiants}"
        print(ligne)
    print("\n  Les mots de passe sont dans le fichier .env (jamais versionné).\n")


if __name__ == "__main__":
    main()
