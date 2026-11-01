"""Inspection d'une source open data : échantillon, format, types, contrat proposé.

L'agent ingestion appelle `inspecter` puis ajuste le contrat proposé (titres,
descriptions, clé) avant de le valider. L'inférence est volontairement simple :
quelques centaines de lignes suffisent pour deviner des types, et le modèle corrige
le reste.
"""

import csv
import io
import json
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime

import httpx

from assistant.construction.contrat import FormatSource, TypeColonne, est_identifiant

TAILLE_MAX_OCTETS = 512_000
LIGNES_MAX = 200
DELAI_SECONDES = 30
MOTS_INSEE = ("code_insee", "insee", "code_commune")
MOTS_LONGITUDE = ("longitude", "lon", "lng", "x")
MOTS_LATITUDE = ("latitude", "lat", "y")
MOTS_CLE = ("id", "code", "identifiant", "numero", "num")


@dataclass
class Inspection:
    """Résultat d'une inspection : ce que l'agent doit savoir pour écrire le contrat."""

    url: str
    format: FormatSource
    type_contenu: str
    nb_lignes_echantillon: int
    apercu: list[dict]
    contrat_propose: dict
    avertissements: list[str] = field(default_factory=list)


def nom_snake(nom_source: str) -> str:
    """Transforme un en-tête quelconque en identifiant snake_case sans accent.

    Exemple :
        >>> nom_snake("Code INSEE (commune)")
        'code_insee_commune'
    """
    sans_accent = unicodedata.normalize("NFKD", nom_source).encode("ascii", "ignore").decode()
    propre = re.sub(r"[^a-z0-9]+", "_", sans_accent.lower()).strip("_")
    if not propre:
        propre = "colonne"
    if propre[0].isdigit():
        propre = f"c_{propre}"
    return propre[:63]


def est_entier(valeur: str) -> bool:
    return bool(re.fullmatch(r"[+-]?\d{1,18}", valeur))


def est_decimal(valeur: str) -> bool:
    return bool(re.fullmatch(r"[+-]?(\d+[.,]\d*|\d*[.,]\d+)([eE][+-]?\d+)?", valeur))


def est_date(valeur: str) -> bool:
    try:
        date.fromisoformat(valeur[:10])
    except ValueError:
        return False
    return len(valeur) == 10


def est_horodatage(valeur: str) -> bool:
    try:
        datetime.fromisoformat(valeur.replace("Z", "+00:00"))
    except ValueError:
        return False
    return len(valeur) > 10


def inferer_type(valeurs: list[object], nom: str = "") -> TypeColonne:
    """Devine le type le plus strict compatible avec toutes les valeurs non vides.

    Les colonnes dont le nom évoque un code (INSEE, postal, station) restent du texte :
    un code `24001` n'est pas un nombre et ne doit pas perdre son zéro initial.
    """
    textes = [str(v).strip() for v in valeurs if v not in (None, "")]
    if not textes:
        return "texte"
    if any(mot in nom for mot in ("code", "insee", "siret", "siren", "postal", "numero")):
        return "texte"
    if all(isinstance(v, bool) for v in valeurs if v is not None):
        return "booleen"
    if all(t.lower() in ("true", "false", "oui", "non", "vrai", "faux") for t in textes):
        return "booleen"
    if all(est_entier(t) for t in textes):
        return "entier"
    if all(est_entier(t) or est_decimal(t) for t in textes):
        return "decimal"
    if all(est_date(t) for t in textes):
        return "date"
    if all(est_date(t) or est_horodatage(t) for t in textes):
        return "horodatage"
    return "texte"


def telecharger_echantillon(url: str, parametres: dict[str, str] | None = None) -> tuple[str, bytes]:
    """Lit au plus `TAILLE_MAX_OCTETS` du début de la ressource.

    Raises:
        ValueError: si la source est injoignable ou refuse la requête.
    """
    try:
        with httpx.Client(timeout=DELAI_SECONDES, follow_redirects=True) as client:
            with client.stream("GET", url, params=parametres or None) as reponse:
                if reponse.status_code >= 400:
                    raise ValueError(f"la source {url} a répondu {reponse.status_code}")
                type_contenu = reponse.headers.get("content-type", "")
                tampon = bytearray()
                for morceau in reponse.iter_bytes():
                    tampon.extend(morceau)
                    if len(tampon) >= TAILLE_MAX_OCTETS:
                        break
    except httpx.HTTPError as erreur:
        raise ValueError(f"source injoignable {url} : {erreur}") from None
    return type_contenu, bytes(tampon)


