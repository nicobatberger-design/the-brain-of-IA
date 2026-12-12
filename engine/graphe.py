"""Graphe du cerveau : adaptateur mince sur la bibliothèque publique synapse.

Une seule implémentation du graphe typé : le constructeur vit dans synapse
(bibliothèque générique), ce module lui injecte le parcours du moteur
(mêmes exclusions que l'indexation, donc cerveau privé jamais dans le
graphe), le parseur de frontmatter du moteur et les magasins JSON du kit
(règles / procédures), puis traduit le résultat vers le format français
attendu par les consommateurs du kit : ``meta``/``noeuds``/``aretes``,
``de``/``vers``, ids ``regle:``/``projet:``, arêtes ``reference``/
``prouve_par``/...

synapse s'importe soit comme paquet installé, soit depuis un dépôt local
pointé par la variable d'environnement SYNAPSE_ROOT. L'import est paresseux :
la traduction et les tests fonctionnent sans la bibliothèque.

Usage : python -m engine.graphe
        python -m engine.graphe voisins <id> [profondeur]
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

from . import config
from .vaults import iter_files, parse_frontmatter, read_text, rel

# Types de note conservés comme type de nœud ; les autres deviennent "note".
NOTE_TYPES = {"log", "decision", "template", "moc", "post-mortem", "user", "project"}


def _importer_synapse():
    """Importe synapse.graph, installé ou depuis SYNAPSE_ROOT, en refusant
    tout homonyme venu d'ailleurs quand SYNAPSE_ROOT est défini."""
    root = config.SYNAPSE_ROOT
    if root:
        root_path = Path(root).expanduser()
        if not (root_path / "synapse" / "graph.py").is_file():
            raise ImportError(
                f"dépôt synapse introuvable : {root_path} (vérifier SYNAPSE_ROOT)")
        if str(root_path) not in sys.path:
            sys.path.insert(0, str(root_path))
        import synapse.graph as sg
        origin = Path(sg.__file__).resolve()
        if origin.parent.parent != root_path.resolve():
            raise ImportError(
                f"un autre paquet 'synapse' a été importé ({origin}) — "
                f"attendu sous {root_path}")
        return sg
    try:
        import synapse.graph as sg
    except ImportError as e:
        raise ImportError(
            "bibliothèque synapse introuvable : l'installer comme paquet "
            "ou définir SYNAPSE_ROOT vers son dépôt") from e
    return sg


# ---- Traduction anglais (synapse) <-> français (kit) ----

_ID_PREFIXES_FR = {"rule:": "regle:", "project:": "projet:"}
_ID_PREFIXES_EN = {v: k for k, v in _ID_PREFIXES_FR.items()}
_ARETES_FR = {"references": "reference", "proves": "prouve_par",
              "documents": "documente_par", "applies": "applique",
              "concerns": "concerne", "belongs_to": "appartient_a",
              "replaces": "remplace"}
_ARETES_EN = {v: k for k, v in _ARETES_FR.items()}


def _id_fr(nid: str) -> str:
    for en, fr in _ID_PREFIXES_FR.items():
        if nid.startswith(en):
            return fr + nid[len(en):]
    return nid


def _id_en(nid: str) -> str:
    for fr, en in _ID_PREFIXES_EN.items():
        if nid.startswith(fr):
            return en + nid[len(fr):]
    return nid


def _noeud_fr(n: dict) -> dict:
    nid, ntype = n["id"], n["type"]
    if nid.startswith("rule:"):
        ntype = "regle"
    elif nid.startswith("project:"):
        ntype = "projet"
    return {"id": _id_fr(nid), "type": ntype, "titre": n.get("title", "")}


def _noeud_en(n: dict) -> dict:
    nid, ntype = n["id"], n["type"]
    if nid.startswith("regle:"):
        ntype = "rule"
    elif nid.startswith("projet:"):
        ntype = "project"
    return {"id": _id_en(nid), "type": ntype, "title": n.get("titre", "")}


def _arete_fr(a: dict) -> dict:
    return {"de": _id_fr(a["from"]), "vers": _id_fr(a["to"]),
            "type": _ARETES_FR.get(a["type"], a["type"])}


def _arete_en(a: dict) -> dict:
    return {"from": _id_en(a["de"]), "to": _id_en(a["vers"]),
            "type": _ARETES_EN.get(a["type"], a["type"])}


def traduire(graph_en: dict) -> dict:
    """Graphe synapse (anglais) -> format du kit (français)."""
    return {
        "meta": {"genere": graph_en["meta"]["generated"],
                 "version": graph_en["meta"]["version"],
                 "nb_noeuds": graph_en["meta"]["node_count"],
                 "nb_aretes": graph_en["meta"]["edge_count"]},
        "noeuds": sorted((_noeud_fr(n) for n in graph_en["nodes"]),
                         key=lambda n: n["id"]),
        "aretes": [_arete_fr(a) for a in graph_en["edges"]],
    }


def _vers_anglais(graph_fr: dict) -> dict:
    return {"meta": graph_fr.get("meta", {}),
            "nodes": [_noeud_en(n) for n in graph_fr["noeuds"]],
            "edges": [_arete_en(a) for a in graph_fr["aretes"]]}


# ---- Hooks injectés dans synapse.graph.build ----

