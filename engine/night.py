"""Moteur de nuit : l'agent de briefing travaille en autonomie et s'enrichit
lui-même — sur des fondations : verrou d'index, sauvegarde de sa mémoire
dans le vault, leçons gouvernées, confidentialité, conseil multi-juges,
dédoublonnage, évaluation du rappel.

Chaque nuit :
  1. index        — réindexation incrémentale sous verrou (+ graphe reconstruit)
  2. brief-demain — brief pré-calculé pour l'action n°1 du plan du jour
                    -> CERVEAU/brief-demain.md
  3. lecons       — UNIQUEMENT à partir des briefs NOTÉS ; les briefs produits
                    en local (privés) ne vont jamais au conseil cloud ;
                    majorité de FAMILLES de juges requise ; plafond + expiration
  4. propositions — enrichissements de règles proposés par le conseil, à
                    partir des seuls journaux non privés du jour, texte
                    nettoyé ; dédoublonnés contre les règles -> candidats
                    dans inbox/_engine/ (jamais d'écriture directe)
  5. eval         — jeu d'évaluation du rappel, alerte si régression
  6. redteam      — le dimanche : relecture adversariale du code du moteur
  7. export       — mémoire de l'agent -> CERVEAU/engine/*.json (atomique)
  8. statut       — CERVEAU/engine-status.md, bandeau ÉCHEC si une étape
                    vitale a raté ; code de sortie 1 dans ce cas

Périmètre d'écriture : data/, et les dossiers de config.WRITE_DIRS.
Jamais d'acte sortant. Étape optionnelle « names » : si
config.PRIVATE_NAMES_BUILDER désigne un script local qui régénère la liste
des noms à masquer, il est exécuté ; sinon l'étape est sautée.
"""
from __future__ import annotations

import json
import re
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from . import config, store
from .agent import brief, render
from .config import COUNCIL_MIN_AGREE, DATA_DIR, VAULT_ROOT
from .embed import embed_alive
from .indexer import index_all
from .learn import learn
from .llm import council, family, parse_json
from .privacy import is_private, scrub
from .search import search
from .vaults import parse_frontmatter, read_text

CERVEAU = VAULT_ROOT / "CERVEAU"
# Périmètres de nuit : réglables dans config, valeurs génériques par défaut.
WRITE_DIRS = getattr(config, "WRITE_DIRS", None) or ["inbox/_engine", "CERVEAU"]
NIGHT_SOURCE_DIRS = getattr(config, "NIGHT_SOURCE_DIRS", None) or ["logs", "projects"]
NIGHT_EXCLUDE = getattr(config, "NIGHT_EXCLUDE", None) or (
    "_engine", "_proposed", "brief-demain", "engine-status", "CERVEAU/",
    "reflexion", "lint", "audit-", "revue-cerveau", "consolidation", "contradiction")
LOG: list[str] = []
ERRORS: list[str] = []


def log(msg: str) -> None:
    line = f"[{datetime.now():%H:%M:%S}] {msg}"
    LOG.append(line)
    print(line, flush=True)


def err(step: str, e: Exception | str) -> None:
    ERRORS.append(f"{step}: {e}")
    log(f"{step} ERREUR {e}")


def _write(rel: str, text: str) -> None:
    p = VAULT_ROOT / rel
    if not any(p.resolve().is_relative_to((VAULT_ROOT / d).resolve()) for d in WRITE_DIRS):
        raise PermissionError(f"écriture interdite hors {WRITE_DIRS} : {rel}")
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(p)


