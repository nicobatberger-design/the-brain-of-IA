# CERVEAU — tableau de bord

> Gabarit vierge. Remplace les exemples fictifs par ton contenu, au fil de
> l'eau. Ce fichier est la porte d'entrée humaine du vault : il dit où
> vivent les choses, pas ce qu'elles contiennent.

## Les magasins

| Dossier | Rôle | Cycle de vie |
|---|---|---|
| `CERVEAU/cerveau-regle/` | Ce que l'agent doit respecter | Validé par toi, rarement modifié |
| `CERVEAU/cerveau-procedures/` | Ce que l'agent sait faire, étape par étape | Validé par toi |
| `CERVEAU/cerveau-prive/` | Ce qui ne doit jamais être indexé ni envoyé | À toi seul |
| `permanent/` | Notes durables : méthodes, recherches, décisions | Long terme |
| `projects/` | Un dossier par projet suivi | Le temps du projet |
| `logs/` | Journaux de session | Brut, consolidé la nuit |
| `inbox/` | Candidats proposés par le système, en attente de validation | Court terme |
| `templates/` | Gabarits de notes | Référence |

## Les principes

1. **Proposer, jamais imposer.** Le système dépose des candidats dans
   `inbox/` ; rien n'entre dans la mémoire durable sans ta validation.
2. **Le cerveau privé n'est jamais indexé.** Ni graphe, ni embeddings, ni
   envoi cloud. Voir `CERVEAU/cerveau-prive/README.md`.
3. **Des fichiers texte, chez toi.** Markdown, JSON, git. Aucune base
   propriétaire : si le kit disparaît, tes notes restent lisibles.
4. **Vérifié ≠ supposé.** Une note dit ce qui est prouvé et ce qui est une
   hypothèse, séparément.

## État du système

<!-- À remplir par le moteur : nombre de notes, nœuds du graphe, dernière
     consolidation, alertes. En attendant, laisse vide ou note à la main. -->
