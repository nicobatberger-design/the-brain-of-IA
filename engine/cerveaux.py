"""Règles et procédures du cerveau, branchées dans le brief — réécriture
générique inspirée du module d'origine (pas une copie).

Lit les magasins JSON du vault gabarit :
  CERVEAU/cerveau-regle/regles.json          (tes règles)
  CERVEAU/cerveau-regle/regles-securite.json (toujours incluses)
  CERVEAU/cerveau-procedures/procedures.json (tes procédures)

Appariement déterministe et local (normalisation des accents + sous-chaînes
+ recouvrement de tokens), sans embeddings. Champs acceptés, au choix :
règle = {id, enonce, declencheurs|contexte_application, titre?, liens?} ;
procédure = {id, titre|nom, quand|declencheur, etapes, liens?}.

Contrat : au plus 6 règles appariées + les règles de sécurité, au plus
3 procédures. JSON absent ou corrompu -> listes vides, le brief continue.
"""
from __future__ import annotations

import json
import re
import unicodedata

from . import config
from .config import VAULT_ROOT

REGLES_JSON = getattr(config, "RULES_PATH", None) or VAULT_ROOT / "CERVEAU" / "cerveau-regle" / "regles.json"
SECURITE_JSON = VAULT_ROOT / "CERVEAU" / "cerveau-regle" / "regles-securite.json"
PROCEDURES_JSON = getattr(config, "PROCEDURES_PATH", None) or VAULT_ROOT / "CERVEAU" / "cerveau-procedures" / "procedures.json"

MAX_REGLES = 6
MAX_PROCEDURES = 3
_STOP = {"pour", "avec", "dans", "les", "des", "une", "sur", "est", "que", "qui", "pas", "toute", "tout",
         "quand", "faire", "fait", "sans", "par", "aux", "the", "via", "etc"}


def _norm(s: str) -> str:
    """Minuscules + accents retirés : « Prépare » -> « prepare »."""
    return unicodedata.normalize("NFKD", (s or "").lower()).encode("ascii", "ignore").decode()


def _tokens(s: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9][a-z0-9_-]{2,}", _norm(s)) if t not in _STOP}


