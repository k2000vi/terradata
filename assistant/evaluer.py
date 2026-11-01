"""Rejoue les agents de construction sur les sources de `evaluation/sources.yml` (ADR 0019).

Exécuté dans le conteneur `mcp` (`make construire-evaluer`). Pour chaque source :
construction avec modèle, puis sans modèle (référence déterministe), et comparaison
des fichiers produits. Écrit `resultats.json` à côté de `sources.yml`.

    python -m assistant.evaluer --sources /opt/evaluation/sources.yml [--sans-modele]
"""

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

import yaml

from assistant.construction.chef_de_projet import Demande, Rapport
from assistant.construire import executer_demande, resumer


def charger_sources(chemin: Path) -> list[dict]:
    """Lit la liste `sources:` du fichier YAML.

    Raises:
        ValueError: fichier sans clé `sources` ou entrée incomplète.
    """
    contenu = yaml.safe_load(chemin.read_text(encoding="utf-8")) or {}
    sources = contenu.get("sources")
    if not isinstance(sources, list) or not sources:
        raise ValueError(f"{chemin} : clé `sources` absente ou vide")
    for source in sources:
        manquantes = {"sujet", "url"} - set(source)
        if manquantes:
            raise ValueError(
                f"{chemin} : source incomplète {source} (manque {', '.join(sorted(manquantes))})"
            )
    return sources


def demande_depuis(source: dict) -> Demande:
    parametres = {str(c): str(v) for c, v in (source.get("parametres") or {}).items()}
    return Demande(source["sujet"], source["url"], source.get("description", ""), parametres)


async def evaluer_source(source: dict, mcp_url: str, sans_modele: bool) -> dict:
    """Construit la proposition et résume le résultat (durée, étapes, fichiers)."""
    debut = time.perf_counter()
    try:
        rapport: Rapport = await executer_demande(demande_depuis(source), mcp_url, sans_modele, True)
        resultat = resumer(rapport)
    except (ConnectionError, RuntimeError, ValueError) as erreur:
        resultat = {
            "sujet": source["sujet"],
            "ok": False,
            "erreur": str(erreur),
            "etapes": [],
            "fichiers": [],
        }
    resultat["duree_s"] = round(time.perf_counter() - debut, 1)
    resultat["sans_modele"] = sans_modele
    return resultat


def afficher(resultats: list[dict]) -> None:
    print(f"\n{'sujet':<26} {'mode':<12} {'état':<5} {'durée':>7}  étapes (essais)")
    for r in resultats:
        mode = "gabarits" if r["sans_modele"] else "agents"
        etat = "OK" if r["ok"] else "KO"
        etapes = ", ".join(f"{e['agent']}{'' if e['ok'] else '✗'}({e['essais']})" for e in r["etapes"])
        print(f"{r['sujet']:<26} {mode:<12} {etat:<5} {r['duree_s']:>6}s  {etapes or r.get('erreur', '')}")


def principal(argv: list[str] | None = None) -> int:
    analyseur = argparse.ArgumentParser(
        description="Évalue les agents de construction sur un jeu de sources."
    )
    analyseur.add_argument("--sources", default="/opt/evaluation/sources.yml")
    analyseur.add_argument("--sans-modele", action="store_true", help="Gabarits seuls (référence)")
    analyseur.add_argument("--mcp-url", default=os.environ.get("MCP_URL", "http://mcp:8000"))
    options = analyseur.parse_args(argv)

    chemin = Path(options.sources)
    try:
        sources = charger_sources(chemin)
    except (OSError, ValueError, yaml.YAMLError) as erreur:
        print(f"Échec : {erreur}", file=sys.stderr)
        return 1

    resultats = [asyncio.run(evaluer_source(s, options.mcp_url, options.sans_modele)) for s in sources]
    afficher(resultats)

    sortie = chemin.with_name("resultats.json")
    sortie.write_text(json.dumps(resultats, ensure_ascii=False, indent=2), encoding="utf-8")
    reussites = sum(r["ok"] for r in resultats)
    print(f"\n{reussites}/{len(resultats)} source(s) réussie(s) — détail : {sortie}")
    return 0 if reussites == len(resultats) else 2


if __name__ == "__main__":
    sys.exit(principal())
