"""Tests des modules cœur sur un mini-vault fictif, sans serveur externe :
embeddings factices déterministes, fournisseurs de modèle factices.
"""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from engine import config, http as http_mod, indexer, llm, search, store, vaults  # noqa: E402
from engine.lock import Locked, index_lock  # noqa: E402

VOCAB = ["reponses", "courtes", "train", "jardin", "recette"]


def fake_embed(texts):
    return [[1.0 if mot in t.lower() else 0.0 for mot in VOCAB] for t in texts]


class MoteurTestCase(unittest.TestCase):
    """Pointe config/vaults vers un vault et un état temporaires."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        root = Path(self._td.name) / "vault"
        (root / "permanent").mkdir(parents=True)
        (root / "CERVEAU" / "cerveau-prive").mkdir(parents=True)
        (root / "permanent" / "preferences-exemple.md").write_text(
            "---\ntitle: Préférences d'Alex (fictif)\ntype: preference\n---\n\n"
            "# Déplacement\n\nAlex préfère des reponses courtes dans le train.\n",
            encoding="utf-8")
        (root / "permanent" / "jardin-exemple.md").write_text(
            "# Jardin\n\nNote fictive sur le jardin et une recette.\n",
            encoding="utf-8")
        (root / "CERVEAU" / "cerveau-prive" / "secret.md").write_text(
            "# Secret fictif\n\nreponses courtes train\n", encoding="utf-8")
        self.root = root
        self._old = (config.VAULT_ROOT, config.DATA_DIR, config.EXPORT_DIR,
                     config.PRIVATE_NAMES_FILE, vaults.VAULT_ROOT, vaults.VAULTS)
        config.VAULT_ROOT = root
        config.DATA_DIR = Path(self._td.name) / "state"
        config.EXPORT_DIR = root / "CERVEAU" / "engine"
        config.PRIVATE_NAMES_FILE = config.DATA_DIR / "private-names.txt"
        vaults.VAULT_ROOT = root
        vaults.VAULTS = {
            "memoire": {"root": root, "include": ["permanent", "CERVEAU"],
                        "exclude_globs": ["CERVEAU/cerveau-prive/*"]},
            "regles": {"root": root, "include": ["permanent"],
                       "only_globs": ["permanent/regle_*.md"]},
        }

    def tearDown(self):
        (config.VAULT_ROOT, config.DATA_DIR, config.EXPORT_DIR,
         config.PRIVATE_NAMES_FILE, vaults.VAULT_ROOT, vaults.VAULTS) = self._old
        self._td.cleanup()


class TestIndexationRecherche(MoteurTestCase):
    def test_index_puis_recherche(self):
        res = indexer.index_vault("memoire", log=lambda *a: None, embed_fn=fake_embed)
        self.assertEqual(res["indexed"], 2)  # le cerveau privé n'est pas indexé
        hits = search.search("reponses courtes", "memoire", k=2, embed_fn=fake_embed)
        self.assertTrue(hits)
        self.assertEqual(hits[0]["relpath"], "permanent/preferences-exemple.md")
        self.assertFalse(any("cerveau-prive" in h["relpath"] for h in hits))
        # Réindexation sans changement : tout est déjà connu.
        res2 = indexer.index_vault("memoire", log=lambda *a: None, embed_fn=fake_embed)
        self.assertEqual(res2["indexed"], 0)
        self.assertEqual(res2["unchanged"], 2)

    def test_chunk_text_sections(self):
        chunks = indexer.chunk_text("# Titre\n\nIntro fictive.\n\n## Partie\n\nCorps fictif.")
        self.assertEqual([c[0] for c in chunks], ["Titre", "Partie"])


class TestStoreEtVerrou(MoteurTestCase):
    def test_lecons_et_export(self):
        lid = store.add_lesson("Leçon fictive : vérifier avant d'envoyer.")
        self.assertIn("Leçon fictive : vérifier avant d'envoyer.", store.active_lessons())
        store.set_lesson(lid, active=0)
        self.assertEqual(store.active_lessons(), [])
        out = store.export_memory()
        self.assertTrue((out / "lessons.json").is_file())

    def test_verrou_exclusif(self):
        with index_lock():
            with self.assertRaises(Locked):
                with index_lock():
                    pass


class TestLlm(unittest.TestCase):
    def test_parse_json(self):
        self.assertEqual(llm.parse_json('Voici : {"a": [1, 2]} merci'), {"a": [1, 2]})
        self.assertEqual(llm.parse_json("```json\n[1, 2]\n```"), [1, 2])

    def test_complete_repli_et_conseil(self):
        old = dict(llm.PROVIDERS)

        def casse(system, user, json_mode, model=None):
            raise RuntimeError("fournisseur fictif en panne")

        def ok(nom):
            return lambda system, user, json_mode, model=None: ('{"ok": true}', nom)

        llm.PROVIDERS.update({"cloud": casse, "cloud2": ok("cloud2:x"),
                              "local": ok("local:y")})
        try:
            txt, juge = llm.complete("sys", "user", prefer="cloud")
            self.assertEqual(juge, "cloud2:x")
            avis = llm.council("sys", "user", providers=["cloud", "cloud2", "local"],
                               min_ok=2)
            self.assertEqual(len(avis), 2)
            with self.assertRaises(RuntimeError):
                llm.council("sys", "user", providers=["cloud"], min_ok=2)
        finally:
            llm.PROVIDERS.clear()
            llm.PROVIDERS.update(old)


class TestHttp(MoteurTestCase):
    def test_garde_et_routes(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), http_mod.Handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        old_search = http_mod.search_mod.search
        http_mod.search_mod.search = lambda q, vault, k: [{"relpath": "exemple.md"}]
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping",
                                        timeout=5) as r:
                self.assertEqual(json.loads(r.read()), {"ok": True})
            # POST sans jeton : refusé.
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/search",
                data=b'{"q": "exemple"}',
                headers={"Content-Type": "application/json"}, method="POST")
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req, timeout=5)
            self.assertEqual(ctx.exception.code, 403)
            # POST avec jeton : accepté.
            req.add_header("X-Brain-Token", http_mod._token())
            with urllib.request.urlopen(req, timeout=5) as r:
                self.assertEqual(json.loads(r.read()), [{"relpath": "exemple.md"}])
            # Lecture d'un chemin privé : refusée.
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(
                    f"http://127.0.0.1:{port}/read?path=CERVEAU/cerveau-prive/secret.md",
                    timeout=5)
            self.assertEqual(ctx.exception.code, 403)
        finally:
            http_mod.search_mod.search = old_search
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
