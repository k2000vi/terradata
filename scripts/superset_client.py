"""Client minimal de l'API REST Superset (stdlib uniquement).

Gère l'authentification (JWT + CSRF + cookie de session) et offre des méthodes
idempotentes « trouver / créer si absent / créer ou mettre à jour » utilisées par
`superset_provisionner.py`.
"""

import http.cookiejar
import json
import urllib.error
import urllib.parse
import urllib.request

DELAI_SECONDES = 60


class ClientSuperset:
    """Client de l'API Superset, authentifié dès la construction.

    Les requêtes ciblent 127.0.0.1 avec l'en-tête `Host` du sous-domaine Superset :
    cela fonctionne même quand le résolveur du poste ignore `*.localhost`.
    """

    def __init__(self, hote: str, utilisateur: str, mot_de_passe: str, port: str = "80") -> None:
        self.hote = hote
        self.base = "http://127.0.0.1" + ("" if port == "80" else f":{port}")
        bocal = http.cookiejar.CookieJar()
        self.ouvreur = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(bocal))
        self.entetes = {"Host": hote, "Content-Type": "application/json", "Referer": f"http://{hote}/"}

        jeton = self.appeler(
            "POST",
            "/api/v1/security/login",
            {"username": utilisateur, "password": mot_de_passe, "provider": "db"},
        )
        self.entetes["Authorization"] = "Bearer " + jeton["access_token"]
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

    def lister(
        self, ressource: str, filtres: list[tuple[str, str, str]] | None = None, taille: int = 100
    ) -> list[dict]:
        """Liste des objets d'une ressource, filtrés au format rison de Superset.

        Superset plafonne chaque page à 100 objets : au-delà, on enchaîne les pages.

        Args:
            ressource: Chemin API (ex. "dataset", "security/roles").
            filtres: Triplets (colonne, opérateur, valeur), ex. [("table_name", "eq", "communes")].
            taille: Nombre maximum d'objets retournés.
        """
        clause_filtres = ""
        if filtres:
            clauses = ",".join(f"(col:{col},opr:{opr},value:'{val}')" for col, opr, val in filtres)
            clause_filtres = f",filters:!({clauses})"

        resultats: list[dict] = []
        page = 0
        while len(resultats) < taille:
            taille_page = min(100, taille - len(resultats))
            requete = urllib.parse.quote(f"(page:{page},page_size:{taille_page}{clause_filtres})")
            lot = self.appeler("GET", f"/api/v1/{ressource}/?q={requete}")["result"]
            resultats.extend(lot)
            if len(lot) < taille_page:
                break
            page += 1
        return resultats

    def trouver(self, ressource: str, colonne: str, valeur: str) -> int | None:
        """Retourne l'id du premier objet dont `colonne` vaut `valeur`, ou None."""
        resultats = self.lister(ressource, [(colonne, "eq", valeur)], taille=1)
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
        """Crée l'objet ou remplace sa définition s'il existe (graphiques, règles RLS, dashboards)."""
        identifiant = self.trouver(ressource, colonne, valeur)
        if identifiant is None:
            return self.creer_si_absent(ressource, colonne, valeur, corps)
        self.appeler("PUT", f"/api/v1/{ressource}/{identifiant}", corps)
        print(f"  ~ {ressource} « {valeur} » mis à jour (id {identifiant})")
        return identifiant
