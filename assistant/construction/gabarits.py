"""Gabarits : du contrat de données au code, sans intervention du modèle.

Chaque fonction instancie un patron déjà présent dans terradata (flow Polars de
`flows/ingestion/`, `stg_*.sql` / `fct_*.sql` de `dbt/models/`, graphiques de
`scripts/superset_provisionner.py`). Le modèle de langage choisit *quoi* (le contrat) ;
le code *comment* reste déterministe, donc relisible et testable.
"""

import json

import yaml

from assistant.construction.contrat import TYPES_SQL, Colonne, ContratDonnees

AGREGATS_PAR_DEFAUT = {"entier": "SUM", "decimal": "AVG"}


# --- Flow Prefect -----------------------------------------------------------------------
def expression_polars(colonne: Colonne) -> str:
    """Expression Polars convertissant la colonne source (lue en texte) vers son type cible."""
    base = f'pl.col("{colonne.nom_source}").cast(pl.Utf8).str.strip_chars()'
    conversions = {
        "texte": base,
        "entier": f"{base}.cast(pl.Int64, strict=False)",
        "decimal": f'{base}.str.replace(",", ".").cast(pl.Float64, strict=False)',
        "booleen": f'{base}.str.to_lowercase().is_in(["true", "oui", "vrai", "1"])',
        "date": f"{base}.str.slice(0, 10).str.to_date(strict=False)",
        "horodatage": f'{base}.str.replace("Z$", "+00:00").str.to_datetime(strict=False)',
    }
    return conversions[colonne.type]


def bloc_telechargement(contrat: ContratDonnees) -> tuple[str, str]:
    """Imports et corps de la tâche de téléchargement selon le format de la source."""
    source = contrat.source
    if source.format == "csv":
        imports = "from outils.telechargement import telecharger_fichier"
        corps = (
            f'    chemin = telecharger_fichier(URL, "{contrat.sujet}.csv")\n'
            f'    return pl.read_csv(chemin, separator="{source.separateur}", infer_schema_length=0, '
            'encoding="utf8-lossy", truncate_ragged_lines=True)'
        )
        return imports, corps
    if source.format == "api_hubeau":
        imports = "from outils.telechargement import parcourir_pages_hubeau"
        corps = (
            '    lignes = parcourir_pages_hubeau(URL, {**PARAMETRES, "size": 10000})\n'
            "    return pl.from_dicts([aplatir(ligne) for ligne in lignes], infer_schema_length=None)"
        )
        return imports, corps
    imports = "from outils.telechargement import obtenir_json"
    if source.format == "geojson":
        extraction = (
            '    entites = reponse["features"] if isinstance(reponse, dict) else reponse\n'
            "    lignes = [aplatir_entite(entite) for entite in entites]"
        )
    else:
        chemin = source.chemin_donnees
        extraction = (
            f'    lignes = reponse["{chemin}"] if isinstance(reponse, dict) else reponse\n'
            if chemin
            else "    lignes = reponse if isinstance(reponse, list) else next(iter(reponse.values()))\n"
        ) + "    lignes = [aplatir(ligne) for ligne in lignes]"
    corps = f"    reponse = obtenir_json(URL, PARAMETRES or None)\n{extraction}\n" + (
        "    return pl.from_dicts(lignes, infer_schema_length=None)"
    )
    return imports, corps


