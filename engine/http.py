"""Porte HTTP locale du moteur, bibliothèque standard uniquement.

Pour les outils qui ne parlent pas le protocole de l'agent principal.
Local uniquement (127.0.0.1), durci par construction :

- en-tête Host vérifié (127.0.0.1 / localhost) : pas de DNS rebinding ;
- tout POST exige ``Content-Type: application/json`` ET l'en-tête
  ``X-Brain-Token: <jeton>`` ; le jeton est généré au premier démarrage
  dans l'état local (http.token), donc une page web tierce ne peut ni le
  lire ni forcer un pré-vol ;
- la lecture de fichier passe par le sandbox du vault et refuse les
  chemins privés (privacy.is_private) : le cerveau privé n'est pas servi.

Routes :
  GET  /api/ping            GET /status
  GET  /search?q=&vault=&k= POST /search {"q": ..., "vault": ..., "k": ...}
  GET  /read?path=<relatif au vault>

Lancer depuis la racine du dépôt : python -m engine.http
"""
from __future__ import annotations

import json
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import config, privacy, store
from . import search as search_mod
from .vaults import read_text, safe_path

ALLOWED_HOSTS = {"127.0.0.1", "localhost"}


def _token() -> str:
    """Jeton persistant dans l'état local ; régénérable en supprimant le fichier."""
    config.ensure_data_dir()
    token_file = Path(config.DATA_DIR) / "http.token"
    try:
        t = token_file.read_text(encoding="utf-8").strip()
        if len(t) >= 24:
            return t
    except Exception:
        pass
    t = secrets.token_urlsafe(24)
    token_file.write_text(t, encoding="utf-8")
    return t


class Handler(BaseHTTPRequestHandler):
    server_version = "the-brain-of-ia-engine/0.1"

    # -- utilitaires --
    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _guard(self) -> bool:
        host = (self.headers.get("host") or "").split(":")[0].lower()
        if host not in ALLOWED_HOSTS:
            self._json(403, {"error": "host non autorisé"})
            return False
        if self.command == "POST":
            ctype = (self.headers.get("content-type") or "").split(";")[0].strip().lower()
            if ctype != "application/json" or self.headers.get("x-brain-token") != _token():
                self._json(403, {"error": "jeton manquant ou invalide"})
                return False
        return True

    def log_message(self, *args) -> None:  # silence : pas de journal d'accès
        pass

    # -- routes --
    def do_GET(self) -> None:
        if not self._guard():
            return
        url = urlparse(self.path)
        qs = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            if url.path == "/api/ping":
                self._json(200, {"ok": True})
            elif url.path == "/status":
                self._json(200, store.stats())
            elif url.path == "/search":
                k = max(1, min(30, int(qs.get("k", 8))))
                self._json(200, search_mod.search(qs.get("q", ""),
                                                  qs.get("vault", "memoire"), k))
            elif url.path == "/read":
                relpath = qs.get("path", "")
                if privacy.is_private(relpath):
                    self._json(403, {"error": "chemin privé"})
                    return
                text = read_text(safe_path(relpath))
                self._send(200, text.encode("utf-8"), "text/plain; charset=utf-8")
            else:
                self._json(404, {"error": "route inconnue"})
        except (PermissionError, FileNotFoundError, ValueError, OSError) as e:
            self._json(403, {"error": str(e)})
        except Exception as e:  # noqa: BLE001 - réponse propre plutôt que connexion coupée
            self._json(500, {"error": f"{type(e).__name__}: {e}"})

    def do_POST(self) -> None:
        if not self._guard():
            return
        url = urlparse(self.path)
        try:
            length = int(self.headers.get("content-length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
            if url.path == "/search":
                k = max(1, min(30, int(body.get("k", 8))))
                self._json(200, search_mod.search(str(body.get("q", "")),
                                                  str(body.get("vault", "memoire")), k))
            else:
                self._json(404, {"error": "route inconnue"})
        except Exception as e:  # noqa: BLE001
            self._json(500, {"error": f"{type(e).__name__}: {e}"})


def main(port: int | None = None) -> None:
    server = ThreadingHTTPServer(("127.0.0.1", port or config.HTTP_PORT), Handler)
    print(f"moteur HTTP local sur http://127.0.0.1:{server.server_address[1]}")
    server.serve_forever()


if __name__ == "__main__":
    main()
