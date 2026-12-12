"""L'agent de briefing : comprend l'annonce de l'utilisateur (transmise par
l'agent principal), fouille le vault, décide intérieur/extérieur, filtre
les règles, détecte le neuf, et remet à l'agent principal un BRIEF sourcé
(pas les fichiers).

Schéma : utilisateur -> agent principal -> agent de briefing. L'utilisateur
ne parle qu'à l'agent principal ; celui-ci appelle le briefing.

Pipeline :
  1. rappel hybride (gratuit, local) : vectoriel + mot-clé + antériorité par
     les noms de fichiers + lecture directe du projet nommé ; bruit de
     maintenance exclu
  2. confidentialité : les extraits privés ne partent JAMAIS vers un
     fournisseur cloud ; s'ils sont nécessaires -> juge local
  3. raisonnement : un juge (fournisseur configurable, voir config /
     BRAIN_PROVIDER ; local par défaut) + leçons gouvernées injectées
  4. le brief est mémorisé (SQLite) pour être noté ensuite -> matière à
     leçons, uniquement s'il est NOTÉ

Configuration optionnelle (config.py) : DEFAULT_PROVIDER, LOCAL_PROVIDER,
OWNER_TERMS (mots à ignorer dans la recherche par noms : ton prénom, celui
de ton agent…), NOISE_PATTERNS, NOTE_EXCLUDE_DIRS.
"""
from __future__ import annotations

import os
import re
import unicodedata
from datetime import date

from . import config
from .config import VAULT_ROOT, WRITE_DIR
from .llm import complete, parse_json
from .privacy import is_private, provider_is_local, scrub, split
from .search import best_score, search
from .store import active_lessons, save_brief
from .vaults import parse_frontmatter, read_text

NEW_THRESHOLD = 0.70   # indicatif seulement ; le verdict « connu » = projet nommé OU jugement du LLM
K_MEM = 12
K_RULES = 6
_NOISE_DEFAUT = (r"(lint|audit|doctor|revue-cerveau|reflexion|metrics|maintenance|"
                 r"consolidation|contradiction|engine-status|brief-demain)")
NOISE = re.compile(getattr(config, "NOISE_PATTERNS", None) or _NOISE_DEFAUT, re.I)
STOP = {"on", "le", "la", "les", "un", "une", "des", "du", "de", "et", "je", "tu", "il", "veux", "faire", "avec", "pour", "sur", "reprend",
        "reprendre", "travailler", "travaille", "nouveau", "projet", "cherche", "chercher", "dans", "que", "qui", "pas", "ça", "ca", "demain", "action"}


def _fournisseur(prefer: str | None) -> str:
    """Fournisseur demandé, sinon config, sinon variable d'environnement,
    sinon le juge local (sûr par défaut : rien ne sort de la machine)."""
    return (prefer or getattr(config, "DEFAULT_PROVIDER", None)
            or os.environ.get("BRAIN_PROVIDER")
            or getattr(config, "LOCAL_PROVIDER", "local"))


def _keywords(annonce: str) -> list[str]:
    words = re.findall(r"[a-zà-ÿ0-9][a-zà-ÿ0-9-]{2,}", annonce.lower())
    return [w for w in words if w not in STOP]


def _projects() -> dict[str, str]:
    out = {}
    base = VAULT_ROOT / "projects"
    if not base.is_dir():
        return out
    for d in base.iterdir():
        if d.is_dir() and (d / "index.md").exists():
            out[d.name.lower()] = f"projects/{d.name}"
    return out


def _named_projects(annonce: str) -> list[str]:
    low = annonce.lower()
    hits = []
    for name, rel in _projects().items():
        stem = name.split("-")[0]
        # Nom complet (avec tirets ou espaces), ou premier mot ENTIER
        # (\b des deux côtés : « mini » ne matche pas « miniatures »).
        if re.search(r"\b" + re.escape(name).replace(r"\-", "[- ]") + r"\b", low) or \
                (len(stem) >= 4 and re.search(r"\b" + re.escape(stem) + r"\b", low)):
            hits.append(rel)
    return hits


