"""Red-team automatique hebdomadaire : le conseil de juges relit le code du
moteur et cherche des failles.

Le dimanche (ou `python -m engine redteam`), les fichiers engine/*.py sont
envoyés au conseil (le code n'est pas privé ; aucune donnée du vault n'est
jointe). Des fichiers supplémentaires peuvent être ajoutés via
config.REDTEAM_EXTRA_FILES. Chaque juge rend des failles ; celles retenues
par au moins 2 familles de juges sont écrites dans CERVEAU/engine-redteam.md.
Rien n'est corrigé automatiquement : l'agent principal lit le rapport en
session et corrige, sous validation humaine.
"""
from __future__ import annotations

import json  # noqa: F401  (conservé pour les extensions du rapport)
import re
from datetime import date, datetime
from pathlib import Path

from . import config
from .config import VAULT_ROOT
from .llm import council, family, parse_json

OUT = VAULT_ROOT / "CERVEAU" / "engine-redteam.md"

SYS = """Tu es un relecteur adversarial (red team) de code Python, indépendant. On te donne le code d'un moteur local
(indexation d'un vault Markdown, agent de brief via LLM, moteur de nuit autonome). Contraintes du système :
les données privées (chemins/contenu) ne doivent JAMAIS partir vers un fournisseur cloud ; l'écriture est limitée aux zones autorisées sauf validation
humaine ; un seul indexeur à la fois ; les leçons auto-apprises ne viennent que de briefs notés.
Trouve 0 à 8 FAILLES RÉELLES et VÉRIFIABLES (fuite privée, corruption, écriture non voulue, exécution, déni de service, logique fausse).
Pas de style, pas de spéculation. JSON uniquement : [{"gravite": "critique|importante|mineure", "fichier": "...", "ligne": "approx", "faille": "1-2 phrases",
"scenario": "entrées/état -> conséquence", "correctif": "précis"}]"""


def _fichiers() -> list[Path]:
    fichiers = sorted(Path(__file__).parent.glob("*.py"))
    for extra in getattr(config, "REDTEAM_EXTRA_FILES", []) or []:
        fichiers.append(Path(extra))
    return fichiers


def run(log=print, providers: list[str] | None = None) -> int:
    parts = []
    for f in _fichiers():
        try:
            parts.append(f"### {f.name}\n```\n{f.read_text(encoding='utf-8', errors='replace')[:60000]}\n```")
        except Exception:
            pass
    user = "\n\n".join(parts)
    try:
        # Gros contexte de code : les fournisseurs sont configurables ; par
        # défaut, le conseil configuré dans config (le code n'est pas privé).
        answers = council(SYS, user, json_mode=True, providers=providers, min_ok=2)
    except Exception as e:
        log(f"redteam : conseil indisponible ({e})")
        return 0
    buckets: list[dict] = []
    for name, txt in answers:
        try:
            items = parse_json(txt)
            if isinstance(items, dict):
                items = items.get("items") or items.get("failles") or []
        except Exception:
            continue
        for it in items if isinstance(items, list) else []:
            if not isinstance(it, dict) or not it.get("faille"):
                continue
            words = set(re.findall(r"[a-zà-ÿ_]{4,}", (str(it.get("fichier", "")) + " " + str(it["faille"])).lower()))
            best, bj = None, 0.0
            for b in buckets:
                j = len(words & b["w"]) / len(words | b["w"]) if words and b["w"] else 0
                if j > bj:
                    best, bj = b, j
            if best and bj >= 0.3:
                best["votes"].add(family(name))
            else:
                buckets.append({"it": it, "w": words, "votes": {family(name)}})
    agreed = [b for b in buckets if len(b["votes"]) >= 2]
    single = [b for b in buckets if len(b["votes"]) == 1]
    order = {"critique": 0, "importante": 1, "mineure": 2}
    agreed.sort(key=lambda b: order.get(str(b["it"].get("gravite", "")).lower(), 3))
    today = date.today().isoformat()
    lines = [f"---\ntitle: Red-team automatique du moteur\ntags: [cerveau, engine, securite, red-team]\n"
             f"created: {today}\nupdated: {today}\nstatus: active\ntype: reference\n---\n",
             f"# Red-team automatique — {datetime.now():%Y-%m-%d %H:%M}\n",
             f"Juges : {', '.join(n for n, _ in answers)}. **{len(agreed)} faille(s) retenue(s) par ≥ 2 familles**, "
             f"{len(single)} avis isolé(s) (non retenus, listés en bas).\n",
             "> Rien n'est corrigé automatiquement : le rapport est relu en session, correction sous validation humaine.\n"]
    for b in agreed:
        it = b["it"]
        lines.append(f"## [{str(it.get('gravite', '?')).upper()}] {it.get('fichier', '?')} (l. {it.get('ligne', '?')}) — {', '.join(sorted(b['votes']))}\n\n"
                     f"{it.get('faille', '')}\n\n- **Scénario** : {it.get('scenario', '')}\n- **Correctif** : {it.get('correctif', '')}\n")
    if single:
        lines.append("## Avis isolés (1 juge)\n")
        lines += [f"- *{str(b['it'].get('gravite', '?'))}* {b['it'].get('fichier', '?')} : {b['it'].get('faille', '')}" for b in single]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    log(f"redteam : {len(agreed)} faille(s) retenue(s), {len(single)} isolée(s) -> CERVEAU/engine-redteam.md")
    return len(agreed)