AIDES_APLATISSEMENT = '''

def aplatir(enregistrement: dict) -> dict:
    """Garde les scalaires ; une géométrie ponctuelle devient longitude/latitude, le reste du JSON texte."""
    ligne: dict = {}
    for cle, valeur in enregistrement.items():
        if cle == "geometry" and isinstance(valeur, dict):
            coordonnees = valeur.get("coordinates") or []
            if len(coordonnees) >= 2 and not isinstance(coordonnees[0], list):
                ligne.setdefault("longitude", coordonnees[0])
                ligne.setdefault("latitude", coordonnees[1])
        elif isinstance(valeur, (dict, list)):
            ligne[cle] = json.dumps(valeur, ensure_ascii=False) if valeur else None
        else:
            ligne[cle] = valeur
    return ligne


def aplatir_entite(entite: dict) -> dict:
    """Entité GeoJSON : propriétés + point (premier sommet pour les lignes et polygones)."""
    ligne = aplatir(entite.get("properties") or {})
    coordonnees = (entite.get("geometry") or {}).get("coordinates")
    while isinstance(coordonnees, list) and coordonnees and isinstance(coordonnees[0], list):
        coordonnees = coordonnees[0]
    if isinstance(coordonnees, list) and len(coordonnees) >= 2:
        ligne["longitude"], ligne["latitude"] = coordonnees[0], coordonnees[1]
    return ligne
'''


def generer_flow(contrat: ContratDonnees) -> str:
    """Flow Prefect `ingestion-<sujet>` sur le patron de `flows/ingestion/communes.py`."""
    imports_telechargement, corps_telechargement = bloc_telechargement(contrat)
    selections = "\n".join(f"        {c.nom}={expression_polars(c)}," for c in contrat.colonnes)
    nom_flow = f"ingestion-{contrat.sujet.replace('_', '-')}"
    parametres = json.dumps(contrat.source.parametres, ensure_ascii=False)
    aides = AIDES_APLATISSEMENT if contrat.source.format != "csv" else ""
    import_json = "import json\n\n" if aides else ""
    editeur = contrat.source.editeur or "open data"
    licence = contrat.source.licence or "licence à vérifier"
    return f'''"""Ingestion : {contrat.titre}.

Source : {contrat.source.url} ({editeur}, {licence}).
Cible : `brut.{contrat.sujet}`, {contrat.description}

Généré par l'agent de construction terradata à partir de `contrat.yml` ; relu par un humain.
"""

{import_json}import polars as pl
from prefect import flow, get_run_logger, task

from outils.chargement import deposer_dans_le_lac, ecrire_table
from outils.lineage import dataset_http, dataset_postgres, dataset_s3, publier_lineage
{imports_telechargement}

URL = "{contrat.source.url}"
PARAMETRES: dict[str, str | int] = {parametres}
{aides}

@task(retries=3, retry_delay_seconds=10)
def telecharger() -> pl.DataFrame:
    """Lit la source telle quelle (toutes les colonnes en texte, converties ensuite)."""
{corps_telechargement}


@task
def mettre_en_forme(brut: pl.DataFrame) -> pl.DataFrame:
    """Renomme et type les colonnes selon le contrat de données."""
    return brut.select(
{selections}
    )


@flow(name="{nom_flow}")
def {contrat.sujet}() -> int:
    """Charge `brut.{contrat.sujet}` et publie le lineage.

    Returns:
        Nombre de lignes chargées.
    """
    journal = get_run_logger()
    df = mettre_en_forme(telecharger())
    uri = deposer_dans_le_lac(df, "{contrat.sujet}")
    nb_lignes = ecrire_table(df, "brut", "{contrat.sujet}")
    journal.info("brut.{contrat.sujet} : %d lignes chargées", nb_lignes)
    publier_lineage(
        "{nom_flow}",
        entrees=[dataset_http(URL)],
        sorties=[dataset_s3(uri), dataset_postgres("brut", "{contrat.sujet}", df.schema)],
        nb_lignes=nb_lignes,
        description="{contrat.titre} vers brut.{contrat.sujet}.",
    )
    return nb_lignes


if __name__ == "__main__":
    {contrat.sujet}()
'''


def generer_deploiement(contrat: ContratDonnees) -> dict:
    """Entrée à ajouter dans `flows/prefect.yaml` lors de l'application."""
    return {
        "name": "demo",
        "description": f"{contrat.titre} ({contrat.source.editeur or 'open data'}).",
        "entrypoint": f"ingestion/{contrat.sujet}.py:{contrat.sujet}",
        "work_pool": {"name": "demo"},
        "tags": ["ingestion", "agent"],
    }


