# Assistant terradata

Interrogez l'état et les données de la plateforme en français :

- **Données analytiques** : Quelles sont les 5 communes les plus peuplées et dans quelle intercommunalité ?
- **Modèles dbt** : Que contient le modèle `dim_commune` et quel est le résultat du dernier build ?
- **Orchestration Prefect** : Quelles sont les dernières exécutions de flows et leur statut ?
- **Tableaux de bord** : Quels dashboards Superset lisent la table `dim_commune` et qui y a accès ?
- **Construction assistée** : `/construire <sujet> <url> [cle=valeur] [description]` génère une proposition de pipeline dans `propositions/<sujet>/`.

Les requêtes sur les données et les métadonnées s'exécutent exclusivement en lecture seule. Le déclenchement d'un déploiement Prefect autorisé demande systématiquement votre confirmation avant exécution.
