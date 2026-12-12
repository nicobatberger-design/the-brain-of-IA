"""Jeu d'évaluation du rappel : la vraie mesure de justesse, rejouée chaque nuit.

data/eval.json = [{"annonce": "...", "attendu": ["relpath ou préfixe", ...],
"mode": "reprendre|nouveau|cerveau"}]. Écris tes propres cas à partir de
ton vault ; les cas par défaut ci-dessous sont FICTIFS (vault d'exemple).

Score par cas : 1 si au moins un extrait attendu est dans les sources
rappelées (préfixe), sans appel LLM. Alerte si la moyenne baisse de plus
de 0.15 par rapport à la veille.
"""
from __future__ import annotations

import json

from .agent import _recall
from .config import DATA_DIR
from .store import add_eval, last_evals

EVAL = DATA_DIR / "eval.json"

# Cas FICTIFS, à remplacer par les tiens (annonces réelles de ton vault).
DEFAULT = [
    {"annonce": "on reprend le projet exemple", "attendu": ["projects/projet-exemple/"], "mode": "reprendre"},
    {"annonce": "on prépare la réunion d'équipe", "attendu": ["permanent/", "projects/projet-exemple/"], "mode": "reprendre"},
    {"annonce": "on travaille sur le cerveau, le moteur", "attendu": ["CERVEAU/", "permanent/"], "mode": "cerveau"},
    {"annonce": "je veux lancer un podcast sur la pêche", "attendu": [], "mode": "nouveau"},
]


def cases() -> list[dict]:
    if not EVAL.exists():
        EVAL.parent.mkdir(parents=True, exist_ok=True)
        EVAL.write_text(json.dumps(DEFAULT, ensure_ascii=False, indent=1), encoding="utf-8")
    return json.loads(EVAL.read_text(encoding="utf-8"))


def run(log=print) -> float:
    total, detail = 0.0, []
    cs = cases()
    for c in cs:
        hits, named = _recall(c["annonce"], 12)
        sources = {h["relpath"] for h in hits} | set(named)
        if c["attendu"]:
            ok = any(any(s.startswith(a) or a in s for s in sources) for a in c["attendu"])
        else:  # sujet nouveau : aucun projet nommé ne doit être détecté
            ok = not named
        total += 1.0 if ok else 0.0
        detail.append({"annonce": c["annonce"], "ok": ok, "named": named, "top": [h["relpath"] for h in hits[:3]]})
        log(f"  eval {'OK ' if ok else 'KO '} {c['annonce']} -> {named or [h['relpath'] for h in hits[:2]]}")
    score = round(total / max(1, len(cs)), 3)
    prev = last_evals(1)
    add_eval(score, {"cases": detail})
    if prev and score < prev[0][1] - 0.15:
        log(f"  !! RÉGRESSION du rappel : {prev[0][1]} -> {score}")
    log(f"  eval score = {score} ({int(total)}/{len(cs)})")
    return score
