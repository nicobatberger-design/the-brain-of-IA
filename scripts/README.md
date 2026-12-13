# scripts — hooks et automatisations

Les scripts qui font vivre le vault. Windows d'abord (PowerShell, tâches
planifiées), comme le système d'origine. Aucun chemin personnel codé en dur :
chaque script prend `-VaultPath`, ou lit `$env:CERVEAU_VAULT`, ou retombe sur
le dossier `vault/` voisin de `scripts/`. Les journaux des scripts vivent hors
du vault (`%LOCALAPPDATA%\the-brain-of-ia\logs`, ou `$env:CERVEAU_LOG_DIR`)
pour ne pas polluer son historique git. `CERVEAU/cerveau-prive/` n'est lu par
aucun de ces scripts.

> **État honnête** : versions génériques et réduites des scripts du système
> d'origine, **éprouvées sous Windows 11** (PowerShell 5.1) le 12/12/2026 :
> installation, hooks dans de vraies sessions Claude Code, doctor,
> consolidation complète avec un modèle local, désinstallation ; et le
> 13/12/2026, la tâche de nuit inscrite pour de bon puis lancée par le
> Planificateur de tâches (code 0, proposition déposée, retrait propre).
> Commence quand même par `install.ps1 -WhatIf`, puis une session réelle.

## Installation en une commande

