"""Configuration du moteur.

Aucun chemin de machine, aucun secret ici : tout passe par des variables
d'environnement (voir ``config.example.env``) avec des valeurs par défaut
relatives au dépôt cloné. Les clés d'API ne sont lues que dans
l'environnement, jamais dans un fichier du vault ni du dépôt.
"""
from __future__ import annotations

import os
from pathlib import Path

# Racine du dépôt (le dossier qui contient engine/ et vault/).
REPO_ROOT = Path(__file__).resolve().parent.parent

# Vault Markdown. Par défaut : le gabarit ``vault/`` du dépôt.
VAULT_ROOT = Path(os.environ.get("BRAIN_VAULT", REPO_ROOT / "vault")).expanduser()

# État local du moteur (SQLite, verrou, jeton HTTP, noms privés) : hors vault,
# jamais versionné. Par défaut : engine/state/ (exclu par le .gitignore du kit).
DATA_DIR = Path(os.environ.get("BRAIN_DATA_DIR", Path(__file__).resolve().parent / "state")).expanduser()

# Registre des vaults logiques (racine commune par défaut : VAULT_ROOT).
# Adapte include/exclude à ton rangement ; garde l'exclusion du cerveau privé.
VAULTS = {
    "memoire": {
        "root": VAULT_ROOT,
        "include": ["permanent", "projects", "logs", "CERVEAU", "inbox"],
        "exclude_globs": [
            "CERVEAU/cerveau-prive/*",   # jamais indexé, jamais dans un prompt cloud
            "inbox/_engine/*",           # sorties du moteur, pas de la mémoire validée
            "inbox/_proposed/*",         # candidats non validés
            "inbox/_proposed-skills/*",
            "*/README.md",               # documentation du kit, pas de la mémoire
            "CERVEAU/cerveau-regle/*.json",       # magasins lus à part, pas des notes
            "CERVEAU/cerveau-procedures/*.json",
            "CERVEAU/vivant.json", "CERVEAU/vivant.md",  # état généré par watch
        ],
    },
    "regles": {
        "root": VAULT_ROOT,
        "include": ["permanent"],
        "only_globs": ["permanent/regle_*.md", "permanent/preference_*.md"],
        "exclude_globs": [],
    },
}

# Chemins toujours protégés (jamais lus ni servis), quel que soit le vault.
PROTECTED_PARTS = {".git", ".obsidian", "secrets", "node_modules", "state", "__pycache__", ".trash"}
PROTECTED_PREFIXES = ("_archive/", "CERVEAU/cerveau-prive/")

MAX_FILE_BYTES = int(os.environ.get("BRAIN_MAX_FILE_BYTES", "500000"))
CHUNK_CHARS = int(os.environ.get("BRAIN_CHUNK_CHARS", "1400"))
CHUNK_OVERLAP = int(os.environ.get("BRAIN_CHUNK_OVERLAP", "150"))
if not 0 <= CHUNK_OVERLAP < CHUNK_CHARS:
    raise ValueError("BRAIN_CHUNK_OVERLAP doit être >= 0 et < BRAIN_CHUNK_CHARS")

# ---------- Modèles locaux (serveur compatible /api/embed et /api/chat) ----------
EMBED_URL = os.environ.get("BRAIN_EMBED_URL", "http://localhost:11434").rstrip("/")
EMBED_MODEL = os.environ.get("BRAIN_EMBED_MODEL", "nomic-embed-text")
LOCAL_LLM_URL = os.environ.get("BRAIN_LOCAL_LLM_URL", EMBED_URL).rstrip("/")
LOCAL_LLM_MODEL = os.environ.get("BRAIN_LOCAL_LLM_MODEL", "qwen2.5:7b")

# ---------- Fournisseurs cloud génériques (compatibles chat/completions) ----------
# Deux emplacements indépendants pour pouvoir croiser les avis (conseil).
# Exemple fictif dans config.example.env ; aucune valeur réelle ici.
def _cloud(prefix: str) -> dict:
    return {
        "url": os.environ.get(f"{prefix}_URL", "").rstrip("/"),
        "api_key": os.environ.get(f"{prefix}_API_KEY", ""),
        # Plusieurs modèles séparés par des virgules = ordre de repli.
        "models": [m.strip() for m in os.environ.get(f"{prefix}_MODEL", "").split(",") if m.strip()],
    }


