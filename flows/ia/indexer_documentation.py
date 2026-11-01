"""Flow `indexer-documentation` : docs/ et README → chunks → embeddings → `rag.documents`.

Le flow est idempotent : la table est vidée puis reconstruite à chaque passage
(la documentation est petite, quelques centaines de chunks). Les fonctions de
découpage sont pures et testées hors Docker.
"""

import os
from pathlib import Path

import psycopg
from prefect import flow, get_run_logger, task
from prefect.artifacts import create_markdown_artifact

from ia.ollama import DIMENSION_EMBEDDING, calculer_embeddings, ia_active, modele_embedding
from outils.chargement import url_analytic

DOSSIER_DOCS = Path(os.environ.get("DOSSIER_DOCS", "/opt/prefect/docs"))
FICHIER_README = Path(os.environ.get("FICHIER_README", "/opt/prefect/README.md"))
TAILLE_CHUNK = 800
CHEVAUCHEMENT = 100
TAILLE_LOT = 16

SQL_CREER_TABLE = f"""
CREATE TABLE IF NOT EXISTS rag.documents (
    id        bigserial PRIMARY KEY,
    source    text NOT NULL,
    titre     text NOT NULL,
    contenu   text NOT NULL,
    embedding vector({DIMENSION_EMBEDDING}) NOT NULL,
    indexe_le timestamptz NOT NULL DEFAULT now()
)
"""


def titre_du_markdown(texte: str, repli: str) -> str:
    """Retourne le premier titre `# ...` du document, ou le nom de fichier à défaut."""
    for ligne in texte.splitlines():
        if ligne.startswith("# "):
            return ligne[2:].strip()
    return repli


def decouper_en_chunks(
    texte: str, taille: int = TAILLE_CHUNK, chevauchement: int = CHEVAUCHEMENT
) -> list[str]:
    """Découpe un texte en morceaux d'environ `taille` caractères, coupés sur des paragraphes.

    Les paragraphes sont accumulés jusqu'à `taille` ; le dernier paragraphe d'un
    chunk est repris au début du suivant (chevauchement) pour ne pas couper une
    idée en deux. Un paragraphe plus long que `taille` est tronçonné brutalement.

    Args:
        texte: Contenu Markdown.
        taille: Longueur visée d'un chunk.
        chevauchement: Longueur maximale du paragraphe repris entre deux chunks.

    Returns:
        Liste de chunks non vides.
    """
    paragraphes = [p.strip() for p in texte.split("\n\n") if p.strip()]
    chunks: list[str] = []
    courant: list[str] = []
    longueur = 0
    for paragraphe in paragraphes:
        while len(paragraphe) > taille:
            if courant:
                chunks.append("\n\n".join(courant))
                courant, longueur = [], 0
            chunks.append(paragraphe[:taille])
            paragraphe = paragraphe[taille:]
        if longueur + len(paragraphe) > taille and courant:
            chunks.append("\n\n".join(courant))
            dernier = courant[-1]
            courant = [dernier] if len(dernier) <= chevauchement else []
            longueur = sum(len(p) for p in courant)
        courant.append(paragraphe)
        longueur += len(paragraphe)
    if courant:
        chunks.append("\n\n".join(courant))
    return [c for c in chunks if c.strip()]


def lister_documents() -> list[Path]:
    """Liste les fichiers Markdown à indexer (docs/ récursif + README)."""
    fichiers = sorted(DOSSIER_DOCS.rglob("*.md")) if DOSSIER_DOCS.exists() else []
    if FICHIER_README.exists():
        fichiers.append(FICHIER_README)
    return fichiers


@task
def preparer_chunks() -> list[dict]:
    """Lit les documents et produit la liste {source, titre, contenu} à vectoriser."""
    journal = get_run_logger()
    resultat: list[dict] = []
    for fichier in lister_documents():
        texte = fichier.read_text(encoding="utf-8")
        source = str(fichier).replace(str(DOSSIER_DOCS), "docs").replace(str(FICHIER_README), "README.md")
        titre = titre_du_markdown(texte, fichier.stem)
        for chunk in decouper_en_chunks(texte):
            resultat.append({"source": source, "titre": titre, "contenu": chunk})
    journal.info("%d document(s), %d chunk(s) à indexer", len(lister_documents()), len(resultat))
    if not resultat:
        raise RuntimeError(f"Aucun document Markdown trouvé dans {DOSSIER_DOCS} ni {FICHIER_README}")
    return resultat


@task(retries=1, retry_delay_seconds=10)
def vectoriser_et_ecrire(chunks: list[dict]) -> int:
    """Calcule les embeddings par lots et remplace le contenu de `rag.documents`.

    Returns:
        Nombre de chunks écrits.
    """
    journal = get_run_logger()
    with psycopg.connect(url_analytic()) as connexion:
        connexion.execute(SQL_CREER_TABLE)
        connexion.execute("TRUNCATE TABLE rag.documents")
        for debut in range(0, len(chunks), TAILLE_LOT):
            lot = chunks[debut : debut + TAILLE_LOT]
            vecteurs = calculer_embeddings([c["contenu"] for c in lot])
            lignes = [
                (c["source"], c["titre"], c["contenu"], str(v)) for c, v in zip(lot, vecteurs, strict=True)
            ]
            with connexion.cursor() as curseur:
                curseur.executemany(
                    "INSERT INTO rag.documents (source, titre, contenu, embedding) "
                    "VALUES (%s, %s, %s, %s::vector)",
                    lignes,
                )
            journal.info("Lot %d-%d vectorisé", debut + 1, debut + len(lot))
        # Index HNSW pour la recherche par similarité cosinus (rapide même sans lui à cette taille).
        connexion.execute(
            "CREATE INDEX IF NOT EXISTS documents_embedding_idx ON rag.documents "
            "USING hnsw (embedding vector_cosine_ops)"
        )
    return len(chunks)


@flow(name="indexer-documentation")
def indexer_documentation() -> int:
    """Indexe la documentation du dépôt dans pgvector pour le RAG.

    Returns:
        Nombre de chunks indexés (0 si Ollama est arrêté).
    """
    journal = get_run_logger()
    if not ia_active():
        journal.warning("Indexation ignorée : Ollama injoignable (profil ia arrêté).")
        return 0
    chunks = preparer_chunks()
    nb = vectoriser_et_ecrire(chunks)
    sources = sorted({c["source"] for c in chunks})
    create_markdown_artifact(
        key="indexation-documentation",
        markdown=(
            f"# Documentation indexée\n\n"
            f"- **{nb} chunks** (≈{TAILLE_CHUNK} caractères) dans `rag.documents`\n"
            f"- Modèle d'embeddings : `{modele_embedding()}` ({DIMENSION_EMBEDDING} dimensions)\n\n"
            "## Sources\n\n" + "\n".join(f"- `{s}`" for s in sources)
        ),
        description="Chunks de documentation vectorisés pour le RAG",
    )
    journal.info("%d chunks indexés dans rag.documents", nb)
    return nb


if __name__ == "__main__":
    indexer_documentation()
