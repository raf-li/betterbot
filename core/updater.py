# Copyright (c) 2026 Rafli.

import subprocess
import threading
import time
from core.logger import get_logger

log = get_logger("core.updater")

# Cached result — updated in background thread so /api/status never blocks
_update_available: bool = False
_last_check: float = 0.0
_CHECK_INTERVAL: float = 1800.0  # Re-check every 30 minutes
_lock = threading.Lock()


def get_update_available() -> bool:
    """
    Returns the cached result of the last update check.
    Spawns a background thread to refresh if the cache is stale.
    Never blocks the caller.
    """
    global _last_check
    with _lock:
        stale = (time.time() - _last_check) > _CHECK_INTERVAL

    if stale:
        t = threading.Thread(target=_refresh_cache, daemon=True)
        t.start()

    return _update_available


def check_now() -> bool:
    """
    Force an immediate synchronous check (called manually on demand).
    Blocks the caller until the check is complete.
    """
    _refresh_cache()
    return _update_available


def _refresh_cache() -> None:
    """
    Runs git fetch + git status and updates the module-level cache.
    Safe to run in a background thread.
    """
    global _update_available, _last_check
    result = _check_core_updates()
    with _lock:
        _update_available = result
        _last_check = time.time()


def _check_core_updates() -> bool:
    """
    Checks if there are updates available on the remote Github repository.
    Runs `git fetch origin main` followed by `git status -uno`.
    Returns True if the branch is behind origin/main.
    """
    try:
        subprocess.run(
            ["git", "fetch", "origin", "main"],
            capture_output=True, check=False, timeout=15
        )
        result = subprocess.run(
            ["git", "status", "-uno"],
            capture_output=True, text=True, check=False, timeout=10
        )
        if "Your branch is behind" in result.stdout:
            log.info("Core update is available on GitHub.")
            return True
        return False
    except FileNotFoundError:
        log.warning("Git is not installed or not in PATH. Core update check skipped.")
        return False
    except subprocess.TimeoutExpired:
        log.warning("Git update check timed out.")
        return False
    except Exception as e:
        log.error(f"Failed to check for core updates: {e}")
        return False
