"""Affiche une proposition d'agents pour relecture humaine avant application (ADR 0019).

Montre le rapport du chef de projet, la destination de chaque fichier dans le dépôt
(et s'il écraserait un fichier existant), le code produit et le dashboard prévu.
Ne modifie rien.

Exemple :
    python scripts/construire_revoir.py piezometrie_stations
    python scripts/construire_revoir.py            # liste les propositions disponibles
"""

import json
import sys

from construire_commun import (
    FICHIER_CONTRAT,
    FICHIER_RAPPORT,
    dossier_proposition,
    lire_dashboard,
    lire_deploiement,
    lister_sujets,
    livrables,
)

LARGEUR = 88


def titre(texte: str) -> None:
    print(f"\n{'=' * LARGEUR}\n{texte}\n{'=' * LARGEUR}")


def afficher_fichier(chemin, etiquette: str) -> None:
    print(
        f"\n--- {etiquette} ({chemin.name}) {'-' * max(0, LARGEUR - len(etiquette) - len(chemin.name) - 8)}"
    )
    print(chemin.read_text(encoding="utf-8").rstrip())


def afficher_dashboard(sujet: str) -> None:
    """Résumé lisible de `dashboard.json` (le JSON complet reste dans la proposition)."""
    try:
        spec = lire_dashboard(sujet)
    except FileNotFoundError as erreur:
        print(f"\nDashboard : {erreur}")
        return
    print(f"\n--- Dashboard Superset « {spec['titre']} » (slug {spec['slug']}) ---")
    print(f"  dataset : {spec['dataset']['schema']}.{spec['dataset']['table']}")
    for graphique in spec.get("graphiques", []):
        detail = json.dumps(graphique.get("mesure") or graphique.get("colonnes"), ensure_ascii=False)
        print(f"  - [{graphique['type']}] {graphique['nom']} : {detail}")
    rls = f"oui, rôle {spec.get('role')} (code_territoire)" if spec.get("rls") else "non"
    print(f"  RLS : {rls}")


def revoir(sujet: str) -> None:
    dossier = dossier_proposition(sujet)
    titre(f"Proposition « {sujet} » — {dossier}")

    rapport = dossier / FICHIER_RAPPORT
    if rapport.is_file():
        print(rapport.read_text(encoding="utf-8").rstrip())
    else:
        print("(pas de RAPPORT.md : construction interrompue ?)")

    titre("Fichiers et destinations dans le dépôt")
    cibles = livrables(sujet)
    for cible in cibles:
        etat = "ÉCRASE un fichier existant" if cible.existe_deja else "nouveau"
        print(f"  {cible.source.name:<36} -> {cible.destination.relative_to(dossier.parents[1])}  [{etat}]")
    print(f"  {'deploiement.yml':<36} -> flows/prefect.yaml (entrée ajoutée)")
    print(f"  {'dashboard.json':<36} -> Superset (API, rôle et RLS si présents)")

    titre("Contenu")
    afficher_fichier(dossier / FICHIER_CONTRAT, "Contrat de données")
    for cible in cibles:
        afficher_fichier(cible.source, "Code")
    print("\n--- Déploiement Prefect (deploiement.yml) ---")
    try:
        print(lire_deploiement(sujet))
    except FileNotFoundError as erreur:
        print(erreur)
    afficher_dashboard(sujet)

    print(
        f"\nPour appliquer : make construire-appliquer SUJET={sujet}\n"
        f"Pour rejeter   : make construire-rejeter SUJET={sujet}"
    )


def main() -> None:
    if len(sys.argv) < 2:
        sujets = lister_sujets()
        print("Propositions disponibles : " + (", ".join(sujets) if sujets else "aucune"))
        print("Usage : python scripts/construire_revoir.py <sujet>")
        return
    try:
        revoir(sys.argv[1])
    except (FileNotFoundError, ValueError) as erreur:
        print(f"Erreur : {erreur}")
        sys.exit(1)


if __name__ == "__main__":
    main()
