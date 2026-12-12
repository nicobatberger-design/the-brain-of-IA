"""État persistant du moteur, en SQLite (bibliothèque standard uniquement).

Tables : fichiers indexés, chunks + vecteurs, briefs, apprentissages,
leçons, propositions, évaluations. La recherche vectorielle est un cosinus
brut sur les chunks du vault : largement assez pour un vault personnel
(quelques milliers de chunks), et zéro dépendance externe à installer.
Si ton vault dépasse ~50 000 chunks, remplace ``search_vectors`` par un
index vectoriel dédié, le reste du moteur ne changera pas.

La mémoire de l'agent (tout sauf les vecteurs, reconstructibles) s'exporte
en JSON dans le vault (``export_memory``) et se réimporte à froid
(``import_memory``) : repartir d'une machine neuve = cloner le vault,
réimporter, réindexer.
"""
from __future__ import annotations

import json
import math
import os
import sqlite3
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from . import config

_SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
  vault TEXT, relpath TEXT, sha TEXT, mtime REAL, nchunks INTEGER, indexed_at REAL,
  PRIMARY KEY (vault, relpath)
);
CREATE TABLE IF NOT EXISTS chunks (
  id TEXT PRIMARY KEY, vault TEXT, relpath TEXT, title TEXT, section TEXT,
  chunk INTEGER, type TEXT, status TEXT, updated TEXT, tags TEXT,
  text TEXT, embedding TEXT
);
CREATE INDEX IF NOT EXISTS idx_chunks_vault ON chunks (vault, relpath);
CREATE TABLE IF NOT EXISTS briefs (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, annonce TEXT, mode TEXT, sujet TEXT,
  brief_json TEXT, llm TEXT, rating INTEGER, note TEXT
);
CREATE TABLE IF NOT EXISTS learnings (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, brief_id INTEGER, kind TEXT, text TEXT, file TEXT
);
CREATE TABLE IF NOT EXISTS lessons (
  id INTEGER PRIMARY KEY AUTOINCREMENT, created TEXT, text TEXT, reason TEXT, briefs TEXT,
  active INTEGER DEFAULT 1, source TEXT DEFAULT 'auto', confirmed TEXT, judges TEXT
);
CREATE TABLE IF NOT EXISTS proposals (
  key TEXT PRIMARY KEY, ts REAL, file TEXT
);
CREATE TABLE IF NOT EXISTS evals (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, score REAL, detail TEXT
);
"""


def db() -> sqlite3.Connection:
    config.ensure_data_dir()
    con = sqlite3.connect(Path(config.DATA_DIR) / "engine.sqlite", timeout=30)
    con.executescript(_SCHEMA)
    con.commit()
    return con


def _index_version_path() -> Path:
    return Path(config.DATA_DIR) / "index.version"


def bump_index_version() -> None:
    """Appelé après chaque indexation : les processus long-vivants savent
    que l'index a changé."""
    config.ensure_data_dir()
    _index_version_path().write_text(str(time.time()), encoding="utf-8")


# ---------- chunks / vecteurs ----------

def replace_file_chunks(vault: str, relpath: str, docs: list[str],
                        metas: list[dict], vecs: list[list[float]]) -> None:
    con = db()
    try:
        con.execute("DELETE FROM chunks WHERE vault=? AND relpath=?", (vault, relpath))
        con.executemany(
            "INSERT OR REPLACE INTO chunks VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            [(f"{relpath}::{m['chunk']}", vault, relpath, m.get("title", ""),
              m.get("section", ""), m["chunk"], m.get("type", ""), m.get("status", ""),
              m.get("updated", ""), m.get("tags", ""), doc, json.dumps(vec))
             for doc, m, vec in zip(docs, metas, vecs)])
        con.commit()
    finally:
        con.close()


def delete_file_chunks(vault: str, relpath: str) -> None:
    con = db()
    try:
        con.execute("DELETE FROM chunks WHERE vault=? AND relpath=?", (vault, relpath))
        con.commit()
    finally:
        con.close()


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def search_vectors(vault: str, query_vec: list[float], k: int = 8,
                   where: dict | None = None, contains: str | None = None) -> list[dict]:
    con = db()
    try:
        rows = con.execute(
            "SELECT relpath, title, section, updated, type, text, embedding "
            "FROM chunks WHERE vault=?", (vault,)).fetchall()
    finally:
        con.close()
    scored = []
    for relpath, title, section, updated, typ, text, emb in rows:
        if contains and contains not in text:
            continue
        meta = {"relpath": relpath, "title": title, "section": section or "",
                "updated": updated or "", "type": typ or ""}
        if where and any(meta.get(key) != val for key, val in where.items()):
            continue
        try:
            vec = json.loads(emb)
        except Exception:
            continue
        scored.append({"score": round(_cosine(query_vec, vec), 3), "relpath": relpath,
                       "title": title, "section": section or "", "updated": updated or "",
                       "type": typ or "", "text": text})
    scored = [h for h in scored if h["score"] > 0]
    scored.sort(key=lambda h: h["score"], reverse=True)
    return scored[:max(0, k)]


