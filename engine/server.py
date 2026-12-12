"""Porte MCP (stdio) du moteur — pour l'agent principal (client MCP).

Outils : engine_brief, engine_search, engine_read, engine_learn,
engine_rate, engine_status. Lecture sandboxée dans le vault ; écriture
limitée à inbox/_engine/ (candidats, jamais la mémoire durable).
"""
from __future__ import annotations

import json

from mcp.server.fastmcp import FastMCP

from . import agent, learn as learn_mod, search as search_mod, store
from .vaults import read_text, safe_path

mcp = FastMCP("the-brain-of-ia-engine")


@mcp.tool()
def engine_brief(annonce: str, prefer: str = "") -> str:
    """Agent de briefing : à partir de l'annonce de l'utilisateur, fouille le
    vault et remet un brief court et sourcé (mode, ce qu'on sait, dernier
    état, règles applicables, à chercher dehors, pièges). À appeler EN
    PREMIER. `prefer` = fournisseur LLM optionnel (défaut : config)."""
    return agent.render(agent.brief(annonce, prefer=prefer or None))


@mcp.tool()
def engine_search(query: str, vault: str = "memoire", k: int = 8) -> str:
    """Recherche sémantique dans un vault logique ('memoire' ou 'regles').
    Retourne extraits + chemins + scores."""
    hits = search_mod.search(query, vault, k)
    return "\n\n".join(f"[{h['score']}] {h['relpath']} ({h['updated']})\n{h['text'][:1200]}" for h in hits) or "(rien)"


@mcp.tool()
def engine_read(relpath: str) -> str:
    """Lit un fichier du vault (chemin relatif, ex. projects/projet-exemple/index.md).
    Sandbox strict."""
    return read_text(safe_path(relpath))


@mcp.tool()
def engine_learn(kind: str, text: str, titre: str = "", brief_id: int | None = None) -> str:
    """Dépose ce qui a changé en session (kind: souvenir|regle|mode|erreur|autre)
    en candidat dans inbox/_engine/. Jamais d'écriture directe en mémoire durable."""
    return learn_mod.learn(kind, text, titre, brief_id)


@mcp.tool()
def engine_rate(brief_id: int, rating: int, note: str = "") -> str:
    """Note un brief (-2..+2) pour que l'agent apprenne de ses résultats."""
    learn_mod.rate(brief_id, rating, note)
    return "ok"


@mcp.tool()
def engine_status() -> str:
    """État du moteur : fichiers/chunks indexés par vault, briefs, apprentissages."""
    return json.dumps(store.stats(), ensure_ascii=False, indent=1)


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
