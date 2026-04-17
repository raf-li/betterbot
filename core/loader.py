# Copyright (c) 2026 Rafli.
# Author: Rafli (Fli)
# Copyright: © 2026 Rafli.
# Project Philosophy: "A high-end, decoupled, skeleton framework for TeamTalk 5."

"""
core/loader.py — Module Manager & Hot-Reload System for the BetterBot Framework.

Lifecycle managed: Load → Validate → DependencySort → Register → [Hot-Reload] → Unload

Key features:
    - Dynamic loading via ``importlib`` without restarting the bot.
    - Hot-reload powered by Watchdog (monitors the ``modules/`` directory).
    - Metadata parsing from ``module.ini`` via ``configparser``.
    - Pip dependency checking before module initialisation.
    - Module-to-module dependency graph with topological sort.
    - Circuit Breaker: auto-suspends a module that fails repeatedly.
    - Versioning: logs a notice when a module's version changes on reload.
    - Error isolation: a broken module cannot affect others.
"""

from __future__ import annotations

import importlib
import importlib.util
import configparser
import inspect
import sys
import threading
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import TYPE_CHECKING, Any, Deque, Dict, List, Optional, Set

from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler, FileSystemEvent

from core.logger import get_logger
from core.base import BaseModule

if TYPE_CHECKING:
    from core.engine import BotEngine

log = get_logger("core.loader")


# ═══════════════════════════════════════════════════════════════════════════════
# Circuit Breaker
# ═══════════════════════════════════════════════════════════════════════════════

class CircuitBreaker:
    """
    Per-module fault circuit breaker.

    Monitors error frequency for a module. If the error count exceeds
    ``max_errors`` within ``window_seconds``, the circuit "opens" and the module
    is suspended for ``cooldown_seconds``. During suspension, ``_dispatch()``
    skips the module entirely.

    States:
        CLOSED  — Normal operation. Errors are counted.
        OPEN    — Module suspended. All hooks are bypassed.
        HALF    — Cooldown expired; next successful dispatch resets the breaker.

    Attributes:
        module_name     (str):          Module display name (for logging).
        max_errors      (int):          Threshold before opening. Default: 5.
        window_seconds  (float):        Rolling error window. Default: 30s.
        cooldown_seconds(float):        Suspension duration. Default: 120s.
    """

    def __init__(
        self,
        module_name:      str,
        max_errors:       int   = 5,
        window_seconds:   float = 30.0,
        cooldown_seconds: float = 120.0,
    ) -> None:
        self.module_name      = module_name
        self.max_errors       = max_errors
        self.window_seconds   = window_seconds
        self.cooldown_seconds = cooldown_seconds

        self._error_timestamps: Deque[float] = deque()
        self._suspended_until: float         = 0.0
        self._lock = threading.Lock()

    # ─── Public API ─────────────────────────────────────────────────────────

    def record_error(self) -> bool:
        """
        Record an error event.

        Returns:
            bool: ``True`` if this error caused the circuit to open (first trip).
        """
        now = time.time()
        just_opened = False

        with self._lock:
            self._error_timestamps.append(now)
            # Prune errors outside the window
            cutoff = now - self.window_seconds
            while self._error_timestamps and self._error_timestamps[0] < cutoff:
                self._error_timestamps.popleft()

            if self._suspended_until == 0.0:
                if len(self._error_timestamps) >= self.max_errors:
                    self._suspended_until = now + self.cooldown_seconds
                    just_opened = True
                    log.error(
                        f"[CircuitBreaker] ⚡ Module '{self.module_name}' "
                        f"tripped after {self.max_errors} errors in "
                        f"{self.window_seconds}s. Suspended for "
                        f"{self.cooldown_seconds:.0f}s."
                    )

        return just_opened

    def is_suspended(self) -> bool:
        """Return ``True`` if the circuit is open (module should be bypassed)."""
        now = time.time()
        with self._lock:
            if self._suspended_until > 0.0:
                if now >= self._suspended_until:
                    # Cooldown expired → half-open; allow next attempt
                    self._suspended_until = 0.0
                    self._error_timestamps.clear()
                    log.info(
                        f"[CircuitBreaker] Module '{self.module_name}' "
                        f"cooldown expired — entering HALF-OPEN state."
                    )
                    return False
                return True
        return False

    def reset(self) -> None:
        """Manually reset the circuit to CLOSED state (e.g., after a reload)."""
        with self._lock:
            self._error_timestamps.clear()
            self._suspended_until = 0.0

    @property
    def error_count(self) -> int:
        """Number of errors currently in the rolling window."""
        now = time.time()
        cutoff = now - self.window_seconds
        with self._lock:
            return sum(1 for ts in self._error_timestamps if ts >= cutoff)

    @property
    def is_open(self) -> bool:
        """Alias for ``is_suspended()``."""
        return self.is_suspended()


