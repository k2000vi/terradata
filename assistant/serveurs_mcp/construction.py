"""Serveur MCP construction : les seuls outils d'écriture des agents, confinés à `propositions/`.

Lecture : inspecter une source, lire le contrat et les fichiers proposés, tout valider.
Écriture (annotation ACTION, donc confirmation côté interface) : enregistrer le contrat,
instancier les gabarits (flow, modèles dbt, dashboard) et retoucher un fichier proposé.
Chaque écriture est aussitôt validée à blanc et le verdict renvoyé au modèle.
"""

import json
import os
from dataclasses import asdict

import httpx
import psycopg
import yaml
from pydantic import ValidationError

from assistant.construction import gabarits, inspection, validations
from assistant.construction.contrat import EXEMPLE_CONTRAT, ContratDonnees
from assistant.construction.propositions import FICHIER_CONTRAT, FICHIER_DASHBOARD, Proposition
from assistant.serveurs_mcp.commun import ACTION, LECTURE_SEULE, creer_serveur

serveur = creer_serveur(
    "construction",
    "Propose un pipeline (flow Prefect, modèles dbt, dashboard Superset) à partir d'une source open data. "
    "N'écrit que dans propositions/<sujet>/ ; rien n'est exécuté.",
)

FICHIER_DEPLOIEMENT = "deploiement.yml"
FICHIER_SCHEMA = "schema.yml"
FICHIER_EBAUCHE = "inspection.yml"
NAMESPACE_MARQUEZ_POSTGRES = "postgres://postgresql:5432"


def tables_existantes_postgres(sujet: str) -> list[str]:
    """Tables `brut.<sujet>` ou `marts.*<sujet>*` déjà présentes dans la base (vide si injoignable)."""
    url = os.environ.get("ASSISTANT_PG_URL")
    if not url:
        return []
    sql = """
        select schemaname || '.' || tablename
        from pg_catalog.pg_tables
        where (schemaname = 'brut' and tablename = %s)
           or (schemaname = 'marts' and tablename like %s)
        order by 1
    """
    try:
        with psycopg.connect(url, connect_timeout=5) as connexion:
            lignes = connexion.execute(sql, (sujet, f"%{sujet}%")).fetchall()
    except psycopg.Error:
        return []
    return [ligne[0] for ligne in lignes]


def datasets_existants_marquez(sujet: str) -> list[str]:
    """Datasets Marquez dont le nom contient le sujet (vide si le profil gouvernance est arrêté)."""
    url = os.environ.get("MARQUEZ_URL")
    if not url:
        return []
    espace = NAMESPACE_MARQUEZ_POSTGRES.replace("/", "%2F").replace(":", "%3A")
    try:
        reponse = httpx.get(
            f"{url.rstrip('/')}/namespaces/{espace}/datasets", params={"limit": 500}, timeout=10
        )
        reponse.raise_for_status()
    except httpx.HTTPError:
        return []
    return sorted(d["name"] for d in reponse.json().get("datasets", []) if sujet in d["name"])


def avertissements_existant(sujet: str) -> list[str]:
    """Signale ce qui existe déjà pour ce sujet, afin que l'agent ne recrée pas une table connue."""
    avertissements = []
    tables = tables_existantes_postgres(sujet)
    if tables:
        avertissements.append(
            f"existe déjà dans PostgreSQL : {', '.join(tables)} : choisir un autre sujet ou enrichir"
        )
    datasets = datasets_existants_marquez(sujet)
    if datasets:
        avertissements.append(f"déjà catalogué dans Marquez : {', '.join(datasets)}")
    return avertissements


def completer_contrat(ebauche: dict, corrections: dict) -> dict:
    """Fusionne les corrections du modèle dans l'ébauche issue de l'inspection.

    Un petit modèle oublie souvent des champs (`sujet`, `source`, `colonnes`) ou renvoie
    une clé sous forme de texte : l'ébauche fournit tout ce qui manque, les colonnes sont
    fusionnées par nom (le modèle peut ne corriger que les descriptions).
    """
    fusion = {**ebauche, **{k: v for k, v in corrections.items() if v not in (None, "", [], {})}}
    if isinstance(corrections.get("source"), dict):
        fusion["source"] = {**ebauche.get("source", {}), **corrections["source"]}
    for champ in ("cle", "colonnes_mesure"):
        if isinstance(fusion.get(champ), str):
            fusion[champ] = [fusion[champ]]
    if isinstance(corrections.get("colonnes"), list) and ebauche.get("colonnes"):
        fusion["colonnes"] = fusionner_colonnes(ebauche["colonnes"], corrections["colonnes"])
    return fusion


