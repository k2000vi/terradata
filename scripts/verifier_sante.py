"""Vérifie que chaque service web répond en HTTP à travers Traefik.

Retourne un code de sortie non nul si au moins un service est en échec, ce qui
permet d'utiliser le script dans la CI (`make sante`).
"""

import argparse
import http.client
import sys
import urllib.error
import urllib.request

from commun import lire_env, services_web, url_service

DELAI_SECONDES = 5


class SansRedirection(urllib.request.HTTPRedirectHandler):
    """Ne suit pas les redirections : une 302 vers le SSO est une réponse en soi."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D102 (signature imposée)
        return None


OUVREUR = urllib.request.build_opener(SansRedirection())


def est_redirection_sso(erreur: urllib.error.HTTPError) -> bool:
    """Vrai si la réponse renvoie vers oauth2-proxy ou Keycloak (service protégé)."""
    destination = erreur.headers.get("Location", "")
    return erreur.code in (301, 302, 303, 307) and ("/oauth2/" in destination or "/realms/" in destination)


def verifier_http(url: str, hote: str) -> tuple[bool, str]:
    """Interroge Traefik sur 127.0.0.1 avec l'en-tête Host attendu.

    On ne passe pas par le DNS : les navigateurs résolvent `*.localhost` tout
    seuls, mais pas toujours le résolveur système (Windows notamment).
    Une redirection vers le SSO compte comme un succès : le service répond et
    il est protégé.

    Args:
        url: Adresse publique du service (sert à construire le chemin et l'affichage).
        hote: Valeur de l'en-tête Host, par exemple `prefect.terradata.localhost`.

    Returns:
        Couple (succès, détail lisible).
    """
    url_locale = url.replace(f"//{hote}", "//127.0.0.1", 1)
    requete = urllib.request.Request(url_locale, headers={"Host": hote})
    try:
        with OUVREUR.open(requete, timeout=DELAI_SECONDES) as reponse:
            return True, f"HTTP {reponse.status}"
    except urllib.error.HTTPError as erreur:
        if est_redirection_sso(erreur):
            return True, f"HTTP {erreur.code}, protégé par le SSO"
        return False, f"HTTP {erreur.code}"
    except urllib.error.URLError as erreur:
        return False, f"injoignable ({erreur.reason})"
    except http.client.HTTPException as erreur:
        return False, f"réponse invalide ({erreur.__class__.__name__})"
    except TimeoutError:
        return False, f"pas de réponse en {DELAI_SECONDES}s"


def profils_demandes() -> tuple[str, ...]:
    """Lit les profils passés en argument (`--profils core streaming`), défaut `core`."""
    analyseur = argparse.ArgumentParser(description=__doc__)
    analyseur.add_argument("--profils", nargs="+", default=["core"], help="profils Compose démarrés")
    return tuple(analyseur.parse_args().profils)


def main() -> None:
    """Teste tous les services et affiche un bilan ; code 1 si un service échoue."""
    env = lire_env()
    domaine = env.get("DOMAINE", "terradata.localhost")
    echecs = 0
    print("\nVérification de santé terradata :\n")
    for service in services_web(env, profils_demandes()):
        url = url_service(service, env) + service.chemin_sante
        succes, detail = verifier_http(url, f"{service.sous_domaine}.{domaine}")
        etat = "OK " if succes else "KO "
        echecs += 0 if succes else 1
        print(f"  [{etat}] {service.nom.ljust(26)} {url}  ({detail})")
    print()
    if echecs:
        print(f"{echecs} service(s) en échec.")
        sys.exit(1)
    print("Tous les services répondent.")


if __name__ == "__main__":
    main()