def _load(path, cle: str) -> list[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        items = data.get(cle) or []
        if not isinstance(items, list):
            return []
        # Une entrée archivée n'est plus servie au brief ; elle reste dans le
        # fichier pour l'historique et un éventuel retour arrière.
        return [e for e in items if isinstance(e, dict)
                and str(e.get("statut", "")).lower() not in ("archivee", "archivée", "superseded", "expired")]
    except Exception:
        return []  # absent/corrompu -> on n'alimente pas, le brief vit sans


def _phrase_hits(phrases: list[str], ann_norm: str, ann_tokens: set[str]) -> int:
    """Une phrase-déclencheur compte si elle apparaît en sous-chaîne de
    l'annonce, ou si tous ses tokens significatifs sont dans l'annonce."""
    hits = 0
    for p in phrases:
        pn = _norm(str(p))
        pt = _tokens(pn)
        if pn and pn in ann_norm:
            hits += 2  # sous-chaîne exacte = signal fort
        elif pt and pt <= ann_tokens:
            hits += 1
    return hits


# Chaque règle/procédure retenue emporte ses voisins directs du graphe
# (profondeur 1, max 5) sous la clé « voisins_graphe ». Graphe absent ou
# corrompu -> clé omise, le brief continue.
_GRAPHE_CACHE: dict | None = None


def _voisins_graphe(node_id: str, maxi: int = 5) -> list[dict]:
    global _GRAPHE_CACHE
    try:
        from .graphe import load, voisins
        if _GRAPHE_CACHE is None:
            _GRAPHE_CACHE = load()
        res = voisins(node_id, profondeur=1, graph=_GRAPHE_CACHE)
        titres = {n["id"]: n.get("titre", "") for n in res["noeuds"]}
        out, vus = [], set()
        for a in res["aretes"]:
            autre = a["vers"] if a["de"] == node_id else a["de"]
            if autre in vus:  # un lien peut exister dans les deux sens
                continue
            vus.add(autre)
            out.append({"id": autre, "titre": titres.get(autre, ""), "arete": a["type"]})
            if len(out) >= maxi:
                break
        return out
    except Exception:
        return []  # jamais casser le brief pour un graphe manquant


def skills_pour(annonce: str, relpaths: list[str], maxi: int = 3) -> list[dict]:
    """Compétences utiles pour l'annonce, via le graphe (nœuds `skill:`).

    Score : 3 par note rappelée qui sert de source à la compétence (arête
    prouve_par), 2 par mot du nom présent dans l'annonce, 1 par mot long de
    sa description présent dans l'annonce. Seuil 2. Graphe relu à chaque
    appel (un serveur MCP vit longtemps : pas de cache figé).
    """
    from .graphe import load
    g = load()
    skills = {n["id"]: n for n in g.get("noeuds", []) if n.get("type") == "skill"}
    if not skills:
        return []
    cibles: dict[str, set] = {}
    for a in g.get("aretes", []):
        if a["de"] in skills and a["type"] == "prouve_par":
            cibles.setdefault(a["de"], set()).add(a["vers"])
    rappel = {"note:" + re.sub(r"\.md$", "", r.replace("\\", "/")) for r in relpaths}

    def racines(texte: str) -> set[str]:
        # Racine = 5 premières lettres (pluriel retiré) : les formes proches
        # d'un même mot se rejoignent.
        out = set()
        for t in _tokens(texte):
            if len(t) < 4:
                continue
            t = t[:-1] if len(t) > 4 and t.endswith("s") else t
            out.add(t[:5])
        return out

    ann = racines(annonce)
    res = []
    for sid, n in skills.items():
        nom = sid.split(":", 1)[1]
        communs = rappel & cibles.get(sid, set())
        m_nom = ann & racines(nom.replace("-", " "))
        m_desc = (ann & racines(n.get("titre", ""))) - m_nom
        score = 3 * len(communs) + 2 * len(m_nom) + len(m_desc)
        if score >= 2:
            raisons = []
            if communs:
                raisons.append(f"s'appuie sur {len(communs)} note(s) rappelée(s)")
            if m_nom or m_desc:
                raisons.append("mots de l'annonce : " + ", ".join(sorted(m_nom | m_desc)[:4]))
            res.append((score, {"skill": nom, "pourquoi": " ; ".join(raisons)}))
    res.sort(key=lambda x: -x[0])
    # Une compétence secondaire n'est gardée que si elle marque au moins la
    # moitié de la première (coupe le bruit des mots communs).
    return [r for s, r in res[:maxi] if s * 2 >= res[0][0]] if res else []


def _fmt_regle(r: dict) -> dict:
    d = {"id": r.get("id", ""), "enonce": str(r.get("enonce", ""))[:220]}
    if r.get("liens"):
        d["liens"] = list(r["liens"])
    v = _voisins_graphe(f"regle:{r.get('id', '')}")
    if v:
        d["voisins_graphe"] = v
    return d


def regles_pour(annonce: str) -> list[dict]:
    """Au plus MAX_REGLES règles appariées, précédées des règles de sécurité.

    Les règles de sécurité viennent de regles-securite.json ; des ids
    supplémentaires peuvent être forcés via config.SECURITY_RULE_IDS.
    """
    secu = _load(SECURITE_JSON, "regles")
    regles = _load(REGLES_JSON, "regles")
    forces = set(getattr(config, "SECURITY_RULE_IDS", []) or [])
    secu_ids = {r.get("id") for r in secu} | forces
    ann_norm, ann_tokens = _norm(annonce), _tokens(annonce)
    scored = []
    for r in regles:
        if r.get("id") in secu_ids:
            continue
        decl = r.get("declencheurs") or r.get("contexte_application") or []
        score = _phrase_hits([str(c) for c in decl], ann_norm, ann_tokens)
        score += len(ann_tokens & _tokens(str(r.get("titre", "")))) * 0.5
        if score > 0:
            scored.append((score, r))
    scored.sort(key=lambda x: -x[0])
    tete = [_fmt_regle(r) for r in secu]
    tete += [_fmt_regle(r) for r in regles if r.get("id") in forces and r.get("id") not in {s.get("id") for s in secu}]
    return tete + [_fmt_regle(r) for _, r in scored[:MAX_REGLES]]


def procedures_pour(annonce: str) -> list[dict]:
    """Au plus MAX_PROCEDURES procédures appariées, format {nom, commande}
    (commande = première étape)."""
    procs = _load(PROCEDURES_JSON, "procedures")
    if not procs:
        return []
    ann_norm, ann_tokens = _norm(annonce), _tokens(annonce)
    scored = []
    for p in procs:
        quand = str(p.get("quand") or p.get("declencheur") or "")
        # Phrases entre guillemets français = déclencheurs explicites.
        phrases = re.findall(r"«\s*([^»]+?)\s*»", quand)
        decl = p.get("declencheurs") or []
        score = _phrase_hits(phrases + [str(d) for d in decl], ann_norm, ann_tokens) * 2.0
        score += len(ann_tokens & (_tokens(quand) | _tokens(str(p.get("titre") or p.get("nom") or "") + " " + str(p.get("id", "")))))
        if score > 0:
            scored.append((score, p))
    scored.sort(key=lambda x: -x[0])
    out = []
    for _, p in scored[:MAX_PROCEDURES]:
        etapes = p.get("etapes") or []
        d = {"nom": str(p.get("titre") or p.get("nom") or p.get("id", "")),
             "commande": str(etapes[0])[:220] if etapes else ""}
        if p.get("liens"):
            d["liens"] = list(p["liens"])
        v = _voisins_graphe(f"procedure:{p.get('id', '')}")
        if v:
            d["voisins_graphe"] = v
        out.append(d)
    return out