Depuis la racine du dépôt (remplace `.\scripts\` par `.\` si tu es déjà
dans `scripts/`) :

```powershell
# Simulation d'abord : rien n'est écrit
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install.ps1 -WhatIf

# Installation standard
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install.ps1
```

`install.ps1` vérifie les prérequis, crée les dossiers manquants du vault
(sans écraser), définit `CERVEAU_VAULT`, fusionne les trois hooks dans
`~/.claude/settings.json` (sauvegarde horodatée avant écriture, hooks
existants préservés), et crée la tâche quotidienne
`TheBrainOfIA-Consolidation` (défaut 03:00, rattrapage si le PC était
éteint). Idempotent : relancer met à jour sans dupliquer.
`.\install.ps1 -Uninstall` retire hooks et tâche, vault intact.

Choix de sécurité par défaut, à activer explicitement si tu les veux :

| Option | Défaut | Effet si activée |
|---|---|---|
| `-EnableAutoCommit` | off | commit local automatique en fin de session, après scan de secrets |
| `-EnablePush` | off | push vers les remotes du vault (exige `-EnableAutoCommit`) |
| `-Provider gemini` / `anthropic` | `ollama` (local) | consolidation par API cloud : **le contenu des notes collectées est envoyé au fournisseur** |
| `-SyncClaudeMd` | off | copie `vault/CLAUDE.md` vers `~/.claude/CLAUDE.md` au démarrage s'ils diffèrent |
| `-ConsolidationTime HH:mm` | `03:00` | heure de la tâche de nuit |
| `-SkipScheduledTask` | — | hooks seulement, pas de tâche de nuit |
| `-VaultPath <chemin>` | `../vault` | ton vault s'il est ailleurs |

Les commandes de hook utilisent `-ExecutionPolicy Bypass` : nécessaire pour
des scripts non signés, et à connaître — c'est un contournement de la
politique d'exécution pour ces scripts précis. En environnement administré,
signe les scripts ou demande à ton administrateur plutôt que de contourner.

## Les scripts

### `hook-session-start.ps1` — SessionStart

Injecte un mini-rapport d'état au démarrage : mémos « retiens… » récents,
état git, inbox, alertes (consolidations en attente ≥ 3, continuité
`CERVEAU/hot.md` périmée, tâche de nuit en panne silencieuse). Modes
`light` (défaut) / `full` / `off`, réglables sans réinstaller via
`CERVEAU/engine-config.json` : `{ "hook_mode": "full" }`.
`hot.md` et `next-action.md` sont optionnels : des fichiers de continuité que
tu maintiens toi-même, lus s'ils existent.

### `hook-user-prompt-submit.ps1` — UserPromptSubmit

Le « retiens… » qui écrit tout seul : « retiens que… », « souviens-toi de… »,
« n'oublie pas que… », « garde en mémoire : … », « enregistre que… » écrivent
le fait dans `inbox/memos-auto.md` immédiatement, sans dépendre du modèle.
Le hook de démarrage les réinjecte ensuite : dit une fois, retrouvé à la
session suivante, avec la source. Le mémo reste un candidat dans `inbox/` :
à toi de le promouvoir ou de le supprimer. Garde-fous : négation ignorée,
doublon exact ignoré, texte ressemblant à un secret refusé.

Routage optionnel par mots-clés, configuré par toi dans
`CERVEAU/routage-mots-cles.json` (absent = désactivé). Exemple fictif :

```json
[
  { "mots": ["atelier", "menuiserie"], "skill": "exemple-atelier", "projet": "atelier-exemple" },
  { "mots": ["comptabilité"], "skill": "exemple-compta" }
]
```

`skill` = skill à charger quand un mot apparaît ; `projet` = dossier sous
`projects/` dont l'index et les deux derniers journaux sont injectés
(tronqués). Un « mode méta » (audit, synthèse, « explique comment marche… »)
désactive le routage : parler des projets ne charge pas leur contexte.

### `hook-stop.ps1` — Stop, à la fin de chaque réponse

Si le vault a changé : scan de secrets intégré sur les fichiers modifiés
(filet déterministe, pas une garantie), refus de tout commit automatique si
`CERVEAU/cerveau-prive/` est modifié, journal de session automatique à partir
de 3 fichiers modifiés — un seul par session, complété au fil des réponses.
Commit et push seulement si activés à l'installation ; un push raté est
retenté à la réponse suivante. Un avertissement identique n'est pas répété
d'une réponse à l'autre.

Pourquoi Stop et pas SessionEnd : à la fermeture, Claude Code ne laisse
qu'une fenêtre très courte aux hooks SessionEnd, que le démarrage de
PowerShell consomme presque entièrement (le hook était annulé, « Hook
cancelled »). Une installation précédente qui avait posé l'ancien
`hook-session-end.ps1` sur SessionEnd est migrée en relançant `install.ps1`.
Réindexation optionnelle via `-EngineCmd` / `$env:CERVEAU_ENGINE_CMD`
(commande lancée détachée, bridée à une fois par 10 minutes) : par exemple
`python -m engine index` depuis la racine du dépôt.

### `consolidation-nightly.ps1` — la nuit propose, l'humain décide

Lit `logs/`, `projects/*/logs/` et `inbox/` des 7 derniers jours
(`-LookbackDays`), demande à un modèle patterns / décisions / liens
manquants / notes candidates, et dépose la proposition dans
`inbox/_proposed/AAAA-MM-JJ-consolidation.md`. Jamais d'écriture dans
`permanent/`.

- **Modèle local par défaut** (`-Provider ollama`) : rien ne quitte la
  machine. `-Provider gemini` ou `anthropic` envoie le contenu collecté au
  fournisseur cloud ; clés uniquement via `GEMINI_API_KEY` /
  `ANTHROPIC_API_KEY` (variables d'environnement, jamais dans le vault,
  jamais journalisées, transmises en en-tête HTTP).
- **Anti-redite** : `CERVEAU/consolidation-ledger.json` mémorise les
  patterns déjà signalés. Marque un pattern `rejected` ou `done` à la main
  pour qu'il ne revienne plus.
- **Vérification avant écriture** : liens `[[...]]` introuvables et notes
  candidates déjà existantes sont marqués dans la proposition ; une réponse
  sans vraie synthèse est écartée.
- `-DryRun` : aucun appel, aucune écriture, statistiques et prompt affichés
  (contenu des notes seulement avec `-ShowContent`).
- `-SortieTest <fichier>` : synthèse écrite là, inbox et registre intacts.

### `vault-doctor.ps1` — santé du vault, lecture seule

Frontmatter manquant, wikilinks cassés, notes `permanent/` orphelines,
`review_after` dépassés, dossiers absents/vides. Code de retour 0/1/2,
sortie `-Json` possible. Contrôles optionnels sur une mémoire héritée via
`-LegacyMemoryPath` / `-LegacyMemoryDir` (aucun chemin par défaut).

## Ce qui n'est pas là, et pourquoi

Le système d'origine a des organes personnels (canaux de messagerie, projets
nommés, prospection, entretien du PC, relais de modèles multiples, dédup
sémantique par embeddings) : ils ne font pas partie du kit. Ce qui est ici est
le mécanisme générique, réduit à ce qui se transmet. Le script d'origine de
création de la tâche planifiée est fusionné dans `install.ps1`. Le scan de
secrets d'origine, script séparé, est intégré en version réduite dans
`hook-stop.ps1`.

## Limites connues

- La fusion de `settings.json` est éprouvée : réglages et hooks existants
  conservés à l'identique, relance sans doublon, désinstallation qui rend le
  fichier d'origine. La tâche de nuit s'est créée sans élévation sur un
  compte Windows ordinaire ; si une politique d'entreprise l'interdit, le
  script indique la cause probable et la tâche peut se créer à la main.
- Un petit modèle local sort souvent du format : sur six réponses de
  qwen2.5:7b, quatre ajoutaient du texte après la dernière section, deux
  répétaient la synthèse, deux mettaient un JSON mal formé dans le registre.
  Le script remet la réponse au format (première copie gardée, ajouts
  retirés, registre lu objet par objet, faux pattern « aucun » écarté, dates
  posées par lui) et le signale par un `WARN` dans le journal.
- Le scan de secrets couvre des motifs connus ; il ne voit pas un secret
  sans format reconnaissable. La règle reste : aucun secret dans le vault.
- Un modèle local faible produit des consolidations faibles : c'est pour ça
  que la sortie est une proposition relue, jamais une écriture directe.
- Les noms de modèles par défaut vieillissent : `-OllamaModel`,
  `-GeminiModel`, `-AnthropicModel` sont là pour ça.
