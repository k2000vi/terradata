"""Applique une proposition d'agents dans le dépôt, puis l'exécute de bout en bout (ADR 0019).

Étapes (chacune peut être sautée par une option) :
1. branche git `agent/<sujet>` ;
2. copie des fichiers (flow Prefect, modèles dbt, schema) aux bons endroits et ajout
   du déploiement dans `flows/prefect.yaml` — refus d'écraser sauf `--forcer` ;
3. ré-enregistrement des déploiements puis exécution du flow d'ingestion et de dbt
   dans le worker Prefect ;
4. provisionnement du dashboard Superset (dataset, graphiques, rôle et RLS).

Rien n'est commité : l'humain relit `git diff` et commite lui-même.

Exemple :
    python scripts/construire_appliquer.py piezometrie_stations
    python scripts/construire_appliquer.py piezometrie_stations --sans-executer --sans-git
"""

import argparse
import shutil
import subprocess
import sys

from commun import RACINE, lire_env, url_service_simple
from construire_commun import (
    FICHIER_DEPLOIEMENT,
    Livrable,
    dossier_proposition,
    lire_dashboard,
    lire_deploiement,
    livrables,
    nom_flow,
)
from construire_superset import provisionner_dashboard
from superset_client import ClientSuperset

WORKER = "terradata-prefect-worker"
PREFECT_YAML = RACINE / "flows" / "prefect.yaml"


def executer(commande: list[str], etiquette: str) -> None:
    """Lance une commande en affichant sa sortie ; erreur française si elle échoue.

    Raises:
        RuntimeError: code de retour non nul.
    """
    print(f"\n>> {etiquette}\n   $ {' '.join(commande)}")
    resultat = subprocess.run(commande, cwd=RACINE)
    if resultat.returncode != 0:
        raise RuntimeError(f"{etiquette} a échoué (code {resultat.returncode})")


def branche_git(sujet: str) -> None:
    """Crée (ou reprend) la branche `agent/<sujet>` ; exige un arbre de travail propre."""
    etat = subprocess.run(["git", "status", "--porcelain"], cwd=RACINE, capture_output=True, text=True)
    if etat.stdout.strip():
        raise RuntimeError("l'arbre de travail git n'est pas propre : commitez ou remisez avant d'appliquer")
    branche = f"agent/{sujet}"
    existe = subprocess.run(["git", "rev-parse", "--verify", "-q", branche], cwd=RACINE, capture_output=True)
    commande = ["git", "checkout", branche] if existe.returncode == 0 else ["git", "checkout", "-b", branche]
    executer(commande, f"branche {branche}")


def copier_fichiers(cibles: list[Livrable], forcer: bool) -> None:
    """Copie chaque livrable à sa destination ; refuse d'écraser sans `--forcer`."""
    conflits = [c.destination for c in cibles if c.existe_deja and not forcer]
    if conflits:
        liste = ", ".join(str(c.relative_to(RACINE)) for c in conflits)
        raise RuntimeError(f"fichiers déjà présents ({liste}) : relancez avec --forcer pour les remplacer")
    for cible in cibles:
        cible.destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(cible.source, cible.destination)
        print(f"  + {cible.destination.relative_to(RACINE)}")


def ajouter_deploiement(sujet: str) -> None:
    """Ajoute l'entrée `deploiement.yml` à la fin de `flows/prefect.yaml` si elle n'y est pas."""
    bloc = lire_deploiement(sujet)
    contenu = PREFECT_YAML.read_text(encoding="utf-8")
    entrypoint = f"ingestion/{sujet}.py:{sujet}"
    if entrypoint in contenu:
        print(f"  = {PREFECT_YAML.relative_to(RACINE)} contient déjà {entrypoint}")
        return
    lignes = bloc.splitlines()
    indente = ["  - " + lignes[0]] + ["    " + ligne for ligne in lignes[1:]]
    PREFECT_YAML.write_text(contenu.rstrip("\n") + "\n\n" + "\n".join(indente) + "\n", encoding="utf-8")
    print(f"  + {PREFECT_YAML.relative_to(RACINE)} ({FICHIER_DEPLOIEMENT} ajouté)")


def executer_pipeline(sujet: str) -> None:
    """Enregistre les déploiements puis lance ingestion et dbt dans le worker."""
    executer(
        ["docker", "exec", "-w", "/opt/prefect/flows", WORKER, "prefect", "--no-prompt", "deploy", "--all"],
        "enregistrement des déploiements Prefect",
    )
    executer(
        ["docker", "exec", WORKER, "prefect", "deployment", "run", f"{nom_flow(sujet)}/demo", "--watch"],
        f"ingestion {sujet}",
    )
    executer(
        ["docker", "exec", WORKER, "prefect", "deployment", "run", "transformation-dbt/demo", "--watch"],
        "transformation dbt (build + tests)",
    )


def provisionner_superset(sujet: str, env: dict[str, str]) -> str:
    """Crée le dashboard décrit par la proposition ; retourne son URL publique."""
    if not env.get("SUPERSET_ADMIN_MDP"):
        raise RuntimeError("SUPERSET_ADMIN_MDP absent du .env : impossible de provisionner Superset")
    hote = f"superset.{env.get('DOMAINE', 'terradata.localhost')}"
    client = ClientSuperset(
        hote,
        env.get("SUPERSET_ADMIN_UTILISATEUR", "admin"),
        env["SUPERSET_ADMIN_MDP"],
        env.get("PORT_HTTP", "80"),
    )
    chemin = provisionner_dashboard(client, sujet, lire_dashboard(sujet))
    return url_service_simple("superset", env) + chemin


def appliquer(sujet: str, options: argparse.Namespace) -> None:
    dossier = dossier_proposition(sujet)
    cibles = livrables(sujet)
    if not any(c.source.name == f"{sujet}.py" for c in cibles):
        raise RuntimeError(f"{dossier / (sujet + '.py')} absent : la proposition est incomplète")

    if not options.sans_git:
        branche_git(sujet)

    print("\n>> copie des fichiers dans le dépôt")
    copier_fichiers(cibles, options.forcer)
    ajouter_deploiement(sujet)

    if not options.sans_executer:
        executer_pipeline(sujet)

    url = None
    if not options.sans_superset:
        print("\n>> provisionnement Superset")
        url = provisionner_superset(sujet, lire_env())

    print(f"\nProposition « {sujet} » appliquée.")
    if url:
        print(f"  dashboard : {url}")
    print("  relisez `git diff`, puis commitez (ex. `feat(agent): ingestion " + sujet + "`).")
    print(
        f"  la proposition reste dans {dossier.relative_to(RACINE)} ; `make construire-rejeter` la supprime."
    )


def main() -> None:
    analyseur = argparse.ArgumentParser(description="Applique une proposition des agents de construction.")
    analyseur.add_argument("sujet")
    analyseur.add_argument("--forcer", action="store_true", help="remplacer les fichiers déjà présents")
    analyseur.add_argument("--sans-git", action="store_true", help="ne pas créer la branche agent/<sujet>")
    analyseur.add_argument("--sans-executer", action="store_true", help="copier sans lancer ingestion ni dbt")
    analyseur.add_argument("--sans-superset", action="store_true", help="ne pas créer le dashboard")
    options = analyseur.parse_args()
    try:
        appliquer(options.sujet, options)
    except (FileNotFoundError, ValueError, RuntimeError) as erreur:
        print(f"\nErreur : {erreur}")
        sys.exit(1)


if __name__ == "__main__":
    main()