def fusionner_colonnes(base: list, corrections: list) -> list:
    """Met à jour les colonnes de l'ébauche par nom ; une colonne inconnue est ajoutée."""
    par_nom = {c.get("nom"): dict(c) for c in base if isinstance(c, dict)}
    for correction in corrections:
        if not isinstance(correction, dict) or "nom" not in correction:
            continue
        par_nom[correction["nom"]] = {**par_nom.get(correction["nom"], {}), **correction}
    return list(par_nom.values())


def fichier_flow(contrat: ContratDonnees) -> str:
    return f"{contrat.sujet}.py"


def resumer_erreurs_pydantic(erreur: ValidationError) -> str:
    """Messages courts « champ : problème » pour que le modèle corrige vite."""
    lignes = []
    for detail in erreur.errors():
        champ = ".".join(str(p) for p in detail["loc"]) or "contrat"
        lignes.append(f"{champ} : {detail['msg'].removeprefix('Value error, ')}")
    return " ; ".join(lignes)


def sources_connues(proposition: Proposition) -> set[str]:
    return {f"brut.{proposition.sujet}"}


def valider_sql_proposition(proposition: Proposition, nom: str, sql: str) -> validations.Resultat:
    contrat = proposition.contrat()
    connus = validations.modeles_existants() | {gabarits.nom_staging(contrat), gabarits.nom_mart(contrat)}
    connus.discard(nom.removesuffix(".sql"))
    return validations.valider_sql_dbt(sql, connus, sources_connues(proposition))


def valider_fichier(proposition: Proposition, nom: str, contenu: str) -> validations.Resultat:
    """Choisit la validation d'après le nom du fichier."""
    if nom.endswith(".py"):
        return validations.valider_flow(contenu)
    if nom.endswith(".sql"):
        return valider_sql_proposition(proposition, nom, contenu)
    resultat = validations.Resultat()
    try:
        if nom == FICHIER_SCHEMA:
            validations.charger_schema(contenu)
        elif nom == FICHIER_DASHBOARD:
            schema = validations.charger_schema(proposition.lire(FICHIER_SCHEMA))
            resultat = validations.valider_dashboard(json.loads(contenu), schema)
        elif nom == FICHIER_CONTRAT:
            proposition.contrat()
    except (ValueError, FileNotFoundError, json.JSONDecodeError) as erreur:
        resultat.erreurs.append(str(erreur))
    return resultat


# --- Lecture -----------------------------------------------------------------------------
@serveur.tool(annotations=LECTURE_SEULE)
def inspecter_source(
    url: str, sujet: str, parametres: dict[str, str] | None = None, chemin_donnees: str = ""
) -> dict:
    """Télécharge un échantillon de la source (CSV, JSON, GeoJSON, API Hub'Eau) et propose un contrat.

    Args:
        url: URL publique de la source.
        sujet: Identifiant snake_case de la future table (ex. qualite_eau).
        parametres: Paramètres de requête pour une API (ex. {"code_departement": "24"}).
        chemin_donnees: Clé JSON contenant la liste d'enregistrements (vide = détection automatique).
    """
    resultat = inspection.inspecter(url, sujet, parametres, chemin_donnees)
    # Vérification déterministe du catalogue : plus fiable que de la confier au modèle.
    resultat.avertissements.extend(avertissements_existant(sujet))
    # L'ébauche est conservée : proposer_contrat la complète si le modèle oublie des champs.
    Proposition(sujet).ecrire(
        FICHIER_EBAUCHE, yaml.safe_dump(resultat.contrat_propose, allow_unicode=True, sort_keys=False)
    )
    return asdict(resultat)


@serveur.tool(annotations=LECTURE_SEULE)
def lire_contrat(sujet: str) -> dict:
    """Retourne le contrat de données enregistré pour un sujet."""
    return Proposition(sujet).contrat().model_dump(mode="json")


@serveur.tool(annotations=LECTURE_SEULE)
def lister_proposition(sujet: str) -> dict:
    """Liste les fichiers déjà produits pour un sujet."""
    return {"sujet": sujet, "fichiers": Proposition(sujet).lister()}


@serveur.tool(annotations=LECTURE_SEULE)
def lire_fichier_proposition(sujet: str, nom: str) -> str:
    """Lit un fichier de la proposition (flow .py, modèle .sql, schema.yml, dashboard.json, RAPPORT.md)."""
    return Proposition(sujet).lire(nom)


@serveur.tool(annotations=LECTURE_SEULE)
def valider_proposition(sujet: str) -> dict:
    """Valide à blanc tous les fichiers d'une proposition et retourne le verdict fichier par fichier."""
    proposition = Proposition(sujet)
    verdicts = {}
    for nom in proposition.lister():
        if nom.endswith(".md"):
            continue
        verdicts[nom] = valider_fichier(proposition, nom, proposition.lire(nom)).vers_dict()
    return {"sujet": sujet, "ok": all(v["ok"] for v in verdicts.values()), "fichiers": verdicts}


