"""Fournisseurs de modèle de langage, génériques et paramétrables.

Trois emplacements, aucun fournisseur imposé, aucune clé dans le code :

- ``local``  : serveur sur ta machine, compatible ``/api/chat``. Gratuit,
  hors ligne. C'est le seul fournisseur autorisé sur les données privées.
- ``cloud``  : endpoint compatible chat/completions, configuré par
  BRAIN_CLOUD_URL / BRAIN_CLOUD_API_KEY / BRAIN_CLOUD_MODEL
  (plusieurs modèles séparés par des virgules = ordre de repli).
- ``cloud2`` : second endpoint indépendant (BRAIN_CLOUD2_*), pour croiser
  les avis. Non configuré = simplement absent de la rotation.

``complete()`` : un seul juge, avec ordre de repli.
``council()``  : plusieurs juges indépendants en parallèle, pour tout ce qui
                 modifie le cerveau (leçons, propositions, contradictions).
                 On ne modifie rien sur un seul avis.

Avant tout envoi cloud, le texte doit passer par privacy.scrub() et les
extraits privés doivent être écartés (privacy.split) : ce module ne décide
pas de la confidentialité, il transporte.
"""
from __future__ import annotations

import json
import queue
import re
import threading
import time
import urllib.error
import urllib.request

from . import config


def _post_json(url: str, body: dict, headers: dict | None = None,
               timeout: float = 120) -> dict:
    req = urllib.request.Request(
        url, data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", **(headers or {})}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _local(system: str, user: str, json_mode: bool,
           model: str | None = None) -> tuple[str, str]:
    m = model or config.LOCAL_LLM_MODEL
    body = {"model": m, "stream": False,
            "options": {"temperature": 0.2, "num_ctx": 16384},
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}]}
    if json_mode:
        body["format"] = "json"
    data = _post_json(f"{config.LOCAL_LLM_URL}/api/chat", body, timeout=900)
    return data["message"]["content"], f"local:{m}"


def _make_cloud(name: str):
    def call(system: str, user: str, json_mode: bool,
             model: str | None = None) -> tuple[str, str]:
        cfg = config.CLOUD_PROVIDERS[name]
        if not cfg["url"] or not cfg["api_key"] or not (model or cfg["models"]):
            raise RuntimeError(f"{name}: non configuré (voir config.example.env)")
        last = None
        for m in ([model] if model else cfg["models"]):
            body = {"model": m, "temperature": 0.2,
                    "messages": [
                        {"role": "system",
                         "content": system + ("\nRéponds uniquement en JSON valide."
                                              if json_mode else "")},
                        {"role": "user", "content": user}]}
            try:
                data = _post_json(cfg["url"], body,
                                  headers={"Authorization": f"Bearer {cfg['api_key']}"},
                                  timeout=120)
                return data["choices"][0]["message"]["content"], f"{name}:{data.get('model', m)}"
            except urllib.error.HTTPError as e:
                last = f"{m}: HTTP {e.code}"
                if e.code not in (404, 429, 502, 503):
                    break
            except Exception as e:  # noqa: BLE001 - repli sur le modèle suivant
                last = f"{m}: {e}"
        raise RuntimeError(f"{name} indisponible ({last})")
    return call


PROVIDERS = {"local": _local, "cloud": _make_cloud("cloud"), "cloud2": _make_cloud("cloud2")}


def _split_name(name: str) -> tuple[str, str | None]:
    base, _, model = name.partition(":")
    return base, model or None


def complete(system: str, user: str, json_mode: bool = False, prefer: str = "cloud",
             providers: list[str] | None = None) -> tuple[str, str]:
    """Un juge, avec repli. ``providers`` = ordre explicite ; sinon ``prefer``
    d'abord, puis l'ordre de config. ``providers=["local"]`` = mode local
    strict (données privées)."""
    if providers:
        order = providers
    else:
        order = [prefer] + [p for p in config.LLM_ORDER if p != prefer]
    errors = []
    for name in order:
        base, model = _split_name(name)
        fn = PROVIDERS.get(base)
        if not fn:
            continue
        try:
            return fn(system, user, json_mode, model)
        except Exception as e:  # noqa: BLE001 - on essaie le fournisseur suivant
            errors.append(str(e))
    raise RuntimeError("aucun modèle disponible : " + " | ".join(errors))


def council(system: str, user: str, json_mode: bool = True,
            providers: list[str] | None = None,
            min_ok: int | None = None) -> list[tuple[str, str]]:
    """Plusieurs juges indépendants, en parallèle. Retourne [(juge, texte)]
    pour ceux qui ont répondu ; lève si moins de ``min_ok`` réponses.

    Dès que le quorum est atteint, les retardataires (souvent le modèle local
    sur CPU) ont un délai de grâce, pas un quart d'heure. Threads daemon :
    un juge encore en train de répondre n'empêche pas le processus de finir.
    """
    names = providers or config.COUNCIL
    quorum = config.COUNCIL_MIN_AGREE if min_ok is None else min_ok
    grace_seconds, hard_seconds = 120, 600
    results: queue.Queue[tuple[str, str]] = queue.Queue()

    def worker(name: str) -> None:
        base, model = _split_name(name)
        try:
            txt, judge = PROVIDERS[base](system, user, json_mode, model)
            results.put((judge, txt))
        except Exception as e:  # noqa: BLE001 - rapporté comme avis en erreur
            results.put((f"{name}:ERREUR", f"__error__ {e}"))

    for n in names:
        threading.Thread(target=worker, args=(n,), daemon=True).start()
    out: list[tuple[str, str]] = []
    t0 = time.time()
    quorum_at = None
    received = 0
    while received < len(names):
        budget = hard_seconds - (time.time() - t0)
        if quorum_at is not None:
            budget = min(budget, grace_seconds - (time.time() - quorum_at))
        if budget <= 0:
            break
        try:
            out.append(results.get(timeout=budget))
            received += 1
        except queue.Empty:
            break
        if quorum_at is None and sum(
                1 for o in out if not o[1].startswith("__error__")) >= quorum:
            quorum_at = time.time()
    ok = [o for o in out if not o[1].startswith("__error__")]
    if len(ok) < quorum:
        raise RuntimeError("conseil insuffisant : " +
                           " | ".join(f"{n} -> {t[:80]}" for n, t in out))
    return ok


def family(judge: str) -> str:
    """Famille d'un juge, pour compter des votes indépendants : deux modèles
    servis par le même emplacement cloud ne comptent que pour une voix.
    Si tes deux emplacements pointent en fait vers le même fournisseur,
    configure un seul des deux."""
    return judge.split(":", 1)[0].lower()


def parse_json(txt: str):
    """Extrait le JSON d'une réponse de modèle, même entouré de texte ou de
    clôtures Markdown. On prend la forme la plus extérieure : celle qui
    s'ouvre en premier (objet ou liste)."""
    txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", txt.strip())
    try:
        return json.loads(txt)
    except Exception:
        pass
    openings = [i for i in (txt.find("{"), txt.find("[")) if i >= 0]
    if openings:
        start = min(openings)
        end = txt.rfind("}" if txt[start] == "{" else "]")
        if end > start:
            return json.loads(txt[start:end + 1])
    return json.loads(txt)
