"""Analyse d'impact sans modèle : « si je change cette table, qui est touché ? » (ADR 0020).

Enchaîne trois outils MCP de façon déterministe, exactement comme l'assistant le
ferait sur la question posée en langage naturel :

    catalogue__lignage_aval -> superset__dashboards_utilisant -> acces__qui_voit

    python -m assistant.impact marts.dim_commune

Tourne dans le conteneur `mcp` ou `assistant` (réseau interne) ; appelé par
`scripts/afficher_impact.py` et `make demo-impact`.
"""

import argparse
import asyncio
import json
import os
import sys

from assistant import client_mcp


def decoder_reponse(texte: str) -> object:
    """Décode la réponse texte d'un outil MCP.

    FastMCP renvoie une liste comme autant de blocs JSON mis bout à bout par
    `appeler_outil` ; on les lit un par un et on reconstitue la liste.
    """
    decodeur = json.JSONDecoder()
    valeurs = []
    position = 0
    while position < len(texte):
        valeur, position = decodeur.raw_decode(texte, position)
        valeurs.append(valeur)
        while position < len(texte) and texte[position].isspace():
            position += 1
    if len(valeurs) == 1:
        return valeurs[0]
    return valeurs


async def appeler(mcp_url: str, serveur: str, outil: str, arguments: dict) -> object:
    """Appelle un outil MCP et décode sa réponse JSON ; lève RuntimeError sur « Erreur : »."""
    texte = await client_mcp.appeler_outil(mcp_url, serveur, outil, arguments)
    if texte.startswith("Erreur :"):
        raise RuntimeError(f"{serveur}__{outil} : {texte.removeprefix('Erreur :').strip()}")
    if texte == "(aucun résultat)":
        return []
    return decoder_reponse(texte)


def tables_finales(lignage: dict) -> list[str]:
    """Tables aval à vérifier dans Superset : la table elle-même et toutes celles qui en dépendent."""
    return [lignage["table"], *sorted({t["nom"] for t in lignage["tables"]})]


async def analyser(table: str, mcp_url: str) -> dict:
    """Construit le rapport d'impact complet pour une table.

    Returns:
        Dictionnaire {table, lignage, dashboards, acces} prêt à afficher.
    """
    lignage = await appeler(mcp_url, "catalogue", "lignage_aval", {"table": table})
    dashboards: dict[str, list[dict]] = {}
    for nom in tables_finales(lignage):
        trouves = await appeler(mcp_url, "superset", "dashboards_utilisant", {"table": nom})
        # Un seul dashboard arrive comme un dict isolé : on uniformise en liste
        if isinstance(trouves, dict):
            trouves = [trouves]
        if trouves:
            dashboards[nom] = trouves
    acces = {}
    for liste in dashboards.values():
        for dashboard in liste:
            cle = dashboard.get("slug") or dashboard["titre"]
            if cle not in acces:
                acces[cle] = await appeler(mcp_url, "acces", "qui_voit", {"dashboard": cle})
    return {"table": lignage["table"], "lignage": lignage, "dashboards": dashboards, "acces": acces}


def afficher(rapport: dict) -> None:
    """Affiche le rapport d'impact de façon lisible, du lignage aux personnes."""
    lignage = rapport["lignage"]
    print(f"\nImpact d'une modification de {rapport['table']}\n")
    print(f"1. Lignage aval (Marquez) : {len(lignage['tables'])} table(s), {len(lignage['jobs'])} job(s)")
    for t in lignage["tables"]:
        print(f"   niveau {t['profondeur']} : {t['nom']}")
    print(f"   {lignage['url']}")

    nb = sum(len(v) for v in rapport["dashboards"].values())
    print(f"\n2. Tableaux de bord Superset concernés : {nb}")
    for table, liste in rapport["dashboards"].items():
        for d in liste:
            print(f"   {d['titre']}  (via {table})  {d['url']}")

    print("\n3. Personnes à prévenir (Keycloak via Superset)")
    for acces in rapport["acces"].values():
        print(f"   {acces['dashboard']} : rôles {', '.join(acces['roles_superset'])}")
        for groupe, membres in acces["membres_par_groupe"].items():
            print(f"      groupe {groupe} : {', '.join(membres) or 'aucun membre'}")
        for regle in acces["regles_rls"]:
            print(f"      RLS « {regle['nom']} » sur {', '.join(regle['tables'])} : {regle['clause']}")
    if not rapport["acces"]:
        print("   aucun tableau de bord ne lit cette table : impact limité aux modèles dbt.")
    print()


def principal(argv: list[str] | None = None) -> int:
    """Point d'entrée : analyse la table donnée et affiche le rapport."""
    analyseur = argparse.ArgumentParser(description="Analyse d'impact d'une table via les serveurs MCP.")
    analyseur.add_argument("table", help="Table schema.table, ex. marts.dim_commune")
    analyseur.add_argument("--mcp-url", default=os.environ.get("MCP_URL", "http://mcp:8000"))
    analyseur.add_argument("--json", action="store_true", help="Sortie JSON brute")
    options = analyseur.parse_args(argv)
    try:
        rapport = asyncio.run(analyser(options.table, options.mcp_url))
    except (RuntimeError, ConnectionError, json.JSONDecodeError) as erreur:
        print(f"Échec de l'analyse d'impact : {erreur}", file=sys.stderr)
        return 1
    if options.json:
        print(json.dumps(rapport, ensure_ascii=False, indent=2))
    else:
        afficher(rapport)
    return 0


if __name__ == "__main__":
    sys.exit(principal())
