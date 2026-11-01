"""Validations à blanc : rien n'est exécuté sur la plateforme, tout est analysé statiquement.

- flow Python : analyse syntaxique, imports sous liste blanche, présence d'un `@flow` ;
- SQL dbt : rendu Jinja de `source()`/`ref()` puis analyse par sqlglot (dialecte PostgreSQL) ;
- schema.yml : structure dbt v2 ;
- dashboard.json : cohérence des colonnes avec le mart.

Les vrais `dbt build` et `prefect deploy` ont lieu à l'application humaine.
"""

import ast
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

import jinja2
import sqlglot
import yaml
from sqlglot import exp

MODULES_AUTORISES = ("polars", "prefect", "outils", "json", "datetime", "re", "math", "typing", "pathlib")
APPELS_INTERDITS = ("eval", "exec", "compile", "__import__", "open", "system", "popen", "run", "Popen")
MODELES_BASE = {"dim_commune", "dim_territoire"}


@dataclass
class Resultat:
    """Verdict d'une validation : liste d'erreurs (bloquantes) et d'avertissements."""

    erreurs: list[str] = field(default_factory=list)
    avertissements: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.erreurs

    def vers_dict(self) -> dict:
        return {"ok": self.ok, "erreurs": self.erreurs, "avertissements": self.avertissements}


# --- Flow Python ------------------------------------------------------------------------
def module_racine(nom: str) -> str:
    return nom.split(".")[0]


def valider_flow(code: str) -> Resultat:
    """Vérifie qu'un flow généré est syntaxiquement correct, sobre en imports et déclare un `@flow`."""
    resultat = Resultat()
    try:
        arbre = ast.parse(code)
    except SyntaxError as erreur:
        resultat.erreurs.append(f"erreur de syntaxe ligne {erreur.lineno} : {erreur.msg}")
        return resultat

    flows_trouves = 0
    for noeud in ast.walk(arbre):
        if isinstance(noeud, ast.Import):
            for alias in noeud.names:
                if module_racine(alias.name) not in MODULES_AUTORISES:
                    resultat.erreurs.append(f"import non autorisé : {alias.name}")
        elif isinstance(noeud, ast.ImportFrom):
            if module_racine(noeud.module or "") not in MODULES_AUTORISES:
                resultat.erreurs.append(f"import non autorisé : {noeud.module}")
        elif isinstance(noeud, ast.Call):
            nom = noeud.func.attr if isinstance(noeud.func, ast.Attribute) else getattr(noeud.func, "id", "")
            if nom in APPELS_INTERDITS:
                resultat.erreurs.append(f"appel interdit dans un flow généré : {nom}()")
        elif isinstance(noeud, ast.FunctionDef):
            for decorateur in noeud.decorator_list:
                cible = decorateur.func if isinstance(decorateur, ast.Call) else decorateur
                if getattr(cible, "id", "") == "flow":
                    flows_trouves += 1
    if flows_trouves != 1:
        resultat.erreurs.append(f"un seul @flow attendu, {flows_trouves} trouvé(s)")
    return resultat


# --- SQL dbt ----------------------------------------------------------------------------
def dossier_modeles() -> Path:
    return Path(os.environ.get("DBT_PROJECT_DIR", "/opt/dbt")) / "models"


def modeles_existants() -> set[str]:
    """Noms des modèles dbt déjà présents dans le projet monté (sans exécuter dbt)."""
    dossier = dossier_modeles()
    if not dossier.exists():
        return set(MODELES_BASE)
    return {p.stem for p in dossier.rglob("*.sql")} | MODELES_BASE


def rendre_jinja_dbt(sql: str, modeles_connus: set[str], sources_connues: set[str]) -> tuple[str, list[str]]:
    """Remplace `source()`/`ref()` par des noms qualifiés et signale les références inconnues."""
    inconnus: list[str] = []

    def source(nom_source: str, table: str) -> str:
        if f"{nom_source}.{table}" not in sources_connues:
            inconnus.append(f"source('{nom_source}', '{table}') inconnue")
        return f"{nom_source}.{table}"

    def ref(nom: str) -> str:
        if nom not in modeles_connus:
            inconnus.append(f"ref('{nom}') inconnu")
        return f"marts.{nom}"

    environnement = jinja2.Environment(undefined=jinja2.StrictUndefined, autoescape=False)
    try:
        rendu = environnement.from_string(sql).render(source=source, ref=ref)
    except jinja2.TemplateError as erreur:
        raise ValueError(f"Jinja invalide : {erreur}") from None
    return rendu, inconnus


