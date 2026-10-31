# ADR 0001 — Docker Compose plutôt que Kubernetes, k3s ou Swarm

- **Statut** : accepté
- **Date** : 2026-10-30

## Contexte

La plateforme doit tourner sur un poste de 32 Go, être comprise par une petite équipe
et rester déployable plus tard sur quelques VM. Les candidats : Kubernetes (ou k3s),
Docker Swarm, Docker Compose.

## Décision

Docker Compose, avec un `Makefile` comme interface unique.

## Raisons

| Critère | Kubernetes / k3s | Swarm | Compose |
|---|---|---|---|
| Coût fixe mémoire | ~1 Go de control plane | faible | nul |
| Courbe d'apprentissage | élevée (Pods, Services, Ingress, PVC, Helm) | moyenne | faible |
| Réseau | CNI séparé, intégration Compose impossible | overlay, incompatible bridge | bridge simple |
| Besoin réel ici | aucun : un seul hôte, pas d'autoscaling | aucun | suffisant |

La haute disponibilité, quand elle sera nécessaire, vient des services eux-mêmes :
réplication PostgreSQL, cluster Raft Redpanda, cluster NiFi. Un orchestrateur ne
remplace aucun de ces mécanismes.

## Conséquences

- Positives : démarrage en une commande, débogage avec `docker logs`, aucune
  dépendance non standard.
- Négatives : pas de redémarrage automatique sur un autre hôte ; en multi-VM, le
  placement est manuel (Ansible). Acceptable pour une plateforme de taille collectivité
  ou PME.
- Révision : si le besoin d'autoscaling ou de déploiements multi-équipes apparaît,
  rouvrir cette ADR.
