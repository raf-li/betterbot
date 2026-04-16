# Copyright (c) 2026 Rafli.
# Author: Rafli (Fli)
# Copyright: © 2026 Rafli.
# Project Philosophy: "A high-end, decoupled, skeleton framework for TeamTalk 5."

"""
core/metrics.py — Telemetry & Observability for the BetterBot Framework.

Collects runtime statistics about command usage, module errors, response
times, and bot uptime. Exposed via the built-in ``.status`` command and
accessible from any module.

Usage in modules (via BaseModule shortcut)::

    # Record a custom metric
    self.bot.metrics.record_event("music_player", "track_played")

    # Read metrics
    report = self.bot.metrics.get_summary()

Built-in .status output (example)::

    ━━━━━━━━━━━━━━━━━━━━━━━━━━━
    📊  BetterBot Status
    ━━━━━━━━━━━━━━━━━━━━━━━━━━━
    Uptime      : 3d 14h 22m
    State       : in_channel
    Queue       : 2 pending
    Memory      : 47.3 MB
    ─ Commands (today) ─
    .play   →  89 calls, 0 errors, avg 12ms
    .ping   →  45 calls, 0 errors, avg 3ms
    ─ Module Errors ─
    music_player : 2 errors
    ━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, DefaultDict, Deque, Dict, List, Optional, Tuple

if TYPE_CHECKING:
    from core.engine import BotEngine


# ─── Data Structures ───────────────────────────────────────────────────────────

@dataclass
class CommandStat:
    """
    Aggregated statistics for a single command trigger.

    Attributes:
        trigger      (str):   The command trigger (e.g. ``".play"``).
        invocations  (int):   Total times the command was called.
        errors       (int):   Total times an exception was raised handling it.
        total_ms     (float): Cumulative execution time in milliseconds.
        last_used_ts (float): Epoch timestamp of the last invocation.
    """
    trigger:      str
    invocations:  int   = 0
    errors:       int   = 0
    total_ms:     float = 0.0
    last_used_ts: float = 0.0

    @property
    def avg_ms(self) -> float:
        """Average execution time per invocation (ms). Returns 0.0 if no calls."""
        if self.invocations == 0:
            return 0.0
        return self.total_ms / self.invocations

    @property
    def error_rate(self) -> float:
        """Error rate as a fraction [0.0 – 1.0]."""
        if self.invocations == 0:
            return 0.0
        return self.errors / self.invocations


@dataclass
class ModuleErrorStat:
    """Error statistics for a single module."""
    module_name: str
    total_errors: int = 0
    recent_errors: Deque[float] = field(default_factory=lambda: deque(maxlen=100))


# ═══════════════════════════════════════════════════════════════════════════════
# Metrics Collector
# ═══════════════════════════════════════════════════════════════════════════════

class MetricsCollector:
    """
    Thread-safe telemetry collector for the BetterBot Framework.

    Tracks:
    - Per-command invocation count, error count, and average response time.
    - Per-module error counts (used by the circuit breaker).
    - Custom events emitted by modules.
    - Bot uptime since instantiation.

    All data is in-memory only. Metrics reset on bot restart.

    Attributes:
        _start_time   (float):                          Bot start epoch timestamp.
        _commands     (Dict[str, CommandStat]):          Per-trigger stats.
        _module_errors(Dict[str, ModuleErrorStat]):      Per-module error stats.
        _custom_events(DefaultDict[str, int]):           Module-defined event counts.
        _lock         (threading.Lock):                  Thread-safety guard.
    """

    def __init__(self) -> None:
        self._start_time     = time.time()
        self._commands:      Dict[str, CommandStat]     = {}
        self._module_errors: Dict[str, ModuleErrorStat] = {}
        self._custom_events: DefaultDict[str, int]      = defaultdict(int)
        self._lock           = threading.Lock()

    # ─── Recording ──────────────────────────────────────────────────────────

    def record_command(
        self,
        trigger:    str,
        duration_ms: float,
        error:       bool = False,
    ) -> None:
        """
        Record the outcome of a command invocation.

        Args:
            trigger     (str):   The command trigger (e.g. ``".play"``).
            duration_ms (float): Wall-clock execution time in milliseconds.
            error       (bool):  True if the handler raised an exception.
        """
        with self._lock:
            if trigger not in self._commands:
                self._commands[trigger] = CommandStat(trigger=trigger)
            stat = self._commands[trigger]
            stat.invocations  += 1
            stat.total_ms     += duration_ms
            stat.last_used_ts  = time.time()
            if error:
                stat.errors += 1

    def record_module_error(self, module_name: str) -> None:
        """
        Record an unhandled exception from a module's event hook.

        Args:
            module_name (str): The module's display name.
        """
        with self._lock:
            if module_name not in self._module_errors:
                self._module_errors[module_name] = ModuleErrorStat(module_name)
            stat = self._module_errors[module_name]
            stat.total_errors += 1
            stat.recent_errors.append(time.time())

    def record_event(self, namespace: str, event_name: str) -> None:
        """
        Record a custom named event from a module.

        Args:
            namespace  (str): Usually the module name.
            event_name (str): A short descriptive event name.

        Example:
            >>> self.bot.metrics.record_event("music_player", "track_played")
        """
        key = f"{namespace}.{event_name}"
        with self._lock:
            self._custom_events[key] += 1

    # ─── Queries ────────────────────────────────────────────────────────────

    @property
    def uptime_seconds(self) -> float:
        """Seconds elapsed since the MetricsCollector was created."""
        return time.time() - self._start_time

    @property
    def uptime_str(self) -> str:
        """
        Human-readable uptime string.

        Returns:
            str: e.g. ``"3d 14h 22m 05s"``
        """
        total = int(self.uptime_seconds)
        days, rem = divmod(total, 86400)
        hours, rem = divmod(rem, 3600)
        mins, secs = divmod(rem, 60)
        parts: List[str] = []
        if days:
            parts.append(f"{days}d")
        if hours:
            parts.append(f"{hours}h")
        if mins:
            parts.append(f"{mins}m")
        parts.append(f"{secs}s")
        return " ".join(parts)

    def get_command_stats(self) -> List[CommandStat]:
        """
        Return all command stats, sorted by invocation count descending.

        Returns:
            List[CommandStat]: Sorted list of stats.
        """
        with self._lock:
            return sorted(
                self._commands.values(),
                key=lambda s: s.invocations,
                reverse=True,
            )

    def get_module_error_stats(self) -> List[ModuleErrorStat]:
        """
        Return all module error stats, sorted by total errors descending.

        Returns:
            List[ModuleErrorStat]: Sorted list of module error stats.
        """
        with self._lock:
            return sorted(
                self._module_errors.values(),
                key=lambda s: s.total_errors,
                reverse=True,
            )

    def get_custom_events(self) -> Dict[str, int]:
        """Return a copy of the custom event counter dict."""
        with self._lock:
            return dict(self._custom_events)

    def get_total_commands(self) -> int:
        """Total number of command invocations across all triggers."""
        with self._lock:
            return sum(s.invocations for s in self._commands.values())

    def get_total_errors(self) -> int:
        """Total command-level errors + module hook-level errors."""
        with self._lock:
            cmd_errors = sum(s.errors for s in self._commands.values())
            mod_errors = sum(s.total_errors for s in self._module_errors.values())
            return cmd_errors + mod_errors

    def get_recent_module_errors(self, module_name: str, window_seconds: float) -> int:
        """
        Count errors from ``module_name`` within the last ``window_seconds``.

        Used by the circuit breaker in the module loader.

        Args:
            module_name    (str):   Module display name.
            window_seconds (float): Time window in seconds.

        Returns:
            int: Error count within the window.
        """
        with self._lock:
            stat = self._module_errors.get(module_name)
            if stat is None:
                return 0
            cutoff = time.time() - window_seconds
            return sum(1 for ts in stat.recent_errors if ts >= cutoff)

    def format_status_report(self, bot: "BotEngine") -> str:
        """
        Build the full status report string for the ``.status`` built-in command.

        Args:
            bot (BotEngine): The bot engine (for state, queue size, memory).

        Returns:
            str: Multi-line status report.
        """
        import os, sys
        try:
            import psutil
            proc   = psutil.Process(os.getpid())
            mem_mb = proc.memory_info().rss / 1_048_576
            mem_str = f"{mem_mb:.1f} MB"
        except ImportError:
            mem_str = "N/A (install psutil)"

        lines = [
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━",
            "📊  BetterBot Status",
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━",
            f"Uptime     : {self.uptime_str}",
            f"State      : {bot.state.value}",
            f"Modules    : {len(bot.loader.get_all_modules())} active",
            f"Queue      : {bot.rate_limiter.queue_size} pending",
            f"Memory     : {mem_str}",
            f"Total cmds : {self.get_total_commands()}",
            f"Total errors: {self.get_total_errors()}",
        ]

        cmd_stats = self.get_command_stats()
        if cmd_stats:
            lines.append("─ Top Commands ─")
            for stat in cmd_stats[:8]:
                err_tag = f"  ⚠️ {stat.errors} err" if stat.errors else ""
                lines.append(
                    f"  {stat.trigger:<14} {stat.invocations:>4}x  "
                    f"avg {stat.avg_ms:.0f}ms{err_tag}"
                )

        mod_errs = self.get_module_error_stats()
        if mod_errs:
            lines.append("─ Module Errors ─")
            for stat in mod_errs:
                lines.append(f"  {stat.module_name} : {stat.total_errors} error(s)")

        lines.append("━━━━━━━━━━━━━━━━━━━━━━━━━━━")
        return "\n".join(lines)

    def reset(self) -> None:
        """Clear all recorded metrics."""
        with self._lock:
            self._commands.clear()
            self._module_errors.clear()
            self._custom_events.clear()
            self._start_time = time.time()