# --- Modèles dbt ---------------------------------------------------------------------
def nom_staging(contrat: ContratDonnees) -> str:
    return f"stg_{contrat.sujet}"


def nom_mart(contrat: ContratDonnees) -> str:
    """`fct_` si le sujet porte des mesures ou un grain temporel, `dim_` sinon."""
    prefixe = "fct" if contrat.colonnes_mesure or contrat.est_temporel else "dim"
    return f"{prefixe}_{contrat.sujet}"


def generer_staging_sql(contrat: ContratDonnees) -> str:
    """Vue staging : types sûrs, point PostGIS si géographique, filtre sur la clé."""
    lignes = []
    for colonne in contrat.colonnes:
        type_sql = TYPES_SQL[colonne.type]
        lignes.append(
            f"    {colonne.nom}" if type_sql == "text" else f"    {colonne.nom}::{type_sql} as {colonne.nom}"
        )
    if contrat.est_geographique:
        lignes.append(
            f"    st_setsrid(st_makepoint({contrat.colonne_longitude}, {contrat.colonne_latitude}), 4326)"
            "::geography as geo_point"
        )
    filtre = " and ".join(f"{nom} is not null" for nom in contrat.cle)
    return (
        f"-- {contrat.titre} : types sûrs depuis brut.{contrat.sujet}.\n"
        "select\n" + ",\n".join(lignes) + "\n"
        f"from {{{{ source('brut', '{contrat.sujet}') }}}}\n"
        f"where {filtre}\n"
    )


def generer_mart_sql(contrat: ContratDonnees) -> str:
    """Mart : la vue staging enrichie de la commune et du territoire (RLS) si un code INSEE existe."""
    colonnes = [f"    s.{colonne.nom}" for colonne in contrat.colonnes]
    if contrat.est_geographique:
        colonnes.append("    s.geo_point")
    if contrat.colonne_insee:
        noms = {c.nom for c in contrat.colonnes}
        alias_commune = "nom_commune_ref" if "nom_commune" in noms else "nom_commune"
        colonnes += [f"    c.nom as {alias_commune}", "    c.code_territoire"]
        jointure = (
            f"left join {{{{ ref('dim_commune') }}}} as c on s.{contrat.colonne_insee} = c.code_insee\n"
        )
    else:
        jointure = ""
    return (
        f"-- {contrat.titre} : grain = {', '.join(contrat.cle)}"
        + (" ; rattaché à la commune et au territoire (RLS).\n" if contrat.colonne_insee else ".\n")
        + "select\n"
        + ",\n".join(colonnes)
        + f"\nfrom {{{{ ref('{nom_staging(contrat)}') }}}} as s\n"
        + jointure
    )


def tests_colonne(contrat: ContratDonnees, colonne: Colonne, dans_mart: bool) -> list:
    """Tests dbt génériques déduits du contrat."""
    tests: list = []
    if colonne.obligatoire or colonne.nom in contrat.cle:
        tests.append("not_null")
    if contrat.cle == [colonne.nom]:
        tests.append("unique")
    if colonne.nom == contrat.colonne_insee:
        tests.append(
            {"dbt_expectations.expect_column_values_to_match_regex": {"regex": "^([0-9]{5}|2[AB][0-9]{3})$"}}
        )
        if dans_mart:
            tests.append(
                {
                    "relationships": {
                        "to": "ref('dim_commune')",
                        "field": "code_insee",
                        "config": {"severity": "warn"},
                    }
                }
            )
    return tests


def description_colonne(colonne: Colonne) -> str:
    return colonne.description or f"Champ source « {colonne.nom_source} »."


