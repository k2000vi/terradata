"""Affiche les URL et identifiants de démonstration après `make demo-light`."""

from commun import lire_env, services_web, url_service


def main() -> None:
    """Imprime un tableau lisible des accès aux services web."""
    env = lire_env()
    print("\nterradata est démarré. Accès :\n")
    for service in services_web(env):
        ligne = f"  {service.nom.ljust(26)} {url_service(service, env)}"
        if service.identifiants:
            ligne += f"   identifiants : {service.identifiants}"
        print(ligne)
    print("\n  Les mots de passe sont dans le fichier .env (jamais versionné).\n")


if __name__ == "__main__":
    main()
