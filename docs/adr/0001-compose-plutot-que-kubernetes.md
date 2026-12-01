# ADR 0001 : Docker Compose plutôt que Kubernetes, k3s ou Swarm

- **Statut** : accepté
- **Date** : 2026-10-30

## Contexte

La plateforme doit tourner sur un poste de développement de 16 à 32 Go de RAM, rester lisible pour une petite équipe et pouvoir être portée sur quelques machines virtuelles Linux sans réécrire la pile. Trois options d'orchestration de conteneurs ont été comparées : Kubernetes (ou k3s), Docker Swarm et Docker Compose.

## Décision

Le déploiement repose sur Docker Compose, piloté par un `Makefile` unique à la racine du dépôt.

## Raisons

| Critère | Kubernetes / k3s | Docker Swarm | Docker Compose |
|---|---|---|---|
| Surcoût mémoire fixe | ~1 Go pour le plan de contrôle | faible | nul |
| Courbe d'apprentissage | élevée (Pods, Services, Ingress, PVC, Helm) | moyenne | faible |
| Modèle réseau | CNI dédié | overlay séparé du bridge standard | réseau bridge simple |
| Adéquation au besoin | surdimensionné sur un hôte unique sans élasticité dynamique | sans gain réel sur un seul hôte | suffisant et standard |

Lorsque la haute disponibilité deviendra nécessaire sur plusieurs serveurs, elle reposera sur les mécanismes natifs des briques d'état (réplication PostgreSQL, consensus Raft de Redpanda) plutôt que sur le redémarrage de conteneurs par un orchestrateur.

## Conséquences

- Démarrage complet en une commande, consultation directe des journaux via `docker logs` et absence d'outillage externe spécifique.
- Pas de bascule automatique d'un conteneur vers un autre hôte en cas de perte matérielle ; sur une topologie multi-machines, la répartition des services reste gérée par configuration (Ansible). Ce compromis convient à l'échelle d'une collectivité ou d'une PME.
- Cette décision sera réexaminée si un besoin d'élasticité automatique ou d'isolation multi-équipes apparaît.
