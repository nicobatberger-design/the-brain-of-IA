"""Recherche sémantique dans un vault : embedding local + cosinus SQLite."""
from __future__ import annotations

from . import store
from .embed import embed


def search(query: str, vault: str = "memoire", k: int = 8, embed_fn=embed,
           where: dict | None = None, where_document: dict | None = None) -> list[dict]:
    """Retourne les k chunks les plus proches, score cosinus décroissant.

    ``where`` filtre sur les métadonnées (égalité, ex. {"type": "decision"}) ;
    ``where_document`` accepte {"$contains": "texte"} (sous-chaîne du chunk).
    ``embed_fn`` est injectable pour les tests (aucun serveur requis)."""
    if not query.strip() or k <= 0:
        return []
    q = embed_fn([query])[0]
    contains = (where_document or {}).get("$contains")
    return store.search_vectors(vault, q, k=k, where=where, contains=contains)


def best_score(hits: list[dict]) -> float:
    return max((h["score"] for h in hits), default=0.0)
