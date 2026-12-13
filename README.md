# The Brain of IA — un cerveau pour ton agent IA

> Claude ne retenait rien d'une session à l'autre, et mes règles personnelles
> n'avaient pas leur place dans ses paramètres. Alors je lui ai construit un
> cerveau en fichiers texte, chez moi. Voici le kit pour faire le tien.
>
> — Nicolas Berger, conducteur de travaux. *« Je fais travailler l'IA avec
> mes règles de terrain, je lui donne une mémoire, et je teste jusqu'à ce
> que ça tienne sur un vrai chantier. Je conçois des outils, des IA
> écrivent le code, je les éprouve jusqu'à ce qu'ils tiennent. »*

Un cerveau pour ton agent IA, en fichiers Markdown que tu possèdes : des notes
vivantes, des règles, des procédures, et un cerveau privé que le système
n'indexe jamais. Le tout sur ton disque, versionné par git, lisible dans
Obsidian, sans base propriétaire.

> **État du kit (12/12/2026)** : moteur et scripts éprouvés de bout en bout
> sous Windows 11 (PowerShell 5.1, Python 3.13), sur le gabarit de vault du
> dépôt et un profil Claude Code vierge. Ce qui a été vérifié :
> l'installation, la relance et la désinstallation, sans toucher aux réglages
> existants ; la démo « bleu » dans de vraies sessions Claude Code ; le hook de
> fin sur un vault git (scan de secrets, journal, commit et push optionnels) ;
> l'indexation, la recherche, le briefing et le graphe. Le moteur Python ne
> dépend que de la bibliothèque standard. La consolidation de nuit a tourné
> en vrai avec un modèle local (qwen2.5:7b, environ 2 min 40 sur processeur) :
> cerveau privé jamais lu, proposition déposée dans `inbox/_proposed/`
> seulement, registre anti-redite repris au passage suivant. Le 13/12/2026,
> la tâche de nuit a aussi été inscrite pour de bon puis lancée par le
> Planificateur de tâches (code 0, environ 4 min 30), avant d'être retirée
> proprement. Cet essai, puis six réponses du modèle capturées ensuite, ont
> montré qu'un petit modèle local sort souvent du format (synthèse répétée,
> texte ajouté, registre au JSON mal formé) : le script remet désormais
> chaque réponse au format, et la tâche tourne cachée.
> Rien ici ne contient de données réelles : tout exemple est fictif et marqué
> comme tel.

## La démo « bleu »

Le test qui dit tout, en dix minutes :

1. Tu dis à Claude : « retiens que ma couleur préférée est le bleu ».
2. Tu fermes tout. Tu éteins le PC, si tu veux.
3. Tu rouvres une session et tu demandes : « quelle est ma couleur préférée ? »
4. Il répond « bleu » — en sachant d'où ça vient.

Ce n'est pas le modèle qui « se souvient ». C'est un fichier, un index et un
briefing : l'information est écrite dans ton vault, indexée en local, puis
rappelée au démarrage de la session suivante. C'est précisément ce qui rend le
système démontrable et transmissible. Le pas à pas est dans
[`examples/demo-bleu/`](examples/demo-bleu/README.md).

## Démarrage en 10 minutes

1. Clone ce dépôt, et synapse à côté si tu veux le graphe
   (`git clone https://github.com/nicobatberger-design/synapse`, puis
   définis `SYNAPSE_ROOT` vers ce clone — voir `engine/config.example.env`).
2. Ouvre le dossier `vault/` dans Obsidian.
3. Depuis la racine du dépôt, lance l'installation en simulation d'abord :
   `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install.ps1 -WhatIf`
   puis la même commande sans `-WhatIf` (hooks de session + tâche de nuit).
4. Fais la démo « bleu » ci-dessus : elle ne demande ni Ollama ni index,
   les hooks de session suffisent.
5. Ensuite seulement : tes règles, tes procédures, l'indexation
   (`python -m engine index`, serveur de modèles local requis) et la
   consolidation de nuit.

Guide complet : [`docs/demarrage.md`](docs/demarrage.md).

