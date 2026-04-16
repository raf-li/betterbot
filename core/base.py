# Copyright (c) 2026 Rafli.
# Author: Rafli (Fli)
# Copyright: © 2026 Rafli.
# Project Philosophy: "A high-end, decoupled, skeleton framework for TeamTalk 5."

"""
core/base.py — Abstract Base Class for all BetterBot modules.

Every module MUST inherit ``BaseModule``. This class provides:

  1. The contract every module must fulfill (abstract methods).
  2. Shortcut accessors for ALL core sub-systems.
  3. All TeamTalk event hooks (override as needed; default is ``pass``).

"Core Stupid, Module Smart":
    The core routes events. Modules carry all the logic.

Sub-system shortcuts available in every module:

  Messaging
  ---------
  self.reply(ctx, text)              Smart reply matching context (preferred)
  self.send_pm(uid, text)            Rate-limited PM
  self.send_channel_msg(ch_id, text) Rate-limited channel message

  Storage  (SQLite, namespaced, persistent)
  ---------
  self.store(key, value)             Save value to SQLite
  self.retrieve(key, default)        Load value from SQLite
  self.delete_stored(key)            Delete one key
  self.clear_storage()               Delete all keys for this module
  self.storage                       Direct Storage instance

  Scheduler  (recurring tasks)
  ---------
  self.schedule(name, func, interval, run_immediately)
  self.cancel(name)
  self.cancel_all()
  self.scheduler                     Direct Scheduler instance

  EventBus  (inter-module pub/sub)
  ---------
  self.emit(event, data)
  self.subscribe(event, callback)
  self.unsubscribe(event, callback)
  self.unsubscribe_all()
  self.events                        Direct EventBus instance

  Permissions  (RBAC)
  ---------
  self.get_role(ctx)                 Role object for the ctx sender
  self.require_role(ctx, role)       Check + deny if insufficient (returns bool)
  self.set_role(username, role)      Assign a role (admin action)
  self.permissions                   Direct PermissionManager instance

  Middleware  (command pipeline)
  ---------
  self.add_middleware(func, phase)   Register before/after middleware
  self.remove_middleware(func)       Remove middleware
  self.middleware                    Direct MiddlewareChain instance

  Metrics
  ---------
  self.bot.metrics.record_event(ns, name)  Log a custom counter
  self.bot.metrics                         Direct MetricsCollector instance

  Conversations  (multi-step wizard)
  ---------
  self.bot.conversations.begin(...)  Start a wizard conversation
  self.bot.conversations.cancel(uid) Cancel active conversation
  self.bot.conversations             Direct ConversationManager instance

  Utilities
  ---------
  self.is_admin(user_id)             ACL check (username + uUserType)
  self.bot.state                     Current BotState enum
  self.shared_data                   Ephemeral cross-module dict
  self.log                           Module-scoped Python logger
  self.name / self.version / self.commands  Manifest fields
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional

if TYPE_CHECKING:
    from core.engine import BotEngine, BotState
    from core.context import Context
    from core.permissions import Role

from TeamTalkPy.TeamTalk5 import (
    TextMessage,
    TextMsgType,
    User,
    Channel,
    ServerProperties,
    RemoteFile,
    MediaFileInfo,
    UserAccount,
    StreamType,
)


class BaseModule(ABC):
    """
    Abstract base class every BetterBot module must inherit.

    Provides typed access to the bot engine, all nine core sub-systems,
    and a full set of optional TeamTalk event hooks.

    Abstract methods that MUST be implemented:
        ``on_command(ctx)``  — Handle an incoming command.
        ``cleanup()``        — Release resources on unload / hot-reload.
    """

    def __init__(self, bot: "BotEngine", manifest: Dict[str, Any]) -> None:
        """
        Args:
            bot      (BotEngine):      Main bot engine instance.
            manifest (Dict[str, Any]): Parsed metadata from ``module.ini``.
        """
        self.bot:      "BotEngine"    = bot
        self.manifest: Dict[str, Any] = manifest
        self.log:      logging.Logger = logging.getLogger(
            f"module.{manifest.get('name', 'unknown').replace(' ', '_').lower()}"
        )

    # ═══════════════════════════════════════════════════════════════════════════
    # Core Properties
    # ═══════════════════════════════════════════════════════════════════════════

    @property
    def name(self) -> str:
        """Display name from ``module.ini`` [metadata] name."""
        return self.manifest.get("name", "Unknown Module")

    @property
    def version(self) -> str:
        """Version string from ``module.ini`` [metadata] version."""
        return self.manifest.get("version", "0.0.0")

    @property
    def commands(self) -> List[str]:
        """Command triggers registered by this module."""
        return self.manifest.get("commands", [])

    @property
    def shared_data(self) -> Dict[str, Any]:
        """
        Bot-level ephemeral cross-module dictionary.

        Use for values that are always recalculated on startup.
        For persistent data, use ``self.store()`` / ``self.retrieve()``.

        Namespace convention: ``self.shared_data["music_player.now_playing"]``
        """
        return self.bot.shared_data

    @property
    def folder_name(self) -> str:
        """Module internal folder name."""
        return self.manifest.get("folder_name", "")

    @property
    def web_schema(self) -> List[Dict[str, Any]]:
        """
        Dynamically define configuration options for the Web Dashboard.
        Example: [{"id": "welc", "type": "text", "label": "Msg", "default": "Hi!"}]
        """
        return []

    def on_web_config_saved(self, new_config: Dict[str, Any]) -> None:
        """Called automatically when the module's Web Config form is saved."""
        pass
        
    def on_web_action(self, action_name: str, payload: Dict[str, Any]) -> Any:
        """Called when a custom action button on the Web Dashboard is triggered."""
        return {"result": f"Action {action_name} not implemented"}

    def t(self, key: str, **kwargs: Any) -> str:
        """
        Translate a message key using the bot's I18nManager.
        
        Args:
            key    (str): Format "message_key" (namespace is automatically prepended).
            kwargs:       Variables for the format string.
            
        Returns:
            str: Translated and formatted string.
        """
        return self.bot.i18n.t(f"{self.folder_name}.{key}", **kwargs)

    # ═══════════════════════════════════════════════════════════════════════════
    # Abstract Methods (MUST implement)
    # ═══════════════════════════════════════════════════════════════════════════

    @abstractmethod
    def on_command(self, ctx: "Context") -> None:
        """
        Primary command handler.

        Called by the engine when a user issues a command that matches one
        of this module's registered triggers.

        Args:
            ctx (Context): Rich command context. Key fields:
                ctx.trigger       — Full trigger, e.g. ".play"
                ctx.command       — Trigger without prefix, e.g. "play"
                ctx.args          — List[str] of space-split arguments
                ctx.arg(n, def)   — Safe arg accessor with default
                ctx.raw_args      — Everything after the trigger as one string
                ctx.user_id       — Sender's session User ID (ephemeral)
                ctx.username      — Sender's permanent account username
                ctx.user_display  — Nickname (falls back to username)
                ctx.is_admin      — bool (cached after first check)
                ctx.is_pm         — bool
                ctx.is_channel_msg— bool
                ctx.reply(text)   — Smart reply (matches source context)
                ctx.reply_pm(t)   — Always PM
                ctx.deny(reason)  — Standardised access-denied reply
                ctx.meta          — Dict for middleware metadata
        """
        ...

    @abstractmethod
    def cleanup(self) -> None:
        """
        Release resources when the module is unloaded or the bot shuts down.

        A minimal correct implementation::

            def cleanup(self) -> None:
                self.cancel_all()       # remove all Scheduler jobs
                self.unsubscribe_all()  # remove all EventBus subscriptions
                # stop threads, close files, sockets, etc.
        """
        ...

    # ═══════════════════════════════════════════════════════════════════════════
    # Messaging Helpers
    # ═══════════════════════════════════════════════════════════════════════════

    def reply(self, ctx_or_msg: Any, content: str) -> None:
        """
        Send a response, respecting the bot's ``response_mode``.

        Accepts either a ``Context`` (preferred) or a raw ``TextMessage``.

        Args:
            ctx_or_msg: ``Context`` or ``TextMessage`` being replied to.
            content    (str): Reply text.
        """
        # Accept Context directly
        if hasattr(ctx_or_msg, "_msg"):
            self.bot._send_response(ctx_or_msg._msg, content)
        else:
            self.bot._send_response(ctx_or_msg, content)

    def send_pm(self, user_id: int, content: str) -> None:
        """Send a private message via the rate limiter."""
        self.bot.send_pm(user_id, content)

    def send_channel_msg(self, channel_id: int, content: str) -> None:
        """Send a channel message via the rate limiter."""
        self.bot.send_channel_msg(channel_id, content)

    def is_admin(self, user_id: int) -> bool:
        """
        Check whether a user has administrator privileges.

        Admin if:
        1. Username is in ``acl.admin_usernames`` (config.json), OR
        2. ``uUserType == USERTYPE_ADMIN`` (server-level admin account).

        Args:
            user_id (int): TeamTalk session User ID.

        Returns:
            bool: ``True`` if admin access is granted.
        """
        return self.bot.is_admin(user_id)

    # ═══════════════════════════════════════════════════════════════════════════
    # Storage Shortcuts (namespaced to self.name)
    # ═══════════════════════════════════════════════════════════════════════════

    @property
    def storage(self):
        """Direct access to the bot's ``Storage`` instance."""
        return self.bot.storage

    def store(self, key: str, value: Any) -> None:
        """
        Persist a value in SQLite under this module's namespace.

        Args:
            key   (str): Storage key.
            value (Any): Any JSON-serialisable Python object.

        Example:
            >>> self.store("welcome_count", 42)
            >>> self.store("settings", {"volume": 80})
        """
        self.bot.storage.set(self.name, key, value)

    def retrieve(self, key: str, default: Any = None) -> Any:
        """
        Read a persisted value from SQLite.

        Args:
            key     (str): Storage key.
            default (Any): Fallback if key is absent. Default: ``None``.

        Returns:
            Any: Stored value or ``default``.
        """
        return self.bot.storage.get(self.name, key, default)

    def delete_stored(self, key: str) -> bool:
        """Delete a single key from this module's SQLite namespace."""
        return self.bot.storage.delete(self.name, key)

    def clear_storage(self) -> int:
        """Delete ALL keys in this module's SQLite namespace. Returns row count."""
        return self.bot.storage.clear_namespace(self.name)

    # ═══════════════════════════════════════════════════════════════════════════
    # Scheduler Shortcuts (auto-namespaced as "<module_name>.<task_name>")
    # ═══════════════════════════════════════════════════════════════════════════

    @property
    def scheduler(self):
        """Direct access to the bot's ``Scheduler`` instance."""
        return self.bot.scheduler

    def schedule(
        self,
        name:            str,
        func:            Callable,
        interval:        float,
        run_immediately: bool = False,
    ) -> None:
        """
        Register a recurring scheduled task for this module.

        Task name is internally prefixed with ``"{self.name}."`` to prevent
        collision with other modules.

        Args:
            name            (str):      Short task ID (e.g. ``"hourly_ping"``).
            func            (Callable): Zero-argument callable.
            interval        (float):    Seconds between executions.
            run_immediately (bool):     Execute once immediately on registration.

        Example:
            >>> self.schedule("tip", self._send_tip, interval=3600)
        """
        self.bot.scheduler.add_job(
            name             = f"{self.name}.{name}",
            func             = func,
            interval_seconds = interval,
            run_immediately  = run_immediately,
        )

    def cancel(self, name: str) -> bool:
        """Remove a specific scheduled task. Returns ``True`` if found."""
        return self.bot.scheduler.remove_job(f"{self.name}.{name}")

    def cancel_all(self) -> int:
        """
        Remove ALL scheduled tasks registered by this module.

        Always call this in ``cleanup()`` to avoid ghost jobs after hot-reload.

        Returns:
            int: Number of tasks removed.
        """
        return self.bot.scheduler.remove_all_jobs_for(f"{self.name}.")

    # ═══════════════════════════════════════════════════════════════════════════
    # EventBus Shortcuts
    # ═══════════════════════════════════════════════════════════════════════════

    @property
    def events(self):
        """Direct access to the bot's ``EventBus`` instance."""
        return self.bot.events

    def emit(self, event_name: str, data: Any = None) -> int:
        """
        Publish a named event to all subscribers.

        Convention: ``"<module_name>.<event>"`` — e.g. ``"music_player.track_started"``

        Args:
            event_name (str): Event identifier.
            data       (Any): Payload (any Python object). Default: ``None``.

        Returns:
            int: Number of subscribers notified.
        """
        return self.bot.events.emit(event_name, data)

    def subscribe(self, event_name: str, callback: Callable) -> None:
        """Subscribe ``callback`` to a named event."""
        self.bot.events.subscribe(event_name, callback)

    def unsubscribe(self, event_name: str, callback: Callable) -> bool:
        """Remove a specific event subscription. Returns ``True`` if found."""
        return self.bot.events.unsubscribe(event_name, callback)

    def unsubscribe_all(self) -> int:
        """
        Remove ALL event subscriptions registered by this module instance.

        Always call this in ``cleanup()`` to avoid dangling callbacks after reload.

        Returns:
            int: Number removed.
        """
        return self.bot.events.unsubscribe_all(owner=self)

    # ═══════════════════════════════════════════════════════════════════════════
    # Permission Shortcuts (RBAC)
    # ═══════════════════════════════════════════════════════════════════════════

    @property
    def permissions(self):
        """Direct access to the bot's ``PermissionManager`` instance."""
        return self.bot.permissions

    def get_role(self, ctx: "Context") -> "Role":
        """
        Get the effective ``Role`` for the sender of a context.

        Args:
            ctx (Context): The command context.

        Returns:
            Role: The sender's effective role.

        Example:
            >>> role = self.get_role(ctx)
            >>> ctx.reply(f"Your role: {role.display}")
        """
        from core.permissions import Role
        try:
            user      = self.bot.getUser(ctx.user_id)
            user_type = int(user.uUserType)
        except Exception:
            user_type = 1
        return self.bot.permissions.get_role(ctx.username, user_type)

    def require_role(self, ctx: "Context", min_role: "Role") -> bool:
        """
        Assert that the command sender meets a minimum role threshold.

        If the check fails, a standardised denial message is sent automatically
        and the method returns ``False``. The caller should ``return`` immediately.

        Args:
            ctx      (Context): The command context.
            min_role (Role):    Minimum required ``Role`` enum value.

        Returns:
            bool: ``True`` if the user's role >= ``min_role``.

        Example:
            >>> from core.permissions import Role
            >>> def _cmd_play(self, ctx):
            ...     if not self.require_role(ctx, Role.DJ):
            ...         return
            ...     # proceed — user is at least DJ
        """
        role = self.get_role(ctx)
        if role >= min_role:
            return True
        ctx.deny(
            f"🔒 Access denied. Required: {min_role.display} | "
            f"Your role: {role.display}"
        )
        return False

    def set_role(self, username: str, role: "Role") -> None:
        """
        Assign a role to a user (admin action; always persisted).

        Args:
            username (str):  Account username.
            role     (Role): Role to assign.

        Example:
            >>> from core.permissions import Role
            >>> self.set_role("rafli", Role.DJ)
        """
        self.bot.permissions.set_role(username, role, granted_by=self.name)

    # ═══════════════════════════════════════════════════════════════════════════
    # Middleware Shortcuts
    # ═══════════════════════════════════════════════════════════════════════════

    @property
    def middleware(self):
        """Direct access to the bot's ``MiddlewareChain`` instance."""
        return self.bot.middleware

    def add_middleware(self, func: Callable, phase: str = "before") -> None:
        """
        Register a middleware function on the global command pipeline.

        Before middleware signature: ``(ctx: Context) -> bool``
        After middleware signature:  ``(ctx: Context, error: Optional[Exception]) -> None``

        Args:
            func  (Callable): The middleware function.
            phase (str):      ``"before"`` or ``"after"``. Default: ``"before"``.

        Example:
            >>> def on_cmd_myself_logged_in(self, user_id, account):
            ...     self.add_middleware(self._ban_guard, phase="before")
            ...     self.add_middleware(self._log_cmd,  phase="after")
            ...
            >>> def _ban_guard(self, ctx) -> bool:
            ...     if self.bot.permissions.is_banned(ctx.username):
            ...         return False   # block the command
            ...     return True
        """
        self.bot.middleware.add(func, phase=phase)

    def remove_middleware(self, func: Callable) -> bool:
        """Remove a middleware function from the pipeline. Returns ``True`` if found."""
        return self.bot.middleware.remove(func)

    def remove_all_middleware(self) -> int:
        """
        Remove all middleware functions registered by this module instance.

        Always call this in ``cleanup()`` if your module registered middleware.

        Returns:
            int: Number of middlewares removed.
        """
        return self.bot.middleware.remove_all_for(owner=self)

    # ═══════════════════════════════════════════════════════════════════════════
    # Event Hooks (Override as needed — default is pass)
    # ═══════════════════════════════════════════════════════════════════════════

    def on_text_message(self, textmessage: TextMessage) -> None:
        """
        Called for EVERY incoming text message, before command routing.

        Fires regardless of whether the message starts with a prefix.
        Use for logging, word filtering, statistics, etc.
        Unlike ``on_command``, this receives the raw ``TextMessage`` object.
        """
        pass

    def on_user_join(self, user: User) -> None:
        """Called when any user (or the bot itself) joins any channel."""
        pass

    def on_user_left(self, channel_id: int, user: User) -> None:
        """Called when a user leaves a channel."""
        pass

    def on_user_state_change(self, user: User) -> None:
        """Called when a user's state changes (mute, voice activity, nickname, etc.)."""
        pass

    def on_user_audio_block(self, user_id: int, stream_type: StreamType) -> None:
        """
        Called when an audio block from a user is available for processing.

        Always call ``self.bot.releaseUserAudioBlock()`` after consuming.
        """
        pass

    def on_connection_success(self) -> None:
        """Called when the TCP/UDP connection to the server is established."""
        pass

    def on_connection_lost(self) -> None:
        """Called when the server connection is lost (auto-reconnect will follow)."""
        pass

    def on_cmd_myself_logged_in(self, user_id: int, useraccount: UserAccount) -> None:
        """
        Called when the bot successfully authenticates with the server.

        This is the recommended place to:
        - Register scheduled tasks (``self.schedule()``)
        - Subscribe to events (``self.subscribe()``)
        - Register middleware (``self.add_middleware()``)
        """
        pass

    def on_user_logged_in(self, user: User) -> None:
        """Called when another user logs in to the server."""
        pass

    def on_user_logged_out(self, user: User) -> None:
        """Called when a user logs out from the server."""
        pass

    def on_channel_new(self, channel: Channel) -> None:
        """Called when a new channel is created on the server."""
        pass

    def on_channel_update(self, channel: Channel) -> None:
        """Called when a channel's properties are updated."""
        pass

    def on_channel_remove(self, channel: Channel) -> None:
        """Called when a channel is removed from the server."""
        pass

    def on_file_new(self, remotefile: RemoteFile) -> None:
        """Called when a file is uploaded to a channel."""
        pass

    def on_file_remove(self, remotefile: RemoteFile) -> None:
        """Called when a file is removed from a channel."""
        pass

    def on_stream_media_file(self, mediafileinfo: MediaFileInfo) -> None:
        """Called when media file streaming status changes."""
        pass

    def on_server_update(self, serverproperties: ServerProperties) -> None:
        """Called when the server's properties are updated."""
        pass

    def on_kicked_from_channel(self, channel_id: int, user: User) -> None:
        """Called when the bot is kicked from a channel."""
        pass

    def __repr__(self) -> str:
        return f"<Module '{self.name}' v{self.version}>"
