# Copyright (c) 2026 Rafli.

"""
core/module_store.py — BetterBot Module Store

Handles fetching the remote module registry, installing, updating,
and deleting community modules from GitHub.

Registry format (registry.json hosted on GitHub):
[
  {
    "folder": "tickets",
    "name": "Ticket Support",
    "version": "1.2.0",
    "author": "Rafli",
    "description": "Support ticket system for TeamTalk.",
    "min_core_version": "1.0.0",
    "files": ["__init__.py", "module.ini", "locales/en.json"]
  }
]
"""

from __future__ import annotations

import os
import json
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from core.logger import get_logger

if TYPE_CHECKING:
    from core.engine import BotEngine

log = get_logger("core.module_store")

try:
    import requests as _requests
    _HAS_REQUESTS = True
except ImportError:
    _HAS_REQUESTS = False
    log.warning("'requests' package not installed. Module Store will be unavailable.")


class ModuleStore:
    """
    Communicates with a remote GitHub-hosted module registry.
    Provides install, update, and delete operations for community modules,
    triggering the hot-reload system automatically after changes.
    """

    def __init__(self, bot: "BotEngine") -> None:
        self.bot = bot

    @property
    def _registry_url(self) -> str:
        return self.bot._config.get("module_store", {}).get("registry_url", "")

    @property
    def _raw_base_url(self) -> str:
        return self.bot._config.get("module_store", {}).get("raw_base_url", "")

    @property
    def _modules_dir(self) -> Path:
        return Path(self.bot._config.get("bot", {}).get("modules_dir", "modules"))

    # ── Public API ──────────────────────────────────────────────────────────

    def fetch_registry(self) -> List[Dict[str, Any]]:
        """
        Downloads and returns the registry.json from the remote store.
        Raises RuntimeError on network or parse failure.
        """
        self._require_requests()
        if not self._registry_url:
            raise RuntimeError(
                "module_store.registry_url is not set in config.json."
            )

        try:
            resp = _requests.get(self._registry_url, timeout=10)
            resp.raise_for_status()
            registry = resp.json()
            log.info(f"Fetched module registry: {len(registry)} module(s) found.")
            return registry
        except Exception as e:
            raise RuntimeError(f"Failed to fetch registry: {e}") from e

    def install_module(self, folder: str) -> Dict[str, Any]:
        """
        Downloads a module from the remote store and installs it locally.
        After placement, triggers the loader's hot-reload for the folder.

        Returns a result dict: {"success": bool, "message": str}
        """
        self._require_requests()
        registry = self.fetch_registry()
        entry = next((m for m in registry if m["folder"] == folder), None)
        if not entry:
            return {"success": False, "message": f"Module '{folder}' not found in registry."}

        # ── Compatibility check ──────────────────────────────────────────────
        compat_err = self._check_core_compat(entry)
        if compat_err:
            return {"success": False, "message": compat_err}

        # ── Download files ───────────────────────────────────────────────────
        target_dir = self._modules_dir / folder
        target_dir.mkdir(parents=True, exist_ok=True)

        files: List[str] = entry.get("files", ["__init__.py", "module.ini"])
        failed = []
        for rel_path in files:
            url = self._build_raw_url(folder, rel_path)
            try:
                resp = _requests.get(url, timeout=10)
                resp.raise_for_status()
                dest = target_dir / rel_path
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(resp.content)
            except Exception as e:
                log.error(f"[Store] Failed to download {rel_path}: {e}")
                failed.append(rel_path)

        if failed:
            return {
                "success": False,
                "message": f"Partial install — could not download: {', '.join(failed)}"
            }

        # ── Hot-reload or fresh load ─────────────────────────────────────────
        already_installed = folder in self.bot.loader.get_all_modules()
        if already_installed:
            self.bot.loader.reload_module(folder)
        else:
            self.bot.loader.load_module(folder)
        log.info(f"[Store] Module '{folder}' installed successfully.")
        return {"success": True, "message": f"Module '{entry['name']}' v{entry['version']} installed and loaded."}

    def update_module(self, folder: str) -> Dict[str, Any]:
        """
        Pulls the latest files for an already-installed module from the store.
        Equivalent to install_module (overwrites existing files).
        """
        if not (self._modules_dir / folder).exists():
            return {"success": False, "message": f"Module '{folder}' is not installed."}
        return self.install_module(folder)

    def delete_module(self, folder: str) -> Dict[str, Any]:
        """
        Unloads and permanently deletes a module folder from disk.
        """
        target_dir = self._modules_dir / folder
        if not target_dir.exists():
            return {"success": False, "message": f"Module '{folder}' not found on disk."}

        self.bot.loader.unload_module(folder)
        try:
            shutil.rmtree(target_dir)
            log.info(f"[Store] Module '{folder}' deleted.")
            return {"success": True, "message": f"Module '{folder}' deleted successfully."}
        except Exception as e:
            return {"success": False, "message": f"Failed to delete module: {e}"}

    def toggle_module(self, folder: str) -> Dict[str, Any]:
        """
        Enable a suspended module (reload it) or disable an active module (unload it).
        """
        active = self.bot.loader.get_all_modules()
        if folder in active:
            # Module is loaded — unload it (disable)
            self.bot.loader.unload_module(folder)
            return {"success": True, "action": "disabled", "message": f"Module '{folder}' disabled."}
        else:
            # Module exists on disk but not loaded — load it (enable)
            target_dir = self._modules_dir / folder
            if not target_dir.exists():
                return {"success": False, "message": f"Module '{folder}' not found on disk."}
            ok = self.bot.loader.load_module(folder)
            if ok:
                return {"success": True, "action": "enabled", "message": f"Module '{folder}' enabled."}
            else:
                return {"success": False, "message": f"Failed to enable '{folder}'. Check logs."}

    # ── Helpers ─────────────────────────────────────────────────────────────

    def _check_core_compat(self, entry: Dict[str, Any]) -> Optional[str]:
        """Returns an error string if the module is incompatible, else None."""
        import core
        min_ver_str = entry.get("min_core_version", "1.0.0")
        try:
            current = tuple(map(int, core.__version__.split(".")))
            required = tuple(map(int, min_ver_str.split(".")))
        except ValueError:
            return None  # Unparseable version — allow install

        if current < required:
            return (
                f"Module '{entry['name']}' requires BetterBot Core v{min_ver_str}, "
                f"but you are running v{core.__version__}. Please update the core first."
            )
        return None

    def _build_raw_url(self, folder: str, file_path: str) -> str:
        """Builds the raw GitHub content URL for a module file."""
        base = self._raw_base_url.rstrip("/")
        return f"{base}/{folder}/{file_path}"

    def _require_requests(self) -> None:
        if not _HAS_REQUESTS:
            raise RuntimeError(
                "The 'requests' package is required for Module Store. "
                "Install it with: pip install requests"
            )
