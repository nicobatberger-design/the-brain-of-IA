"""Tests de la double barrière de confidentialité, exemples fictifs."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from engine import config, privacy  # noqa: E402


class TestPrivacy(unittest.TestCase):
    def test_chemin_prive_par_motif(self):
        self.assertTrue(privacy.is_private("CERVEAU/cerveau-prive/note.md"))
        self.assertTrue(privacy.is_private("permanent/finances-exemple.md"))
        self.assertFalse(privacy.is_private("permanent/note-exemple.md"))

    def test_frontmatter_confidentiel(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "note.md").write_text(
                "---\ntitle: Exemple fictif\nconfidentiel: true\n---\n\nTexte.\n",
                encoding="utf-8")
            old = config.VAULT_ROOT
            config.VAULT_ROOT = root
            try:
                self.assertTrue(privacy.is_private("note.md"))
            finally:
                config.VAULT_ROOT = old

    def test_scrub_masque_les_identifiants(self):
        texte = ("Écrire à alex.exemple@example.com ou au 06 12 34 56 78, "
                 "montant 1 200 euros, voir https://alex:motdepasse@example.com/x")
        nettoye = privacy.scrub(texte)
        self.assertNotIn("alex.exemple@example.com", nettoye)
        self.assertNotIn("06 12 34 56 78", nettoye)
        self.assertNotIn("1 200", nettoye)
        self.assertNotIn("motdepasse", nettoye)
        self.assertEqual(privacy.scrub(nettoye), nettoye)  # idempotent

    def test_looks_private_et_split(self):
        hits = [
            {"relpath": "permanent/note-exemple.md", "text": "Note fictive sans identifiant."},
            {"relpath": "permanent/autre.md",
             "text": "Contacts fictifs : a@example.com et b@example.com"},
        ]
        pub, priv = privacy.split(hits)
        self.assertEqual(len(pub), 1)
        self.assertEqual(len(priv), 1)

    def test_fournisseur_local(self):
        self.assertTrue(privacy.provider_is_local("local"))
        self.assertTrue(privacy.provider_is_local("local:modele-exemple"))
        self.assertFalse(privacy.provider_is_local("cloud"))


if __name__ == "__main__":
    unittest.main()
