"""Apprendre : ce qui a changé en session retourne au cerveau — en candidat.

Écrit uniquement dans la zone d'écriture autorisée (config.WRITE_DIR,
par défaut inbox/_engine/) + trace SQLite. Jamais d'écriture directe dans
la mémoire durable : un apprentissage de type règle/procédure est en plus
déposé dans la file d'attente `_candidats.json` du magasin concerné, et la
promotion reste une validation humaine.

Un apprentissage touchant une catégorie privée (santé, finances, famille,
identifiants…) n'est copié nulle part : seul un signalement sans données
est écrit. Les mots-clés privés génériques sont ci-dessous ; ajoute les
tiens (noms, organismes…) via config.PRIVATE_KEYWORDS — jamais en dur ici.

Nomenclature : `learn-*` pour les dépôts de session, `night-regle-*` pour
les propositions du moteur de nuit (source « engine-night »).
"""
from __future__ import annotations

import json
import re
import unicodedata
from datetime import datetime
from pathlib import Path

from . import config
from .config import VAULT_ROOT, WRITE_DIR
from .store import add_learning, rate_brief

KINDS = {"souvenir", "regle", "mode", "erreur", "autre"}

_CANDIDATS_REGLE = Path(getattr(config, "CANDIDATS_REGLE", None)
                        or VAULT_ROOT / "CERVEAU" / "cerveau-regle" / "_candidats.json")
_CANDIDATS_PROC = Path(getattr(config, "CANDIDATS_PROC", None)
                       or VAULT_ROOT / "CERVEAU" / "cerveau-procedures" / "_candidats.json")

# Détection par mots-clés (sur texte normalisé sans accents, cf. _n).
_KW_REGLE = ("regle", "interdit", "toujours", "jamais", "garde-fou", "ne pas ")
_KW_PROC = ("procedure", "etapes", "commande", "circuit", "script", "pipeline")
# Catégories privées génériques : finances, santé, famille, identifiants.
_KW_PRIVE = ("tresorerie", "budget perso", "impot", "salaire", "banque", "credit",
             "sante", "medical", "diagnostic", "famille", "situation personnelle",
             "mot de passe", "password", "token", "cle api", "iban", "secret")


def _n(s: str) -> str:
    return unicodedata.normalize("NFKD", (s or "").lower()).encode("ascii", "ignore").decode()


def _detect(kind: str, text: str, titre: str) -> str:
    """'prive' | 'regle' | 'procedure' | '' — le typage explicite prime."""
    t = _n(f"{titre} {text}")
    prive = _KW_PRIVE + tuple(_n(k) for k in (getattr(config, "PRIVATE_KEYWORDS", []) or []))
    if any(k in t for k in prive):
        return "prive"
    if kind == "regle":
        return "regle"
    if any(k in t for k in _KW_REGLE):
        return "regle"
    if any(k in t for k in _KW_PROC):
        return "procedure"
    return ""