def detecter_format(url: str, type_contenu: str, debut: str) -> FormatSource:
    """Choisit le lecteur à partir de l'URL, de l'en-tête HTTP et des premiers caractères."""
    if "hubeau.eaufrance.fr/api" in url:
        return "api_hubeau"
    texte = debut.lstrip()
    if "geo+json" in type_contenu or '"FeatureCollection"' in texte[:300] or url.endswith(".geojson"):
        return "geojson"
    if "json" in type_contenu or texte.startswith(("{", "[")) or url.endswith(".json"):
        return "json"
    return "csv"


def decoder(octets: bytes) -> str:
    """UTF-8 d'abord, latin-1 en secours (fréquent sur data.gouv.fr)."""
    try:
        return octets.decode("utf-8")
    except UnicodeDecodeError:
        return octets.decode("latin-1")


def lire_csv(texte: str) -> tuple[list[dict], str]:
    """Lit un CSV en devinant le séparateur ; ignore la dernière ligne, souvent tronquée."""
    lignes = texte.splitlines()
    if len(lignes) > 1:
        lignes = lignes[:-1]
    try:
        dialecte = csv.Sniffer().sniff("\n".join(lignes[:20]), delimiters=",;\t|")
        separateur = dialecte.delimiter
    except csv.Error:
        separateur = ";" if lignes and lignes[0].count(";") > lignes[0].count(",") else ","
    lecteur = csv.DictReader(io.StringIO("\n".join(lignes)), delimiter=separateur)
    return [dict(ligne) for _, ligne in zip(range(LIGNES_MAX), lecteur, strict=False)], separateur


def extraire_liste_json(donnees: object, chemin: str) -> tuple[list, str]:
    """Trouve la liste d'enregistrements dans un JSON (racine, clé donnée ou première liste)."""
    if isinstance(donnees, list):
        return donnees, ""
    if not isinstance(donnees, dict):
        raise ValueError("JSON inattendu : ni liste ni objet")
    if chemin and isinstance(donnees.get(chemin), list):
        return donnees[chemin], chemin
    for cle, valeur in donnees.items():
        if isinstance(valeur, list) and valeur and isinstance(valeur[0], dict):
            return valeur, cle
    raise ValueError(f"aucune liste d'enregistrements trouvée dans le JSON (clés : {', '.join(donnees)})")


def aplatir_geojson(entites: list[dict]) -> list[dict]:
    """Une ligne par entité : propriétés + longitude/latitude du point (ou du premier sommet)."""
    lignes = []
    for entite in entites:
        ligne = dict(entite.get("properties") or {})
        geometrie = entite.get("geometry") or {}
        coordonnees = geometrie.get("coordinates")
        while isinstance(coordonnees, list) and coordonnees and isinstance(coordonnees[0], list):
            coordonnees = coordonnees[0]
        if isinstance(coordonnees, list) and len(coordonnees) >= 2:
            ligne["longitude"], ligne["latitude"] = coordonnees[0], coordonnees[1]
        lignes.append(ligne)
    return lignes


def lire_json(texte: str, format_source: FormatSource, chemin: str) -> tuple[list[dict], str]:
    """Décode un JSON éventuellement tronqué par l'échantillonnage."""
    try:
        donnees = json.loads(texte)
    except json.JSONDecodeError:
        donnees = json.loads(reparer_json_tronque(texte))
    if format_source == "geojson":
        liste, _ = extraire_liste_json(donnees, "features")
        return aplatir_geojson(liste[:LIGNES_MAX]), "features"
    liste, chemin_trouve = extraire_liste_json(donnees, chemin or "data")
    lignes = [aplatir_dict(e) for e in liste[:LIGNES_MAX] if isinstance(e, dict)]
    return lignes, chemin_trouve


def reparer_json_tronque(texte: str) -> str:
    """Coupe au dernier objet complet d'une liste tronquée puis referme les crochets ouverts."""
    position = texte.rfind("},")
    if position == -1:
        raise ValueError("JSON tronqué irréparable : réduisez la taille demandée (paramètre size)")
    tronque = texte[: position + 1]
    ouverts = tronque.count("[") - tronque.count("]")
    accolades = tronque.count("{") - tronque.count("}")
    return tronque + "]" * ouverts + "}" * accolades


def aplatir_dict(enregistrement: dict) -> dict:
    """Garde les scalaires ; les sous-objets « geometry » deviennent longitude/latitude."""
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


def choisir(noms: list[str], mots: tuple[str, ...], types: dict[str, str], type_attendu: str) -> str | None:
    """Première colonne dont le nom contient un des mots et dont le type convient."""
    for mot in mots:
        for nom in noms:
            if (nom == mot or mot in nom.split("_")) and types[nom] == type_attendu:
                return nom
    return None


def proposer_cle(noms: list[str], lignes: list[dict], noms_sources: dict[str, str]) -> list[str]:
    """Une colonne « code »/« id » unique sur l'échantillon ; sinon la première colonne."""
    for nom in noms:
        if any(mot in nom.split("_") for mot in MOTS_CLE):
            valeurs = [ligne.get(noms_sources[nom]) for ligne in lignes]
            if len(set(map(str, valeurs))) == len(valeurs):
                return [nom]
    return [noms[0]] if noms else []