# ═══════════════════════════════════════════════════════════════════════════════
# INI Parser
# ═══════════════════════════════════════════════════════════════════════════════

def _parse_module_ini(ini_path: Path) -> Dict[str, Any]:
    """
    Read and parse a ``module.ini`` file into a Python dictionary.

    Parsed fields:
        - ``name``             (str)       : Display name
        - ``version``          (str)       : Semantic version string
        - ``author``           (str)       : Author name
        - ``description``      (str)       : Short description
        - ``commands``         (List[str]) : Command triggers (with prefix)
        - ``dependencies``     (List[str]) : Required pip package names
        - ``requires_modules`` (List[str]) : Required module folder names
        - ``enabled``          (bool)      : Whether to load this module
        - ``ini_path``         (str)       : Absolute path to the ini file

    Raises:
        FileNotFoundError: If ``module.ini`` does not exist.
        ValueError: If ``[metadata]`` or ``name`` is missing.
    """
    if not ini_path.exists():
        raise FileNotFoundError(f"module.ini not found: {ini_path}")

    parser = configparser.ConfigParser(inline_comment_prefixes=(";", "#"))
    parser.read(ini_path, encoding="utf-8")

    if "metadata" not in parser:
        raise ValueError(f"[metadata] section missing in: {ini_path}")

    meta = parser["metadata"]
    name = meta.get("name", "").strip()
    if not name:
        raise ValueError(f"'name' field is empty in: {ini_path}")

    raw_commands = parser.get("commands", "triggers", fallback="")
    # Strip any accidental prefix characters so the bare command name is stored.
    # The actual prefix-expanded triggers are generated at runtime by
    # get_command_map() using the bot's configured command_prefix list.
    commands = [
        c.strip().lstrip("./\\!$#@%^&*~`")
        for c in raw_commands.split(",")
        if c.strip()
    ]

    raw_deps = parser.get("dependencies", "pip_packages", fallback="")
    dependencies = [d.strip() for d in raw_deps.split(",") if d.strip()]

    raw_requires = parser.get("dependencies", "requires_modules", fallback="")
    requires_modules = [r.strip() for r in raw_requires.split(",") if r.strip()]

    min_core_version = parser.get("dependencies", "min_core_version", fallback="1.0.0").strip()

    enabled_str = parser.get("settings", "enabled", fallback="true")
    enabled = enabled_str.strip().lower() in ("true", "1", "yes", "on")

    return {
        "name":             name,
        "folder_name":      ini_path.parent.name,
        "version":          meta.get("version", "0.0.0").strip(),
        "author":           meta.get("author", "Unknown").strip(),
        "description":      meta.get("description", "").strip(),
        "commands":         commands,
        "dependencies":     dependencies,
        "requires_modules": requires_modules,
        "min_core_version": min_core_version,
        "enabled":          enabled,
        "ini_path":         str(ini_path),
    }


# ═══════════════════════════════════════════════════════════════════════════════
# Dependency Resolver
# ═══════════════════════════════════════════════════════════════════════════════