def bloc_modele(contrat: ContratDonnees, nom: str, description: str, dans_mart: bool) -> dict:
    colonnes = []
    for colonne in contrat.colonnes:
        entree: dict = {"name": colonne.nom, "description": description_colonne(colonne)}
        tests = tests_colonne(contrat, colonne, dans_mart)
        if tests:
            entree["data_tests"] = tests
        colonnes.append(entree)
    if dans_mart and contrat.colonne_insee:
        noms = {c.nom for c in contrat.colonnes}
        alias_commune = "nom_commune_ref" if "nom_commune" in noms else "nom_commune"
        colonnes.append({"name": alias_commune, "description": "Nom de la commune (dim_commune)."})
        colonnes.append(
            {"name": "code_territoire", "description": "Territoire de la commune (filtre RLS Superset)."}
        )
    modele: dict = {"name": nom, "description": description, "columns": colonnes}
    if len(contrat.cle) > 1:
        modele["data_tests"] = [
            {"dbt_expectations.expect_compound_columns_to_be_unique": {"column_list": contrat.cle}}
        ]
    return modele


def generer_schema_yml(contrat: ContratDonnees) -> str:
    """`schema.yml` dbt : source brute + staging + mart, descriptions et tests."""
    source = {
        "name": "brut",
        "tables": [
            {
                "name": contrat.sujet,
                "description": f"{contrat.titre} ({contrat.source.editeur or 'open data'}).",
                "columns": [{"name": nom, "data_tests": ["not_null"]} for nom in contrat.cle],
            }
        ],
    }
    schema = {
        "version": 2,
        "sources": [source],
        "models": [
            bloc_modele(contrat, nom_staging(contrat), f"{contrat.titre} nettoyé : types sûrs.", False),
            bloc_modele(
                contrat, nom_mart(contrat), f"{contrat.description} Grain = {', '.join(contrat.cle)}.", True
            ),
        ],
    }
    return yaml.safe_dump(schema, allow_unicode=True, sort_keys=False, width=110)


# --- Tableau de bord Superset ---------------------------------------------------------
def libelle(nom: str) -> str:
    return nom.replace("_", " ").capitalize()


def generer_dashboard(contrat: ContratDonnees) -> dict:
    """Spécification du dashboard, interprétée par `scripts/construire_appliquer.py`.

    Trois graphiques au plus : un total, une courbe si grain temporel, un tableau.
    Règle RLS si une colonne territoire existe (code INSEE dans le contrat).
    """
    graphiques: list[dict] = []
    mesure_principale = None
    if contrat.colonnes_mesure:
        nom = contrat.colonnes_mesure[0]
        agregat = AGREGATS_PAR_DEFAUT[contrat.colonne(nom).type]
        mesure_principale = {"colonne": nom, "agregat": agregat, "libelle": libelle(nom)}
        graphiques.append(
            {
                "type": "total",
                "nom": f"{libelle(nom)} ({agregat.lower()})",
                "mesure": mesure_principale,
                "sous_titre": contrat.titre,
            }
        )
    else:
        graphiques.append(
            {
                "type": "total",
                "nom": f"Nombre de {libelle(contrat.sujet).lower()}",
                "mesure": {"colonne": contrat.cle[0], "agregat": "COUNT", "libelle": "Total"},
                "sous_titre": contrat.titre,
            }
        )
    if contrat.est_temporel and mesure_principale:
        graphiques.append(
            {
                "type": "courbe",
                "nom": f"{mesure_principale['libelle']} par jour",
                "colonne_temps": contrat.colonne_temps,
                "mesure": mesure_principale,
            }
        )
    colonnes_tableau = [c.nom for c in contrat.colonnes[:6]]
    if contrat.colonne_insee and "nom_commune" not in colonnes_tableau:
        colonnes_tableau = ["nom_commune", *colonnes_tableau][:6]
    tri = contrat.colonnes_mesure[0] if contrat.colonnes_mesure else colonnes_tableau[-1]
    graphiques.append(
        {
            "type": "tableau",
            "nom": f"Détail : {contrat.titre.lower()}",
            "colonnes": colonnes_tableau,
            "tri": tri,
            "limite": 50,
        }
    )
    return {
        "slug": contrat.sujet.replace("_", "-"),
        "titre": contrat.titre,
        "dataset": {"schema": "marts", "table": nom_mart(contrat)},
        "graphiques": graphiques,
        "rls": contrat.colonne_insee is not None,
        "role": "Territoire" if contrat.colonne_insee else None,
    }