def _chemins_memoire():
    """Parcours du moteur (exclusions de config comprises) + ceinture-bretelles
    cerveau privé. Seuls les fichiers sous le vault deviennent des nœuds."""
    root = Path(config.VAULT_ROOT).resolve()
    vus: set[Path] = set()
    for vault in ("memoire", "regles"):
        if vault not in config.VAULTS:
            continue
        for p in iter_files(vault):
            if p.suffix.lower() != ".md" or p in vus:
                continue
            if not p.resolve().is_relative_to(root):
                continue
            if "cerveau-prive" in rel(p):
                continue
            vus.add(p)
            yield p


def _lire_note(path: Path) -> tuple[dict, str]:
    return parse_frontmatter(read_text(path))


def _charger_brain(path: Path, kind: str) -> list[dict]:
    """Magasin JSON du kit (règles / procédures) -> schéma synapse.

    Accepte les champs du gabarit (``enonce``/``preuve`` pour une règle,
    ``titre``/``applique`` pour une procédure) comme les champs explicites
    (``titre``/``source``/``liens``). Les entrées archivées ou périmées ne
    sont pas des nœuds du vivant."""
    listkey = "regles" if kind == "rule" else "procedures"
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    entries = []
    for e in data.get(listkey, []):
        if str(e.get("statut", "")).lower() in ("archivee", "archivée",
                                                 "superseded", "expired"):
            continue
        title = e.get("titre") or e.get("nom") or e.get("enonce") or e["id"]
        raw_source = e.get("source") or e.get("preuve") or ""
        source = "+".join(_id_en(part.strip())
                          for part in re.split(r"[+,]", str(raw_source)) if part.strip())
        links = e.get("liens") or e.get("applique") or []
        entries.append({"id": e["id"], "title": title, "source": source,
                        "links": [_id_en(str(l).strip()) for l in links]})
    return entries


# ---- API publique ----

def build(log=print) -> dict:
    sg = _importer_synapse()
    t0 = time.time()
    rules = Path(config.RULES_PATH)
    procs = Path(config.PROCEDURES_PATH)
    graph_en = sg.build(
        notes_dir=Path(config.VAULT_ROOT), out_path=None,
        log=lambda *a, **k: None,
        iter_paths=_chemins_memoire,
        # Toujours un chemin, jamais None : synapse saute de lui-même un
        # fichier absent (vault neuf sans regles.json), mais plante sur None.
        rules_path=rules,
        procedures_path=procs,
        read_note=_lire_note, note_types=NOTE_TYPES, brain_loader=_charger_brain,
    )
    graph = traduire(graph_en)
    out = Path(config.GRAPH_PATH)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(graph, ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"graphe: {graph['meta']['nb_noeuds']} noeuds, "
        f"{graph['meta']['nb_aretes']} aretes en {time.time() - t0:.1f}s -> {out}")
    return graph


def load() -> dict:
    return json.loads(Path(config.GRAPH_PATH).read_text(encoding="utf-8"))


def _voisins_local(node_id: str, profondeur: int, graph: dict) -> dict:
    """Repli sans synapse : parcours en largeur, arêtes dans les deux sens."""
    ids = {n["id"] for n in graph["noeuds"]}
    if node_id not in ids:
        return {"centre": node_id, "noeuds": [], "aretes": []}
    adj: dict[str, list[dict]] = {}
    for a in graph["aretes"]:
        adj.setdefault(a["de"], []).append(a)
        adj.setdefault(a["vers"], []).append(a)
    vus = {node_id}
    front = {node_id}
    aretes: list[dict] = []
    for _ in range(max(0, profondeur)):
        suivant: set[str] = set()
        for nid in front:
            for a in adj.get(nid, []):
                autre = a["vers"] if a["de"] == nid else a["de"]
                if a not in aretes:
                    aretes.append(a)
                if autre not in vus:
                    vus.add(autre)
                    suivant.add(autre)
        front = suivant
        if not front:
            break
    noeuds = sorted((n for n in graph["noeuds"] if n["id"] in vus),
                    key=lambda n: n["id"])
    return {"centre": node_id, "noeuds": noeuds, "aretes": aretes}


def voisins(node_id: str, profondeur: int = 1, graph: dict | None = None) -> dict:
    """Voisinage typé d'un nœud, utilisable par un briefing.
    Retourne centre + noeuds + aretes du sous-graphe (format français)."""
    g = graph or load()
    try:
        sg = _importer_synapse()
    except ImportError:
        return _voisins_local(node_id, profondeur, g)
    res = sg.neighbors(_id_en(node_id), profondeur, _vers_anglais(g))
    return {"centre": node_id,
            "noeuds": [_noeud_fr(n) for n in res["nodes"]],
            "aretes": [_arete_fr(a) for a in res["edges"]]}


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "voisins":
        g = load()
        res = voisins(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 1, g)
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return
    g = build()
    deg: dict[str, int] = {}
    for a in g["aretes"]:
        deg[a["de"]] = deg.get(a["de"], 0) + 1
        deg[a["vers"]] = deg.get(a["vers"], 0) + 1
    idx = {n["id"]: n for n in g["noeuds"]}
    print("Nœuds les plus connectés :")
    for nid, d in sorted(deg.items(), key=lambda x: -x[1])[:5]:
        print(f"  {d:4d}  {nid}  ({idx[nid]['type']} — {idx[nid]['titre']})")


if __name__ == "__main__":
    try:
        main()
    except ImportError as e:
        sys.exit(f"Erreur : {e}")
