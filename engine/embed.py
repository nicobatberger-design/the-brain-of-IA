"""Embeddings locaux : serveur sur ta machine, compatible ``/api/embed``.

Bibliothèque standard uniquement (urllib). Aucun texte ne quitte la machine
pour être indexé.
"""
from __future__ import annotations

import json
import urllib.request

from . import config


def _post_json(url: str, body: dict, timeout: float) -> dict:
    req = urllib.request.Request(
        url, data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def embed(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []
    out: list[list[float]] = []
    # Lots de 32 pour rester sous les limites de requête du serveur local.
    for i in range(0, len(texts), 32):
        batch = [t[:8000] for t in texts[i:i + 32]]
        data = _post_json(f"{config.EMBED_URL}/api/embed",
                          {"model": config.EMBED_MODEL, "input": batch}, timeout=300)
        out.extend(data["embeddings"])
    return out


def embed_alive() -> bool:
    try:
        with urllib.request.urlopen(f"{config.EMBED_URL}/api/tags", timeout=3) as r:
            return r.status == 200
    except Exception:
        return False