def _topological_sort(
    modules: List[str],
    dep_map: Dict[str, List[str]],
) -> List[str]:
    """
    Topological sort of modules based on ``requires_modules`` declarations.

    Returns modules in load order such that if module A requires module B,
    then B appears before A in the result list.

    Circular dependencies are detected and the offending modules are appended
    at the end with a warning logged.

    Args:
        modules (List[str]): All module folder names to sort.
        dep_map (Dict[str, List[str]]): ``{folder_name: [required_folder_names]}``

    Returns:
        List[str]: Sorted list of module folder names.
    """
    visited:    Set[str] = set()
    in_stack:   Set[str] = set()
    result:     List[str] = []
    circular:   List[str] = []

    def visit(name: str) -> None:
        if name in in_stack:
            log.warning(
                f"[DependencyGraph] Circular dependency detected involving '{name}'."
            )
            circular.append(name)
            return
        if name in visited:
            return

        in_stack.add(name)
        for dep in dep_map.get(name, []):
            if dep in modules:
                visit(dep)
            else:
                log.warning(
                    f"[DependencyGraph] '{name}' requires '{dep}', "
                    f"which is not available."
                )
        in_stack.discard(name)
        visited.add(name)
        result.append(name)

    for mod in modules:
        visit(mod)

    # Append circular-dependency modules at the end (best-effort)
    for mod in circular:
        if mod not in result:
            result.append(mod)

    return result


# ═══════════════════════════════════════════════════════════════════════════════
# Dependency Checker (pip packages)
# ═══════════════════════════════════════════════════════════════════════════════

def _check_pip_dependencies(module_name: str, dependencies: List[str]) -> bool:
    """
    Verify that all pip packages required by a module can be imported.

    Args:
        module_name  (str):       Module display name (for logging).
        dependencies (List[str]): List of pip package names to verify.

    Returns:
        bool: ``True`` if all dependencies are satisfied.
    """
    if not dependencies:
        return True

    missing: List[str] = []
    for package in dependencies:
        spec = importlib.util.find_spec(package.replace("-", "_").lower())
        if spec is None:
            missing.append(package)

    if missing:
        log.error(
            f"[{module_name}] Missing pip packages — "
            f"run: pip install {' '.join(missing)}"
        )
        return False
    return True


# ═══════════════════════════════════════════════════════════════════════════════
# Watchdog Handler
# ═══════════════════════════════════════════════════════════════════════════════

class _ModuleWatcher(FileSystemEventHandler):
    """
    Watchdog handler that monitors the ``modules/`` directory for changes.

    Applies a 1-second debounce to prevent multiple reloads from rapid
    editor save operations. Handles:
    - File modified (.py / .ini) → reload module
    - New directory created      → load new module (2s delay)
    - Directory deleted          → unload module
    """

    DEBOUNCE_DELAY: float = 1.0

    def __init__(self, loader: "ModuleLoader") -> None:
        super().__init__()
        self._loader = loader
        self._timers: Dict[str, threading.Timer] = {}
        self._lock = threading.Lock()

    def _get_module_name(self, path: str) -> Optional[str]:
        p = Path(path)
        modules_root = self._loader.modules_path.resolve()
        try:
            relative = p.resolve().relative_to(modules_root)
            return relative.parts[0] if relative.parts else None
        except ValueError:
            return None

    def _should_handle(self, path: str) -> bool:
        return Path(path).suffix in (".py", ".ini")

    def _schedule_reload(self, module_name: str) -> None:
        with self._lock:
            if module_name in self._timers:
                self._timers[module_name].cancel()
            timer = threading.Timer(
                self.DEBOUNCE_DELAY, self._do_reload, args=(module_name,)
            )
            self._timers[module_name] = timer
            timer.daemon = True
            timer.start()

    def _do_reload(self, module_name: str) -> None:
        with self._lock:
            self._timers.pop(module_name, None)
        log.info(f"[Watchdog] Change detected → reloading: '{module_name}'")
        self._loader.reload_module(module_name)

    def on_modified(self, event: FileSystemEvent) -> None:
        if event.is_directory or not self._should_handle(event.src_path):
            return
        name = self._get_module_name(event.src_path)
        if name:
            self._schedule_reload(name)

    def on_created(self, event: FileSystemEvent) -> None:
        if event.is_directory:
            name = Path(event.src_path).name
            log.info(f"[Watchdog] New folder → loading: '{name}'")
            t = threading.Timer(self.DEBOUNCE_DELAY * 2, self._loader.load_module, args=(name,))
            t.daemon = True
            t.start()
        elif self._should_handle(event.src_path):
            name = self._get_module_name(event.src_path)
            if name:
                self._schedule_reload(name)

    def on_deleted(self, event: FileSystemEvent) -> None:
        if event.is_directory:
            name = Path(event.src_path).name
            log.info(f"[Watchdog] Folder deleted → unloading: '{name}'")
            self._loader.unload_module(name)


