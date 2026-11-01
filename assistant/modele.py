"""Client Ollama : une conversation avec appel d'outils (`/api/chat`).

Le modèle est petit (qwen3 4b) : température nulle, réflexion désactivée et
contexte de 8 192 jetons suffisent et gardent des réponses rapides sur CPU.
"""

import os
from dataclasses import dataclass, field
from typing import Any

import httpx

DELAI_SECONDES = 300


@dataclass
class AppelOutil:
    """Demande d'appel d'outil émise par le modèle."""

    nom: str
    arguments: dict[str, Any]


@dataclass
class ReponseModele:
    """Tour de parole du modèle : du texte et/ou des appels d'outils."""

    contenu: str = ""
    appels: list[AppelOutil] = field(default_factory=list)


class ClientOllama:
    """Client asynchrone de l'API de conversation d'Ollama.

    Args:
        url: Base de l'API (défaut : variable OLLAMA_URL).
        modele: Nom du modèle (défaut : variable OLLAMA_MODELE_GENERATION).
    """

    def __init__(self, url: str | None = None, modele: str | None = None) -> None:
        self.url = (url or os.environ.get("OLLAMA_URL", "http://ollama:11434")).rstrip("/")
        self.modele = modele or os.environ.get("OLLAMA_MODELE_GENERATION", "qwen3:4b-instruct")
        self.options = {
            "temperature": 0,
            "num_ctx": int(os.environ.get("OLLAMA_CONTEXTE", "8192")),
            "num_thread": int(os.environ.get("OLLAMA_THREADS", "4")),
        }

    async def converser(self, messages: list[dict], outils: list[dict] | None = None) -> ReponseModele:
        """Envoie l'historique au modèle et retourne sa réponse.

        Args:
            messages: Historique au format OpenAI/Ollama (`role`, `content`, …).
            outils: Définitions d'outils au format `{"type": "function", ...}` ; None pour les interdire.

        Raises:
            RuntimeError: si Ollama est injoignable ou renvoie une erreur.
        """
        corps: dict[str, Any] = {
            "model": self.modele,
            "messages": messages,
            "stream": False,
            "think": False,
            "options": self.options,
        }
        if outils:
            corps["tools"] = outils
        try:
            async with httpx.AsyncClient(timeout=DELAI_SECONDES) as client:
                reponse = await client.post(f"{self.url}/api/chat", json=corps)
        except httpx.HTTPError as erreur:
            raise RuntimeError(f"Ollama injoignable sur {self.url} : {erreur}") from None
        if reponse.status_code != 200:
            raise RuntimeError(f"Ollama a répondu {reponse.status_code} : {reponse.text[:300]}")

        message = reponse.json().get("message", {})
        appels = [
            AppelOutil(nom=appel["function"]["name"], arguments=appel["function"].get("arguments") or {})
            for appel in message.get("tool_calls", [])
        ]
        return ReponseModele(contenu=message.get("content", "") or "", appels=appels)
