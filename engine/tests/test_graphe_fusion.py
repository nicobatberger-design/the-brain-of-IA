"""Tests de l'adaptateur graphe, sur données entièrement fictives.

Version publique du test de fusion d'origine : le test historique comparait
deux implémentations sur un vault réel (golden) — impossible et indésirable
dans un kit public. Ici on vérifie ce qui doit rester vrai partout :
traduction anglais -> français, schéma de sortie, voisinage, chargement des
magasins JSON du kit, exclusion du cerveau privé du parcours.

Lancer depuis la racine du dépôt :
    python -m unittest discover -s engine/tests -v
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from engine import config, graphe, vaults  # noqa: E402

# Graphe fictif au format synapse (anglais) : un personnage inventé, Alex,
# une règle inventée, une note qui la prouve.
GRAPH_EN = {
    "meta": {"generated": "2026-01-01 00:00", "version": 1,
             "node_count": 3, "edge_count": 2},
    "nodes": [
        {"id": "rule:reponses-courtes", "type": "rule",
         "title": "Répondre en phrases courtes en déplacement"},
        {"id": "note:permanent/preferences-exemple", "type": "note",
         "title": "Préférences d'Alex (fictif)"},
        {"id": "project:exemple", "type": "project", "title": "Projet exemple"},
    ],
    "edges": [
        {"from": "rule:reponses-courtes",
         "to": "note:permanent/preferences-exemple", "type": "proves"},
        {"from": "rule:reponses-courtes", "to": "project:exemple",
         "type": "concerns"},
    ],
}


class TestTraduction(unittest.TestCase):
    def test_schema_sortie(self):
        g = graphe.traduire(GRAPH_EN)
        self.assertEqual(set(g), {"meta", "noeuds", "aretes"})
        self.assertEqual(set(g["meta"]),
                         {"genere", "version", "nb_noeuds", "nb_aretes"})
        self.assertEqual(g["meta"]["nb_noeuds"], len(g["noeuds"]))
        self.assertEqual(g["meta"]["nb_aretes"], len(g["aretes"]))
        self.assertTrue(all(set(n) == {"id", "type", "titre"} for n in g["noeuds"]))
        self.assertTrue(all(set(a) == {"de", "vers", "type"} for a in g["aretes"]))
        self.assertEqual([n["id"] for n in g["noeuds"]],
                         sorted(n["id"] for n in g["noeuds"]))

    def test_ids_et_types_traduits(self):
        g = graphe.traduire(GRAPH_EN)
        ids = {n["id"] for n in g["noeuds"]}
        self.assertIn("regle:reponses-courtes", ids)
        self.assertIn("projet:exemple", ids)
        self.assertFalse(any(i.startswith(("rule:", "project:")) for i in ids))
        types = {a["type"] for a in g["aretes"]}
        self.assertEqual(types, {"prouve_par", "concerne"})
        regle = next(n for n in g["noeuds"] if n["id"].startswith("regle:"))
        self.assertEqual(regle["type"], "regle")

    def test_aretes_referencent_des_noeuds_existants(self):
        g = graphe.traduire(GRAPH_EN)
        ids = {n["id"] for n in g["noeuds"]}
        self.assertTrue(all(a["de"] in ids and a["vers"] in ids
                            for a in g["aretes"]))


class TestVoisins(unittest.TestCase):
    def test_voisins_format_francais(self):
        # Repli local forcé : le test ne dépend pas de synapse installé.
        original = graphe._importer_synapse

        def absent():
            raise ImportError("synapse absent (test)")

        graphe._importer_synapse = absent
        try:
            g = graphe.traduire(GRAPH_EN)
            res = graphe.voisins("regle:reponses-courtes", 1, g)
        finally:
            graphe._importer_synapse = original
        self.assertEqual(set(res), {"centre", "noeuds", "aretes"})
        self.assertEqual(res["centre"], "regle:reponses-courtes")
        self.assertEqual(len(res["noeuds"]), 3)
        self.assertEqual(len(res["aretes"]), 2)


class TestMagasinsEtParcours(unittest.TestCase):
    def test_charger_brain_regles_fictives(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "regles.json"
            p.write_text(json.dumps({"regles": [
                {"id": "exemple-1", "enonce": "Règle fictive d'Alex.",
                 "preuve": "permanent/preferences-exemple.md"},
                {"id": "exemple-archivee", "enonce": "Ancienne règle fictive.",
                 "statut": "archivee"},
            ]}), encoding="utf-8")
            entries = graphe._charger_brain(p, "rule")
        self.assertEqual(len(entries), 1)  # l'archivée n'est pas un nœud vivant
        self.assertEqual(entries[0]["title"], "Règle fictive d'Alex.")
        self.assertIn("preferences-exemple", entries[0]["source"])

    def test_cerveau_prive_hors_parcours(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "permanent").mkdir()
            (root / "CERVEAU" / "cerveau-prive").mkdir(parents=True)
            (root / "permanent" / "note-exemple.md").write_text(
                "# Note fictive\n", encoding="utf-8")
            (root / "CERVEAU" / "cerveau-prive" / "secret-exemple.md").write_text(
                "# Ne doit jamais apparaître\n", encoding="utf-8")
            old = (config.VAULT_ROOT, vaults.VAULT_ROOT, vaults.VAULTS)
            try:
                config.VAULT_ROOT = root
                vaults.VAULT_ROOT = root
                vaults.VAULTS = {
                    "memoire": {"root": root, "include": ["permanent", "CERVEAU"],
                                "exclude_globs": ["CERVEAU/cerveau-prive/*"]},
                    "regles": {"root": root, "include": ["permanent"],
                               "only_globs": ["permanent/regle_*.md"]},
                }
                chemins = [vaults.rel(p) for p in graphe._chemins_memoire()]
            finally:
                config.VAULT_ROOT, vaults.VAULT_ROOT, vaults.VAULTS = old
        self.assertIn("permanent/note-exemple.md", chemins)
        self.assertFalse(any("cerveau-prive" in c for c in chemins))


if __name__ == "__main__":
    unittest.main()
