"""Serveur MCP PostgreSQL : exploration et requêtes SELECT sur les marts, en lecture seule.

Trois barrières indépendantes garantissent la lecture seule :
1. le rôle PostgreSQL `assistant` n'a que SELECT sur les schémas autorisés ;
2. la connexion force `default_transaction_read_only = on` et un `statement_timeout` ;
3. `verifier_requete_lecture` refuse tout ce qui n'est pas un unique SELECT/WITH.
"""

import os
import re

import psycopg
from mcp.server.fastmcp.exceptions import ToolError
from psycopg.rows import dict_row

from assistant.serveurs_mcp.commun import LECTURE_SEULE, creer_serveur, variable_obligatoire

LIMITE_LIGNES_MAX = 100
DELAI_REQUETE_MS = 15_000

MOTS_INTERDITS = re.compile(
    r"\b(insert|update|delete|merge|drop|alter|create|truncate|grant|revoke|copy|call|do|"
    r"vacuum|analyze|reindex|cluster|lock|listen|notify|set|reset|pg_sleep|pg_read_file|"
    r"pg_terminate_backend|pg_cancel_backend|lo_import|lo_export|dblink)\b",
    re.IGNORECASE,
)
COMMENTAIRE_LIGNE = re.compile(r"--[^\n]*")
COMMENTAIRE_BLOC = re.compile(r"/\*.*?\*/", re.DOTALL)
LITTERAL_TEXTE = re.compile(r"'(?:[^']|'')*'")

serveur = creer_serveur(
    "postgresql",
    "Base analytique PostgreSQL : tables des marts (communes, adresses, hydrométrie…) interrogeables en SQL.",
)


def schemas_autorises() -> tuple[str, ...]:
    """Schémas explorables (`ASSISTANT_SCHEMAS`, défaut `marts`)."""
    return tuple(s.strip() for s in os.environ.get("ASSISTANT_SCHEMAS", "marts").split(",") if s.strip())


def verifier_requete_lecture(sql: str) -> str:
    """Valide qu'une requête est un unique SELECT (ou WITH … SELECT) sans mot-clé d'écriture.

    Args:
        sql: Requête proposée par le modèle.

    Returns:
        La requête nettoyée (commentaires retirés, point-virgule final enlevé).

    Raises:
        ValueError: avec la raison précise du refus.
    """
    nettoyee = COMMENTAIRE_BLOC.sub(" ", COMMENTAIRE_LIGNE.sub(" ", sql)).strip().rstrip(";").strip()
    if not nettoyee:
        raise ValueError("Requête vide")
    if ";" in nettoyee:
        raise ValueError("Une seule instruction SQL est autorisée (point-virgule interdit)")
    premier_mot = nettoyee.split(None, 1)[0].lower()
    if premier_mot not in {"select", "with"}:
        raise ValueError(f"Seules les requêtes SELECT sont autorisées (reçu « {premier_mot.upper()} »)")
    # Les mots-clés sont cherchés hors des littéraux texte : « WHERE nom = 'Lock' » est légitime.
    interdit = MOTS_INTERDITS.search(LITTERAL_TEXTE.sub("''", nettoyee))
    if interdit:
        raise ValueError(f"Mot-clé interdit en lecture seule : {interdit.group(0).upper()}")
    return nettoyee


async def ouvrir_connexion() -> psycopg.AsyncConnection:
    """Connexion lecture seule, autocommit, délai d'exécution borné."""
    return await psycopg.AsyncConnection.connect(
        variable_obligatoire("ASSISTANT_PG_URL"),
        autocommit=True,
        row_factory=dict_row,
        options=f"-c default_transaction_read_only=on -c statement_timeout={DELAI_REQUETE_MS}",
        connect_timeout=5,
    )