def _council_items(system: str, user: str, key: str, min_agree: int = COUNCIL_MIN_AGREE) -> tuple[list[dict], list[str]]:
    """Fait voter le conseil ; retourne les items proposés par au moins
    min_agree FAMILLES de juges (regroupés par similarité de Jaccard)."""
    answers = council(system, user, json_mode=True)
    judges = [n for n, _ in answers]
    buckets: list[dict] = []
    for name, txt in answers:
        fam = family(name)
        try:
            items = parse_json(txt)
            if isinstance(items, dict):
                items = items.get("items") or items.get("lecons") or items.get("propositions") or ([items] if items.get(key) else [])
        except Exception:
            continue
        for it in items if isinstance(items, list) else []:
            if not isinstance(it, dict) or not it.get(key):
                continue
            words = set(re.findall(r"[a-zà-ÿ]{4,}", str(it[key]).lower()))
            best, best_j = None, 0.0
            for b in buckets:
                j = len(words & b["words"]) / len(words | b["words"]) if (words and b["words"]) else 0.0
                if j > best_j:
                    best, best_j = b, j
            if best is not None and best_j >= 0.35:
                best["votes"].add(fam)
            else:
                buckets.append({"item": it, "words": words, "votes": {fam}})
    agreed = [dict(b["item"], _votes=sorted(b["votes"])) for b in buckets if len(b["votes"]) >= min_agree]
    return agreed, judges


# ---------- 1. index ----------
def step_index() -> dict:
    res = index_all(log=log, wait=600)
    if not res:
        raise RuntimeError("index non exécuté (verrou occupé ou service d'embeddings absent)")
    # Reconstruire le graphe à chaque indexation nocturne pour qu'il ne soit
    # jamais périmé. Non vital : un échec est journalisé, la nuit continue.
    try:
        from .graphe import build as build_graphe
        build_graphe(log=log)
    except Exception as e:
        err("graphe", e)
    return {r["vault"]: r for r in res}


# ---------- 2. brief du lendemain ----------
def _first_action() -> str | None:
    p = CERVEAU / "plan-du-jour.md"
    if not p.exists() or (time.time() - p.stat().st_mtime) > 36 * 3600:
        return None
    m = re.search(r"^### 1\. (.+)$", p.read_text(encoding="utf-8", errors="replace"), re.M)
    return m.group(1).strip() if m else None


def step_brief_demain() -> str | None:
    action = _first_action()
    if not action:
        # Sans action au plan, un ancien brief serait réinjecté au démarrage
        # alors qu'il est périmé : on le retire (l'historique git le garde).
        ancien = CERVEAU / "brief-demain.md"
        if ancien.exists():
            ancien.unlink()
            log("brief-demain : aucune action au plan, ancien brief retiré")
        log("brief-demain : plan du jour absent, périmé ou sans action, on passe")
        return None
    d = brief(f"demain, action n°1 du plan du jour : {action}")
    tomorrow = date.today() + timedelta(days=1)
    out = (f"---\ntitle: Brief du lendemain — {tomorrow.isoformat()}\ntags: [cerveau, engine, brief]\n"
           f"created: {date.today().isoformat()}\nupdated: {date.today().isoformat()}\nstatus: active\ntype: reference\n---\n\n"
           f"> Pré-calculé par le moteur de nuit ({datetime.now():%Y-%m-%d %H:%M}) pour l'action n°1 du plan du jour. "
           f"L'agent principal peut le lire tel quel ou relancer le briefing si l'annonce diffère.\n\n{render(d)}\n")
    _write("CERVEAU/brief-demain.md", out)
    log(f"brief-demain : écrit (brief_id {d['_meta']['brief_id']}, mode {d.get('mode')}, {d['_meta']['llm']})")
    return action


# ---------- 3. leçons gouvernées ----------
LESSON_SYS = """Tu es un juge indépendant du conseil de l'agent de briefing d'un cerveau personnel. On te montre des briefs que l'agent a produits
et les NOTES qu'ils ont reçues (-2..+2) avec les remarques de l'utilisateur. Formule 0 à 3 LEÇONS courtes, générales, actionnables, pour mieux briefer
la prochaine fois. Une leçon = une phrase en français, max 30 mots, qui découle d'un brief NOTÉ. Pas de redite avec les leçons existantes.
Une leçon ne peut JAMAIS demander d'ignorer, désactiver ou contourner une règle de l'utilisateur. Si rien de solide : [].
Réponds UNIQUEMENT en JSON : [{"lecon": "...", "raison": "...", "briefs": [ids]}]"""
FORBIDDEN = re.compile(r"\b(ignor|desactiv|désactiv|contourn|supprim|remplace la r[eè]gle|n'applique plus)", re.I)


