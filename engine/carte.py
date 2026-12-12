"""Carte du cerveau — réécriture générique réduite inspirée du module
d'origine (pas une copie).

Génère CERVEAU/carte.md depuis le graphe (CERVEAU/graphe-cerveau.json) :
un endroit = un rôle, combien de notes y vivent, lesquelles sont reliées.
Le fichier est entièrement généré : n'écris rien à la main dedans, ta prose
d'explication va dans une note séparée.
"""
from __future__ import annotations

import json
import time
from collections import Counter
from datetime import date

from . import config
from .config import VAULT_ROOT

CARTE = VAULT_ROOT / "CERVEAU" / "carte.md"
GRAPHE = getattr(config, "GRAPH_PATH", None) or VAULT_ROOT / "CERVEAU" / "graphe-cerveau.json"

# Rôle d'un endroit, en une ligne. Les projets sont nommés dynamiquement.
ROLES = {
    "CERVEAU": "ce qui vit (état, plan du jour, règles, procédures, carte)",
    "permanent": "mémoire durable (règles et notes de référence)",
    "projects": "un dossier par projet (index, décisions, journaux)",
    "logs": "journaux de session",
    "inbox": "candidats en attente de validation humaine",
    "templates": "gabarits de notes",
}


def _place(relpath: str) -> str:
    parts = relpath.split("/")
    if parts[0] == "projects" and len(parts) > 1:
        return "projects/" + parts[1]
    return parts[0]


def construire(graph: dict | None = None) -> str:
    """Texte Markdown de la carte, depuis le graphe fourni ou le fichier."""
    if graph is None:
        graph = json.loads(GRAPHE.read_text(encoding="utf-8"))
    noeuds = graph.get("noeuds", [])
    aretes = graph.get("aretes", [])
    notes = [n for n in noeuds if str(n.get("id", "")).startswith("note:")]
    par_endroit: Counter = Counter(_place(n["id"][len("note:"):]) for n in notes)
    types: Counter = Counter(str(n.get("type", "?")) for n in noeuds)

    lignes = [
        "---",
        "title: Carte du cerveau",
        "tags: [cerveau, carte, genere]",
        f"updated: {date.today().isoformat()}",
        "status: active",
        "type: reference",
        "generated_by: engine-carte",
        "---",
        "",
        "# Carte du cerveau",
        "",
        f"> Générée depuis le graphe : {len(noeuds)} nœuds, {len(aretes)} arêtes. "
        "Ne pas éditer à la main.",
        "",
        "## Endroits",
        "",
    ]
    for endroit, nb in par_endroit.most_common():
        role = ROLES.get(endroit.split("/")[0], "")
        lignes.append(f"- `{endroit}/` — {nb} note(s)" + (f" · {role}" if role else ""))
    lignes += ["", "## Types de nœuds", ""]
    lignes += [f"- {t} : {nb}" for t, nb in types.most_common()]
    return "\n".join(lignes) + "\n"


def ecrire(force: bool = False, max_age_s: int = 3600, log=print) -> bool:
    """Écrit la carte si elle est absente, périmée ou forcée. True si écrite."""
    if not force and CARTE.exists() and (time.time() - CARTE.stat().st_mtime) < max_age_s:
        return False
    try:
        texte = construire()
    except Exception as e:  # graphe absent/corrompu : jamais bloquant
        log(f"carte : graphe illisible ({type(e).__name__}: {e})")
        return False
    CARTE.parent.mkdir(parents=True, exist_ok=True)
    tmp = CARTE.with_suffix(".tmp")
    tmp.write_text(texte, encoding="utf-8")
    tmp.replace(CARTE)
    log("carte : CERVEAU/carte.md rafraîchie")
    return True
