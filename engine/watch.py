"""Organe vivant — réécriture générique inspirée du module d'origine
(pas une copie : le canal de messagerie d'origine était personnel).

Boucle légère (toutes les 60 s) qui nourrit le cerveau EN CONTINU au lieu
d'une fois par nuit :
  1. Canal externe (optionnel) : nouvelles lignes d'un fichier JSONL de
     messages -> événements + ORDRES ouverts (verbes d'action de
     l'utilisateur). Format attendu, une ligne par message :
     {"ts": <millisecondes>, "from": "<id>", "text": "...", "id": "..."}
  2. Fichiers : dossiers surveillés -> indexation incrémentale quand ça bouge
  3. Graphe : reconstruction quand notes ou magasins ont changé
  4. Sortie : CERVEAU/vivant.json (lu par le brief) + CERVEAU/vivant.md

Configuration (config.py ou variables d'environnement) :
  CHANNEL_INBOX / BRAIN_CHANNEL_INBOX : chemin du JSONL (absent = pas de canal)
  CHANNEL_STATE / BRAIN_CHANNEL_STATE : JSON d'état du canal ({"connected": bool})
  CHANNEL_OWNER_ID (défaut "owner"), CHANNEL_AGENT_ID (défaut "agent")
  WATCH_DIRS : dossiers relatifs au vault à surveiller
Ne modifie jamais les magasins (règles/procédures) — écrit seulement
CERVEAU/vivant.*. Arrêt propre : fichier CERVEAU/vivant.stop. Un seul
exemplaire : verrou data/watch.lock (pid).
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from . import config
from .config import DATA_DIR, VAULT_ROOT

OUT_JSON = VAULT_ROOT / "CERVEAU" / "vivant.json"
OUT_MD = VAULT_ROOT / "CERVEAU" / "vivant.md"
STOP = VAULT_ROOT / "CERVEAU" / "vivant.stop"
LOCK = DATA_DIR / "watch.lock"
CURSOR = DATA_DIR / "watch-cursor.json"
LOGF = DATA_DIR / "watch.log"

OWNER_ID = getattr(config, "CHANNEL_OWNER_ID", None) or os.environ.get("BRAIN_CHANNEL_OWNER", "owner")
AGENT_ID = getattr(config, "CHANNEL_AGENT_ID", None) or os.environ.get("BRAIN_CHANNEL_AGENT", "agent")


def _chemin_config(nom_config: str, nom_env: str) -> Path | None:
    v = getattr(config, nom_config, None) or os.environ.get(nom_env)
    return Path(v) if v else None


# Un ordre = un message de l'utilisateur qui contient tôt un verbe d'action.
_ORDRE_RE = re.compile(r"\b(envoie|envoies|fais|fait le|prépare|prepare|lance|range|corrige|répond|reponds|réponds|appelle|"
                       r"cherche|regarde|analyse|vérifie|verifie|crée|cree|mets|met à jour|supprime|classe|télécharge|telecharge|"
                       r"continue|reprends|arrête|arrete|laisse tomber)\b", re.I)
_CLOS_RE = re.compile(r"(✅|\bfait\b|\bterminé\b|\btermine\b|\blivré\b|\blivre\b|\benvoyé\b|\benvoye\b|\bclassé\b|\bclasse\b|\bcorrigé\b|\bcorrige\b|\brangé\b|\brange\b)", re.I)
_STOP_RE = re.compile(r"(laisse tomber|abandonn|c'est bon|c est bon|oublie)", re.I)


def _log(msg: str) -> None:
    LOGF.parent.mkdir(parents=True, exist_ok=True)
    with LOGF.open("a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n")


_LIGNES_CORROMPUES_VUES: set = set()  # une ligne corrompue est signalée UNE fois


def _read_jsonl(path: Path | None) -> list[dict]:
    out = []
    if path is None:
        return out
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except Exception as e:
                cle = (str(path), hash(line))
                if cle not in _LIGNES_CORROMPUES_VUES:  # sinon journalisée toutes les 60 s
                    _LIGNES_CORROMPUES_VUES.add(cle)
                    _log(f"{path.name} : ligne corrompue ignorée ({str(e)[:60]}) : {line[:80]!r}")
    except FileNotFoundError:
        pass
    return out


def ordres_ouverts(msgs: list[dict], horizon_h: int = 72) -> list[dict]:
    """Un ordre de l'utilisateur reste OUVERT tant qu'aucun message de
    l'agent postérieur ne le clôt (fait/livré/✅) et que l'utilisateur ne
    l'a pas annulé (« laisse tomber », « c'est bon »)."""
    since = (datetime.now() - timedelta(hours=horizon_h)).timestamp() * 1000
    msgs = sorted([m for m in msgs if m.get("ts", 0) >= since], key=lambda m: m.get("ts", 0))
    ouverts = []
    for i, m in enumerate(msgs):
        if m.get("from") != OWNER_ID:
            continue
        txt = m.get("text") or ""
        if not _ORDRE_RE.search(txt[:160]):
            continue
        apres = msgs[i + 1:]
        annule = any(x.get("from") == OWNER_ID and _STOP_RE.search(x.get("text") or "") for x in apres)
        clos = any(x.get("from") == AGENT_ID and _CLOS_RE.search(x.get("text") or "") for x in apres)
        if annule:
            continue
        ouverts.append({"id": m.get("id"), "quand": datetime.fromtimestamp(m["ts"] / 1000).strftime("%d/%m %H:%M"),
                        "texte": txt[:200], "statut": "clos?" if clos else "OUVERT"})
    return [o for o in ouverts if o["statut"] == "OUVERT"]


def _snapshot_fichiers(dirs: list[Path]) -> dict[str, float]:
    snap = {}
    for d in dirs:
        if not d.exists():
            continue
        for p in d.rglob("*"):
            if p.is_file() and p.suffix.lower() in {".md", ".json", ".jsonl"} and "__pycache__" not in p.parts:
                try:
                    snap[str(p)] = p.stat().st_mtime
                except OSError:
                    pass
    return snap


def tick(cursor: dict) -> dict:
    """Un tour : canal -> ordres ; fichiers -> index + graphe si changement ;
    écrit vivant.json/.md."""
    inbox = _chemin_config("CHANNEL_INBOX", "BRAIN_CHANNEL_INBOX")
    msgs = _read_jsonl(inbox)
    n_owner = sum(1 for m in msgs if m.get("from") == OWNER_ID)
    dernier = msgs[-1] if msgs else None
    ordres = ordres_ouverts(msgs)
    pont = None
    state = _chemin_config("CHANNEL_STATE", "BRAIN_CHANNEL_STATE")
    if state is not None:
        try:
            pont = json.loads(state.read_text(encoding="utf-8")).get("connected", False)
        except Exception:
            pont = None

    # Fichiers : indexation + graphe seulement si quelque chose a bougé.
    watch_dirs = getattr(config, "WATCH_DIRS", None) or \
        ["logs", "projects", "permanent", "inbox/_engine",
         "CERVEAU/cerveau-regle", "CERVEAU/cerveau-procedures"]
    dirs = [VAULT_ROOT / d for d in watch_dirs]
    snap = _snapshot_fichiers(dirs)
    changed = [p for p, mt in snap.items() if cursor.get("fichiers", {}).get(p) != mt]

    def publier(indexe, graphe, note: str = "") -> None:
        """Écrit vivant.json + vivant.md. Appelé AVANT le travail lourd
        (note « en cours ») et APRÈS : le vivant doit rester vivant même
        quand le cerveau digère (une indexation peut durer des minutes)."""
        vivant = {
            "genere": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "canal_connecte": pont,
            "messages_utilisateur_total": n_owner,
            "dernier_message": {"de": dernier.get("from"),
                                "quand": datetime.fromtimestamp(dernier["ts"] / 1000).strftime("%d/%m %H:%M"),
                                "texte": (dernier.get("text") or "")[:200]} if dernier else None,
            "dernier_mot_utilisateur": bool(dernier and dernier.get("from") == OWNER_ID),
            "ordres_ouverts": ordres,
            "fichiers_changes_ce_tour": [str(Path(p).relative_to(VAULT_ROOT)) if str(p).startswith(str(VAULT_ROOT)) else p
                                         for p in changed[:20]],
            "index_nouveaux_ou_maj": indexe,
            "graphe": graphe,
            "en_cours": note or None,
        }
        OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
        tmp = OUT_JSON.with_suffix(".tmp")
        tmp.write_text(json.dumps(vivant, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, OUT_JSON)

        md = ["---", "title: Vivant — état du cerveau à l'instant", "tags: [cerveau, vivant, genere]",
              f"updated: {vivant['genere'][:10]}", "status: active", "type: reference",
              "generated_by: engine-watch", "---", "",
              f"# Vivant — état du cerveau à l'instant ({vivant['genere']})", "",
              "> Écrit toutes les 60 s par `engine watch`. Le brief le lit ; tu peux l'ouvrir.", "",
              f"- Canal externe : {'connecté' if pont else ('DÉCONNECTÉ' if pont is False else 'non configuré/inconnu')}",
              f"- Dernier message : {vivant['dernier_message']['de'] if dernier else '—'} "
              f"{vivant['dernier_message']['quand'] if dernier else ''} — « {vivant['dernier_message']['texte'] if dernier else ''} »",
              f"- Dernier mot à l'utilisateur : {'OUI → lui répondre d''abord' if vivant['dernier_mot_utilisateur'] else 'non'}", "",
              f"## Ordres ouverts ({len(ordres)})"]
        md += [f"- {o['quand']} — {o['texte']}" for o in ordres] or ["- aucun"]
        md += ["", f"## Dernier tour : {len(changed)} fichier(s) changé(s)"
               + (f", index +{indexe}" if indexe is not None else "")
               + (f", graphe {graphe['noeuds']} nœuds / {graphe['aretes']} arêtes" if graphe else "")]
        if note:
            md += [f"- ⏳ {note}"]
        OUT_MD.write_text("\n".join(md) + "\n", encoding="utf-8")

    indexe = graphe = None
    if changed:
        publier(None, None, note=f"indexation de {len(changed)} fichier(s) en cours (démarrée {datetime.now():%H:%M:%S})")
        try:
            from .indexer import index_all
            res = index_all(force=False, log=lambda *a, **k: None)
            indexe = sum(r.get("new", 0) + r.get("updated", 0) for r in res if isinstance(r, dict))
        except Exception as e:  # embeddings absents, verrou, etc. : on continue, la nuit rattrapera
            _log(f"index: {e}")
        try:
            from .graphe import build
            g = build(log=lambda *a, **k: None)
            graphe = {"noeuds": len(g.get("noeuds", g.get("nodes", []))),
                      "aretes": len(g.get("aretes", g.get("edges", [])))}
        except Exception as e:
            _log(f"graphe: {e}")
        cursor["fichiers"] = snap
    # La carte se rafraîchit depuis le graphe, au plus une fois par heure
    # (forcée si le graphe vient d'être reconstruit). Jamais bloquant.
    try:
        from .carte import ecrire as _carte
        _carte(force=bool(graphe), log=_log)
    except Exception as e:
        _log(f"carte: {e}")

    publier(indexe, graphe)
    return cursor


def _pid_alive(pid: int) -> bool:
    if sys.platform == "win32":
        try:
            import ctypes
            h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
            if h:
                ctypes.windll.kernel32.CloseHandle(h)
                return True
            return False
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def run(interval: int = 60, once: bool = False) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if LOCK.exists():
        try:
            pid = int(LOCK.read_text().strip())
            if pid != os.getpid() and _pid_alive(pid):
                print(f"watch déjà actif (pid {pid})")
                return
        except Exception as e:
            _log(f"watch.lock illisible ({e!r}) : on le remplace")
    LOCK.write_text(str(os.getpid()))
    cursor = {}
    try:
        cursor = json.loads(CURSOR.read_text(encoding="utf-8"))
    except FileNotFoundError:
        pass  # premier démarrage : normal
    except Exception as e:
        _log(f"watch-cursor.json illisible ({e!r}) : réindexation complète au premier tour")
    _log(f"démarrage pid {os.getpid()} intervalle {interval}s")
    try:
        while True:
            if STOP.exists():
                STOP.unlink()
                _log("arrêt demandé (vivant.stop)")
                break
            t0 = time.time()
            try:
                cursor = tick(cursor)
                CURSOR.write_text(json.dumps(cursor), encoding="utf-8")
            except Exception as e:
                _log(f"tick: {e!r}")
            if once:
                break
            time.sleep(max(5, interval - (time.time() - t0)))
    finally:
        try:
            LOCK.unlink()
        except OSError:
            pass


if __name__ == "__main__":
    run(once="--once" in sys.argv)