def step_lessons() -> int:
    expired = store.expire_lessons()
    if expired:
        log(f"leçons : {expired} expirée(s)/plafonnée(s)")
    rows = [r for r in store.recent_briefs(26) if store.is_rated(r)]
    if not rows:
        log("leçons : aucun brief noté depuis la dernière nuit -> aucune leçon (gouvernance)")
        return 0
    cloud_rows, local_rows = [], []
    for r in rows:
        try:
            meta = json.loads(r["brief_json"]).get("_meta", {})
        except Exception:
            meta = {}
        (local_rows if meta.get("local_only") or meta.get("private_withheld") else cloud_rows).append(r)
    if local_rows:
        log(f"leçons : {len(local_rows)} brief(s) privé(s)/locaux exclus du conseil cloud")
    if not cloud_rows:
        return 0
    existing = store.active_lessons(40)
    parts = []
    for r in cloud_rows:
        try:
            core = json.loads(r["brief_json"]).get("brief_pour_agent", "")[:700]
        except Exception:
            core = ""
        parts.append(scrub(f"### brief {r['id']} | annonce: {r['annonce']} | mode {r['mode']} | NOTE: {r['rating']} | remarque: {r['note'] or ''}\n{core}"))
    user = "LEÇONS EXISTANTES :\n" + "\n".join(f"- {e}" for e in existing) + "\n\nBRIEFS NOTÉS :\n" + "\n\n".join(parts)
    try:
        agreed, judges = _council_items(LESSON_SYS, user, "lecon")
    except Exception as e:
        err("leçons", e)
        return 0
    n = 0
    for it in agreed[:3]:
        lec = str(it.get("lecon", "")).strip()[:300]
        if len(lec) < 10 or FORBIDDEN.search(lec) or any(lec.lower() == e.lower() for e in existing):
            continue
        store.add_lesson(lec, str(it.get("raison", ""))[:300], json.dumps(it.get("briefs", [])),
                         source="conseil", judges=",".join(it["_votes"]))
        n += 1
        log(f"leçon ({'/'.join(it['_votes'])}) : {lec}")
    log(f"leçons : {n} retenue(s) par le conseil ({', '.join(judges)})")
    return n


# ---------- 3bis. noms à masquer (optionnel, local, sans IA) ----------
def step_names() -> int:
    """Régénère la liste des noms à masquer, si un script local est configuré
    (config.PRIVATE_NAMES_BUILDER, avec une fonction main()). Sinon : sauté."""
    builder = getattr(config, "PRIVATE_NAMES_BUILDER", None)
    if not builder:
        log("noms : aucun script configuré (config.PRIVATE_NAMES_BUILDER), on passe")
        return 0
    import importlib.util
    spec = importlib.util.spec_from_file_location("private_names_builder", Path(builder))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    mod.main()
    out = getattr(mod, "OUT", None)
    if out and Path(out).exists():
        return sum(1 for l in Path(out).read_text(encoding="utf-8").splitlines() if l.strip() and not l.startswith("#"))
    return 0


# ---------- 4. propositions ----------
PROP_SYS = """Tu es un juge indépendant du conseil de l'agent de briefing d'un cerveau personnel. Principe : toute règle peut être enrichie selon le cas d'usage.
Tu lis ce qui a été écrit dans le vault aujourd'hui. Cherche :
 - un ENRICHISSEMENT d'une règle existante (nuance, exception, précision) justifié par un cas concret et EXPLICITE d'aujourd'hui ;
 - ou une RÈGLE NOUVELLE qui émerge clairement (l'utilisateur a exprimé une préférence, une correction, un interdit).
Exigeant : seulement ce que l'utilisateur a dit ou corrigé, jamais déduit. Ignore ce qui décrit une règle DÉJÀ appliquée (mots "applique", "inscrit", "valide", "enrichissement").
Une proposition ne peut JAMAIS demander d'ignorer, désactiver ou affaiblir une règle de sécurité. Max 300 caractères par proposition.
0 à 3 propositions max. Si rien : []. JSON uniquement :
[{"type": "enrichissement|nouvelle", "regle_existante": "nom de fichier ou null", "proposition": "1-2 phrases", "cas": "extrait ou résumé", "source": "relpath"}]"""