def _append_candidat(path: Path, kind: str, text: str, titre: str, brief_id, source: str, now) -> None:
    """Ajoute le candidat à la file d'attente _candidats.json (créée si absente)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        data = {"meta": {"role": "File d'attente de candidats — promotion vers le magasin = validation humaine uniquement.",
                         "cree": f"{now:%Y-%m-%d}"}, "candidats": []}
    except Exception as e:
        # Un _candidats.json corrompu ne doit jamais être écrasé par un
        # fichier neuf (candidats en attente perdus sans un mot) : on ne
        # touche pas au fichier et on remonte l'erreur à l'appelant.
        raise RuntimeError(f"{path.name} illisible ({e!r}) : candidat NON déposé, fichier conservé tel quel") from e
    data.setdefault("candidats", []).append({
        "id": f"cand-{now:%Y%m%d-%H%M%S}-{slug(titre, 40)}",
        "date": f"{now:%Y-%m-%d %H:%M}",
        "kind": kind, "titre": titre, "texte": text,
        "source": source, "brief_id": brief_id, "statut": "en_attente",
    })
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def _route(kind: str, text: str, titre: str, brief_id, source: str, now) -> str:
    """Suffixe de statut pour le retour de learn() ('' si rien à router)."""
    cible = _detect(kind, text, titre)
    try:
        if cible == "regle":
            _append_candidat(_CANDIDATS_REGLE, kind, text, titre, brief_id, source, now)
            return " | candidat -> CERVEAU/cerveau-regle/_candidats.json (en attente de validation)"
        if cible == "procedure":
            _append_candidat(_CANDIDATS_PROC, kind, text, titre, brief_id, source, now)
            return " | candidat -> CERVEAU/cerveau-procedures/_candidats.json (en attente de validation)"
    except Exception as e:
        # Le routage ne fait pas échouer learn(), mais l'échec est visible
        # dans le retour (jamais de silence total).
        return f" | ROUTAGE ÉCHOUÉ (candidat NON déposé) : {e}"
    return ""


def slug(s: str, n: int = 50) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
    return s[:n] or "note"


def _yaml(s: str) -> str:
    """Valeur de frontmatter sur une ligne, sans caractère qui casse le YAML."""
    return re.sub(r"[\r\n\"]+", " ", s or "").strip()[:120]


def _chemin_libre(base: str) -> Path:
    path = WRITE_DIR / f"{base}.md"
    i = 2
    while path.exists():
        path = WRITE_DIR / f"{base}-{i}.md"
        i += 1
    return path


def learn(kind: str, text: str, titre: str = "", brief_id: int | None = None, source: str = "agent") -> str:
    """Dépose un candidat d'apprentissage. Retourne son chemin relatif."""
    if kind not in KINDS:
        kind = "autre"
    WRITE_DIR.mkdir(parents=True, exist_ok=True)
    now = datetime.now()
    titre = titre or text.splitlines()[0][:60]
    # Contenu privé : SIGNALEMENT seul, aucune donnée copiée (ni inbox, ni
    # candidats). L'humain décide de la suite et migre lui-même la note.
    if _detect(kind, text, titre) == "prive":
        p = _chemin_libre(f"{now:%Y-%m-%d-%H%M}-signalement-prive")
        p.write_text(
            f"---\ntitle: \"Signalement apprentissage privé\"\ntags: [engine, apprentissage, prive]\n"
            f"created: {now:%Y-%m-%d}\nupdated: {now:%Y-%m-%d}\nstatus: active\ntype: fleeting\nsource: {source}\n---\n\n"
            f"# Signalement — apprentissage touchant le cerveau privé\n\n"
            f"Un apprentissage (kind: {kind}) touche une catégorie privée.\n"
            f"Conformément à la politique, RIEN n'a été copié. Si pertinent, migre toi-même la note.\n",
            encoding="utf-8",
        )
        return f"inbox/_engine/{p.name} (privé : signalement seul, contenu non copié)"
    prefix = "night-regle" if source == "engine-night" and kind == "regle" else f"learn-{kind}"
    path = _chemin_libre(f"{now:%Y-%m-%d-%H%M}-{prefix}-{slug(titre)}")
    path.write_text(
        f"---\ntitle: \"{_yaml(titre)}\"\ntags: [engine, apprentissage, {kind}]\ncreated: {now:%Y-%m-%d}\n"
        f"updated: {now:%Y-%m-%d}\nstatus: active\ntype: fleeting\nsource: {source}\n"
        f"brief_id: {brief_id if brief_id is not None else ''}\n---\n\n# {_yaml(titre)}\n\n{text}\n\n"
        f"> Candidat déposé par le moteur, en attente de validation humaine.\n",
        encoding="utf-8",
    )
    rel = f"inbox/_engine/{path.name}"
    add_learning(kind, text, rel, brief_id)
    return rel + _route(kind, text, titre, brief_id, source, now)


def rate(brief_id: int, rating: int, note: str = "") -> None:
    """Retour sur un brief (-2..+2). rating 0 = pas de note (seule la remarque compte)."""
    rate_brief(brief_id, max(-2, min(2, int(rating))), note)
