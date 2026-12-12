"""CLI : python -m engine <index|search|brief|learn|rate|status|watch|carte|
serve|http|night|eval|redteam|export-memory|import-memory|lessons> ..."""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")


def main() -> None:
    p = argparse.ArgumentParser(prog="engine")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("index"); s.add_argument("--force", action="store_true"); s.add_argument("--vault")
    s = sub.add_parser("search"); s.add_argument("query"); s.add_argument("--vault", default="memoire"); s.add_argument("-k", type=int, default=8)
    s = sub.add_parser("brief"); s.add_argument("annonce"); s.add_argument("--json", action="store_true")
    s.add_argument("--local", action="store_true", help="juge local uniquement (rien ne sort de la machine)")
    s.add_argument("--provider", help="fournisseur LLM (défaut : config / BRAIN_PROVIDER)")
    s = sub.add_parser("learn"); s.add_argument("kind"); s.add_argument("text")
    s.add_argument("--titre", default=""); s.add_argument("--brief-id", type=int); s.add_argument("--source", default="agent")
    s = sub.add_parser("rate"); s.add_argument("brief_id", type=int); s.add_argument("rating", type=int); s.add_argument("--note", default="")
    sub.add_parser("status")
    s = sub.add_parser("watch"); s.add_argument("--once", action="store_true"); s.add_argument("--interval", type=int, default=60)
    sub.add_parser("carte")
    sub.add_parser("serve")
    s = sub.add_parser("http"); s.add_argument("--port", type=int, default=8765)
    s = sub.add_parser("night"); s.add_argument("steps", nargs="*", help="index names brief lessons proposals eval redteam export status (défaut : tout)")
    sub.add_parser("eval")
    sub.add_parser("redteam")
    sub.add_parser("export-memory")
    s = sub.add_parser("import-memory"); s.add_argument("--force", action="store_true", help="écrase la base locale même si non vide")
    s = sub.add_parser("lessons"); s.add_argument("--all", action="store_true")
    s.add_argument("--off", type=int); s.add_argument("--on", type=int); s.add_argument("--confirm", type=int)
    a = p.parse_args()

    if a.cmd == "index":
        from .indexer import index_all, index_one_locked
        res = index_one_locked(a.vault) if a.vault else index_all(force=a.force, wait=30)
        total = sum(r.get("indexed", 0) + r.get("unchanged", 0)
                    for r in (res if isinstance(res, list) else [res] if res else []))
        if total == 0:
            print("Aucune note à indexer pour l'instant : écris une première note "
                  "dans vault/permanent/ (ou dis « retiens… » à Claude), puis relance.")
    elif a.cmd == "search":
        from .search import search
        for h in search(a.query, a.vault, a.k):
            print(f"[{h['score']}] {h['relpath']} ({h['updated']})\n  {h['text'][:300].replace(chr(10), ' ')}\n")
    elif a.cmd == "brief":
        from . import config
        from .agent import brief, render
        prefer = a.provider or (getattr(config, "LOCAL_PROVIDER", "local") if a.local else None)
        d = brief(a.annonce, prefer=prefer)
        print(json.dumps(d, ensure_ascii=False, indent=1) if a.json else render(d))
    elif a.cmd == "learn":
        from .learn import learn
        print(learn(a.kind, a.text, a.titre, a.brief_id, source=a.source))
    elif a.cmd == "rate":
        from .learn import rate
        rate(a.brief_id, a.rating, a.note); print("ok")
    elif a.cmd == "watch":
        from .watch import run as watch
        watch(interval=a.interval, once=a.once)
    elif a.cmd == "carte":
        from .carte import ecrire
        ecrire(force=True)
    elif a.cmd == "status":
        from .store import stats
        print(json.dumps(stats(), ensure_ascii=False, indent=1))
    elif a.cmd == "serve":
        from .server import main as serve
        serve()
    elif a.cmd == "http":
        try:
            from .http import main as http
        except ImportError:
            sys.exit("module http absent de ce kit (porte HTTP locale non incluse)")
        http(a.port)
    elif a.cmd == "night":
        from .night import run
        run(a.steps or None)
    elif a.cmd == "eval":
        from .eval import run
        run()
    elif a.cmd == "redteam":
        from .redteam import run
        run()
    elif a.cmd == "export-memory":
        from .config import DATA_DIR
        from .store import export_memory
        print(export_memory(extra={"eval.json": DATA_DIR / "eval.json"}))
    elif a.cmd == "import-memory":
        from .store import import_memory
        print(json.dumps(import_memory(only_if_empty=not a.force), ensure_ascii=False, indent=1))
    elif a.cmd == "lessons":
        from .store import lessons, set_lesson
        if a.off: set_lesson(a.off, active=0)
        if a.on: set_lesson(a.on, active=1)
        if a.confirm: set_lesson(a.confirm, confirm=True)
        for l in lessons(not a.all):
            print(f"[{l['id']}] {'ON ' if l['active'] else 'off'} {l['created'][:10]} {l['source']:8} {l['text']}"
                  + (f"  (juges: {l['judges']})" if l['judges'] else ""))


if __name__ == "__main__":
    try:
        main()
    except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
        sys.exit(f"Service local injoignable ({e}). Pour indexer/chercher/briefer, "
                 "démarre ton serveur de modèles local (ex. Ollama) et vérifie "
                 "BRAIN_EMBED_URL / BRAIN_LOCAL_LLM_URL (voir engine/config.example.env).")
    except (ImportError, RuntimeError) as e:
        sys.exit(f"Erreur : {e}")