def _project_context(rel: str, allow_private: bool) -> str:
    """Index + décisions + 2 derniers journaux d'un projet nommé : lecture
    directe, pas de pari vectoriel."""
    parts = []
    base = VAULT_ROOT / rel
    files = [f for f in [base / "index.md", base / "architecture" / "decisions.md"] if f.exists()]
    logs = sorted((base / "logs").glob("*.md")) if (base / "logs").is_dir() else []
    for f in files + logs[-2:]:
        r = f.relative_to(VAULT_ROOT).as_posix()
        if not allow_private and is_private(r):
            parts.append("### " + r + "\n(extrait confidentiel — non transmis au juge cloud)")
            continue
        try:
            _, body = parse_frontmatter(read_text(f))
            parts.append("### " + r + "\n" + body[:2500])
        except Exception as e:
            # Erreur journalisée, jamais avalée : le brief dit qu'un fichier
            # du projet est illisible.
            parts.append("### " + r + "\n(fichier ILLISIBLE, contexte manquant : " + repr(e)[:120] + ")")
    return "\n\n".join(parts)


# ANTÉRIORITÉ PAR LES NOMS. Une analyse ou une décision passée peut ne pas
# ressortir au rappel vectoriel (filtre mot-clé sensible à la casse, sujet
# qui n'est pas un dossier projects/, journal récent qui noie l'ancien).
# Remède : les noms de l'annonce (sigles, noms propres, paires de mots)
# sont cherchés dans les NOMS DE FICHIERS, sans casse, et ces notes passent
# en tête du brief.
GENERIQUES = {"pdf", "ht", "ttc", "cr", "ok", "go", "ia", "ai", "api", "mcp", "http",
              "json", "html", "vs", "nb", "rdv", "tva"}
_NOTES_CACHE: dict = {}


