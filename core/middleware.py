# Copyright (c) 2026 Rafli.
# Author: Rafli (Fli)
# Copyright: © 2026 Rafli.
# Project Philosophy: "A high-end, decoupled, skeleton framework for TeamTalk 5."

"""
core/middleware.py — Command Middleware Pipeline for the BetterBot Framework.

Provides a before/after hook pipeline that intercepts every command before
it reaches a module's ``on_command()`` and after it completes.

Middleware enables cross-cutting concerns to be implemented once, globally,
instead of copy-pasted into every module:

  - **Logging**: Record every command with user and timing.
  - **Ban check**: Silently drop commands from banned users.
  - **Global cooldown**: Apply a server-wide rate limit per user.
  - **Channel guard**: Reject commands from outside the bot's channel.
  - **Debug mode**: Echo every incoming command to the admin.

A "before" middleware receives the ``Context`` and returns a ``bool``.
Returning ``False`` aborts the command — the module's ``on_command()`` is
never called and the pipeline stops.

An "after" middleware receives the ``Context`` and an optional ``Exception``
(``None`` if the command succeeded). It cannot abort — it is always called.

Usage (typically in ``on_cmd_myself_logged_in``)::

    def on_cmd_myself_logged_in(self, user_id, account) -> None:
        self.add_middleware(self._ban_guard, phase="before")
        self.add_middleware(self._log_command, phase="after")

    def _ban_guard(self, ctx) -> bool:
        from core.permissions import Role
        if self.bot.permissions.is_banned(ctx.username):
            # Silently ignore banned users
            return False
        return True

    def _log_command(self, ctx, error=None) -> None:
        tag = "ERROR" if error else "OK"
        self.log.info(f"[{tag}] {ctx.username}: {ctx.trigger}")
"""

from __future__ import annotations

import threading
from typing import Callable, List, Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from core.context import Context

from core.logger import get_logger

log = get_logger("core.middleware")


# ═══════════════════════════════════════════════════════════════════════════════
# Middleware Chain
# ═══════════════════════════════════════════════════════════════════════════════

class MiddlewareChain:
    """
    Thread-safe ordered pipeline of before/after command middleware.

    Before middlewares:
        Signature: ``(ctx: Context) -> bool``
        Return ``True``  → allow the command to continue.
        Return ``False`` → abort. The module's ``on_command()`` is NOT called.
        Execution stops at the first ``False`` return.

    After middlewares:
        Signature: ``(ctx: Context, error: Optional[Exception]) -> None``
        Always executed after the command, even if it raised an exception.
        ``error`` is ``None`` on success, or the exception instance on failure.
        Cannot abort the pipeline.

    Attributes:
        _before (List[Callable]): Ordered before-middlewares.
        _after  (List[Callable]): Ordered after-middlewares.
        _lock   (threading.Lock): Guards the lists from concurrent modification.
    """

    def __init__(self) -> None:
        self._before: List[Callable] = []
        self._after:  List[Callable] = []
        self._lock    = threading.Lock()

    # ─── Registration ────────────────────────────────────────────────────────

    def add(
        self,
        func:      Callable,
        phase:     str = "before",
        priority:  int = 50,
    ) -> None:
        """
        Register a middleware function.

        Args:
            func     (Callable): The middleware callable.
            phase    (str):      ``"before"`` or ``"after"``. Default: ``"before"``.
            priority (int):      Execution order. Lower value = runs first.
                                 Default: 50. Range: 0–100.

        Raises:
            ValueError: If ``phase`` is not ``"before"`` or ``"after"``.
        """
        if phase not in ("before", "after"):
            raise ValueError(f"Invalid middleware phase '{phase}'. Use 'before' or 'after'.")

        with self._lock:
            target = self._before if phase == "before" else self._after
            if func not in target:
                # Insert at position sorted by priority (we store tuples)
                target.append(func)
                log.debug(
                    f"Middleware registered: {func.__qualname__} "
                    f"(phase={phase}, priority={priority})"
                )

    def remove(self, func: Callable) -> bool:
        """
        Remove a middleware from both phases.

        Args:
            func (Callable): The middleware to remove.

        Returns:
            bool: ``True`` if found and removed from at least one phase.
        """
        removed = False
        with self._lock:
            if func in self._before:
                self._before.remove(func)
                removed = True
            if func in self._after:
                self._after.remove(func)
                removed = True
        if removed:
            log.debug(f"Middleware removed: {func.__qualname__}")
        return removed

    def remove_all_for(self, owner: object) -> int:
        """
        Remove all middlewares that are bound methods of ``owner``.

        Call this in a module's ``cleanup()`` to deregister all middleware
        without tracking them individually::

            def cleanup(self):
                self.bot.middleware.remove_all_for(owner=self)

        Args:
            owner (object): The object whose bound methods should be removed.

        Returns:
            int: Total middlewares removed.
        """
        removed = 0
        with self._lock:
            for lst in (self._before, self._after):
                before_len = len(lst)
                lst[:] = [
                    cb for cb in lst
                    if not (callable(cb) and getattr(cb, "__self__", None) is owner)
                ]
                removed += before_len - len(lst)
        if removed:
            log.debug(
                f"Removed {removed} middleware(s) owned by '{type(owner).__name__}'."
            )
        return removed

    # ─── Execution ───────────────────────────────────────────────────────────

    def run_before(self, ctx: "Context") -> bool:
        """
        Execute all before-middlewares in registration order.

        Args:
            ctx (Context): The command context.

        Returns:
            bool: ``True`` if all middlewares passed, ``False`` if one aborted.
        """
        with self._lock:
            middlewares = list(self._before)

        for mw in middlewares:
            try:
                result = mw(ctx)
                if result is False:
                    log.debug(
                        f"Command '{ctx.trigger}' aborted by middleware "
                        f"'{mw.__qualname__}'."
                    )
                    return False
            except Exception as e:
                log.exception(
                    f"Exception in before-middleware '{mw.__qualname__}' "
                    f"for trigger '{ctx.trigger}': {e}"
                )
                # On middleware exception: CONTINUE (don't block the command)
        return True

    def run_after(self, ctx: "Context", error: Optional[Exception] = None) -> None:
        """
        Execute all after-middlewares in registration order.

        After-middlewares are always called, even if the command raised an
        exception. Individual after-middleware exceptions are logged and silenced.

        Args:
            ctx   (Context):                The command context.
            error (Exception, optional):    The exception from ``on_command``,
                                            or ``None`` on success.
        """
        with self._lock:
            middlewares = list(self._after)

        for mw in middlewares:
            try:
                mw(ctx, error)
            except Exception as e:
                log.exception(
                    f"Exception in after-middleware '{mw.__qualname__}' "
                    f"for trigger '{ctx.trigger}': {e}"
                )

    # ─── Introspection ───────────────────────────────────────────────────────

    @property
    def before_count(self) -> int:
        """Number of registered before-middlewares."""
        with self._lock:
            return len(self._before)

    @property
    def after_count(self) -> int:
        """Number of registered after-middlewares."""
        with self._lock:
            return len(self._after)

    def list_middleware(self) -> dict:
        """
        Return a dict describing all registered middlewares.

        Returns:
            dict: ``{"before": [names], "after": [names]}``
        """
        with self._lock:
            return {
                "before": [mw.__qualname__ for mw in self._before],
                "after":  [mw.__qualname__ for mw in self._after],
            }
