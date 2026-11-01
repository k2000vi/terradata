"""Ligne de commande des agents de construction.

    python -m assistant.construire --sujet piezometrie \\
        --url https://hubeau.eaufrance.fr/api/v1/niveaux_nappes/stations \\
        --param code_departement=24 --description "Stations de mesure des nappes"
    python -m assistant.construire --sujet irve --url https://… --sans-modele

Écrit `propositions/<sujet>/` et `RAPPORT.md` ; n'exécute rien sur la plateforme.
Utilisée par `make construire` et `make construire-evaluer`.
"""

import argparse
import asyncio
import json
import os
import sys
from typing import Any

from assistant import agent, client_mcp
from assistant.construction.agents import Agent
from assistant.construction.chef_de_projet import Demande, Rapport, construire
from assistant.modele import ClientOllama


def analyser_arguments(argv: list[str] | None = None) -> argparse.Namespace:
    analyseur = argparse.ArgumentParser(description="Propose un pipeline complet pour une source open data.")
    analyseur.add_argument("--sujet", required=True, help="Identifiant snake_case (nom de la table brut)")
    analyseur.add_argument("--url", required=True, help="URL publique de la source")
    analyseur.add_argument("--description", default="", help="Intention en une phrase")
    analyseur.add_argument(
        "--param", action="append", default=[], metavar="CLE=VALEUR", help="Paramètre d'API"
    )
    analyseur.add_argument(
        "--sans-modele", action="store_true", help="Gabarits seuls, sans modèle de langage"
    )
    analyseur.add_argument("--json", action="store_true", help="Sortie JSON (évaluation)")
    analyseur.add_argument("--mcp-url", default=os.environ.get("MCP_URL", "http://mcp:8000"))
    return analyseur.parse_args(argv)


def lire_parametres(paires: list[str]) -> dict[str, str]:
    parametres = {}
    for paire in paires:
        if "=" not in paire:
            raise ValueError(f"paramètre invalide « {paire} » : attendu CLE=VALEUR")
        cle, valeur = paire.split("=", 1)
        parametres[cle.strip()] = valeur.strip()
    return parametres


def analyser_commande(texte: str) -> Demande:
    """Lit la commande de discussion `/construire <sujet> <url> [cle=valeur…] [description libre]`.

    Les mots contenant `=` sont des paramètres d'API ; le reste forme la description.

    Raises:
        ValueError: sujet ou URL manquants, ou URL qui n'est pas en http(s).
    """
    mots = texte.split()
    if mots and mots[0].lower() == "/construire":
        mots = mots[1:]
    if len(mots) < 2 or not mots[1].startswith(("http://", "https://")):
        raise ValueError(
            "usage : /construire <sujet_snake_case> <https://url-de-la-source> [cle=valeur …] [description]"
        )
    sujet, url, *reste = mots
    parametres = lire_parametres([m for m in reste if "=" in m])
    description = " ".join(m for m in reste if "=" not in m)
    return Demande(sujet, url, description, parametres)


def fabrique_modele(definition: Agent):
    """Un client Ollama par agent, avec le modèle choisi par sa variable d'environnement."""
    return ClientOllama(modele=definition.modele()).converser


async def executer_demande(demande: Demande, mcp_url: str, sans_modele: bool, silencieux: bool) -> Rapport:
    outils = await client_mcp.lister_outils(mcp_url, ("construction",))

    async def executer(outil: client_mcp.Outil, arguments: dict[str, Any]) -> str:
        return await client_mcp.appeler_outil(mcp_url, outil.serveur, outil.nom, arguments)

    async def tracer(evenement: agent.EvenementOutil) -> None:
        if not silencieux:
            arguments = agent.formater_arguments(evenement.arguments)[:160]
            print(f"  > {agent.nom_complet(evenement.outil)} {arguments}")
            print(f"    {agent.tronquer_resultat(evenement.resultat, 240)}")

    return await construire(
        demande,
        outils,
        executer,
        fabrique_modele,
        observer=tracer,
        sans_modele=sans_modele,
        max_iterations=int(os.environ.get("CONSTRUIRE_MAX_ITERATIONS", "8")),
    )


def resumer(rapport: Rapport) -> dict:
    return {
        "sujet": rapport.demande.sujet,
        "ok": rapport.ok,
        "sans_modele": rapport.sans_modele,
        "etapes": [
            {"agent": e.agent, "ok": e.ok, "essais": e.essais, "duree_s": e.duree_s, "erreurs": e.erreurs}
            for e in rapport.etapes
        ],
        "fichiers": rapport.fichiers,
    }


def principal(argv: list[str] | None = None) -> int:
    options = analyser_arguments(argv)
    try:
        demande = Demande(options.sujet, options.url, options.description, lire_parametres(options.param))
        rapport = asyncio.run(executer_demande(demande, options.mcp_url, options.sans_modele, options.json))
    except (ConnectionError, RuntimeError, ValueError) as erreur:
        print(f"Échec : {erreur}", file=sys.stderr)
        return 1

    if options.json:
        print(json.dumps(resumer(rapport), ensure_ascii=False))
    else:
        for etape in rapport.etapes:
            etat = "OK " if etape.ok else "KO "
            print(
                f"{etat} {etape.agent:<13} {etape.essais} essai(s), {etape.duree_s} s  {etape.resume[:120]}"
            )
            for erreur in etape.erreurs:
                print(f"     - {erreur}")
        print(
            f"\nProposition : propositions/{demande.sujet}/ "
            f"({len(rapport.fichiers)} fichiers), voir RAPPORT.md"
        )
    return 0 if rapport.ok else 2


if __name__ == "__main__":
    sys.exit(principal())
