# cerveau-prive — jamais indexé

Ce dossier est volontairement vide dans le kit. Il accueillera, chez toi,
ce qui ne doit jamais sortir :

- jamais indexé (ni graphe, ni embeddings) ;
- jamais cité ni résumé par l'agent ;
- jamais envoyé à un service cloud ;
- jamais publié, sous aucun prétexte.

La règle est dans le code des deux côtés : le moteur exclut ces chemins de
l'indexation, et synapse exclut ces chemins du graphe. C'est une barrière par
construction, pas une promesse.

Si tu versionnes ton vault avec git, réfléchis avant de pousser ce dossier
vers un hébergeur : le plus sûr est de l'exclure du dépôt distant, ou de ne
pousser que vers un dépôt privé que tu contrôles.