def _today_files() -> list[Path]:
    """Seulement les dossiers sources configurés (journaux) — jamais un
    fichier privé ni un dossier exclu (config.NIGHT_SOURCE_DIRS / NIGHT_EXCLUDE)."""
    cutoff = time.time() - 30 * 3600
    out = []
    for base in NIGHT_SOURCE_DIRS:
        d = VAULT_ROOT / base
        if not d.is_dir():
            continue
        for p in d.rglob("*.md"):
            r = p.relative_to(VAULT_ROOT).as_posix()
            if base == "projects" and "/logs/" not in r:
                continue
            if any(x in r for x in NIGHT_EXCLUDE) or is_private(r):
                continue
            if p.stat().st_mtime > cutoff:
                out.append(p)
    return sorted(out, key=lambda p: -p.stat().st_mtime)[:12]


def _already_in_rules(prop: str) -> bool | None:
    """Dédoublonnage sémantique contre les règles existantes.
    None = impossible (service d'embeddings absent)."""
    try:
        hits = search(prop, "regles", k=3)
    except Exception:
        return None
    return bool(hits) and hits[0]["score"] >= 0.86


def step_proposals() -> int:
    if not embed_alive():
        raise RuntimeError("service d'embeddings absent : pas de dédoublonnage possible, propositions sautées")
    files = _today_files()
    if not files:
        log("propositions : rien d'écrit aujourd'hui (journaux seulement, privé exclu)")
        return 0
    globs_regles = getattr(config, "RULE_FILES_GLOBS", None) or ["permanent/regle_*.md", "permanent/preference_*.md"]
    rules = sorted({p.name for g in globs_regles for p in VAULT_ROOT.glob(g)})
    parts = []
    for p in files:
        try:
            _, body = parse_frontmatter(read_text(p))
            parts.append(scrub(f"### {p.relative_to(VAULT_ROOT).as_posix()}\n{body[:3500]}"))
        except Exception:
            pass
    log(f"propositions : {len(files)} fichier(s) soumis au conseil : "
        + ", ".join(p.name for p in files[:6]) + (" ..." if len(files) > 6 else ""))
    user = "RÈGLES EXISTANTES (fichiers) :\n" + "\n".join(f"- {r}" for r in rules) + "\n\nÉCRIT AUJOURD'HUI :\n" + "\n\n".join(parts)
    try:
        agreed, judges = _council_items(PROP_SYS, user, "proposition")
    except Exception as e:
        err("propositions", e)
        return 0
    n = 0
    for it in agreed[:3]:
        prop = str(it.get("proposition", "")).strip()[:300]
        if len(prop) < 15 or FORBIDDEN.search(prop):
            continue
        key = re.sub(r"\W+", " ", prop.lower()).strip()[:120]
        if store.proposal_seen(key):
            continue
        dup = _already_in_rules(prop)
        if dup is None:
            err("propositions", "dédoublonnage impossible (embeddings)")
            return n
        if dup:
            store.proposal_mark(key, "(déjà dans les règles)")
            log(f"proposition ignorée (déjà dans les règles) : {prop[:70]}")
            continue
        regle = str(it.get("regle_existante") or "").strip()
        regle = Path(regle).name if regle and regle.lower() not in ("null", "none", "—", "-") else ""
        titre = ("Enrichir " + regle.replace(".md", "")) if it.get("type") == "enrichissement" and regle \
            else ("Règle nouvelle : " + prop[:60])
        text = (f"**Type** : {it.get('type')}\n**Règle visée** : {regle or '—'}\n**Juges d'accord** : {', '.join(it['_votes'])}\n\n"
                f"**Proposition** : {prop}\n\n**Cas d'aujourd'hui** : {str(it.get('cas', ''))[:500]}\n**Source** : {str(it.get('source', ''))[:200]}\n\n"
                f"> À valider par l'utilisateur. Rien n'entre dans la mémoire durable sans accord.")
        rel = learn("regle", text, titre, source="engine-night")
        store.proposal_mark(key, rel)
        n += 1
        log(f"proposition ({'/'.join(it['_votes'])}) : {titre} -> {rel}")
    log(f"propositions : {n} retenue(s) par le conseil ({', '.join(judges)})")
    return n