def valider_sql_dbt(sql: str, modeles_connus: set[str], sources_connues: set[str]) -> Resultat:
    """Un seul SELECT PostgreSQL valide, dont toutes les références existent."""
    resultat = Resultat()
    try:
        rendu, inconnus = rendre_jinja_dbt(sql, modeles_connus, sources_connues)
    except ValueError as erreur:
        resultat.erreurs.append(str(erreur))
        return resultat
    resultat.erreurs.extend(inconnus)

    try:
        expressions = sqlglot.parse(rendu, read="postgres")
    except sqlglot.errors.ParseError as erreur:
        resultat.erreurs.append(f"SQL invalide : {str(erreur).splitlines()[0]}")
        return resultat
    expressions = [e for e in expressions if e is not None]
    if len(expressions) != 1:
        resultat.erreurs.append(f"une seule instruction attendue, {len(expressions)} trouvée(s)")
    elif not isinstance(expressions[0], exp.Select | exp.Union):
        resultat.erreurs.append("un modèle dbt doit être une requête SELECT")
    if "select *" in rendu.lower():
        resultat.avertissements.append("évitez `select *` : listez les colonnes pour documenter le mart")
    return resultat


# --- schema.yml et dashboard ------------------------------------------------------------
def charger_schema(texte: str) -> dict:
    """Charge un schema.yml dbt et vérifie sa structure minimale.

    Raises:
        ValueError: YAML illisible ou structure inattendue.
    """
    try:
        schema = yaml.safe_load(texte)
    except yaml.YAMLError as erreur:
        raise ValueError(f"schema.yml illisible : {erreur}") from None
    if not isinstance(schema, dict) or schema.get("version") != 2:
        raise ValueError("schema.yml doit être un objet avec `version: 2`")
    for modele in schema.get("models", []):
        if not isinstance(modele, dict) or "name" not in modele:
            raise ValueError("chaque entrée de `models` doit avoir un `name`")
    return schema


def colonnes_du_modele(schema: dict, nom: str) -> set[str]:
    for modele in schema.get("models", []):
        if modele["name"] == nom:
            return {c["name"] for c in modele.get("columns", [])}
    raise ValueError(f"modèle « {nom} » absent de schema.yml")


def valider_dashboard(spec: dict, schema: dict) -> Resultat:
    """Le dataset doit être un mart du schema.yml et chaque graphique n'utiliser que ses colonnes."""
    resultat = Resultat()
    table = spec.get("dataset", {}).get("table", "")
    try:
        colonnes = colonnes_du_modele(schema, table)
    except ValueError as erreur:
        resultat.erreurs.append(str(erreur))
        return resultat
    colonnes |= {"nom_commune", "code_territoire"} if "code_territoire" in colonnes else set()

    graphiques = spec.get("graphiques", [])
    if not 1 <= len(graphiques) <= 4:
        resultat.erreurs.append(f"entre 1 et 4 graphiques attendus, {len(graphiques)} déclaré(s)")
    for graphique in graphiques:
        utilisees = set(graphique.get("colonnes", []))
        if "mesure" in graphique:
            utilisees.add(graphique["mesure"]["colonne"])
        if graphique.get("colonne_temps"):
            utilisees.add(graphique["colonne_temps"])
        if graphique.get("tri"):
            utilisees.add(graphique["tri"])
        absentes = sorted(utilisees - colonnes)
        if absentes:
            resultat.erreurs.append(
                f"graphique « {graphique.get('nom')} » : colonnes absentes du mart {absentes}"
            )
    if spec.get("rls") and "code_territoire" not in colonnes:
        resultat.erreurs.append("RLS demandée mais le mart n'a pas de colonne code_territoire")
    return resultat


def rendre_apercu_dashboard(spec: dict) -> str:
    """Texte lisible du dashboard proposé (pour le rapport et l'interface)."""
    lignes = [
        f"Tableau de bord « {spec['titre']} » (slug {spec['slug']}) sur marts.{spec['dataset']['table']}"
    ]
    for graphique in spec["graphiques"]:
        detail = json.dumps(
            {k: v for k, v in graphique.items() if k not in ("type", "nom")}, ensure_ascii=False
        )
        lignes.append(f"  - [{graphique['type']}] {graphique['nom']} {detail}")
    lignes.append("  RLS : " + ("oui, rôle Territoire (code_territoire)" if spec.get("rls") else "non"))
    return "\n".join(lignes)
