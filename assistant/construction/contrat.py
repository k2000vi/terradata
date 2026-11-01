"""Contrat de données : la seule chose que les agents se transmettent.

Le contrat décrit une source open data et la table `brut.<sujet>` qu'elle produira :
colonnes typées, clé, colonne temporelle, rattachement communal. Il est produit par
l'agent ingestion, lu par l'agent modélisation (qui en déduit staging, mart et tests)
puis par l'agent restitution (qui en déduit métriques et graphiques).

Exemple :
    contrat = ContratDonnees.model_validate(yaml.safe_load(texte))
    sauvegarder(contrat, Path("propositions/piezometrie/contrat.yml"))
"""

import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator

TypeColonne = Literal["texte", "entier", "decimal", "booleen", "date", "horodatage"]
FormatSource = Literal["csv", "json", "geojson", "api_hubeau"]
Frequence = Literal["ponctuelle", "quotidienne", "hebdomadaire", "mensuelle", "annuelle"]

MOTIF_IDENTIFIANT = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
TYPES_NUMERIQUES = ("entier", "decimal")
TYPES_TEMPORELS = ("date", "horodatage")

# Correspondance type du contrat -> type SQL PostgreSQL (staging) et type Polars (flow).
TYPES_SQL: dict[str, str] = {
    "texte": "text",
    "entier": "bigint",
    "decimal": "double precision",
    "booleen": "boolean",
    "date": "date",
    "horodatage": "timestamp",
}
TYPES_POLARS: dict[str, str] = {
    "texte": "pl.Utf8",
    "entier": "pl.Int64",
    "decimal": "pl.Float64",
    "booleen": "pl.Boolean",
    "date": "pl.Date",
    "horodatage": "pl.Datetime",
}


def est_identifiant(valeur: str) -> bool:
    """Vrai si `valeur` est un nom SQL/Python sûr en minuscules (snake_case)."""
    return bool(MOTIF_IDENTIFIANT.match(valeur))


class Colonne(BaseModel):
    """Une colonne de la table brute, renommée en snake_case français."""

    nom: str = Field(description="Nom cible en snake_case (ex. code_commune_insee)")
    nom_source: str = Field(description="Nom exact du champ dans la source")
    type: TypeColonne
    description: str = ""
    obligatoire: bool = Field(default=False, description="Produit un test dbt not_null")

    @field_validator("nom")
    @classmethod
    def valider_nom(cls, valeur: str) -> str:
        if not est_identifiant(valeur):
            raise ValueError(f"nom de colonne invalide « {valeur} » : attendu snake_case minuscule")
        return valeur


class Source(BaseModel):
    """Où et comment lire la donnée (open data sans authentification)."""

    url: str = Field(description="URL http(s) publique du fichier ou de l'API")
    format: FormatSource
    chemin_donnees: str = Field(default="", description="Clé JSON contenant la liste (ex. data)")
    separateur: str = Field(default=",", description="Séparateur CSV")
    parametres: dict[str, str] = Field(default_factory=dict, description="Paramètres de requête API")
    editeur: str = ""
    licence: str = Field(default="", description="Ex. Licence Ouverte 2.0")

    @field_validator("url")
    @classmethod
    def valider_url(cls, valeur: str) -> str:
        if not valeur.startswith(("http://", "https://")):
            raise ValueError(f"URL de source invalide « {valeur} » : http(s) attendu")
        return valeur


class ContratDonnees(BaseModel):
    """Contrat complet d'une nouvelle source : identité, source, colonnes, clés d'analyse."""

    sujet: str = Field(description="Identifiant court snake_case, nom de la table brut.<sujet>")
    titre: str = Field(min_length=3, description="Titre lisible (ex. Stations piézométriques)")
    description: str = Field(min_length=10)
    source: Source
    colonnes: list[Colonne] = Field(min_length=1)
    cle: list[str] = Field(min_length=1, description="Colonnes identifiant une ligne (test unique)")
    colonne_temps: str | None = Field(default=None, description="Colonne date/horodatage pour les courbes")
    colonne_insee: str | None = Field(default=None, description="Colonne code INSEE pour joindre dim_commune")
    colonne_longitude: str | None = None
    colonne_latitude: str | None = None
    colonnes_mesure: list[str] = Field(default_factory=list, description="Colonnes numériques à agréger")
    frequence: Frequence = "ponctuelle"

    @field_validator("sujet")
    @classmethod
    def valider_sujet(cls, valeur: str) -> str:
        if not est_identifiant(valeur):
            raise ValueError(f"sujet invalide « {valeur} » : attendu snake_case minuscule (ex. piezometrie)")
        return valeur

    @model_validator(mode="after")
    def valider_coherence(self) -> "ContratDonnees":
        noms = [colonne.nom for colonne in self.colonnes]
        doublons = {nom for nom in noms if noms.count(nom) > 1}
        if doublons:
            raise ValueError(f"colonnes en double : {', '.join(sorted(doublons))}")
        types = {colonne.nom: colonne.type for colonne in self.colonnes}

        references = {
            "cle": self.cle,
            "colonne_temps": [self.colonne_temps] if self.colonne_temps else [],
            "colonne_insee": [self.colonne_insee] if self.colonne_insee else [],
            "colonne_longitude": [self.colonne_longitude] if self.colonne_longitude else [],
            "colonne_latitude": [self.colonne_latitude] if self.colonne_latitude else [],
            "colonnes_mesure": self.colonnes_mesure,
        }
        for champ, valeurs in references.items():
            inconnues = [v for v in valeurs if v not in types]
            if inconnues:
                raise ValueError(f"{champ} référence des colonnes absentes : {', '.join(inconnues)}")

        if self.colonne_temps and types[self.colonne_temps] not in TYPES_TEMPORELS:
            raise ValueError(f"colonne_temps « {self.colonne_temps} » doit être de type date ou horodatage")
        if self.colonne_insee and types[self.colonne_insee] != "texte":
            raise ValueError(f"colonne_insee « {self.colonne_insee} » doit être de type texte")
        mauvaises_mesures = [m for m in self.colonnes_mesure if types[m] not in TYPES_NUMERIQUES]
        if mauvaises_mesures:
            raise ValueError(f"colonnes_mesure non numériques : {', '.join(mauvaises_mesures)}")
        if (self.colonne_longitude is None) != (self.colonne_latitude is None):
            raise ValueError("colonne_longitude et colonne_latitude vont ensemble")
        return self

    @property
    def est_temporel(self) -> bool:
        """Vrai si le mart aura un grain temporel (courbe possible)."""
        return self.colonne_temps is not None

    @property
    def est_geographique(self) -> bool:
        """Vrai si un point PostGIS peut être construit."""
        return self.colonne_longitude is not None

    def colonne(self, nom: str) -> Colonne:
        """Retourne la colonne nommée (KeyError si absente)."""
        for colonne in self.colonnes:
            if colonne.nom == nom:
                return colonne
        raise KeyError(f"colonne inconnue « {nom} » dans le contrat {self.sujet}")


