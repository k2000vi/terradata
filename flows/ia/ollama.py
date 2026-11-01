"""Client minimal pour l'API Ollama (embeddings et génération), exécution CPU locale.

Ollama tourne dans le profil `ia` ; les flows détectent son absence avec
`ia_active()` et se replient sans erreur (comme le lineage avec Marquez).
Seules deux routes sont utilisées : `/api/embed` et `/api/chat`.
"""

import os
import re
import socket
from urllib.parse import urlparse

import httpx

DELAI_CONNEXION_S = 2.0
DELAI_EMBEDDING_S = 300.0
DELAI_GENERATION_S = 600.0
DIMENSION_EMBEDDING = 1024  # bge-m3
MAX_TOKENS_REPONSE = 800
BLOC_REFLEXION = re.compile(r"<think>.*?</think>\s*", re.DOTALL)


def url_ollama() -> str:
    """Retourne l'URL d'Ollama (`OLLAMA_URL`, par défaut http://ollama:11434)."""
    return os.environ.get("OLLAMA_URL", "http://ollama:11434").rstrip("/")


def modele_embedding() -> str:
    """Nom du modèle d'embeddings (`OLLAMA_MODELE_EMBEDDING`, défaut bge-m3)."""
    return os.environ.get("OLLAMA_MODELE_EMBEDDING", "bge-m3")


def modele_generation() -> str:
    """Nom du modèle de génération (`OLLAMA_MODELE_GENERATION`, défaut qwen3:4b-instruct)."""
    return os.environ.get("OLLAMA_MODELE_GENERATION", "qwen3:4b-instruct")


def nombre_threads() -> int:
    """Threads llama.cpp (`OLLAMA_THREADS`, défaut 4).

    Doit correspondre au quota `cpus` du conteneur Ollama : llama.cpp lance sinon
    un thread par cœur physique de la machine et le quota cgroup les étrangle
    (mesuré sur un portable 24 cœurs limité à 4 : 1,5 tok/s au lieu de 12).
    """
    valeur = os.environ.get("OLLAMA_THREADS", "4")
    try:
        return max(1, int(float(valeur)))
    except ValueError as erreur:
        raise ValueError(f"OLLAMA_THREADS doit être un entier, reçu « {valeur} »") from erreur


def ia_active() -> bool:
    """Vrai si Ollama accepte une connexion TCP (profil `ia` démarré).

    Un test socket de 2 s évite d'attendre un long timeout HTTP quand le
    service n'est pas lancé.
    """
    partie = urlparse(url_ollama())
    try:
        with socket.create_connection((partie.hostname, partie.port or 11434), timeout=DELAI_CONNEXION_S):
            return True
    except OSError:
        return False


def calculer_embeddings(textes: list[str]) -> list[list[float]]:
    """Calcule les vecteurs d'une liste de textes en un seul appel.

    Args:
        textes: Textes à vectoriser (un chunk de documentation, une question…).

    Returns:
        Un vecteur de 1024 flottants par texte, dans le même ordre.

    Raises:
        RuntimeError: si Ollama répond une erreur ou une dimension inattendue.
    """
    if not textes:
        return []
    reponse = httpx.post(
        f"{url_ollama()}/api/embed",
        json={"model": modele_embedding(), "input": textes, "options": {"num_thread": nombre_threads()}},
        timeout=DELAI_EMBEDDING_S,
    )
    if reponse.status_code != 200:
        raise RuntimeError(f"Ollama /api/embed a répondu {reponse.status_code} : {reponse.text[:300]}")
    vecteurs = reponse.json().get("embeddings", [])
    if len(vecteurs) != len(textes) or any(len(v) != DIMENSION_EMBEDDING for v in vecteurs):
        raise RuntimeError(
            f"Ollama a renvoyé {len(vecteurs)} vecteur(s) pour {len(textes)} texte(s), "
            f"dimension attendue {DIMENSION_EMBEDDING} (modèle {modele_embedding()})"
        )
    return vecteurs


def generer(prompt: str, systeme: str = "", temperature: float = 0.2) -> str:
    """Génère une réponse texte complète (sans streaming, sans mode « réflexion »).

    Args:
        prompt: Question et contexte.
        systeme: Consignes de comportement du modèle.
        temperature: 0 = déterministe, 1 = créatif ; bas pour un usage factuel.

    Returns:
        Le texte généré, sans espaces superflus ni bloc `<think>`.

    Raises:
        RuntimeError: si Ollama répond une erreur.
    """
    messages = [{"role": "user", "content": prompt}]
    if systeme:
        messages.insert(0, {"role": "system", "content": systeme})
    corps = {
        "model": modele_generation(),
        "messages": messages,
        "stream": False,
        # Variante « instruct » recommandée ; `think: False` couvre les variantes
        # qui réfléchissent par défaut (inutile et lent sur CPU).
        "think": False,
        "options": {
            "temperature": temperature,
            "num_ctx": 8192,
            "num_predict": MAX_TOKENS_REPONSE,
            "num_thread": nombre_threads(),
        },
    }
    reponse = httpx.post(f"{url_ollama()}/api/chat", json=corps, timeout=DELAI_GENERATION_S)
    if reponse.status_code != 200:
        raise RuntimeError(f"Ollama /api/chat a répondu {reponse.status_code} : {reponse.text[:300]}")
    contenu = reponse.json().get("message", {}).get("content", "")
    return nettoyer_reflexion(contenu)


def nettoyer_reflexion(texte: str) -> str:
    """Retire un éventuel bloc `<think>…</think>` laissé par un modèle « thinking »."""
    return BLOC_REFLEXION.sub("", texte).strip()
