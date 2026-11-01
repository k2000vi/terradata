"""Recherche sémantique dans `rag.documents` et réponse à une question (RAG).

Utilisable de trois façons :
- flow Prefect `question-documentation` (artefact Markdown dans l'UI) ;
- ligne de commande : `python -m ia.repondre "ma question"` ;
- fonction `repondre()` appelée par le flow de diagnostic.
"""

import sys

import psycopg
from prefect import flow, get_run_logger
from prefect.artifacts import create_markdown_artifact

from ia.ollama import calculer_embeddings, generer, ia_active, modele_generation
from outils.chargement import url_analytic

NB_EXTRAITS = 5

CONSIGNES = (
    "Tu es l'assistant de la plateforme data terradata. Réponds en français, de façon "
    "concise et factuelle, uniquement à partir des extraits de documentation fournis. "
    "Cite la source entre crochets, ex. [docs/adr/0008-sso-keycloak.md]. "
    "Si les extraits ne permettent pas de répondre, dis-le clairement."
)


def rechercher_extraits(question: str, nb: int = NB_EXTRAITS) -> list[dict]:
    """Retourne les chunks les plus proches de la question (distance cosinus pgvector).

    Args:
        question: Texte de la question.
        nb: Nombre d'extraits à retourner.

    Returns:
        Liste de {source, titre, contenu, distance} triée par pertinence.
    """
    vecteur = calculer_embeddings([question])[0]
    with psycopg.connect(url_analytic()) as connexion:
        lignes = connexion.execute(
            "SELECT source, titre, contenu, embedding <=> %s::vector AS distance "
            "FROM rag.documents ORDER BY distance LIMIT %s",
            (str(vecteur), nb),
        ).fetchall()
    return [{"source": s, "titre": t, "contenu": c, "distance": round(d, 3)} for s, t, c, d in lignes]


def construire_prompt(question: str, extraits: list[dict]) -> str:
    """Assemble la question et les extraits numérotés dans un seul prompt."""
    blocs = [f"[{e['source']}] ({e['titre']})\n{e['contenu']}" for e in extraits]
    return "Extraits de documentation :\n\n" + "\n\n---\n\n".join(blocs) + f"\n\nQuestion : {question}"


def repondre(question: str) -> dict:
    """Recherche les extraits pertinents puis génère la réponse.

    Returns:
        {question, reponse, extraits}.

    Raises:
        RuntimeError: si la table `rag.documents` est vide (lancer indexer-documentation).
    """
    extraits = rechercher_extraits(question)
    if not extraits:
        raise RuntimeError("rag.documents est vide : lancer d'abord le flow indexer-documentation.")
    reponse = generer(construire_prompt(question, extraits), systeme=CONSIGNES)
    return {"question": question, "reponse": reponse, "extraits": extraits}


def formater_markdown(resultat: dict) -> str:
    """Met en forme la réponse et ses sources pour un artefact ou la console."""
    sources = "\n".join(
        f"- `{e['source']}` — {e['titre']} (distance {e['distance']})" for e in resultat["extraits"]
    )
    return (
        f"# {resultat['question']}\n\n{resultat['reponse']}\n\n"
        f"## Sources consultées\n\n{sources}\n\n_Modèle : {modele_generation()}, exécution CPU locale._\n"
    )


@flow(name="question-documentation")
def question_documentation(question: str) -> str:
    """Répond à une question sur la plateforme et publie la réponse en artefact.

    Args:
        question: Question en langage naturel.

    Returns:
        La réponse générée (chaîne vide si Ollama est arrêté).
    """
    journal = get_run_logger()
    if not ia_active():
        journal.warning("Question ignorée : Ollama injoignable (profil ia arrêté).")
        return ""
    resultat = repondre(question)
    create_markdown_artifact(
        key="reponse-documentation",
        markdown=formater_markdown(resultat),
        description="Réponse RAG sur la documentation terradata",
    )
    journal.info("Réponse : %s", resultat["reponse"][:200])
    return resultat["reponse"]


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print('Usage : python -m ia.repondre "votre question"')
        sys.exit(2)
    print(formater_markdown(repondre(" ".join(sys.argv[1:]))))
