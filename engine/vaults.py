"""Accès au vault : énumération des fichiers, lecture sandboxée, frontmatter.

Version nettoyée pour le kit public : aucun chemin de machine, aucun nom
personnel. Les dossiers et exclusions viennent de `config` (VAULTS,
PROTECTED_PARTS, PROTECTED_PREFIXES, MAX_FILE_BYTES).
"""
from __future__ import annotations

import fnmatch
import re
from pathlib import Path
from typing import Iterator

from .config import MAX_FILE_BYTES, PROTECTED_PARTS, PROTECTED_PREFIXES, VAULT_ROOT, VAULTS

TEXT_EXT = {".md", ".txt", ".json", ".csv"}
_FM_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.S)


def rel(path: Path) -> str:
    """Chemin relatif au vault (posix). Hors vault : identifiant court."""
    try:
        return path.resolve().relative_to(VAULT_ROOT.resolve()).as_posix()
    except ValueError:
        return "externe:" + path.parent.name if path.name == "SKILL.md" else path.name


def is_protected(relpath: str) -> bool:
    parts = relpath.split("/")
    if any(p in PROTECTED_PARTS for p in parts):
        return True
    return relpath.startswith(PROTECTED_PREFIXES)


def safe_path(relpath: str) -> Path:
    """Résout un chemin relatif au vault, refuse toute sortie du sandbox."""
    p = (VAULT_ROOT / relpath).resolve()
    if VAULT_ROOT.resolve() not in p.parents and p != VAULT_ROOT.resolve():
        raise PermissionError(f"hors vault : {relpath}")
    r = rel(p)
    if is_protected(r):
        raise PermissionError(f"chemin protégé : {r}")
    return p


def read_text(path: Path) -> str:
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError(f"fichier trop gros (> {MAX_FILE_BYTES} o) : {rel(path)}")
    return path.read_text(encoding="utf-8", errors="replace")


def parse_frontmatter(text: str) -> tuple[dict, str]:
    """Frontmatter YAML simple (clé: valeur, une ligne par clé) + corps."""
    m = _FM_RE.match(text)
    if not m:
        return {}, text
    fm: dict = {}
    for line in m.group(1).splitlines():
        if ":" in line and not line.startswith(" "):
            k, v = line.split(":", 1)
            fm[k.strip()] = v.strip().strip("'\"")
    return fm, text[m.end():]


def iter_files(vault: str) -> Iterator[Path]:
    """Fichiers texte d'un vault logique, selon le registre `config.VAULTS`."""
    spec = VAULTS[vault]
    root: Path = spec["root"]
    only = spec.get("only_globs")
    excl = spec.get("exclude_globs", [])
    for inc in spec["include"]:
        base = root / inc
        if base.is_file():
            if not is_protected(rel(base)):
                yield base
            continue
        if not base.is_dir():
            continue
        for p in base.rglob("*"):
            if not p.is_file() or p.suffix.lower() not in TEXT_EXT:
                continue
            r = rel(p)
            if is_protected(r):
                continue
            if only and not any(fnmatch.fnmatch(r, g) for g in only):
                continue
            if any(fnmatch.fnmatch(r, g) for g in excl):
                continue
            yield p
    for extra in spec.get("extra_files", []):
        if Path(extra).is_file():
            yield Path(extra)