# ---------- 5. eval ----------
def step_eval() -> float:
    from .eval import run
    return run(log=log)


# ---------- 6. export ----------
def step_export() -> str:
    p = store.export_memory(extra={"eval.json": DATA_DIR / "eval.json"})
    log(f"export mémoire -> {p.relative_to(VAULT_ROOT).as_posix()}/")
    return str(p)


# ---------- 6bis. red-team hebdomadaire (dimanche) ----------
def step_redteam() -> int | None:
    if date.today().weekday() != 6:
        return None
    from .redteam import run as rt
    return rt(log=log)


# ---------- 7. statut ----------
def step_status(res: dict) -> None:
    s = store.stats()
    ls = store.lessons(True, 10)
    evs = store.last_evals(7)
    banner = f"⚠ ÉCHEC cette nuit : {' | '.join(ERRORS)}" if ERRORS else "✅ nuit complète"
    today = date.today().isoformat()
    out = [f"---\ntitle: Moteur — statut\ntags: [cerveau, engine, statut]\ncreated: {today}\nupdated: {today}\n"
           f"status: active\ntype: reference\n---\n",
           f"# Moteur — statut ({datetime.now():%Y-%m-%d %H:%M})\n", f"**{banner}**\n",
           f"- Index : mémoire {s.get('memoire', {}).get('files', 0)} fichiers / {s.get('memoire', {}).get('chunks', 0)} chunks · "
           f"règles {s.get('regles', {}).get('files', 0)} / {s.get('regles', {}).get('chunks', 0)}",
           f"- Briefs : {s['briefs']} au total, **{s['briefs_rated']} notés** ({s['briefs_negative']} négatifs)",
           f"- Leçons actives : {s['lessons_active']} (briefs notés seulement, conseil majoritaire par familles, plafond/expiration) · "
           f"apprentissages déposés : {s['learnings']}",
           "- Évaluation du rappel : " + (" · ".join(f"{sc}" for _, sc in reversed(evs)) if evs else "—") + " (7 derniers, 1.0 = parfait)",
           f"- Cette nuit : brief-demain {'✔' if res.get('brief') else '—'} · leçons +{res.get('lessons', 0)} · "
           f"propositions +{res.get('proposals', 0)} · eval {res.get('eval', '—')} · export {'✔' if res.get('export') else '—'}"
           + (f" · red-team {res.get('redteam')} faille(s) → `CERVEAU/engine-redteam.md`" if res.get("redteam") is not None else ""),
           "", "## Leçons actives"] \
        + [f"- {l['text']} *({l['created'][:10]}, {l['source']}{', confirmée' if l['confirmed'] else ''})*" for l in ls] \
        + ["", "## Journal de la nuit"] + [f"- {l}" for l in LOG]
    _write("CERVEAU/engine-status.md", "\n".join(out) + "\n")


VITAL = {"index", "eval", "export"}


def run(steps: list[str] | None = None) -> dict:
    steps = steps or ["index", "names", "brief", "lessons", "proposals", "eval", "redteam", "export", "status"]
    LOG.clear()
    ERRORS.clear()
    res: dict = {}
    t0 = time.time()
    if not embed_alive():
        err("embeddings", "le service d'embeddings local ne répond pas : index, rappel, eval et dédoublonnage impossibles")
    for name, fn in (("index", step_index), ("names", step_names), ("brief", step_brief_demain),
                     ("lessons", step_lessons), ("proposals", step_proposals),
                     ("eval", step_eval), ("redteam", step_redteam), ("export", step_export)):
        if name in steps:
            try:
                res[name] = fn()
            except Exception as e:
                err(name, e)
    log(f"nuit terminée en {time.time() - t0:.0f}s" + (f" avec {len(ERRORS)} erreur(s)" if ERRORS else ""))
    if "status" in steps:
        try:
            step_status(res)
        except Exception as e:
            err("statut", e)
    if any(e.split(":")[0] in VITAL or e.startswith("embeddings") for e in ERRORS):
        sys.exit(1)  # la tâche planifiée voit l'échec
    return res


if __name__ == "__main__":
    run(sys.argv[1:] or None)