# ═══════════════════════════════════════════════════════════════════════════════
# Module Loader
# ═══════════════════════════════════════════════════════════════════════════════

class ModuleLoader:
    """
    Lifecycle manager for all BetterBot modules.

    Responsibilities:
    - Scanning ``modules/`` and loading all valid modules in dependency order.
    - Dynamic load / unload / reload via ``importlib``.
    - Hot-reload via Watchdog without disconnecting or restarting.
    - Pip dependency checking before module initialisation.
    - Module-to-module dependency graph (topological sort on startup).
    - Circuit breaker: auto-suspends repeatedly-failing modules.
    - Versioning: logs a notice when a module's version changes on reload.

    Attributes:
        modules_path  (Path):                  Absolute path to modules/ folder.
        _registry     (Dict[str, BaseModule]): Active modules {folder: instance}.
        _manifests    (Dict[str, Dict]):       Last-known manifests.
        _circuits     (Dict[str, CircuitBreaker]): Per-module circuit breakers.
        _suspended    (Set[str]):              Currently suspended module names.
        _observer     (Observer):              Watchdog observer.
        _bot          (BotEngine):             Bot engine reference.
    """

    def __init__(self, bot: "BotEngine", modules_dir: str = "modules") -> None:
        self._bot         = bot
        self.modules_path = Path(modules_dir).resolve()
        self._registry:  Dict[str, BaseModule]      = {}
        self._manifests: Dict[str, Dict[str, Any]]  = {}
        self._circuits:  Dict[str, CircuitBreaker]  = {}
        self._observer:  Optional[Observer]          = None
        self._lock       = threading.Lock()

        self.modules_path.mkdir(parents=True, exist_ok=True)
        log.info(f"ModuleLoader initialized. modules_path={self.modules_path}")

    # ─── Public API ─────────────────────────────────────────────────────────

    def scan_and_load_all(self) -> None:
        """
        Scan ``modules/`` and load all valid modules in dependency order.

        Dependency resolution:
        1. Collect all folders that have a ``module.ini``.
        2. Parse ``requires_modules`` from each INI.
        3. Topological sort so dependencies load first.
        4. Load each module in sorted order.
        """
        log.info(f"Scanning modules at: {self.modules_path}")
        available: List[str] = []
        dep_map:   Dict[str, List[str]] = {}

        for item in sorted(self.modules_path.iterdir()):
            if item.is_dir() and not item.name.startswith((".", "_")):
                ini_path = item / "module.ini"
                if ini_path.exists():
                    available.append(item.name)
                    try:
                        manifest = _parse_module_ini(ini_path)
                        dep_map[item.name] = manifest.get("requires_modules", [])
                    except Exception:
                        dep_map[item.name] = []
                else:
                    log.warning(f"Folder '{item.name}' has no module.ini — skipped.")

        if not available:
            log.warning("No modules found. Bot will run in fallback mode.")
            return

        # Sort by dependency graph
        load_order = _topological_sort(available, dep_map)
        log.info(f"Found {len(load_order)} module(s). Load order: {load_order}")

        for module_name in load_order:
            self.load_module(module_name)

    def load_module(self, module_name: str) -> bool:
        """
        Load a single module from ``modules/<module_name>/``.

        Steps: Read INI → Check enabled → Check pip deps → Check module deps
               → Import → Find class → Instantiate → Register

        Args:
            module_name (str): Module folder name.

        Returns:
            bool: ``True`` on success.
        """
        ini_path = self.modules_path / module_name / "module.ini"

        # 1. Read manifest
        try:
            manifest = _parse_module_ini(ini_path)
        except (FileNotFoundError, ValueError) as e:
            log.error(f"[{module_name}] Failed to read module.ini: {e}")
            return False

        display_name = manifest["name"]

        # 2. Enabled check
        if not manifest["enabled"]:
            log.info(f"[{display_name}] Skipped (enabled=false).")
            return False

        # 3. Pip dependencies
        if not _check_pip_dependencies(display_name, manifest["dependencies"]):
            return False

        # 4. Core Version Check
        import core
        core_ver_tuple = tuple(map(int, core.__version__.split(".")))
        try:
            min_core_tuple = tuple(map(int, manifest.get("min_core_version", "1.0.0").split(".")))
        except ValueError:
            min_core_tuple = (1, 0, 0)
            
        if core_ver_tuple < min_core_tuple:
            log.error(
                f"[{display_name}] Load blocked: module requires BetterBot Core v{manifest.get('min_core_version')}, "
                f"but current core version is v{core.__version__}. Please update the core first."
            )
            return False

        # 5. Module-to-module dependency check
        for req in manifest.get("requires_modules", []):
            if req not in self._registry:
                log.warning(
                    f"[{display_name}] Required module '{req}' is not loaded. "
                    f"Attempting to continue — behaviour may be undefined."
                )

        # 6. Version change notice
        self._check_version_change(module_name, manifest["version"])

        # 6. Import via importlib
        try:
            pkg_key = f"modules.{module_name}"
            for key in list(sys.modules.keys()):
                if key == pkg_key or key.startswith(f"{pkg_key}."):
                    del sys.modules[key]

            parent = str(self.modules_path.parent)
            if parent not in sys.path:
                sys.path.insert(0, parent)

            imported = importlib.import_module(f"modules.{module_name}")
        except Exception as e:
            log.exception(f"[{display_name}] Import failed: {e}")
            return False

        # 7. Find BaseModule subclass
        module_class = self._find_module_class(imported)
        if module_class is None:
            log.error(f"[{display_name}] No BaseModule subclass found in __init__.py")
            return False

        # 8. Instantiate
        try:
            instance = module_class(self._bot, manifest)
        except Exception as e:
            log.exception(f"[{display_name}] Instantiation failed: {e}")
            return False

        # 9. Register + reset circuit breaker
        with self._lock:
            self._registry[module_name]  = instance
            self._manifests[module_name] = manifest

        if module_name in self._circuits:
            self._circuits[module_name].reset()
        else:
            self._circuits[module_name] = CircuitBreaker(display_name)

        # 10. Load module translations
        module_dir = str(self.modules_path / module_name)
        self._bot.i18n.load_module_locales(module_name, module_dir)

        log.info(
            f"✅ Module '{display_name}' v{manifest['version']} loaded. "
            f"Commands: {manifest['commands']}"
        )
        return True

    def unload_module(self, module_name: str) -> bool:
        """
        Remove a module from the registry and call its ``cleanup()``.

        Args:
            module_name (str): Module folder name.

        Returns:
            bool: ``True`` if found and unloaded.
        """
        with self._lock:
            if module_name not in self._registry:
                return False
            instance = self._registry.pop(module_name)
            self._manifests.pop(module_name, None)

        try:
            instance.cleanup()
            self._bot.i18n.unload_module_locales(module_name)
            log.info(f"🔴 Module '{instance.name}' unloaded.")
        except Exception as e:
            log.exception(f"[{module_name}] Error during cleanup: {e}")

        return True

    def reload_module(self, module_name: str) -> bool:
        """Hot-reload: unload then re-load a module."""
        log.info(f"🔄 Hot-reload: '{module_name}'")
        self.unload_module(module_name)
        result = self.load_module(module_name)
        if result:
            log.info(f"✅ Hot-reload of '{module_name}' succeeded.")
        else:
            log.error(f"❌ Hot-reload of '{module_name}' failed.")
        return result

    # ─── Circuit Breaker API ─────────────────────────────────────────────────

    def record_module_error(self, module_name: str) -> None:
        """
        Record an error event for a module's circuit breaker.

        Called by ``BotEngine._dispatch()`` when a module hook raises an exception.

        Args:
            module_name (str): Module folder name (not display name).
        """
        circuit = self._circuits.get(module_name)
        if circuit:
            circuit.record_error()

    def is_suspended(self, module_name: str) -> bool:
        """
        Check whether a module is currently suspended by its circuit breaker.

        Args:
            module_name (str): Module folder name.

        Returns:
            bool: ``True`` if the module should be skipped.
        """
        circuit = self._circuits.get(module_name)
        return circuit.is_suspended() if circuit else False

    def get_circuit_status(self) -> Dict[str, bool]:
        """
        Return a snapshot of circuit-breaker states for all modules.

        Returns:
            Dict[str, bool]: ``{folder_name: is_open}``
        """
        with self._lock:
            return {
                name: cb.is_open
                for name, cb in self._circuits.items()
            }

    # ─── Registry Queries ────────────────────────────────────────────────────

    def get_all_modules(self) -> Dict[str, BaseModule]:
        """Return a snapshot of all active modules."""
        with self._lock:
            return dict(self._registry)

    def get_command_map(self) -> Dict[str, BaseModule]:
        """
        Build a ``{trigger: module_instance}`` map for command routing.

        For each bare command name registered in a module's manifest
        (e.g. ``"webregister"``), this method generates one trigger per
        configured prefix (e.g. ``.webregister``, ``/webregister``).

        This means module developers only write the bare command name in
        ``module.ini`` — they never need to hardcode prefixes.

        First-registered trigger wins on conflict.
        """
        prefixes: List[str] = getattr(self._bot, "_prefixes", ["."])
        cmd_map: Dict[str, BaseModule] = {}
        with self._lock:
            for module_name, instance in self._registry.items():
                for bare_cmd in instance.commands:
                    # bare_cmd should already be prefix-free (ensured by
                    # _parse_module_ini), but strip just in case.
                    bare_cmd = bare_cmd.lstrip("./\\!$#@%^&*~`")
                    for prefix in prefixes:
                        trigger = f"{prefix}{bare_cmd}"
                        if trigger in cmd_map:
                            log.warning(
                                f"Command conflict '{trigger}': "
                                f"'{instance.name}' vs '{cmd_map[trigger].name}'. "
                                f"'{cmd_map[trigger].name}' takes precedence."
                            )
                        else:
                            cmd_map[trigger] = instance
        return cmd_map

    # ─── Watchdog ────────────────────────────────────────────────────────────

    def start_watchdog(self) -> None:
        """Start the Watchdog observer for the modules/ directory."""
        if self._observer and self._observer.is_alive():
            return
        handler = _ModuleWatcher(self)
        self._observer = Observer()
        self._observer.schedule(handler, str(self.modules_path), recursive=True)
        self._observer.daemon = True
        self._observer.start()
        log.info(f"👁️  Watchdog active — monitoring: {self.modules_path}")

    def stop_watchdog(self) -> None:
        """Stop the Watchdog observer gracefully."""
        if self._observer:
            self._observer.stop()
            self._observer.join(timeout=5)
            log.info("Watchdog stopped.")

    # ─── Internal Helpers ────────────────────────────────────────────────────

    def _find_module_class(self, imported_module: Any) -> Optional[type]:
        for attr_name in dir(imported_module):
            attr = getattr(imported_module, attr_name)
            if (
                inspect.isclass(attr)
                and issubclass(attr, BaseModule)
                and attr is not BaseModule
            ):
                return attr
        return None

    def _check_version_change(self, module_name: str, new_version: str) -> None:
        old = self._manifests.get(module_name)
        if old and old.get("version") != new_version:
            log.info(
                f"📦 '{old.get('name', module_name)}' updated: "
                f"v{old['version']} → v{new_version}"
            )