# ---------- briefs ----------

def save_brief(annonce: str, mode: str, sujet: str, brief: dict, llm: str) -> int:
    con = db()
    cur = con.execute(
        "INSERT INTO briefs (ts, annonce, mode, sujet, brief_json, llm) VALUES (?,?,?,?,?,?)",
        (time.time(), annonce, mode, sujet, json.dumps(brief, ensure_ascii=False), llm))
    con.commit()
    bid = cur.lastrowid
    con.close()
    return int(bid)


def rate_brief(brief_id: int, rating: int, note: str = "") -> None:
    """rating 0 = pas de note : on stocke NULL (une remarque seule ne fait
    pas un brief « noté »)."""
    con = db()
    con.execute("UPDATE briefs SET rating=?, note=? WHERE id=?",
                (rating if rating else None, note, brief_id))
    con.commit()
    con.close()


def is_rated(row: dict) -> bool:
    return row.get("rating") not in (None, 0) or bool((row.get("note") or "").strip())


def recent_briefs(hours: float = 36) -> list[dict]:
    con = db()
    rows = con.execute(
        "SELECT id, ts, annonce, mode, sujet, rating, note, llm, brief_json "
        "FROM briefs WHERE ts > ? ORDER BY id", (time.time() - hours * 3600,)).fetchall()
    con.close()
    keys = ("id", "ts", "annonce", "mode", "sujet", "rating", "note", "llm", "brief_json")
    return [dict(zip(keys, r)) for r in rows]


# ---------- apprentissages ----------

def add_learning(kind: str, text: str, file: str, brief_id: int | None = None) -> None:
    con = db()
    con.execute("INSERT INTO learnings (ts, brief_id, kind, text, file) VALUES (?,?,?,?,?)",
                (time.time(), brief_id, kind, text, file))
    con.commit()
    con.close()


# ---------- leçons (gouvernance : plafond + expiration) ----------

def add_lesson(text: str, reason: str = "", briefs: str = "[]",
               source: str = "auto", judges: str = "") -> int:
    con = db()
    cur = con.execute(
        "INSERT INTO lessons (created, text, reason, briefs, source, judges) VALUES (?,?,?,?,?,?)",
        (datetime.now().strftime("%Y-%m-%d %H:%M"), text, reason, briefs, source, judges))
    con.commit()
    lid = cur.lastrowid
    con.close()
    return int(lid)


def set_lesson(lesson_id: int, active: int | None = None, confirm: bool = False) -> None:
    con = db()
    if active is not None:
        con.execute("UPDATE lessons SET active=? WHERE id=?", (active, lesson_id))
    if confirm:
        con.execute("UPDATE lessons SET confirmed=?, active=1 WHERE id=?",
                    (date.today().isoformat(), lesson_id))
    con.commit()
    con.close()


def expire_lessons() -> int:
    """Désactive les leçons automatiques non confirmées depuis plus de
    LESSONS_TTL_DAYS, puis applique le plafond (les plus récentes restent)."""
    con = db()
    limit = (datetime.now() - timedelta(days=config.LESSONS_TTL_DAYS)).strftime("%Y-%m-%d")
    n = con.execute(
        "UPDATE lessons SET active=0 WHERE active=1 AND source IN ('auto','conseil') "
        "AND (confirmed IS NULL OR confirmed < ?) AND created < ?", (limit, limit)).rowcount
    ids = [r[0] for r in con.execute(
        "SELECT id FROM lessons WHERE active=1 ORDER BY (confirmed IS NOT NULL) DESC, id DESC")]
    for lid in ids[config.LESSONS_MAX_ACTIVE:]:
        con.execute("UPDATE lessons SET active=0 WHERE id=?", (lid,))
        n += 1
    con.commit()
    con.close()
    return n


def lessons(active_only: bool = True, limit: int = 100) -> list[dict]:
    con = db()
    q = ("SELECT id, created, text, reason, briefs, active, source, confirmed, judges "
         "FROM lessons" + (" WHERE active=1" if active_only else "") + " ORDER BY id DESC LIMIT ?")
    rows = con.execute(q, (limit,)).fetchall()
    con.close()
    keys = ("id", "created", "text", "reason", "briefs", "active", "source", "confirmed", "judges")
    return [dict(zip(keys, r)) for r in rows]