# --- Écriture ----------------------------------------------------------------------------
@serveur.tool(annotations=ACTION)
def proposer_contrat(contrat: dict, sujet: str = "") -> dict:
    """Valide et enregistre le contrat de données (propositions/<sujet>/contrat.yml).

    Args:
        contrat: Objet au format renvoyé par inspecter_source.contrat_propose, corrigé
            (titre, description, descriptions de colonnes, clé, colonnes_mesure, licence).
            Les champs omis sont repris de l'inspection précédente du même sujet.
        sujet: Sujet inspecté, si le contrat ne le contient pas.
    """
    sujet = contrat.get("sujet") or sujet
    if sujet:
        ebauche = Proposition(sujet)
        if ebauche.existe(FICHIER_EBAUCHE):
            contrat = completer_contrat(yaml.safe_load(ebauche.lire(FICHIER_EBAUCHE)) or {}, contrat)
    try:
        valide = ContratDonnees.model_validate(contrat)
    except ValidationError as erreur:
        raise ValueError(f"contrat refusé : {resumer_erreurs_pydantic(erreur)}") from None
    proposition = Proposition(valide.sujet)
    proposition.enregistrer_contrat(valide)
    avertissements = []
    if not valide.source.licence:
        avertissements.append("licence non renseignée")
    sans_description = [c.nom for c in valide.colonnes if not c.description]
    if sans_description:
        avertissements.append(f"{len(sans_description)} colonne(s) sans description")
    return {
        "sujet": valide.sujet,
        "fichier": FICHIER_CONTRAT,
        "colonnes": len(valide.colonnes),
        "cle": valide.cle,
        "temporel": valide.est_temporel,
        "insee": valide.colonne_insee,
        "mesures": valide.colonnes_mesure,
        "avertissements": avertissements,
    }


@serveur.tool(annotations=ACTION)
def generer_flow(sujet: str) -> dict:
    """Instancie le flow Prefect d'ingestion depuis le contrat, l'écrit et le valide."""
    proposition = Proposition(sujet)
    contrat = proposition.contrat()
    code = gabarits.generer_flow(contrat)
    proposition.ecrire(fichier_flow(contrat), code)
    proposition.ecrire(
        FICHIER_DEPLOIEMENT,
        yaml.safe_dump(gabarits.generer_deploiement(contrat), allow_unicode=True, sort_keys=False),
    )
    return {
        "fichiers": [fichier_flow(contrat), FICHIER_DEPLOIEMENT],
        **validations.valider_flow(code).vers_dict(),
    }


@serveur.tool(annotations=ACTION)
def generer_modeles_dbt(sujet: str) -> dict:
    """Instancie staging, mart et schema.yml dbt depuis le contrat, les écrit et les valide."""
    proposition = Proposition(sujet)
    contrat = proposition.contrat()
    fichiers = {
        f"{gabarits.nom_staging(contrat)}.sql": gabarits.generer_staging_sql(contrat),
        f"{gabarits.nom_mart(contrat)}.sql": gabarits.generer_mart_sql(contrat),
        FICHIER_SCHEMA: gabarits.generer_schema_yml(contrat),
    }
    verdicts = {}
    for nom, contenu in fichiers.items():
        proposition.ecrire(nom, contenu)
        verdicts[nom] = valider_fichier(proposition, nom, contenu).vers_dict()
    return {"ok": all(v["ok"] for v in verdicts.values()), "fichiers": verdicts}


@serveur.tool(annotations=ACTION)
def generer_dashboard(sujet: str) -> dict:
    """Instancie la spécification du tableau de bord Superset (dashboard.json) et la valide."""
    proposition = Proposition(sujet)
    contrat = proposition.contrat()
    spec = gabarits.generer_dashboard(contrat)
    contenu = json.dumps(spec, ensure_ascii=False, indent=2)
    proposition.ecrire(FICHIER_DASHBOARD, contenu)
    verdict = valider_fichier(proposition, FICHIER_DASHBOARD, contenu)
    return {
        "fichier": FICHIER_DASHBOARD,
        "apercu": validations.rendre_apercu_dashboard(spec),
        **verdict.vers_dict(),
    }


@serveur.tool(annotations=ACTION)
def ecrire_fichier_proposition(sujet: str, nom: str, contenu: str) -> dict:
    """Remplace un fichier de la proposition (retouche d'un SQL, d'une description…) puis le valide.

    Args:
        sujet: Sujet de la proposition.
        nom: Nom de fichier sans dossier (.py, .sql, .yml, .json, .md).
        contenu: Contenu complet du fichier.
    """
    proposition = Proposition(sujet)
    proposition.ecrire(nom, contenu)
    return {"fichier": nom, **valider_fichier(proposition, nom, contenu).vers_dict()}


@serveur.tool(annotations=LECTURE_SEULE)
def exemple_contrat() -> dict:
    """Exemple complet de contrat de données valide, à imiter."""
    return EXEMPLE_CONTRAT
