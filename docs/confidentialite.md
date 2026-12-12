# Confidentialité — ce qui ne sort jamais

La confidentialité du système est par construction, pas par promesse.

## Le cerveau privé

`CERVEAU/cerveau-prive/` n'est jamais indexé : ni graphe synapse, ni
embeddings, ni citation, ni envoi cloud. La règle est dans le code des deux
côtés (moteur et synapse excluent ces chemins).

## La double barrière

Avant tout envoi vers un service cloud, le module de confidentialité du
moteur applique deux barrières :

1. **Par chemin** : certains dossiers ne partent jamais.
2. **Par contenu** : masquage des e-mails, téléphones, identifiants
   bancaires et administratifs, montants, et noms de tiers construits
   localement. Le juge local reçoit le texte brut ; le cloud, jamais.

## Les secrets

Jamais de clé dans le vault ni dans git. Le hook de fermeture de session
scanne les secrets avant tout commit. Le `.gitignore` du kit exclut par
défaut secrets, embeddings, graphe généré, dashboards et état local.

## Ce que le kit ne contient pas

Aucune donnée réelle de son auteur : pas une note, pas un nom de tiers, pas
un chemin de machine, pas un registre, pas un graphe réel. Tout exemple est
fictif et marqué comme tel. Le kit est construit par liste blanche : on n'y
met que ce qui a été relu.

## Ta part

- Versionne ton vault dans un dépôt privé que tu contrôles.
- Ne pousse jamais ton cerveau privé vers un hébergeur public.
- Relis les candidats avant de les promouvoir : la validation humaine est
  la dernière barrière, et la plus importante.