def vers_yaml(contrat: ContratDonnees) -> str:
    """Sérialise le contrat en YAML lisible (ordre des champs conservé, accents intacts)."""
    return yaml.safe_dump(contrat.model_dump(mode="json"), allow_unicode=True, sort_keys=False, width=100)


def depuis_yaml(texte: str) -> ContratDonnees:
    """Charge et valide un contrat depuis son texte YAML.

    Raises:
        ValueError: si le YAML est invalide ou si le contrat est incohérent.
    """
    try:
        donnees = yaml.safe_load(texte)
    except yaml.YAMLError as erreur:
        raise ValueError(f"contrat.yml illisible : {erreur}") from None
    if not isinstance(donnees, dict):
        raise ValueError("contrat.yml doit contenir un objet YAML")
    return ContratDonnees.model_validate(donnees)


def sauvegarder(contrat: ContratDonnees, chemin: Path) -> None:
    """Écrit `contrat.yml` (crée le dossier parent)."""
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(vers_yaml(contrat), encoding="utf-8")


def charger(chemin: Path) -> ContratDonnees:
    """Lit un `contrat.yml` existant.

    Raises:
        FileNotFoundError: si le fichier n'existe pas (l'agent ingestion n'a pas encore produit le contrat).
    """
    if not chemin.exists():
        raise FileNotFoundError(f"contrat absent : {chemin} (lancez d'abord l'agent ingestion)")
    return depuis_yaml(chemin.read_text(encoding="utf-8"))


# Contrat de référence (Hub'Eau piézométrie) : montré au modèle comme exemple et utilisé par les tests.
EXEMPLE_CONTRAT: dict = {
    "sujet": "piezometrie_stations",
    "titre": "Stations piézométriques",
    "description": "Points de mesure du niveau des nappes souterraines (ADES via Hub'Eau), une ligne par station.",  # noqa: E501
    "source": {
        "url": "https://hubeau.eaufrance.fr/api/v1/niveaux_nappes/stations",
        "format": "api_hubeau",
        "chemin_donnees": "data",
        "parametres": {"code_departement": "24"},
        "editeur": "BRGM / Hub'Eau",
        "licence": "Licence Ouverte 2.0",
    },
    "colonnes": [
        {
            "nom": "code_bss",
            "nom_source": "code_bss",
            "type": "texte",
            "description": "Code BSS de la station",
            "obligatoire": True,
        },
        {
            "nom": "code_commune_insee",
            "nom_source": "code_commune_insee",
            "type": "texte",
            "description": "Commune de la station (code INSEE)",
        },
        {
            "nom": "nom_commune",
            "nom_source": "nom_commune",
            "type": "texte",
            "description": "Nom de la commune",
        },
        {
            "nom": "date_debut_mesure",
            "nom_source": "date_debut_mesure",
            "type": "date",
            "description": "Première mesure disponible",
        },
        {
            "nom": "altitude_station",
            "nom_source": "altitude_station",
            "type": "decimal",
            "description": "Altitude du repère (m NGF)",
        },
        {
            "nom": "nb_mesures_piezo",
            "nom_source": "nb_mesures_piezo",
            "type": "entier",
            "description": "Nombre de mesures piézométriques",
        },
        {"nom": "longitude", "nom_source": "x", "type": "decimal", "description": "Longitude WGS84"},
        {"nom": "latitude", "nom_source": "y", "type": "decimal", "description": "Latitude WGS84"},
    ],
    "cle": ["code_bss"],
    "colonne_temps": None,
    "colonne_insee": "code_commune_insee",
    "colonne_longitude": "longitude",
    "colonne_latitude": "latitude",
    "colonnes_mesure": ["nb_mesures_piezo", "altitude_station"],
    "frequence": "annuelle",
}