@serveur.tool(annotations=LECTURE_SEULE)
async def lister_tables(schema: str = "marts") -> list[dict]:
    """Liste les tables et vues d'un schéma autorisé, avec leur commentaire.

    Args:
        schema: Schéma à explorer (par défaut `marts`, le seul ouvert à l'assistant).
    """
    if schema not in schemas_autorises():
        raise ToolError(
            f"Schéma « {schema} » non autorisé ; schémas possibles : {', '.join(schemas_autorises())}"
        )
    requete = """
        SELECT c.relname AS table, c.relkind AS type,
               obj_description(c.oid, 'pg_class') AS description
        FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = %s AND c.relkind IN ('r', 'v', 'm', 'p')
        ORDER BY c.relname
    """
    types = {"r": "table", "v": "vue", "m": "vue matérialisée", "p": "table partitionnée"}
    async with await ouvrir_connexion() as connexion:
        lignes = await (await connexion.execute(requete, (schema,))).fetchall()
    return [
        {
            "table": f"{schema}.{ligne['table']}",
            "type": types[ligne["type"]],
            "description": ligne["description"] or "",
        }
        for ligne in lignes
    ]


@serveur.tool(annotations=LECTURE_SEULE)
async def decrire_table(table: str) -> dict:
    """Donne les colonnes (nom, type, commentaire) et le nombre de lignes d'une table.

    Args:
        table: Nom qualifié `schema.table`, ex. `marts.dim_commune`.
    """
    schema, _, nom = table.partition(".")
    if not nom or schema not in schemas_autorises():
        raise ToolError(f"Attendu « schema.table » avec un schéma parmi {', '.join(schemas_autorises())}")
    requete_colonnes = """
        SELECT a.attname AS colonne, format_type(a.atttypid, a.atttypmod) AS type,
               col_description(a.attrelid, a.attnum) AS description
        FROM pg_attribute a
        JOIN pg_class c ON c.oid = a.attrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = %s AND c.relname = %s AND a.attnum > 0 AND NOT a.attisdropped
        ORDER BY a.attnum
    """
    async with await ouvrir_connexion() as connexion:
        colonnes = await (await connexion.execute(requete_colonnes, (schema, nom))).fetchall()
        if not colonnes:
            raise ToolError(f"Table {table} introuvable (utilisez lister_tables)")
        # Identifiants vérifiés ci-dessus contre le catalogue : `sql.Identifier` les échappe.
        compte = await (
            await connexion.execute(
                psycopg.sql.SQL("SELECT count(*) AS n FROM {}").format(psycopg.sql.Identifier(schema, nom))
            )
        ).fetchone()
    return {
        "table": table,
        "nombre_lignes": compte["n"] if compte else None,
        "colonnes": [
            {"colonne": c["colonne"], "type": c["type"], "description": c["description"] or ""}
            for c in colonnes
        ],
    }


@serveur.tool(annotations=LECTURE_SEULE)
async def executer_requete_lecture(sql: str, limite: int = 20) -> dict:
    """Exécute une requête SQL SELECT (PostgreSQL) et retourne les premières lignes.

    Args:
        sql: Requête SELECT ou WITH…SELECT, sans point-virgule ; nommez les tables `schema.table`.
        limite: Nombre maximal de lignes retournées (1 à 100).
    """
    try:
        requete = verifier_requete_lecture(sql)
    except ValueError as erreur:
        raise ToolError(f"Requête refusée : {erreur}") from None
    limite = max(1, min(int(limite), LIMITE_LIGNES_MAX))
    try:
        async with await ouvrir_connexion() as connexion:
            curseur = await connexion.execute(requete)
            lignes = await curseur.fetchmany(limite + 1)
            colonnes = [d.name for d in curseur.description or []]
    except psycopg.Error as erreur:
        raise ToolError(f"PostgreSQL a refusé la requête : {str(erreur).strip().splitlines()[0]}") from None
    return {
        "colonnes": colonnes,
        "lignes": [{k: _serialisable(v) for k, v in ligne.items()} for ligne in lignes[:limite]],
        "nombre_lignes_retournees": min(len(lignes), limite),
        "tronque": len(lignes) > limite,
    }


def _serialisable(valeur: object) -> object:
    """Convertit dates, décimaux et géométries en texte pour la sérialisation JSON."""
    if valeur is None or isinstance(valeur, (bool, int, float, str)):
        return valeur
    return str(valeur)