def proposer_contrat(sujet: str, url: str, format_source: FormatSource, lignes: list[dict], **source) -> dict:
    """Construit un brouillon de contrat à partir des lignes échantillonnées."""
    noms_sources: dict[str, str] = {}
    colonnes = []
    for nom_source in lignes[0].keys():
        nom = nom_snake(nom_source)
        if nom in noms_sources:
            nom = f"{nom}_{len(noms_sources)}"
        noms_sources[nom] = nom_source
        valeurs = [ligne.get(nom_source) for ligne in lignes]
        type_colonne = inferer_type(valeurs, nom)
        colonnes.append({"nom": nom, "nom_source": nom_source, "type": type_colonne, "description": ""})
    noms = list(noms_sources)
    types = {c["nom"]: c["type"] for c in colonnes}

    cle = proposer_cle(noms, lignes, noms_sources)
    colonne_insee = choisir(noms, MOTS_INSEE, types, "texte")
    if colonne_insee is None:
        colonne_insee = next((n for n in noms if "insee" in n and types[n] == "texte"), None)
    longitude = choisir(noms, MOTS_LONGITUDE, types, "decimal")
    latitude = choisir(noms, MOTS_LATITUDE, types, "decimal")
    temps = next((n for n in noms if types[n] in ("date", "horodatage")), None)
    exclues = set(cle) | {colonne_insee, longitude, latitude}
    coordonnees = {n for n in noms if n in MOTS_LONGITUDE or n in MOTS_LATITUDE}
    mesures = [n for n in noms if types[n] in ("entier", "decimal") and n not in exclues | coordonnees]
    for colonne in colonnes:
        colonne["obligatoire"] = colonne["nom"] in cle

    return {
        "sujet": sujet,
        "titre": sujet.replace("_", " ").capitalize(),
        "description": f"Source open data {url} chargée dans brut.{sujet}.",
        "source": {"url": url, "format": format_source, **source},
        "colonnes": colonnes,
        "cle": cle,
        "colonne_temps": temps,
        "colonne_insee": colonne_insee,
        "colonne_longitude": longitude if longitude and latitude else None,
        "colonne_latitude": latitude if longitude and latitude else None,
        "colonnes_mesure": mesures[:5],
        "frequence": "ponctuelle",
    }


def inspecter(
    url: str, sujet: str, parametres: dict[str, str] | None = None, chemin_donnees: str = ""
) -> Inspection:
    """Télécharge un échantillon et en déduit un contrat proposé.

    Args:
        url: URL publique de la source.
        sujet: Identifiant snake_case de la future table `brut.<sujet>`.
        parametres: Paramètres de requête (API) ; pour Hub'Eau, `size` est borné à 200.
        chemin_donnees: Clé JSON contenant les enregistrements (vide = détection).

    Raises:
        ValueError: source injoignable, format illisible ou sujet invalide.
    """
    if not est_identifiant(sujet):
        raise ValueError(f"sujet invalide « {sujet} » : attendu snake_case minuscule, ex. qualite_eau")
    parametres = dict(parametres or {})
    if "hubeau.eaufrance.fr" in url:
        parametres["size"] = str(min(int(parametres.get("size", LIGNES_MAX)), LIGNES_MAX))
    type_contenu, octets = telecharger_echantillon(url, parametres)
    texte = decoder(octets)
    format_source = detecter_format(url, type_contenu, texte[:500])
    avertissements: list[str] = []

    details: dict = {}
    if format_source == "csv":
        lignes, separateur = lire_csv(texte)
        details["separateur"] = separateur
    else:
        lignes, chemin_trouve = lire_json(texte, format_source, chemin_donnees)
        details["chemin_donnees"] = chemin_trouve
        # `size` ne sert qu'à l'échantillon : le flow pagine lui-même.
        parametres_flow = {k: v for k, v in parametres.items() if k != "size"}
        if parametres_flow:
            details["parametres"] = parametres_flow
    if not lignes:
        raise ValueError(f"aucune ligne lisible dans {url} (format détecté : {format_source})")
    if len(octets) >= TAILLE_MAX_OCTETS:
        avertissements.append("source volumineuse : seul le début a été analysé, les types sont indicatifs")

    contrat = proposer_contrat(sujet, url, format_source, lignes, **details)
    if contrat["colonne_insee"] is None:
        avertissements.append("aucune colonne code INSEE détectée : pas de jointure dim_commune ni de RLS")
    return Inspection(
        url=url,
        format=format_source,
        type_contenu=type_contenu,
        nb_lignes_echantillon=len(lignes),
        apercu=lignes[:3],
        contrat_propose=contrat,
        avertissements=avertissements,
    )