def _sans_accent(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def _toutes_notes() -> list[str]:
    import time as _t
    if _NOTES_CACHE.get("t", 0) > _t.time() - 600:
        return _NOTES_CACHE["notes"]
    exclus_dirs = getattr(config, "NOTE_EXCLUDE_DIRS", None) or \
        ("chats", "_archive", "references", ".obsidian", ".git", "CERVEAU", "inbox", "templates", "engine")
    exclus = re.compile(r"^(" + "|".join(re.escape(d) for d in exclus_dirs) + r")/")
    notes = [p.relative_to(VAULT_ROOT).as_posix() for p in VAULT_ROOT.rglob("*.md")]
    _NOTES_CACHE.update(t=_t.time(), notes=[n for n in notes if not exclus.match(n)])
    return _NOTES_CACHE["notes"]


def _noms(annonce: str) -> tuple[list[str], list[str]]:
    """(entités, paires) : sigles et noms propres de l'annonce, et paires de
    mots consécutifs, en forme de fichier."""
    projets = set(_projects())
    # Ton prénom et celui de ton agent sont partout : ils ne désignent aucun
    # sujet. Déclare-les dans config.OWNER_TERMS.
    generiques = GENERIQUES | {_sans_accent(t.lower()) for t in (getattr(config, "OWNER_TERMS", []) or [])}
    ents = []
    mots = re.findall(r"[A-Za-zÀ-ÿ0-9][A-Za-zÀ-ÿ0-9]*", annonce)
    for i, m in enumerate(mots):
        base = _sans_accent(m.lower())
        if base in generiques or base in STOP or base in projets or len(base) < 3:
            continue
        if (m.isupper() and len(m) <= 6) or (i > 0 and m[0].isupper() and len(m) >= 4):
            ents.append(base)
    for g in re.finditer(r"\b[A-ZÀ-Ý][\wÀ-ÿ]+(?:\s+(?:en|de|du|la|le|des|et)\s+[A-ZÀ-Ý][\wÀ-ÿ]+|\s+[A-ZÀ-Ý][\wÀ-ÿ]+)+", annonce):
        ents.append(_sans_accent(re.sub(r"\s+", "", g.group(0).lower())))
    # Un code court avec chiffre compte aussi (ex. « 3D »).
    kws = [_sans_accent(w) for w in re.findall(r"[a-zà-ÿ0-9][a-zà-ÿ0-9-]*", annonce.lower())
           if w not in STOP and (len(w) >= 3 or re.search(r"\d", w))]
    paires = [a + "-" + b for a, b in zip(kws, kws[1:])]
    return list(dict.fromkeys(ents)), paires


def _par_les_noms(annonce: str, n: int = 5) -> list[dict]:
    ents, paires = _noms(annonce)
    if not ents and not paires:
        return []
    formes = []
    for rel in _toutes_notes():
        bas = _sans_accent(rel.lower())
        formes.append((rel, bas, set(re.split(r"[-_/.]", bas)), bas.replace("-", "")))

    def touche(e, f):
        return e in f[2] or (len(e) >= 7 and e in f[3])
    # Rareté : un nom présent dans 5 notes désigne le sujet ; un mot présent
    # partout ne désigne rien.
    poids = {}
    for e in ents:
        nb = sum(1 for f in formes if touche(e, f))
        poids[e] = 2.0 if nb <= 12 else 1.0 if nb <= 40 else 0.3
    notes = []
    for f in formes:
        pts = sum(poids[e] for e in ents if touche(e, f)) + sum(1.5 for p in paires if p in f[1])
        if pts >= 1.5:
            pts += 0.5 if f[0].startswith(("projects/", "permanent/")) and "/logs/" not in f[0] else 0  # analyse > journal
            date_f = re.search(r"20\d\d-\d\d-\d\d", f[0])
            notes.append((pts, date_f.group(0) if date_f else "", f[0]))
    notes.sort(key=lambda x: (x[0], x[1]), reverse=True)  # le plus de noms en commun, puis le plus récent
    out = []
    for pts, d, rel in notes[:n]:
        try:
            fm, body = parse_frontmatter(read_text(VAULT_ROOT / rel))
        except Exception:
            continue
        out.append({"score": 0.99, "relpath": rel, "title": (fm or {}).get("title", rel), "section": "",
                    "updated": str((fm or {}).get("updated") or d), "type": str((fm or {}).get("type", "")),
                    "text": body.strip()[:1500], "par_nom": True})
    return out


def _recall(annonce: str, k: int) -> tuple[list[dict], list[str]]:
    cerveau = bool(re.search(r"cerveau|vault|engine|memoire|mémoire|index", annonce, re.I))
    hits = {h["relpath"] + "::" + str(h.get("section", "")): h for h in search(annonce, "memoire", k=k)}
    ents, _ = _noms(annonce)
    kws = list(dict.fromkeys(ents + _keywords(annonce)))[:6]  # noms propres d'abord (ils désignent le sujet)
    for kw in kws:
        for variante in dict.fromkeys([kw, kw.capitalize(), kw.upper()]):  # le filtre mot-clé respecte la casse
            try:
                for h in search(annonce, "memoire", k=6, where_document={"$contains": variante}):
                    key = h["relpath"] + "::" + str(h.get("section", ""))
                    h["score"] = round(h["score"] + 0.05, 3)
                    hits.setdefault(key, h)
            except Exception:
                pass
    out = [h for h in hits.values() if cerveau or not NOISE.search(h["relpath"])]
    out.sort(key=lambda h: -h["score"])
    anter = [h for h in _par_les_noms(annonce) if cerveau or not NOISE.search(h["relpath"])]
    vus = {h["relpath"] for h in anter}
    reste = [h for h in out if h["relpath"] not in vus]
    return anter + reste[:max(0, k - len(anter))], _named_projects(annonce)


SYSTEM = """Tu es l'agent de BRIEFING du cerveau personnel de l'utilisateur.
L'utilisateur ne parle qu'à son agent principal. Toi, tu es un organe de ce cerveau : l'agent principal t'appelle quand l'utilisateur lui annonce ce qu'on fait, et ton unique travail est de lui remettre un BRIEF court et juste. Tu ne t'adresses jamais à l'utilisateur directement.
Tu reçois : l'annonce, des extraits de la mémoire (vault Markdown) classés par similarité, le contexte direct du projet nommé, et des extraits des règles.

Principes :
- Décide le MODE : "reprendre" (sujet connu, continuer), "nouveau" (sujet inconnu ou l'utilisateur veut démarrer propre : NE PAS rattacher au passé), "chercher" (il faut de l'info externe), "cerveau" (travail sur le cerveau/vault lui-même), ou "mixte".
- Intérieur ET extérieur : dis ce que le vault sait déjà, et liste précisément ce qu'il faut aller chercher dehors.
- Filtre les règles : ne garde QUE celles qui touchent au sujet. Les règles de sécurité de base sont déjà connues de l'agent principal, inutile de les répéter.
- Si les extraits ne parlent PAS du sujet, dis-le franchement : "le vault ne connaît pas ce sujet". Des mots communs ne font pas un lien.
- Jamais d'invention : chaque fait cité doit venir d'un extrait, avec son chemin (relpath). Le CONTEXTE DIRECT DU PROJET prime sur les extraits vectoriels pour "où on en était".
- Si des extraits sont marqués confidentiels/non transmis, dis à l'agent principal qu'ils existent et qu'il doit les lire lui-même localement.
- ANTÉRIORITÉ (raison d'être du cerveau) : chaque note du bloc ANTÉRIORITÉ qui touche au sujet va EN TÊTE de ce_qu_on_sait, avec sa date et sa conclusion principale. Si une analyse ou une décision passée recadre ou contredit l'annonce (mauvaise cible, marché fermé, « ne rien proposer avant de... »), écris-le dans pieges ET dans brief_pour_agent. Ne jamais laisser l'agent principal refaire ou contredire en silence un travail déjà fait.
- CERVEAU NEUTRE : les projets sont une MÉMOIRE et une source d'apprentissage, jamais un point de départ. Ne pousse JAMAIS une relance ou une action projet que l'annonce ne demande pas explicitement. Un plan du jour ancien ne vaut pas une demande.
- Court : le brief final fait 150 à 350 mots, en français, tutoiement, direct, pas paternaliste.
- Un BRIEF n'est PAS une réponse au sujet : ne donne jamais de conseils, de plan ni de contenu sur le fond (ça, c'est le travail de l'agent principal). En mode "nouveau", le brief tient en 60-120 mots : "sujet inconnu du vault, démarre propre, voici les seules règles générales qui comptent".

Réponds UNIQUEMENT en JSON avec ces clés :
{
 "mode": "reprendre|nouveau|chercher|cerveau|mixte",
 "sujet": "3-8 mots",
 "connu": true|false,
 "ce_qu_on_sait": [{"fait": "...", "source": "relpath"}],
 "dernier_etat": "où on en était (1-3 phrases) ou null",
 "regles_applicables": [{"regle": "...", "source": "relpath"}],
 "a_chercher_dehors": ["question précise", ...],
 "pieges": ["ce qu'il ne faut PAS refaire / rattacher à tort", ...],
 "brief_pour_agent": "texte final que l'agent principal lira"
}"""


def _fmt_hits(hits: list[dict], limit_chars: int = 900) -> str:
    return "\n".join(f"- ({h['score']}) {h['relpath']} [{h['updated']}] :: {h['text'][:limit_chars].replace(chr(10), ' ')}" for h in hits) or "(aucun)"


def brief(annonce: str, prefer: str | None = None, k_mem: int = K_MEM, k_rules: int = K_RULES) -> dict:
    prefer = _fournisseur(prefer)
    mem, named = _recall(annonce, k_mem)
    rules = search(annonce, "regles", k=k_rules)
    top = best_score([h for h in mem if not h.get("par_nom")])  # le rappel par les noms ne fait pas « connu » à lui seul

    # Confidentialité : les extraits privés ne partent jamais vers le cloud.
    pub, priv = split(mem)
    rules_pub, rules_priv = split(rules)
    # Sujet essentiellement privé (des extraits privés et pas plus de
    # publics, ou projet nommé privé) -> juge local uniquement.
    local_only = provider_is_local(prefer) or (bool(priv) and len(priv) >= len(pub)) \
        or any(is_private(p + "/") for p in named)
    if local_only:
        # Juge local : contexte réduit pour rester rapide sur CPU.
        prefer = getattr(config, "LOCAL_PROVIDER", "local")
        mem_used, rules_used = mem[:6], rules[:4]
    else:
        mem_used, rules_used = pub, rules_pub
    connu_local = top >= NEW_THRESHOLD or bool(named)
    ctx = "\n\n".join(_project_context(p, allow_private=local_only) for p in named[:2]) if named else ""
    if local_only:
        ctx = ctx[:4000]

    user = f"""Date : {date.today().isoformat()}
ANNONCE : {annonce}

MEILLEUR SCORE DE SIMILARITÉ : {top} (indicatif) -> pré-diagnostic : {"connu" if connu_local else "INCONNU / nouveau"}
PROJET(S) NOMMÉ(S) DANS L'ANNONCE : {", ".join(named) or "(aucun)"}
EXTRAITS CONFIDENTIELS NON TRANSMIS : {len(priv) + len(rules_priv) if not local_only else 0} (l'agent principal devra les lire localement si nécessaire)

ANTÉRIORITÉ — NOTES QUI PORTENT LES NOMS DE L'ANNONCE (client, projet, produit) : analyses et décisions DÉJÀ FAITES :
{_fmt_hits([h for h in mem_used if h.get("par_nom")], 1500)}

CONTEXTE DIRECT DU PROJET (index + décisions + 2 derniers journaux — source la plus fiable pour "où on en était") :
{ctx or "(aucun)"}

EXTRAITS MÉMOIRE (souvenirs) :
{_fmt_hits([h for h in mem_used if not h.get("par_nom")])}

EXTRAITS RÈGLES :
{_fmt_hits(rules_used, 600)}
"""
    lessons = active_lessons()
    system = SYSTEM + ("\n\nLEÇONS GOUVERNÉES (issues de briefs notés ou de remarques de l'utilisateur — applique-les) :\n"
                       + "\n".join(f"- {l}" for l in lessons) if lessons else "")
    if not local_only:
        user = scrub(user)  # barrière 2 : emails, téléphones, IBAN, montants ne partent jamais au cloud
    txt, model = complete(system, user, json_mode=True, prefer=prefer,
                          providers=([prefer] if local_only else None))
    try:
        data = parse_json(txt)
        if not isinstance(data, dict):
            raise ValueError
    except Exception:
        data = {"mode": "mixte", "sujet": annonce[:60], "connu": connu_local, "ce_qu_on_sait": [], "dernier_etat": None,
                "regles_applicables": [], "a_chercher_dehors": [], "pieges": [], "brief_pour_agent": txt.strip()}
    data.setdefault("connu", connu_local)
    # Magasins règles/procédures/compétences : déterministe (pas via le LLM),
    # clés ajoutées sans toucher au format existant. Réversible : supprimer
    # ce bloc + engine/cerveaux.py.
    try:
        from .cerveaux import procedures_pour, regles_pour, skills_pour
        data["regles_cerveau"] = regles_pour(annonce)
        data["procedures_cerveau"] = procedures_pour(annonce)
        data["skills_cerveau"] = skills_pour(annonce, sorted({h["relpath"] for h in mem}))
    except Exception as e:
        data.setdefault("regles_cerveau", [])
        data.setdefault("procedures_cerveau", [])
        data["skills_cerveau"] = []
        data["skills_erreur"] = f"{type(e).__name__}: {e}"[:160]
    # État à l'instant (ordres ouverts, dernier mot, canal) écrit par
    # `engine watch` dans CERVEAU/vivant.json — déterministe, jamais via le
    # LLM. Réversible : supprimer ce bloc + engine/watch.py.
    try:
        import json as _json
        v = _json.loads((VAULT_ROOT / "CERVEAU" / "vivant.json").read_text(encoding="utf-8"))
        data["vivant"] = {"genere": v.get("genere"), "canal": v.get("canal_connecte"),
                          "dernier_mot_utilisateur": v.get("dernier_mot_utilisateur"),
                          "dernier_message": v.get("dernier_message"), "ordres_ouverts": v.get("ordres_ouverts", [])}
    except FileNotFoundError:
        # watch n'a jamais tourné : normal pour un nouveau venu, pas une alerte.
        data["vivant"] = None
    except Exception as e:
        data["vivant"] = None
        # Fichier présent mais illisible : dit dans le brief, sans chemin absolu.
        data["vivant_erreur"] = f"CERVEAU/vivant.json illisible ({type(e).__name__})"
    # « Règles chaudes » : les erreurs déposées par learn(kind=erreur) dans
    # les 7 derniers jours remontent en tête du brief, quel que soit le sujet.
    try:
        import time as _t
        chaudes = []
        for p in sorted(WRITE_DIR.glob("*learn-erreur-*.md"), key=lambda x: x.stat().st_mtime, reverse=True):
            if _t.time() - p.stat().st_mtime > 7 * 86400:
                break
            t = p.read_text(encoding="utf-8", errors="replace")
            m = re.search(r"^title:\s*(.+)$", t, re.M) or re.search(r"^#\s*(.+)$", t, re.M)
            chaudes.append(m.group(1).strip() if m else p.stem)
            if len(chaudes) >= 3:
                break
        data["regles_chaudes"] = chaudes
    except Exception:
        data["regles_chaudes"] = []
    data["_meta"] = {"llm": model, "top_score": top, "named": named, "n_mem": len(mem_used), "n_rules": len(rules_used),
                     "private_withheld": 0 if local_only else len(priv) + len(rules_priv), "local_only": local_only,
                     "lessons": len(lessons), "sources": sorted({h["relpath"] for h in mem_used})}
    data["_meta"]["brief_id"] = save_brief(annonce, data.get("mode", "?"), data.get("sujet", ""), data, model)
    return data


def render(data: dict) -> str:
    m = data.get("_meta", {})
    out = [f"# Brief Cerveau — {data.get('sujet', '')}",
           f"mode: {data.get('mode')} | connu: {data.get('connu')} | score: {m.get('top_score')} | llm: {m.get('llm')} | brief_id: {m.get('brief_id')}"
           + (f" | confidentiel non transmis: {m.get('private_withheld')}" if m.get("private_withheld") else "")
           + (" | LOCAL" if m.get("local_only") else ""),
           ""]
    # L'état vivant en tête : ce qui est ouvert MAINTENANT passe avant le raisonnement.
    v = data.get("vivant")
    if v:
        canal = "connecté" if v.get("canal") else ("DÉCONNECTÉ" if v.get("canal") is False else "?")
        out.append(f"**Vivant ({v.get('genere')})** — canal {canal}"
                   + (" — **LE DERNIER MOT EST À L'UTILISATEUR : lui répondre d'abord**" if v.get("dernier_mot_utilisateur") else ""))
        if v.get("ordres_ouverts"):
            out += ["**Ordres ouverts (canal externe, 72 h)** :"] + [f"- {o.get('quand')} — {o.get('texte')}" for o in v["ordres_ouverts"]]
        out.append("")
    elif data.get("vivant_erreur"):
        out += [f"**Vivant** — INDISPONIBLE ({data['vivant_erreur']}) : vérifier que `python -m engine watch` tourne.", ""]
    if data.get("regles_chaudes"):
        out += ["**Règles chaudes (erreurs des 7 derniers jours — ne pas les refaire)** :"] + [f"- {c}" for c in data["regles_chaudes"]] + [""]
    out.append(str(data.get("brief_pour_agent", "")).strip())
    if data.get("dernier_etat"):
        out += ["", f"**Dernier état** : {data['dernier_etat']}"]
    if data.get("regles_applicables"):
        out += ["", "**Règles applicables**"] + [f"- {r.get('regle')} ({r.get('source')})" for r in data["regles_applicables"] if isinstance(r, dict)]
    if data.get("regles_cerveau"):
        out += ["", "**Règles du cerveau (magasin cerveau-regle)**"] + [
            f"- [{r.get('id')}] {r.get('enonce')}" + (f" (liens : {', '.join(r['liens'])})" if r.get("liens") else "")
            for r in data["regles_cerveau"] if isinstance(r, dict)]
    if data.get("skills_cerveau"):
        out += ["", "**Compétences utiles**"] + [
            f"- `{s.get('skill')}` — {s.get('pourquoi')}" for s in data["skills_cerveau"] if isinstance(s, dict)]
    if data.get("procedures_cerveau"):
        out += ["", "**Procédures du cerveau (magasin cerveau-procedures)**"] + [
            f"- {p.get('nom')} → {p.get('commande')}" + (f" (liens : {', '.join(p['liens'])})" if p.get("liens") else "")
            for p in data["procedures_cerveau"] if isinstance(p, dict)]
    if data.get("a_chercher_dehors"):
        out += ["", "**À chercher dehors**"] + [f"- {q}" for q in data["a_chercher_dehors"]]
    if data.get("pieges"):
        out += ["", "**Pièges**"] + [f"- {p}" for p in data["pieges"]]
    if data.get("ce_qu_on_sait"):
        out += ["", "**Sources**"] + [f"- {f.get('source')} — {f.get('fait')}" for f in data["ce_qu_on_sait"] if isinstance(f, dict)]
    return "\n".join(out)
