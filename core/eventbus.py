# Copyright (c) 2026 Rafli.
# Author: Rafli (Fli)
# Copyright: © 2026 Rafli.
# Project Philosophy: "A high-end, decoupled, skeleton framework for TeamTalk 5."

"""
core/eventbus.py — Inter-Module Pub/Sub Event Bus for the BetterBot Framework.

Enables fully decoupled communication between modules. Module A can emit
a named event, and Module B can subscribe to it — without either module
importing or knowing about the other.

This is the recommended pattern for cross-module coordination. Use
``shared_data`` for sharing *state*; use the event bus for sharing *events*.

Usage (via BaseModule shortcuts)::

    # Module A — emit an event
    self.emit("music.track_started", {"title": "Song Name", "duration": 240})

    # Module B — subscribe (typically in on_cmd_myself_logged_in)
    self.subscribe("music.track_started", self._on_track_started)
    self.subscribe("music.track_started", self._another_handler)

    # Module B — unsubscribe (typically in cleanup)
    self.unsubscribe("music.track_started", self._on_track_started)

    # Or remove ALL subscriptions registered by this module's callbacks:
    self.bot.events.unsubscribe_all(owner=self)

Event naming convention: ``"<module_name>.<event_name>"``
    e.g. ``"music_player.started"``, ``"greeter.user_welcomed"``
"""

from __future__ import annotations

import threading
from typing import Any, Callable, Dict, List, Optional, Set

from core.logger import get_logger

log = get_logger("core.eventbus")


class EventBus:
    """
    Thread-safe, synchronous pub/sub event bus.

    Each subscriber callback is called **synchronously** in the thread that
    calls ``emit()``. If you need non-blocking emission, wrap the emitter call
    in a ``threading.Thread``.

    Error isolation: an exception in one subscriber is logged and silently
    swallowed — it does not prevent other subscribers from receiving the event.

    Attributes:
        _subscriptions (Dict[str, List[Callable]]): Mapping of event name → callbacks.
        _lock          (threading.RLock):           Reentrant lock allowing emit
                                                    to be called from within a handler.
    """

    def __init__(self) -> None:
        self._subscriptions: Dict[str, List[Callable]] = {}
        self._lock = threading.RLock()

    # ─── Subscription Management ───────────────────────────────────────────────

    def subscribe(self, event_name: str, callback: Callable) -> None:
        """
        Subscribe a callback to a named event.

        Subscribing the same callback to the same event twice is idempotent
        (it will only be registered once).

        Args:
            event_name (str):      The event to listen for.
                                   Use namespaced names: ``"module.event"``.
            callback   (Callable): Function called when the event fires.
                                   Receives one argument: the event data (``Any``).

        Example:
            >>> bus.subscribe("music.started", lambda data: print(data["title"]))
        """
        with self._lock:
            if event_name not in self._subscriptions:
                self._subscriptions[event_name] = []
            if callback not in self._subscriptions[event_name]:
                self._subscriptions[event_name].append(callback)
                log.debug(
                    f"EventBus: '{callback.__qualname__}' subscribed to '{event_name}'."
                )

    def unsubscribe(self, event_name: str, callback: Callable) -> bool:
        """
        Remove a specific callback from an event.

        Args:
            event_name (str):      The event name.
            callback   (Callable): The callback to remove.

        Returns:
            bool: ``True`` if removed, ``False`` if it was not registered.
        """
        with self._lock:
            listeners = self._subscriptions.get(event_name, [])
            if callback in listeners:
                listeners.remove(callback)
                log.debug(
                    f"EventBus: '{callback.__qualname__}' unsubscribed from '{event_name}'."
                )
                return True
        return False

    def unsubscribe_all(self, owner: object) -> int:
        """
        Remove all callbacks that are bound methods of ``owner``.

        Call this in a module's ``cleanup()`` to automatically deregister all
        its subscriptions without tracking them individually::

            def cleanup(self):
                self.bot.events.unsubscribe_all(owner=self)

        Args:
            owner (object): The object whose bound methods should be removed.

        Returns:
            int: Total number of subscriptions removed.
        """
        removed = 0
        with self._lock:
            for event_name, listeners in self._subscriptions.items():
                before = len(listeners)
                self._subscriptions[event_name] = [
                    cb for cb in listeners
                    # A bound method's __self__ points to its instance
                    if not (callable(cb) and getattr(cb, "__self__", None) is owner)
                ]
                removed += before - len(self._subscriptions[event_name])

        if removed:
            log.debug(
                f"EventBus: removed {removed} subscription(s) owned by "
                f"'{type(owner).__name__}'."
            )
        return removed

    # ─── Event Emission ────────────────────────────────────────────────────────

    def emit(self, event_name: str, data: Any = None) -> int:
        """
        Fire an event, calling all registered subscribers synchronously.

        Subscriber exceptions are caught, logged, and silenced — they do not
        prevent other subscribers from being notified.

        Args:
            event_name (str): The event to fire.
            data       (Any): Payload passed to every subscriber callback.
                              Can be any Python object. Default: ``None``.

        Returns:
            int: Number of subscribers that were notified.

        Example:
            >>> bus.emit("music.started", {"title": "Song", "duration": 180})
        """
        with self._lock:
            # Snapshot the list to allow subscribe/unsubscribe during emit
            listeners = list(self._subscriptions.get(event_name, []))

        if not listeners:
            log.debug(f"EventBus: event '{event_name}' fired with no subscribers.")
            return 0

        log.debug(
            f"EventBus: emitting '{event_name}' to {len(listeners)} subscriber(s)."
        )
        notified = 0
        for callback in listeners:
            try:
                callback(data)
                notified += 1
            except Exception as e:
                log.exception(
                    f"EventBus: error in subscriber '{callback.__qualname__}' "
                    f"for event '{event_name}': {e}"
                )

        return notified

    # ─── Introspection ─────────────────────────────────────────────────────────

    def list_events(self) -> List[str]:
        """
        Return all event names that have at least one subscriber.

        Returns:
            List[str]: Sorted list of active event names.
        """
        with self._lock:
            return sorted(
                name for name, cbs in self._subscriptions.items() if cbs
            )

    def subscriber_count(self, event_name: str) -> int:
        """
        Return the number of subscribers for a specific event.

        Args:
            event_name (str): The event name to query.

        Returns:
            int: Subscriber count (0 if the event has no subscribers).
        """
        with self._lock:
            return len(self._subscriptions.get(event_name, []))
