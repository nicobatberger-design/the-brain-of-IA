# Démarrage

Critère : dix minutes jusqu'à la démo « bleu » réussie.

## Prérequis

- Windows (le kit est Windows d'abord : PowerShell, tâches planifiées).
- Claude Code.
- Obsidian.
- Python 3.11+ (le moteur : `python -m engine ...`).
- Un serveur de modèles local (ex. Ollama) pour indexer, chercher, briefer
  et consolider — pas nécessaire pour la démo « bleu ».
- Git, et un minimum d'aisance technique.

## Pas à pas

1. **Clone le dépôt** et, à côté, synapse si tu veux le graphe :
   `git clone https://github.com/nicobatberger-design/synapse`, puis définis
   la variable d'environnement `SYNAPSE_ROOT` vers ce clone (ou installe
   synapse comme paquet Python). Sans synapse, tout fonctionne sauf la
   construction du graphe, qui le dit clairement.
2. **Ouvre `vault/` dans Obsidian** comme coffre. Parcours `CERVEAU.md` :
   c'est la carte des magasins.
3. **Lis les exemples fictifs** de `examples/vault-fictif/`, dans l'ordre.
   Cinq minutes qui montrent la forme de tout le système.
4. **Installe les hooks**, depuis la racine du dépôt :
   `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install.ps1 -WhatIf`
   d'abord pour voir ce qu'il ferait, puis la même commande sans `-WhatIf`.
   Il pose les trois hooks de session
   et la tâche de consolidation de nuit, sans écraser tes réglages existants.
   Le moteur Python se configure par variables d'environnement
   (`engine/config.example.env`).
5. **Fais la démo « bleu »** : `examples/demo-bleu/README.md`. Elle passe
   par le hook « retiens… » et sa réinjection au démarrage : ni index ni
   modèle local requis.
6. **Écris ta première règle** : copie
   `vault/CERVEAU/cerveau-regle/exemples-fictifs.json` en `regles.json` dans
   le même dossier (c'est le fichier que le moteur lit), puis remplace les
   exemples par ta règle. Même principe pour les procédures :
   `exemples-fictifs.json` → `procedures.json`. Une règle qui compte
   vraiment pour toi, pas dix.
7. **Versionne ton vault** avec git, dans un dépôt privé que tu contrôles.
   Réfléchis à ce que tu pousses : le cerveau privé, jamais vers un
   hébergeur public.

## Ensuite

- L'indexation et la recherche (`python -m engine index`, puis
  `python -m engine search "..."`), une fois ton serveur de modèles local
  démarré ; le briefing (`python -m engine brief "ton sujet"`) ensuite.
- La consolidation de nuit (tâche posée par l'installation, modèle local
  par défaut).
- Tes procédures, une par une, à partir de ce que tu répètes.
- Le graphe synapse, quand tes notes commencent à se relier.
