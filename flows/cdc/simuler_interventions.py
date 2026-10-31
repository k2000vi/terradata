"""Simule l'activité d'une application métier sur `operationnel.interventions`.

Chaque exécution insère des interventions, en met à jour certaines et en
supprime une : autant d'événements INSERT / UPDATE / DELETE capturés par
Debezium et publiés dans `cdc.operationnel.interventions`.
"""

import random

import psycopg
from prefect import flow, get_run_logger, task

from outils.chargement import url_analytic

TYPES = ["voirie", "eau potable", "assainissement", "eclairage", "espaces verts"]
STATUTS_SUIVANTS = {"planifiee": "en_cours", "en_cours": "terminee"}


@task
def communes_disponibles(nb: int) -> list[str]:
    """Tire `nb` codes INSEE parmi les communes chargées.

    Raises:
        RuntimeError: si `brut.communes` est vide (lancer `make demo-donnees`).
    """
    with psycopg.connect(url_analytic()) as connexion:
        codes = [ligne[0] for ligne in connexion.execute("select code_insee from brut.communes").fetchall()]
    if not codes:
        raise RuntimeError("brut.communes est vide : lancez d'abord make demo-donnees.")
    return random.sample(codes, min(nb, len(codes)))


@task
def inserer_interventions(codes_insee: list[str]) -> list[int]:
    """Crée une intervention planifiée par commune et retourne les identifiants."""
    requete = """
        insert into operationnel.interventions (code_insee, type, description, cout_estime_eur)
        values (%s, %s, %s, %s) returning id
    """
    identifiants: list[int] = []
    with psycopg.connect(url_analytic()) as connexion:
        for code in codes_insee:
            type_intervention = random.choice(TYPES)
            cout = round(random.uniform(500, 25_000), 2)
            ligne = connexion.execute(
                requete, (code, type_intervention, f"Intervention {type_intervention} (simulation)", cout)
            ).fetchone()
            identifiants.append(ligne[0])
    return identifiants


@task
def faire_avancer(identifiants: list[int]) -> int:
    """Passe chaque intervention au statut suivant (planifiee → en_cours → terminee)."""
    requete = """
        update operationnel.interventions
        set statut = %s, modifie_le = now()
        where id = %s
    """
    nb = 0
    with psycopg.connect(url_analytic()) as connexion:
        for identifiant in identifiants:
            statut = connexion.execute(
                "select statut from operationnel.interventions where id = %s", (identifiant,)
            ).fetchone()
            if statut and statut[0] in STATUTS_SUIVANTS:
                connexion.execute(requete, (STATUTS_SUIVANTS[statut[0]], identifiant))
                nb += 1
    return nb


@task
def annuler(identifiant: int) -> None:
    """Supprime une intervention (événement DELETE)."""
    with psycopg.connect(url_analytic()) as connexion:
        connexion.execute("delete from operationnel.interventions where id = %s", (identifiant,))


@flow(name="cdc-simuler-interventions")
def simuler_interventions(nb_interventions: int = 5) -> dict[str, int]:
    """Génère un lot d'événements métier : insertions, mises à jour, une suppression.

    Args:
        nb_interventions: Nombre d'interventions à créer.

    Returns:
        Nombre d'événements par type.
    """
    journal = get_run_logger()
    codes = communes_disponibles(nb_interventions)
    identifiants = inserer_interventions(codes)
    nb_maj = faire_avancer(identifiants[: max(1, len(identifiants) // 2)])
    annuler(identifiants[-1])
    bilan = {"insertions": len(identifiants), "mises_a_jour": nb_maj, "suppressions": 1}
    journal.info("operationnel.interventions : %s", bilan)
    return bilan


if __name__ == "__main__":
    simuler_interventions()