def active_lessons(limit: int | None = None) -> list[str]:
    return [l["text"] for l in lessons(True, limit or config.LESSONS_MAX_ACTIVE)]


# ---------- propositions ----------

def proposal_seen(key: str) -> bool:
    con = db()
    r = con.execute("SELECT 1 FROM proposals WHERE key=?", (key,)).fetchone()
    con.close()
    return r is not None


def proposal_mark(key: str, file: str) -> None:
    con = db()
    con.execute("INSERT OR REPLACE INTO proposals VALUES (?,?,?)", (key, time.time(), file))
    con.commit()
    con.close()


# ---------- évaluation ----------

def add_eval(score: float, detail: dict) -> None:
    con = db()
    con.execute("INSERT INTO evals (ts, score, detail) VALUES (?,?,?)",
                (time.time(), score, json.dumps(detail, ensure_ascii=False)))
    con.commit()
    con.close()


def last_evals(n: int = 7) -> list[tuple[float, float]]:
    con = db()
    rows = con.execute("SELECT ts, score FROM evals ORDER BY id DESC LIMIT ?", (n,)).fetchall()
    con.close()
    return rows


# ---------- statistiques ----------

def stats() -> dict:
    con = db()
    out: dict = {}
    for vault, n, nch in con.execute(
            "SELECT vault, COUNT(*), COALESCE(SUM(nchunks),0) FROM files GROUP BY vault"):
        out[vault] = {"files": n, "chunks": nch}
    out["briefs"] = con.execute("SELECT COUNT(*) FROM briefs").fetchone()[0]
    r = con.execute(
        "SELECT COUNT(*), COALESCE(SUM(CASE WHEN rating<0 THEN 1 ELSE 0 END),0) "
        "FROM briefs WHERE rating IS NOT NULL").fetchone()
    out["briefs_rated"], out["briefs_negative"] = r[0], r[1]
    out["learnings"] = con.execute("SELECT COUNT(*) FROM learnings").fetchone()[0]
    out["lessons_active"] = con.execute(
        "SELECT COUNT(*) FROM lessons WHERE active=1").fetchone()[0]
    con.close()
    return out


# ---------- export / import de la mémoire ----------

TABLES = ("briefs", "learnings", "lessons", "proposals", "evals")


def _export_dir() -> Path:
    return Path(config.EXPORT_DIR)


def export_memory(extra: dict[str, Path] | None = None) -> Path:
    """Exporte la mémoire de l'agent en JSON dans le vault (versionnable).
    Les vecteurs ne sont pas exportés : ils se reconstruisent par réindexation."""
    out_dir = _export_dir()
    out_dir.mkdir(parents=True, exist_ok=True)

    def atomic(path: Path, text: str) -> None:  # jamais de JSON à moitié écrit
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)

    con = db()
    for t in TABLES:
        cols = [r[1] for r in con.execute(f"PRAGMA table_info({t})")]
        rows = [dict(zip(cols, r)) for r in con.execute(f"SELECT * FROM {t}")]
        atomic(out_dir / f"{t}.json", json.dumps(rows, ensure_ascii=False, indent=0))
    con.close()
    for name, src in (extra or {}).items():
        if Path(src).exists():
            atomic(out_dir / name, Path(src).read_text(encoding="utf-8"))
    (out_dir / "README.md").write_text(
        "---\ntitle: Mémoire de l'agent (export)\n"
        f"updated: {date.today().isoformat()}\nstatus: active\ntype: reference\n---\n\n"
        "# Mémoire de l'agent — export\n\n"
        "Export automatique des tables SQLite du moteur : briefs, apprentissages, "
        "leçons, propositions, évaluations. Les vecteurs ne sont pas exportés : "
        "une réindexation complète les reconstruit.\n", encoding="utf-8")
    return out_dir


def import_memory(only_if_empty: bool = True) -> dict:
    """Restaure les tables depuis l'export JSON (par défaut seulement si la
    base locale est vide, pour ne jamais écraser un état plus récent)."""
    con = db()
    out: dict = {}
    for t in TABLES:
        f = _export_dir() / f"{t}.json"
        if not f.exists():
            continue
        n = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        if only_if_empty and n:
            out[t] = f"gardé ({n} lignes locales)"
            continue
        rows = json.loads(f.read_text(encoding="utf-8"))
        if not rows:
            continue
        cols = list(rows[0].keys())
        con.execute(f"DELETE FROM {t}")
        con.executemany(
            f"INSERT OR REPLACE INTO {t} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
            [tuple(r.get(c) for c in cols) for r in rows])
        out[t] = f"restauré {len(rows)}"
    con.commit()
    con.close()
    return out
