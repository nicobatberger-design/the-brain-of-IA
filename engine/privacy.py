"""Confidentialité : double barrière avant tout envoi vers un fournisseur cloud.

1. Par CHEMIN (``is_private``) : motifs de config + frontmatter
   ``confidentiel: true`` / ``private: true`` / ``prive: true`` dans la note.
2. Par CONTENU (``scrub``) : tout texte qui part au cloud est nettoyé —
   e-mails, téléphones, IBAN, identifiants administratifs, montants,
   URLs avec identifiants, noms de tiers listés localement — remplacés par
   des jetons neutres. Le modèle local, lui, reçoit le texte brut.

Le cerveau privé n'est de toute façon jamais indexé (voir config.VAULTS) :
ces barrières protègent ce qui est indexé mais ne doit pas sortir.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from . import config

_RX = re.compile("|".join(config.PRIVATE_PATTERNS), re.I)
_FLAG = re.compile(r"^(confidentiel|private|prive)\s*:\s*(true|oui|yes|1)\s*$", re.I | re.M)

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE = re.compile(r"(?<!\d)(?:\+33\s?|0)[1-9](?:[\s.-]?\d{2}){4}(?!\d)")
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){3,7}\b")
_SIRET = re.compile(r"\b\d{3}\s?\d{3}\s?\d{3}(?:\s?\d{5})?\b")
_EURO = re.compile(r"(?<!\w)\d[\d\s.,]{0,12}\s?(?:€|euros?)(?!\w)", re.I)
_URLCRED = re.compile(r"https?://[^\s/]+:[^\s@]+@\S+")


@lru_cache(maxsize=4096)
def _flagged_at(root: str, relpath: str, mtime: float) -> bool:
    """Frontmatter confidentiel (800 premiers caractères) ; cache invalidé
    dès que le fichier change (clé = mtime)."""
    try:
        with open(Path(root) / relpath, encoding="utf-8", errors="replace") as f:
            head = f.read(800)
    except Exception:
        return False
    return head.startswith("---") and bool(_FLAG.search(head.split("\n---", 1)[0]))


def _flagged(relpath: str) -> bool:
    root = Path(config.VAULT_ROOT)
    try:
        mtime = (root / relpath).stat().st_mtime
    except Exception:
        return False
    return _flagged_at(str(root), relpath, mtime)


def is_private(relpath: str) -> bool:
    return bool(_RX.search(relpath)) or _flagged(relpath)


# Noms à masquer (personnes, organisations) : fichier local hors git,
# une entrée par ligne. Absent ou vide = rien à masquer.
_names_cache: dict = {"path": None, "mtime": None, "rx": None}


def _names_rx():
    path = Path(config.PRIVATE_NAMES_FILE)
    try:
        m = path.stat().st_mtime
    except Exception:
        return None
    if _names_cache["path"] != str(path) or _names_cache["mtime"] != m:
        names = [line.strip() for line in path.read_text(encoding="utf-8").splitlines()
                 if line.strip() and not line.startswith("#")]
        _names_cache["rx"] = (
            re.compile("|".join(r"\b" + re.escape(n) + r"\b"
                                for n in sorted(names, key=len, reverse=True)), re.I)
            if names else None)
        _names_cache["path"], _names_cache["mtime"] = str(path), m
    return _names_cache["rx"]


def looks_private(text: str) -> bool:
    """Barrière par contenu d'un extrait non marqué : au moins deux
    e-mails/téléphones/IBAN, ou un nom de la liste locale -> privé."""
    if not text:
        return False
    n = len(_EMAIL.findall(text)) + len(_PHONE.findall(text)) + len(_IBAN.findall(text))
    if n >= 2:
        return True
    rx = _names_rx()
    return bool(rx and rx.search(text))


def split(hits: list[dict]) -> tuple[list[dict], list[dict]]:
    """Sépare des résultats de recherche en (publics, privés)."""
    pub, priv = [], []
    for h in hits:
        (priv if (is_private(h.get("relpath", "")) or looks_private(h.get("text", ""))) else pub).append(h)
    return pub, priv


def scrub(text: str) -> str:
    """Nettoyage de contenu avant tout envoi cloud (barrière 2). Idempotent."""
    if not text:
        return text
    text = _URLCRED.sub("[url-avec-identifiants]", text)
    text = _EMAIL.sub("[email]", text)
    text = _IBAN.sub("[iban]", text)
    text = _PHONE.sub("[telephone]", text)
    text = _SIRET.sub("[identifiant]", text)
    text = _EURO.sub("[montant]", text)
    rx = _names_rx()
    if rx is not None:
        text = rx.sub("[nom]", text)
    return text


def provider_is_local(provider: str) -> bool:
    """Seul le fournisseur local peut recevoir du texte privé non nettoyé."""
    return provider.split(":", 1)[0] == "local"
