"""Indexation incrémentale des vaults.

Découpage par titres -> embeddings locaux -> SQLite (voir store.py).
Un fichier inchangé (même empreinte) n'est pas réindexé ; un fichier disparu
ou déclaré périmé dans son frontmatter est purgé de l'index — la note reste
dans le vault, seul l'index l'ignore. Le cerveau privé n'entre jamais ici :
il est exclu par le registre des vaults (config.VAULTS).
"""
from __future__ import annotations

import hashlib
import re
import sys
import time

from . import config, store
from .embed import embed
from .vaults import iter_files, parse_frontmatter, read_text, rel

_HEAD_RE = re.compile(r"^(#{1,3} .+)$", re.M)


def chunk_text(body: str) -> list[tuple[str, str]]:
    """Découpe par sections (#, ##, ###), puis en fenêtres de CHUNK_CHARS
    avec chevauchement."""
    sections: list[tuple[str, str]] = []
    pos = 0
    title = ""
    for m in _HEAD_RE.finditer(body):
        seg = body[pos:m.start()].strip()
        if seg:
            sections.append((title, seg))
        title = m.group(1).lstrip("# ").strip()
        pos = m.end()
    tail = body[pos:].strip()
    if tail:
        sections.append((title, tail))
    out: list[tuple[str, str]] = []
    step = max(1, config.CHUNK_CHARS - config.CHUNK_OVERLAP)
    for t, seg in sections:
        if len(seg) <= config.CHUNK_CHARS:
            out.append((t, seg))
            continue
        i = 0
        while i < len(seg):
            out.append((t, seg[i:i + config.CHUNK_CHARS]))
            if i + config.CHUNK_CHARS >= len(seg):
                break
            i += step
    return out


def index_vault(vault: str, force: bool = False, log=print, embed_fn=embed) -> dict:
    """``embed_fn`` est injectable pour les tests (aucun serveur requis)."""
    t0 = time.time()
    con = store.db()
    known = {r: (sha, n) for r, sha, n in con.execute(
        "SELECT relpath, sha, nchunks FROM files WHERE vault=?", (vault,))}
    con.close()
    seen: set[str] = set()
    n_new = n_chunks = n_skip = 0
    for path in iter_files(vault):
        r = rel(path)
        seen.add(r)
        try:
            text = read_text(path)
        except Exception as e:
            log(f"  skip {r}: {e}")
            continue
        sha = hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()
        if not force and r in known and known[r][0] == sha:
            n_skip += 1
            continue
        fm, body = parse_frontmatter(text)
        if fm.get("status", "").lower() in ("superseded", "expired"):
            seen.discard(r)  # traité comme disparu : anciens chunks purgés plus bas
            n_skip += 1
            continue
        title = fm.get("title") or path.stem
        chunks = chunk_text(body)
        if not chunks:
            continue
        docs, metas = [], []
        for i, (sec, seg) in enumerate(chunks):
            docs.append(f"[{title}{(' > ' + sec) if sec else ''}]\n{seg}")
            metas.append({
                "chunk": i, "title": title, "section": sec or "",
                "type": fm.get("type", ""), "status": fm.get("status", ""),
                "updated": fm.get("updated", fm.get("created", "")),
                "tags": fm.get("tags", ""),
            })
        vecs = embed_fn(docs)
        store.replace_file_chunks(vault, r, docs, metas, vecs)
        con = store.db()
        con.execute("INSERT OR REPLACE INTO files VALUES (?,?,?,?,?,?)",
                    (vault, r, sha, path.stat().st_mtime, len(chunks), time.time()))
        con.commit()
        con.close()
        n_new += 1
        n_chunks += len(chunks)
        if n_new % 25 == 0:
            log(f"  {vault}: {n_new} fichiers, {n_chunks} chunks ({time.time() - t0:.0f}s)")
    gone = [r for r in known if r not in seen]
    if gone:
        con = store.db()
        for r in gone:
            con.execute("DELETE FROM files WHERE vault=? AND relpath=?", (vault, r))
        con.commit()
        con.close()
        for r in gone:
            store.delete_file_chunks(vault, r)
    res = {"vault": vault, "indexed": n_new, "chunks": n_chunks, "unchanged": n_skip,
           "removed": len(gone), "seconds": round(time.time() - t0, 1)}
    log(f"  {vault}: {res}")
    return res


def index_all(force: bool = False, log=print, wait: float = 0.0) -> list[dict]:
    """Indexe tous les vaults sous verrou. Si un autre indexeur tourne :
    attend ``wait`` secondes puis abandonne proprement."""
    from .lock import Locked, index_lock
    try:
        with index_lock(wait_seconds=wait):
            res = [index_vault(v, force=force, log=log) for v in config.VAULTS]
            store.bump_index_version()
            return res
    except Locked as e:
        log(f"  index ignoré : {e}")
        return []


def index_one_locked(vault: str, log=print, wait: float = 30.0) -> dict | None:
    from .lock import Locked, index_lock
    try:
        with index_lock(wait_seconds=wait):
            res = index_vault(vault, log=log)
            store.bump_index_version()
            return res
    except Locked as e:
        log(f"  index {vault} ignoré : {e}")
        return None


if __name__ == "__main__":
    index_all(force="--force" in sys.argv)
