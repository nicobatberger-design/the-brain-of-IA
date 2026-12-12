# engine — le moteur

Le moteur nettoyé du kit : aucun chemin de machine, aucun nom de tiers,
aucun secret, aucun contenu réel de vault. Tout exemple est fictif.

## Modules cœur

| Module | Rôle |
|---|---|
| `config.py` | Chemins et réglages par variables d'environnement (voir `config.example.env`) |
| `vaults.py` | Énumération des fichiers, lecture sandboxée, frontmatter |
| `privacy.py` | Double barrière confidentialité (chemin + contenu) avant tout envoi cloud |
| `embed.py` | Embeddings via un serveur local compatible `/api/embed` |
| `indexer.py` | Découpage par titres, indexation incrémentale, purge des notes périmées |
| `store.py` | État SQLite : chunks, vecteurs, briefs, leçons, propositions ; export/import JSON |
| `lock.py` | Un seul indexeur à la fois, verrou périmé repris |
| `search.py` | Recherche sémantique (cosinus) dans un vault logique |
| `llm.py` | Fournisseurs génériques paramétrables : `local`, `cloud`, `cloud2` ; appel simple et conseil |
| `graphe.py` | Adaptateur mince sur la bibliothèque publique synapse |
| `http.py` | Porte HTTP locale durcie (127.0.0.1, jeton, sandbox, chemins privés refusés) |
| `tests/` | Tests du moteur, données fictives, bibliothèque standard uniquement |

Les autres modules du dossier (briefing, apprentissage, nuit, surveillance…)
s'appuient sur ces modules cœur.

## Dépendances

Bibliothèque standard Python uniquement pour les modules cœur. Deux services
externes, tous deux optionnels selon l'usage :

- un serveur local d'embeddings/modèle (compatible `/api/embed` et
  `/api/chat`) pour indexer, chercher et faire tourner le juge local ;
- la bibliothèque synapse pour construire le graphe (paquet installé ou
  `SYNAPSE_ROOT` vers son dépôt). Sans elle, la traduction et le voisinage
  local fonctionnent quand même.

Un fournisseur cloud n'est utilisé que si tu le configures toi-même
(`BRAIN_CLOUD_*`, voir `config.example.env`) ; les clés vivent dans
l'environnement, jamais dans le dépôt ni le vault.

## Lancer

Depuis la racine du dépôt :

```bash
python -m engine index          # indexe les vaults logiques (modèle local requis)
python -m engine search "devis" # recherche sémantique
python -m engine brief "devis"  # briefing sourcé sur un sujet
python -m engine.graphe         # construit le graphe (synapse requis)
python -m engine http           # porte HTTP locale
python -m unittest discover -s engine/tests -v
```

## Modules écartés à l'étape 2 (non copiés)

- `night_besoins.py` et `night_veille.py` : boucles de nuit liées à des
  sources et mandats personnels ; les génériciser serait réécrire le produit.
  Chantier séparé si le kit veut ces boucles.
- `night_sessions.py` : lié à un canal de messagerie personnel ; le concept
  pourra revenir sur le format JSONL générique de `watch.py`.
- `dashboard.py` : dépend d'une page et de prompts personnels, non publiable
  en l'état.

`watch.py`, `cerveaux.py` et `carte.py` sont des réécritures génériques
inspirées de l'original, signalées comme telles en tête de fichier.
`server.py` exige le paquet `mcp` (dépendance optionnelle, non testée ici).
