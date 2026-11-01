# ADR 0009 — IA locale CPU (Ollama) plutôt qu'API externe

- **Statut** : accepté
- **Date** : 2026-11-01

## Contexte

La plateforme embarque deux usages d'IA générative :

- un **assistant documentaire** (RAG) qui répond aux questions sur la plateforme à partir
  de `docs/` et du `README.md` ;
- un **diagnostic d'incident** : quand un flow Prefect échoue, un modèle lit les logs et
  propose une cause probable et une action de réparation, publiées en artefact Prefect et
  en alerte Alertmanager → ntfy.

Les documents indexés et les logs analysés peuvent contenir des informations internes
(noms de serveurs, de tables, extraits de données). La plateforme doit rester clonable sur
un poste sans GPU et sans clé d'API.

## Décision

**Ollama** sert les modèles en local, sur CPU, dans le profil optionnel `ia` :

| Rôle | Modèle | Taille | Pourquoi |
|---|---|---|---|
| embeddings | `bge-m3` | 1024 dimensions, ~1,2 Go | multilingue, bon sur le français, dimension stockée en `vector(1024)` dans pgvector |
| génération | `qwen3:4b-instruct` | ~2,5 Go | meilleur compromis qualité/vitesse CPU pour du français technique ; variante *instruct* : la variante par défaut « réfléchit » avant de répondre, ce qui triple la latence et fuit dans la réponse même avec `think: false` |

Le conteneur télécharge les modèles au premier démarrage et n'est déclaré sain que lorsque
les deux sont présents (`start_period` long). Les flows détectent Ollama par un simple test
de socket : s'il est absent, la plateforme fonctionne sans IA (le diagnostic se limite aux
logs bruts, l'assistant signale que le profil `ia` n'est pas actif).

Pas de reranker : avec une base documentaire de quelques centaines de chunks, la recherche
cosinus HNSW de pgvector suffit ; un reranker ajouterait un modèle et des secondes de CPU.

## Raisons

| Option | Confidentialité | Coût | Reproductible hors ligne | Qualité FR |
|---|---|---|---|---|
| API externe (OpenAI, Mistral…) | données envoyées à un tiers | à l'usage, clé à gérer | non | excellente |
| Ollama local, GPU | totale | matériel | oui | très bonne |
| **Ollama local, CPU** | totale | aucun | oui | bonne avec des modèles 2–4 Md de paramètres |
| vLLM / TGI | totale | GPU obligatoire | oui | — |

Le choix CPU est une **contrainte de portabilité**, pas une préférence : la cible est un
poste de développement 16 Go ou une petite VM. Le compose plafonne Ollama à 8 Go et
`OLLAMA_CPUS` cœurs (4 par défaut) pour ne pas affamer PostgreSQL et Prefect ; la même
valeur est passée en `num_thread` à llama.cpp, sinon il lance un thread par cœur de la
machine et le quota cgroup les étrangle (mesuré : 8× plus lent sur un portable 24 cœurs).

## Conséquences

- Les embeddings sont stockés dans `rag.documents` (schéma `rag`, base `analytic`), index
  HNSW cosinus ; changer de modèle d'embedding impose de réindexer (`indexer-documentation`).
- Latence attendue sur CPU : 5 à 30 s par réponse générée. Acceptable pour un diagnostic
  asynchrone ou une question ponctuelle, pas pour un chatbot grand public.
- Le profil `ia` est optionnel : CI et démos de base tournent sans lui.
- Si un GPU est disponible, il suffit d'ajouter la réservation `nvidia` dans
  `services/ollama/compose.yml` ; les flows ne changent pas.
- Les modèles sont épinglés par nom (`OLLAMA_MODELE_*` dans `.env`) ; monter en gamme
  (`qwen3:8b`) est une décision locale, pas un changement de code.
