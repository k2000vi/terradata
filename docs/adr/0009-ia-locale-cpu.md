# ADR 0009 : IA locale sur CPU (Ollama) plutôt qu'API externe

- **Statut** : accepté
- **Date** : 2026-11-01

## Contexte

La plateforme intègre de l'IA générative pour la recherche documentaire (RAG sur `docs/` et `README.md`), le diagnostic automatique d'échec des flows Prefect et l'assistant conversationnel MCP. Les journaux d'exécution, schémas de tables et extraits analysés peuvent contenir des informations techniques internes qui ne doivent pas transiter vers un fournisseur cloud tiers. Par ailleurs, le dépôt doit rester utilisable sur un poste standard dépourvu de carte graphique dédiée et sans abonnement API externe.

## Décision

**Ollama** exécute les modèles localement sur CPU au sein du profil optionnel `ia` :

| Usage | Modèle par défaut | Empreinte | Justification |
|---|---|---|---|
| Embeddings | `bge-m3` | 1 024 dimensions, ~1,2 Go | Modèle multilingue performant en français, stocké en `vector(1024)` dans `pgvector` |
| Génération et appel d'outils | `qwen3:4b-instruct` | ~2,5 Go | Bon équilibre qualité / latence sur CPU en français ; la variante `instruct` évite les longs blocs de raisonnement interne qui alourdissent le temps de réponse |

Le conteneur télécharge automatiquement les modèles absents au premier lancement avant de passer à l'état sain. Les flows testent la disponibilité d'Ollama par une simple connexion TCP de deux secondes : si le profil `ia` est arrêté, le reste de la plateforme continue de fonctionner et le diagnostic d'incident publie uniquement les erreurs brutes extraites des logs.

Aucun modèle de reranking supplémentaire n'est ajouté : sur quelques centaines de segments documentaires, l'index HNSW cosinus de `pgvector` suffit sans pénaliser le temps CPU.

## Raisons

| Approche | Confidentialité | Coût récurrent | Exécution hors ligne | Matériel requis |
|---|---|---|---|---|
| API distante (OpenAI, Mistral, etc.) | transfert des prompts hors du réseau | facturation à l'usage, gestion de clé | non | aucun |
| Ollama local avec GPU | complète | nul | oui | GPU dédié |
| Ollama local sur CPU | complète | nul | oui | CPU standard (16 Go de RAM) |
| vLLM / TGI | complète | nul | oui | GPU obligatoire |

## Conséquences

- Le conteneur Ollama est limité dans Compose à 8 Go de RAM et `OLLAMA_CPUS` cœurs (4 par défaut) afin de préserver les ressources de PostgreSQL et Prefect. Cette même valeur est transmise à `llama.cpp` via l'option `num_thread` : sans cet alignement, le moteur instancie autant de threads que de cœurs physiques sur l'hôte et subit une forte contention face au quota CPU Docker.
- Les vecteurs étant enregistrés en dimension 1 024 dans `rag.documents`, tout changement de modèle d'embedding suppose de relancer le flow `indexer-documentation`.
- Le temps de réponse sur CPU varie de 5 à 30 secondes selon la longueur du contexte, ce qui convient à l'assistance interne et aux diagnostics asynchrones.
- Sur une machine équipée d'un GPU NVIDIA, l'ajout de la réservation matérielle dans `services/ollama/compose.yml` accélère l'inférence sans aucun changement côté code Python, et les noms de modèles restent surchargeables dans `.env` (`OLLAMA_MODELE_*`).
