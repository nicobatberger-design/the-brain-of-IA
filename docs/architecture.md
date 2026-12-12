# Architecture

Le système en une phrase : des fichiers texte chez toi, un moteur qui les
indexe et les rappelle au bon moment, et un humain qui valide tout ce qui
devient durable.

## Les magasins

Notes vivantes (`permanent/`, `projects/`, `logs/`), règles
(`CERVEAU/cerveau-regle/`), procédures (`CERVEAU/cerveau-procedures/`),
cerveau privé (`CERVEAU/cerveau-prive/`, jamais indexé). Chaque type a son
magasin, son cycle de vie ([`cycle-de-vie.md`](cycle-de-vie.md)), son niveau
de confiance. La plupart des
« deuxièmes cerveaux » mélangent tout ; ici, non.

## Les trois architectures de restitution

Le système d'origine a traversé trois architectures, documentées dans
l'étude de terrain publique de synapse :

1. **v1 — tout injecter** : ~7 000 jetons de contexte au démarrage, souvent
   les mauvaises règles.
2. **v2 — briefing ciblé** : l'agent démarre « nu », tu annonces le sujet,
   un second agent fouille la mémoire et rend un brief d'environ 700 jetons :
   ce qu'on sait, dernier état, règles applicables, pièges connus.
3. **v3 — briefing par le graphe** : le briefing interroge les voisins du
   sujet dans le graphe synapse, et dit aussi quelle compétence charger.

## Le flux complet

- **Entrée** : conversation (hook « retiens… »), notes Obsidian, canaux
  externes surveillés.
- **Stockage** : Markdown versionné, JSON pour règles et procédures, index
  vectoriel local (embeddings calculés sur ta machine), état SQLite exporté
  chaque nuit.
- **Restitution** : hook de démarrage + briefing sourcé. L'agent reçoit un
  brief, pas des fichiers entiers.
- **Apprentissage** : candidats dans `inbox/`, validation humaine,
  consolidation de nuit qui propose sans imposer.
- **Fermeture** : scan de secrets, journal, commit, push, réindexation.

## Le rôle de synapse

[synapse](https://github.com/nicobatberger-design/synapse) est la couche de
liaison : il lit les notes et les magasins JSON et produit un graphe de
nœuds et d'arêtes typés (une règle est *prouvée* par une note, une procédure
*applique* une règle…). Le moteur du kit ne réimplémente pas le graphe : un
adaptateur mince injecte le parcours du vault dans la bibliothèque publique.
Une seule implémentation, partagée entre le public et le privé.

## Principes

- Proposer, jamais imposer.
- Confidentialité par construction (voir `confidentialite.md`).
- Vérifier le contenu produit, pas seulement les codes de retour.
- Gratuit d'abord, déterministe dès que possible : un modèle ne sert que là
  où un script ne suffit pas.
- Mesures honnêtes, échecs documentés.
