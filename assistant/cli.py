"""Interface en ligne de commande de l'agent, sans interface web ni SSO.

    python -m assistant.cli "Quelles sont les 5 communes les plus peuplées ?"
    python -m assistant.cli --oui "Lance le déploiement transformation-dbt/demo"

Utilisée par `make demo-assistant` et pour déboguer les serveurs MCP.
"""

import argparse
import asyncio
import os
import sys
from typing import Any

from assistant import agent, client_mcp
from assistant.modele import ClientOllama


def analyser_arguments(argv: list[str] | None = None) -> argparse.Namespace:
    """Lit la question et les options de la ligne de commande."""
    analyseur = argparse.ArgumentParser(description="Pose une question à l'assistant terradata.")
    analyseur.add_argument("question", help="Question en langage naturel")
    analyseur.add_argument(
        "--oui", action="store_true", help="Confirme automatiquement les actions (lancement de flows)"
    )
    analyseur.add_argument("--mcp-url", default=os.environ.get("MCP_URL", "http://mcp:8000"))
    return analyseur.parse_args(argv)


async def executer_question(question: str, mcp_url: str, confirmer_tout: bool) -> str:
    """Lance la boucle d'agent sur une question et retourne la réponse."""
    outils = await client_mcp.lister_outils(mcp_url)
    modele = ClientOllama()

    async def executer(outil: client_mcp.Outil, arguments: dict[str, Any]) -> str:
        return await client_mcp.appeler_outil(mcp_url, outil.serveur, outil.nom, arguments)

    async def confirmer(outil: client_mcp.Outil, arguments: dict[str, Any]) -> bool:
        print(
            f"  ? action {agent.nom_complet(outil)} {agent.formater_arguments(arguments)} -> "
            f"{'confirmée (--oui)' if confirmer_tout else 'refusée (ajoutez --oui)'}"
        )
        return confirmer_tout

    async def tracer(evenement: agent.EvenementOutil) -> None:
        print(f"  > {agent.nom_complet(evenement.outil)} {agent.formater_arguments(evenement.arguments)}")
        print(f"    {agent.tronquer_resultat(evenement.resultat, 300)}")

    print(f"{len(outils)} outils MCP disponibles.")
    return await agent.repondre(
        [{"role": "user", "content": question}],
        outils,
        appeler_modele=modele.converser,
        executer=executer,
        confirmer=confirmer,
        observer=tracer,
        max_iterations=int(os.environ.get("ASSISTANT_MAX_ITERATIONS", "6")),
    )


def principal(argv: list[str] | None = None) -> int:
    """Point d'entrée : affiche la réponse ou l'erreur, retourne le code de sortie."""
    options = analyser_arguments(argv)
    try:
        reponse = asyncio.run(executer_question(options.question, options.mcp_url, options.oui))
    except (ConnectionError, RuntimeError) as erreur:
        print(f"Échec : {erreur}", file=sys.stderr)
        return 1
    print("\n" + reponse)
    return 0


if __name__ == "__main__":
    sys.exit(principal())