CLOUD_PROVIDERS = {
    "cloud": _cloud("BRAIN_CLOUD"),
    "cloud2": _cloud("BRAIN_CLOUD2"),
}
# Ordre par défaut d'un appel simple, et composition du conseil (avis croisés).
LLM_ORDER = [p.strip() for p in os.environ.get("BRAIN_LLM_ORDER", "cloud,cloud2,local").split(",") if p.strip()]
COUNCIL = [p.strip() for p in os.environ.get("BRAIN_COUNCIL", "cloud,cloud2,local").split(",") if p.strip()]
COUNCIL_MIN_AGREE = int(os.environ.get("BRAIN_COUNCIL_MIN_AGREE", "2"))

# ---------- Confidentialité ----------
# Motifs de CHEMIN qui ne sortent jamais vers un fournisseur cloud.
# Génériques par catégorie ; ajoute les tiens, retire ceux qui ne te concernent pas.
PRIVATE_PATTERNS = [
    r"cerveau-prive",
    # personnel / finances
    r"situation[_-]personnelle", r"tresorerie", r"\bfinances?\b", r"\bbudget\b",
    r"\bbanque\b", r"\bimpots?\b", r"\bcredit\b", r"\bsalaire\b",
    r"\bcandidatures?\b", r"\bcv[-_/]",
    # nominatif tiers (clients, prospects, contacts)
    r"\bcrm\b", r"prospect", r"prospection", r"\bcontacts?[-_/]", r"\bclients?[-_/]",
    r"\boutbox\b",
    # infra sensible / données brutes
    r"\bsecrets?\b", r"\.csv$", r"\.key$", r"\.pem$",
]
# Noms de tiers à masquer dans tout texte envoyé au cloud : un par ligne,
# dans l'état local (hors git). Fichier absent = aucun masquage de noms.
PRIVATE_NAMES_FILE = Path(os.environ.get("BRAIN_PRIVATE_NAMES", DATA_DIR / "private-names.txt")).expanduser()

# ---------- Écriture ----------
# Le moteur n'écrit dans le vault que des candidats, jamais de la mémoire durable.
WRITE_DIR = VAULT_ROOT / "inbox" / "_engine"

# ---------- Gouvernance des leçons ----------
LESSONS_MAX_ACTIVE = int(os.environ.get("BRAIN_LESSONS_MAX_ACTIVE", "20"))
LESSONS_TTL_DAYS = int(os.environ.get("BRAIN_LESSONS_TTL_DAYS", "60"))

# ---------- Fichiers d'état ----------
STATE_DB = DATA_DIR / "engine.sqlite"
EXPORT_DIR = Path(os.environ.get("BRAIN_EXPORT_DIR", VAULT_ROOT / "CERVEAU" / "engine")).expanduser()
GRAPH_PATH = Path(os.environ.get("BRAIN_GRAPH_PATH", VAULT_ROOT / "CERVEAU" / "graphe-cerveau.json")).expanduser()
RULES_PATH = Path(os.environ.get(
    "BRAIN_RULES_PATH", VAULT_ROOT / "CERVEAU" / "cerveau-regle" / "regles.json")).expanduser()
PROCEDURES_PATH = Path(os.environ.get(
    "BRAIN_PROCEDURES_PATH", VAULT_ROOT / "CERVEAU" / "cerveau-procedures" / "procedures.json")).expanduser()
# Dépôt de la bibliothèque de graphe, si elle n'est pas installée comme paquet.
SYNAPSE_ROOT = os.environ.get("SYNAPSE_ROOT", "")

HTTP_PORT = int(os.environ.get("BRAIN_HTTP_PORT", "8765"))


def ensure_data_dir() -> Path:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return DATA_DIR

# ---------- Réglages lus par les autres modules du moteur ----------
# Fournisseur par défaut d'un briefing, et fournisseur local (données privées).
DEFAULT_PROVIDER = os.environ.get("BRAIN_PROVIDER", "local")
LOCAL_PROVIDER = "local"
# Termes trop génériques pour désigner un sujet (ton prénom, celui de ton
# agent…) : déclarés par l'utilisateur, jamais en dur dans le kit.
OWNER_TERMS = [t.strip() for t in os.environ.get("BRAIN_OWNER_TERMS", "").split(",") if t.strip()]
# Mots-clés privés supplémentaires pour le tri des apprentissages.
PRIVATE_KEYWORDS = [t.strip() for t in os.environ.get("BRAIN_PRIVATE_KEYWORDS", "").split(",") if t.strip()]
# Ids de règles de sécurité forcées, fichiers supplémentaires à relire en
# revue de code : vides par défaut, à remplir dans ta copie.
SECURITY_RULE_IDS: list[str] = []
REDTEAM_EXTRA_FILES: list[str] = []
