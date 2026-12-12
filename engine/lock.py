"""Verrou d'écriture de l'index : un seul indexeur à la fois.

Tous les déclencheurs (hook de session, tâche de nuit, réindexation manuelle,
serveur HTTP) passent par ``index_lock()``. Le verrou est un fichier
``index.lock`` dans l'état local, contenant pid + horodatage (+ heure de
création du processus sous Windows, pour distinguer un PID réutilisé).
Un verrou périmé (processus mort ou trop vieux) est repris.
"""
from __future__ import annotations

import os
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from . import config

STALE_SECONDS = 4 * 3600


def _lock_path() -> Path:
    return Path(config.DATA_DIR) / "index.lock"


class Locked(RuntimeError):
    """Un autre processus indexe déjà."""


def _proc_start(pid: int) -> int | None:
    """Heure de création du processus (Windows uniquement) : avec le PID,
    elle identifie un processus sans ambiguïté. 0 = PID inexistant,
    None = inconnu (autre plateforme ou accès refusé)."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes
        k = ctypes.windll.kernel32  # type: ignore[attr-defined]
        h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            # 87 = ERROR_INVALID_PARAMETER : le PID n'existe plus.
            return 0 if k.GetLastError() == 87 else None
        try:
            c, e, kt, ut = (wintypes.FILETIME() for _ in range(4))
            if not k.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(e),
                                     ctypes.byref(kt), ctypes.byref(ut)):
                return None
            return (c.dwHighDateTime << 32) | c.dwLowDateTime
        finally:
            k.CloseHandle(h)
    except Exception:
        return None


def _pid_alive(pid: int, start: int | None) -> bool:
    s = _proc_start(pid)
    if s == 0:
        return False
    if s is not None:
        return start is None or s == start
    if sys.platform == "win32":
        return True  # accès refusé : dans le doute, vivant, on ne vole pas le verrou
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _read() -> tuple[int, float, int | None] | None:
    try:
        parts = _lock_path().read_text(encoding="utf-8").split()
        return int(parts[0]), float(parts[1]), (int(parts[2]) if len(parts) > 2 else None)
    except Exception:
        return None


@contextmanager
def index_lock(wait_seconds: float = 0.0):
    """Prend le verrou (attend jusqu'à ``wait_seconds``), sinon lève Locked."""
    config.ensure_data_dir()
    lock = _lock_path()
    deadline = time.time() + wait_seconds
    while True:
        cur = _read()
        if cur:
            pid, ts, start = cur
            if time.time() - ts > STALE_SECONDS or not _pid_alive(pid, start):
                lock.unlink(missing_ok=True)  # verrou périmé / processus mort
            elif time.time() < deadline:
                time.sleep(0.2)
                continue
            else:
                raise Locked(f"index déjà en cours (pid {pid} depuis {int(time.time() - ts)}s)")
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            time.sleep(0.1)  # course perdue de justesse : on relit
            continue
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(f"{os.getpid()} {time.time()} {_proc_start(os.getpid()) or ''}".strip())
        break
    try:
        yield
    finally:
        cur = _read()
        if cur and cur[0] == os.getpid():
            lock.unlink(missing_ok=True)
