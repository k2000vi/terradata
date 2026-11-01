"""Dossier des propositions : la seule zone où les agents ont le droit d'écrire.

Chaque sujet possède son dossier `propositions/<sujet>/` ; tout chemin est résolu
puis vérifié à l'intérieur de ce dossier (pas de `..`, pas de lien symbolique sortant),
et seules quelques extensions sont acceptées. Le reste du dépôt n'est jamais touché par
les agents : l'application dans `flows/` et `dbt/` est un geste humain.
"""

import os
from dataclasses import dataclass
from pathlib import Path

from assistant.construction.contrat import ContratDonnees, charger, est_identifiant, sauvegarder

EXTENSIONS_AUTORISEES = (".py", ".sql", ".yml", ".yaml", ".json", ".md")
TAILLE_MAX_FICHIER = 200_000
FICHIER_CONTRAT = "contrat.yml"
FICHIER_RAPPORT = "RAPPORT.md"
FICHIER_DASHBOARD = "dashboard.json"


def racine() -> Path:
    """Dossier racine des propositions (`PROPOSITIONS_DIR`, défaut ./propositions)."""
    return Path(os.environ.get("PROPOSITIONS_DIR", "propositions")).resolve()


@dataclass(frozen=True)
class Proposition:
    """Accès borné au dossier d'un sujet."""

    sujet: str

    def __post_init__(self) -> None:
        if not est_identifiant(self.sujet):
            raise ValueError(f"sujet invalide « {self.sujet} » : attendu snake_case minuscule")

    @property
    def dossier(self) -> Path:
        return racine() / self.sujet

    def chemin(self, relatif: str) -> Path:
        """Résout un chemin relatif et refuse tout ce qui sort du dossier du sujet.

        Raises:
            ValueError: chemin absolu, remontée `..`, extension interdite ou sous-dossier.
        """
        if not relatif or relatif != Path(relatif).name:
            raise ValueError(
                f"chemin refusé « {relatif} » : seul un nom de fichier (sans dossier) est accepté"
            )
        if not relatif.endswith(EXTENSIONS_AUTORISEES):
            raise ValueError(f"extension refusée pour « {relatif} » : {', '.join(EXTENSIONS_AUTORISEES)}")
        cible = (self.dossier / relatif).resolve()
        if cible.parent != self.dossier.resolve():
            raise ValueError(f"chemin refusé « {relatif} » : hors du dossier {self.dossier}")
        return cible

    def ecrire(self, relatif: str, contenu: str) -> Path:
        """Écrit (ou remplace) un fichier de la proposition.

        Raises:
            ValueError: chemin refusé ou contenu trop volumineux.
        """
        if len(contenu) > TAILLE_MAX_FICHIER:
            raise ValueError(f"contenu trop volumineux pour « {relatif} » ({len(contenu)} caractères)")
        cible = self.chemin(relatif)
        cible.parent.mkdir(parents=True, exist_ok=True)
        cible.write_text(contenu, encoding="utf-8", newline="\n")
        return cible

    def lire(self, relatif: str) -> str:
        """Lit un fichier de la proposition.

        Raises:
            FileNotFoundError: si le fichier n'a pas encore été produit.
        """
        cible = self.chemin(relatif)
        if not cible.exists():
            raise FileNotFoundError(f"fichier absent : {self.sujet}/{relatif}")
        return cible.read_text(encoding="utf-8")

    def existe(self, relatif: str) -> bool:
        return self.chemin(relatif).exists()

    def lister(self) -> list[str]:
        """Noms des fichiers déjà produits, triés."""
        if not self.dossier.exists():
            return []
        return sorted(p.name for p in self.dossier.iterdir() if p.is_file())

    def contrat(self) -> ContratDonnees:
        return charger(self.chemin(FICHIER_CONTRAT))

    def enregistrer_contrat(self, contrat: ContratDonnees) -> Path:
        if contrat.sujet != self.sujet:
            raise ValueError(f"le contrat porte le sujet « {contrat.sujet} », attendu « {self.sujet} »")
        cible = self.chemin(FICHIER_CONTRAT)
        sauvegarder(contrat, cible)
        return cible


def lister_sujets() -> list[str]:
    """Sujets ayant au moins un fichier proposé."""
    base = racine()
    if not base.exists():
        return []
    return sorted(p.name for p in base.iterdir() if p.is_dir() and est_identifiant(p.name))