## Comment ça marche

- **Entrée** : la conversation (un hook « retiens… » écrit le mémo
  automatiquement, sans dépendre de la bonne volonté du modèle), tes notes
  Obsidian, et des canaux externes surveillés.
- **Stockage** : notes Markdown versionnées, règles et procédures en JSON
  séparés, cerveau privé jamais indexé, index vectoriel local, état exporté
  chaque nuit pour pouvoir repartir à froid.
- **Restitution** : au démarrage, un briefing ciblé (~700 jetons, contre
  ~7 000 pour « tout injecter ») qui interroge les voisins du sujet dans le
  graphe et ne transmet qu'un brief sourcé.
- **Apprentissage** : le système propose, tu valides. Jamais d'écriture directe
  dans la mémoire durable, jamais d'acte sortant sans ton clic.

Détails : [`docs/architecture.md`](docs/architecture.md) et
[`docs/confidentialite.md`](docs/confidentialite.md).

## Le lien avec synapse

Ce kit dépend de [synapse](https://github.com/nicobatberger-design/synapse)
pour le graphe typé : une règle est *prouvée* par une note, une procédure
*applique* une règle, un projet *concerne*… Deux dépôts, un système : synapse
est le moteur de liaison, ce kit est le cerveau complet prêt à remplir. Le
code public de synapse est réellement le code qui tourne dans le système
privé d'origine — une seule implémentation, partagée.

## Mesures, honnêtement

Le système d'origine tourne au quotidien sur la machine de son auteur ; ce
kit en est la version transmissible, sans ses souvenirs. Chiffres déjà
publics dans synapse : graphe de
**2 571 nœuds et 6 482 arêtes au 4 octobre 2026**, briefing passé de
**~7 000 à ~700 jetons** entre la première et la deuxième architecture.
Les échecs sont documentés aussi : tâches de nuit en panne silencieuse,
cascade de sessions, modèle local faible. Le premier test complet du kit
sous Windows en a trouvé huit autres, corrigés depuis. Parmi eux, un
installeur qui aurait effacé des hooks existants portant le même nom de
fichier, un hook de fin de session que Claude Code coupait à la fermeture,
et un scan de secrets aveugle aux fichiers des dossiers nouveaux. La méthode : éprouver jusqu'à ce que ça tienne, et écrire ce qui
est vérifié séparément de ce qui est supposé.

## Prérequis, sans détour

- **Windows d'abord** (PowerShell 5.1, fourni avec Windows, suffit ; tâches
  planifiées). Le portage viendra si
  le kit trouve son public.
- **Claude Code** comme agent principal.
- **Obsidian** comme interface humaine du vault.
- **Python 3.11+** pour le moteur (`python -m engine ...`).
- **Un serveur de modèles local** (ex. Ollama, modèles d'embedding et de
  chat téléchargés) pour indexer, chercher, briefer et consolider. La démo
  « bleu » et les hooks fonctionnent sans.
- Un minimum d'aisance technique : cloner un dépôt, lancer un script.

## Ce que contient ce dépôt

| Dossier | Rôle |
|---|---|
| `vault/` | Le gabarit Obsidian vide, prêt à remplir |
| `engine/` | Le moteur nettoyé : briefing, graphe, confidentialité, nuit, tests |
| `scripts/` | Hooks de session, consolidation, doctor, installation |
| `examples/` | Démo « bleu » et mini-cerveau fictif |
| `docs/` | Architecture, démarrage, confidentialité |

## Ce que le kit ne contient pas, volontairement

Le système d'origine a aussi des boucles de nuit branchées sur les sources
personnelles de son auteur, un canal de messagerie personnel et un tableau
de bord personnel. Rien de tout ça n'est dans le kit : ce sont des pièces
liées à une vie précise, pas transmissibles telles quelles. Le kit donne le
système, pas les souvenirs — à chacun de brancher ses propres sources.

## Licence

MIT — voir [`LICENSE`](LICENSE). Sers-t'en, modifie-le, redistribue-le.
