"""Tests des flows d'ingestion (transformations pures, sans réseau ni base)."""

from ingestion.communes import mettre_en_forme
from ingestion.hydrometrie import decouper


def test_mettre_en_forme_aplatit_le_json_geo_api() -> None:
    communes = [
        {
            "code": "24322",
            "nom": "Périgueux",
            "codeDepartement": "24",
            "codeRegion": "75",
            "codesPostaux": ["24000"],
            "population": 29055,
            "surface": 1012.02,
            "centre": {"type": "Point", "coordinates": [0.7184, 45.1911]},
        },
        {
            "code": "24037",
            "nom": "Bergerac",
            "codeDepartement": "24",
            "codeRegion": "75",
            "codesPostaux": ["24100", "24101"],
            "population": 26833,
            "surface": 5614.0,
            "centre": {"type": "Point", "coordinates": [0.4817, 44.8536]},
        },
    ]

    df = mettre_en_forme.fn(communes)

    assert df.columns == [
        "code_insee",
        "nom",
        "code_departement",
        "code_region",
        "codes_postaux",
        "population",
        "surface_ha",
        "longitude",
        "latitude",
    ]
    assert df.height == 2
    bergerac = df.row(1, named=True)
    assert bergerac["codes_postaux"] == "24100,24101"
    assert bergerac["longitude"] == 0.4817
    assert bergerac["latitude"] == 44.8536


def test_decouper_respecte_la_taille_et_garde_le_reste() -> None:
    assert decouper(["a", "b", "c", "d", "e"], 2) == [["a", "b"], ["c", "d"], ["e"]]
    assert decouper([], 3) == []
    assert decouper(["a"], 10) == [["a"]]
