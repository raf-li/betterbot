# Copyright (c) 2026 Rafli.
# Author: Rafli (Fli)
# Copyright: © 2026 Rafli.
# Project Philosophy: "A high-end, decoupled, skeleton framework for TeamTalk 5."

"""
core/engine.py — Bot Engine: TeamTalk Connection & Event Dispatcher.

The heart of the BetterBot Framework. ``BotEngine`` inherits the TeamTalk SDK
wrapper and orchestrates all core sub-systems:

Core sub-systems:
    ModuleLoader    — Dynamic module loading & hot-reload (Watchdog)
    RateLimiter     — Anti-flood message queue (configurable delay)
    Storage         — Persistent SQLite key-value store
    Scheduler       — Recurring task scheduler (cron-like)
    EventBus        — Inter-module pub/sub event system
    MetricsCollector— Command telemetry & observability
    PermissionManager— 7-tier RBAC with SQLite persistence
    ConversationMgr — Multi-step UI wizard support
    MiddlewareChain — Before/after command hook pipeline
    Auto-Reconnect  — Exponential backoff on connection loss
    BotState        — Explicit lifecycle state machine

Command dispatch flow::

    SDK Event → BotEngine.onCmdUserTextMessage()
      → ConversationManager.intercept()  (short-circuit if active)
      → _route_command()
          → check built-ins
          → build Context(trigger, args, prefix)
          → MiddlewareChain.run_before(ctx)   (can abort)
          → record metrics start time
          → module.on_command(ctx)
          → record metrics end time
          → MiddlewareChain.run_after(ctx, error)

Built-in admin commands:
    .help [module]        — Auto-generated help (public)
    .status               — Live telemetry report (admin)
    .modules              — Active module list (admin)
    .reload <name>|all    — Hot-reload modules (admin)
    .config reload        — Reload config.json (admin)
    .role get <user>      — Query a user's role (admin)
    .role set <user> <r>  — Assign a role (admin)
    .role remove <user>   — Remove a custom role (admin)
    .shutdown             — Graceful shutdown (admin)
"""

from __future__ import annotations

import json
import threading
import time
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional

from TeamTalkPy.TeamTalk5 import (
    TeamTalk,
    TextMessage,
    TextMsgType,
    UserType,
    User,
    Channel,
    ServerProperties,
    RemoteFile,
    MediaFileInfo,
    UserAccount,
    BannedUser,
    ServerStatistics,
    ClientErrorMsg,
    SoundDevice,
    StreamType,
    buildTextMessage,
)

from core.logger    import get_logger
from core.loader    import ModuleLoader
from core.base      import BaseModule
from core.ratelimiter import RateLimiter
from core.storage   import Storage
from core.scheduler import Scheduler
from core.eventbus  import EventBus
from core.metrics   import MetricsCollector
from core.permissions import PermissionManager, Role
from core.conversations import ConversationManager
from core.middleware import MiddlewareChain
from core.context   import Context
from core.i18n      import I18nManager
from core.utils     import tt_str
from core.web       import WebServer
from core.module_store import ModuleStore

log = get_logger("core.engine")



# ═══════════════════════════════════════════════════════════════════════════════
# Bot State Machine
# ═══════════════════════════════════════════════════════════════════════════════

class BotState(Enum):
    """
    Explicit lifecycle states for the BotEngine.

    Transitions::
        IDLE → CONNECTING → CONNECTED → LOGGING_IN → LOGGED_IN → IN_CHANNEL
               ↑                                                       |
               └──────────── RECONNECTING ← (connection lost) ─────────┘
                                                                  ↓
                                                              STOPPING
    """
    IDLE         = "idle"
    CONNECTING   = "connecting"
    CONNECTED    = "connected"
    LOGGING_IN   = "logging_in"
    LOGGED_IN    = "logged_in"
    IN_CHANNEL   = "in_channel"
    RECONNECTING = "reconnecting"
    STOPPING     = "stopping"


# ═══════════════════════════════════════════════════════════════════════════════
# Bot Engine
# ═══════════════════════════════════════════════════════════════════════════════

class BotEngine(TeamTalk):
    """
    Central bot engine. Connects to TeamTalk, loads modules, dispatches events.

    All sub-systems are instantiated here and exposed as public properties so
    that modules can access them via ``self.bot.<system>``.

    For module developers: prefer the shortcuts in ``BaseModule`` (e.g.
    ``self.store()``, ``self.emit()``) over accessing ``self.bot`` directly.

    Attributes:
        state         (BotState):           Current lifecycle state.
        shared_data   (dict):               Ephemeral cross-module state dict.
        loader        (ModuleLoader):       Module lifecycle manager.
        rate_limiter  (RateLimiter):        Anti-flood message queue.
        storage       (Storage):            SQLite persistence layer.
        scheduler     (Scheduler):          Recurring task runner.
        events        (EventBus):           Inter-module pub/sub bus.
        metrics       (MetricsCollector):   Telemetry & observability.
        permissions   (PermissionManager):  RBAC role system.
        conversations (ConversationManager):Multi-step wizard manager.
        middleware    (MiddlewareChain):    Before/after command hooks.
    """

    # Reconnect backoff parameters
    _BACKOFF_INITIAL: float = 5.0
    _BACKOFF_MAX:     float = 120.0
    _BACKOFF_FACTOR:  float = 2.0

    def __init__(self, config: Dict[str, Any], config_path: str = "config.json") -> None:
        """
        Args:
            config      (dict): Validated configuration dict (loaded from config.json).
            config_path (str):  Path to config.json (used for hot-reload).
        """
        super().__init__()

        self._config      = config
        self._config_path = config_path
        self.state        = BotState.IDLE
        self.shared_data: Dict[str, Any] = {}
        self.start_time   = time.time()

        # ── Server / Auth settings ─────────────────────────────────────────────
        srv  = config["server"]
        auth = config["auth"]
        bot  = config["bot"]
        acl  = config.get("acl", {})

        self._host       = srv["host"]
        self._tcp_port   = int(srv["tcp_port"])
        self._udp_port   = int(srv["udp_port"])
        self._encrypted  = bool(srv.get("encrypted", False))
        self._nickname   = auth["nickname"]
        self._username   = auth["username"]
        self._password   = auth["password"]
        self._client_name= auth.get("client_name", "BetterBot/1.0")
        self._channel_id = int(config["channel"]["id"])
        self._ch_password= config["channel"].get("password", "")

        raw_prefix = bot.get("command_prefix", [".", "/"])
        self._prefixes: List[str] = (
            [raw_prefix] if isinstance(raw_prefix, str) else list(raw_prefix)
        )
        self._response_mode = bot.get("response_mode", "auto")
        self._acl_admins = [u.lower() for u in acl.get("admin_usernames", [])]

        self._reconnect_delay = self._BACKOFF_INITIAL
        self._reconnect_timer: Optional[threading.Timer] = None
        self._stop_event = threading.Event()

        # ── Sub-systems ────────────────────────────────────────────────────────
        rate_ms    = int(bot.get("rate_limit_ms", 300))
        max_q      = int(bot.get("max_queue_size", 50))
        db_path    = config.get("storage", {}).get("db_path", "data/betterbot.db")
        modules_dir= bot.get("modules_dir", "modules")

        self.rate_limiter  = RateLimiter(delay_ms=rate_ms, max_queue=max_q)
        self.storage       = Storage(db_path)
        self.scheduler     = Scheduler()
        self.events        = EventBus()
        self.metrics       = MetricsCollector()
        self.permissions   = PermissionManager(self.storage, self._acl_admins)
        self.conversations = ConversationManager(self)
        self.middleware    = MiddlewareChain()
        self.loader        = ModuleLoader(self, modules_dir)
        self.i18n          = I18nManager(self)
        self.i18n.load_core_locales()
        self.store         = ModuleStore(self)
        self.web           = WebServer(self)

        log.info("BetterBot is starting…")

    # ═══════════════════════════════════════════════════════════════════════════
    # Run / Stop
    # ═══════════════════════════════════════════════════════════════════════════

    def reload_config(self) -> bool:
        """Reads the configuration file from disk and updates memory."""
        try:
            with open(self._config_path, "rt", encoding="utf8") as f:
                new_conf = json.load(f)
            self._config.update(new_conf)
            log.info("Configuration reloaded successfully.")
            import core.logger
            core.logger.setup_logging(self._config)
            return True
        except Exception as e:
            log.error(f"Failed to reload config: {e}")
            return False

    # ═══════════════════════════════════════════════════════════════════════════
    # Server Management Helpers
    # ═══════════════════════════════════════════════════════════════════════════

    # Internal state for async account collection
    _account_collection: list | None = None
    _account_event: "__import__('threading').Event | None" = None
    _account_cmd_id: int = -1

    def fetch_user_accounts(self, timeout: float = 3.0) -> list:
        """
        Synchronously (with timeout) fetches the server's registered user
        accounts. Fires doListUserAccounts() and blocks until the engine
        signals completion via onCmdSuccess/onCmdProcessing.
        """
        import threading
        self._account_collection = []
        self._account_event = threading.Event()
        self._account_cmd_id = self.doListUserAccounts(0, 200)
        self._account_event.wait(timeout)
        result = list(self._account_collection)
        self._account_collection = None
        self._account_event = None
        self._account_cmd_id = -1
        return result

    def onUserAccount(self, useraccount) -> None:
        """Fired for each account returned by doListUserAccounts."""
        if self._account_collection is not None:
            self._account_collection.append({
                "username":      str(useraccount.szUsername),
                "user_type":     int(useraccount.uUserType),
                "note":          str(useraccount.szNote),
                "init_channel":  str(useraccount.szInitChannel),
                "last_modified": str(useraccount.szLastModified),
                "last_login":    str(useraccount.szLastLoginTime),
            })

    def onCmdSuccess(self, cmd_id: int) -> None:
        """Signal account collection completion when our command finishes."""
        if cmd_id == self._account_cmd_id and self._account_event is not None:
            self._account_event.set()

    def run(self) -> None:
        """
        Start all sub-systems, load modules, connect to the server, and run
        the main event loop until the bot is stopped.
        """
        # self.rate_limiter.start()
        self.scheduler.start()
        
        web_port = int(self._config.get("web", {}).get("port", 8080))
        self.web.start(port=web_port)

        self.loader.scan_and_load_all()
        self.loader.start_watchdog()

        self._connect_and_login()

        # Main event loop — the SDK's pumpMessage() must be called regularly
        try:
            while not self._stop_event.is_set():
                self.runEventLoop(1)
                self._stop_event.wait(0.01)
        except Exception as e:
            log.exception(f"Critical error in main loop: {e}")
        finally:
            self._shutdown_systems()

    def stop(self) -> None:
        """
        Signal the bot to stop gracefully. Callable from any thread.

        Cancels any pending reconnect timer, sets the stop event, and
        waits for the main loop to exit.
        """
        if self.state == BotState.STOPPING:
            return
        log.info("BotEngine.stop() called — initiating graceful shutdown.")
        self._set_state(BotState.STOPPING)
        self._cancel_reconnect_timer()
        self._stop_event.set()

    # ═══════════════════════════════════════════════════════════════════════════
    # Connection
    # ═══════════════════════════════════════════════════════════════════════════

    def _connect_and_login(self) -> None:
        if self.state == BotState.STOPPING:
            return
        log.info(
            f"Connecting to {self._host}:{self._tcp_port} "
            f"(encrypted={self._encrypted})…"
        )
        self._set_state(BotState.CONNECTING)
        self.connect(
            self._host,
            self._tcp_port,
            self._udp_port,
            0,
            0,
            int(self._encrypted),
        )

    def _do_login(self) -> None:
        self._set_state(BotState.LOGGING_IN)
        log.info("✅ Connected! Logging in…")
        self.doLogin(
            self._nickname,
            self._username,
            self._password,
            self._client_name,
        )

    def _do_join_channel(self) -> None:
        self._set_state(BotState.LOGGED_IN)
        log.info(f"Joining channel ID: {self._channel_id}…")
        self.doJoinChannelByID(self._channel_id, self._ch_password)

    def _schedule_reconnect(self) -> None:
        if self.state == BotState.STOPPING:
            return
        self._set_state(BotState.RECONNECTING)
        delay = self._reconnect_delay
        log.info(f"Reconnecting in {delay:.0f}s…")
        self._reconnect_timer = threading.Timer(delay, self._connect_and_login)
        self._reconnect_timer.daemon = True
        self._reconnect_timer.start()
        # Exponential backoff
        self._reconnect_delay = min(
            self._reconnect_delay * self._BACKOFF_FACTOR,
            self._BACKOFF_MAX,
        )

    def _cancel_reconnect_timer(self) -> None:
        if self._reconnect_timer and self._reconnect_timer.is_alive():
            self._reconnect_timer.cancel()
        self._reconnect_timer = None

    def _set_state(self, new_state: BotState) -> None:
        old_state  = self.state
        self.state = new_state
        if old_state != new_state:
            log.debug(f"State: {old_state.value} → {new_state.value}")
            self.events.emit("core.state_changed", {
                "old": old_state.value,
                "new": new_state.value,
            })

    # ═══════════════════════════════════════════════════════════════════════════
    # Shutdown
    # ═══════════════════════════════════════════════════════════════════════════

    def _shutdown_systems(self) -> None:
        log.info("Shutting down sub-systems…")
        self._cancel_reconnect_timer()
        self.loader.stop_watchdog()
        self.scheduler.stop()
        self.rate_limiter.stop()

        # Call cleanup() on all modules
        for name, module in self.loader.get_all_modules().items():
            try:
                module.cleanup()
            except Exception as e:
                log.exception(f"[{name}] Error during shutdown cleanup: {e}")

        self.storage.close()

        try:
            self.doLogout()
            self.disconnect()
        except Exception:
            pass

        log.info("✅ BotEngine shutdown complete.")

    # ═══════════════════════════════════════════════════════════════════════════
    # Messaging
    # ═══════════════════════════════════════════════════════════════════════════

    def send_pm(self, user_id: int, text: str) -> None:
        """Send a private message via the rate limiter."""
        msg = buildTextMessage(
            content      = text,  # Ubah 'szMessage' jadi 'content'
            nMsgType     = TextMsgType.MSGTYPE_USER,
            nToUserID    = user_id,
            nFromUserID  = self.getMyUserID(),
        )
        self.rate_limiter.enqueue(lambda m=msg[0]: self.doTextMessage(m))

    def send_channel_msg(self, channel_id: int, text: str) -> None:
        """Send a channel message via the rate limiter."""
        msg = buildTextMessage(
            content      = text,  # Ubah 'szMessage' jadi 'content'
            nMsgType     = TextMsgType.MSGTYPE_CHANNEL,
            nChannelID   = channel_id,
            nFromUserID  = self.getMyUserID(),
        )
        self.rate_limiter.enqueue(lambda m=msg[0]: self.doTextMessage(m))

    def _send_response(self, original_msg: TextMessage, text: str) -> None:
        """Route a reply based on the bot's configured response_mode."""
        mode     = self._response_mode
        msg_type = int(original_msg.nMsgType)
        uid      = int(original_msg.nFromUserID)
        ch_id    = int(original_msg.nChannelID)

        if mode == "pm":
            self.send_pm(uid, text)
        elif mode == "channel":
            target = ch_id if ch_id > 0 else self.getMyChannelID()
            if target > 0:
                self.send_channel_msg(target, text)
            else:
                self.send_pm(uid, text)
        else:  # "auto"
            if msg_type == TextMsgType.MSGTYPE_USER:
                self.send_pm(uid, text)
            elif msg_type == TextMsgType.MSGTYPE_CHANNEL:
                self.send_channel_msg(ch_id if ch_id > 0 else self.getMyChannelID(), text)
            else:
                self.send_pm(uid, text)

    # ═══════════════════════════════════════════════════════════════════════════
    # ACL
    # ═══════════════════════════════════════════════════════════════════════════

    def is_admin(self, user_id: int) -> bool:
        """
        Check if a user has admin privileges.

        1. Resolves the session user_id to an account username.
        2. Checks the ``acl.admin_usernames`` whitelist.
        3. Falls back to server-level ``uUserType == USERTYPE_ADMIN``.

        Args:
            user_id (int): TeamTalk session User ID.

        Returns:
            bool: ``True`` if admin access is granted.
        """
        try:
            user      = self.getUser(user_id)
            username  = tt_str(user.szUsername).strip().lower()
            user_type = int(user.uUserType)
        except Exception:
            return False

        if username in self._acl_admins:
            return True
        if user_type == UserType.USERTYPE_ADMIN:
            return True
        return False

    # ═══════════════════════════════════════════════════════════════════════════
    # Event Dispatch
    # ═══════════════════════════════════════════════════════════════════════════

    def _dispatch(self, hook: str, *args: Any) -> None:
        """
        Dispatch a named hook to all active modules, with circuit breaker
        protection, metrics recording, and sandbox isolation.

        Args:
            hook  (str):  Method name on BaseModule (e.g. ``"on_user_join"``).
            *args (Any):  Arguments forwarded to the hook.
        """
        for folder_name, module in self.loader.get_all_modules().items():
            # Circuit breaker check
            if self.loader.is_suspended(folder_name):
                log.debug(
                    f"[CircuitBreaker] Skipping '{module.name}' for hook '{hook}' "
                    f"(circuit open)."
                )
                continue

            method = getattr(module, hook, None)
            if method is None or not callable(method):
                continue

            try:
                method(*args)
            except Exception as e:
                log.exception(
                    f"[{module.name}] Unhandled exception in hook '{hook}': {e}"
                )
                # Record in metrics and circuit breaker
                self.metrics.record_module_error(module.name)
                self.loader.record_module_error(folder_name)

    # ═══════════════════════════════════════════════════════════════════════════
    # Command Routing
    # ═══════════════════════════════════════════════════════════════════════════

    def _route_command(self, textmessage: TextMessage) -> None:
        """
        Route an incoming message to a built-in or module command handler.

        Full pipeline:
          1. Extract trigger, args, and prefix.
          2. Check built-in commands.
          3. Build ``Context`` object.
          4. Run ``MiddlewareChain.run_before(ctx)`` — abort if False.
          5. Dispatch to module ``on_command(ctx)``.
          6. Record timing in ``MetricsCollector``.
          7. Run ``MiddlewareChain.run_after(ctx, error)``.
        """
        raw     = tt_str(textmessage.szMessage).strip()
        trigger = raw.split()[0].lower() if raw.split() else ""
        args    = raw.split()[1:]
        prefix  = next((p for p in self._prefixes if trigger.startswith(p)), "")

        # ── Built-in commands ──────────────────────────────────────────────────
        if self._handle_builtin(textmessage, trigger, args):
            return

        # ── Module command lookup ──────────────────────────────────────────────
        cmd_map = self.loader.get_command_map()
        module  = cmd_map.get(trigger)

        if module is None:
            # No module registered for this trigger — silent ignore
            return

        # ── Build Context ──────────────────────────────────────────────────────
        ctx = Context(
            bot         = self,
            textmessage = textmessage,
            trigger     = trigger,
            args        = args,
            prefix      = prefix,
        )

        # ── Middleware before ──────────────────────────────────────────────────
        if not self.middleware.run_before(ctx):
            return   # Middleware aborted the command

        # ── Dispatch + Timing ──────────────────────────────────────────────────
        start_time = time.monotonic()
        error: Optional[Exception] = None
        try:
            module.on_command(ctx)
        except Exception as e:
            error = e
            log.exception(
                f"[{module.name}] Unhandled exception in on_command('{trigger}'): {e}"
            )
            duration_ms = (time.monotonic() - start_time) * 1000
            self.metrics.record_command(trigger, duration_ms, error=True)
            self.metrics.record_module_error(module.name)
        else:
            duration_ms = (time.monotonic() - start_time) * 1000
            self.metrics.record_command(trigger, duration_ms, error=False)

        # ── Middleware after ───────────────────────────────────────────────────
        self.middleware.run_after(ctx, error)

    def _handle_builtin(
        self,
        textmessage: TextMessage,
        trigger:     str,
        args:        List[str],
    ) -> bool:
        """
        Handle built-in commands. Returns ``True`` if command was consumed.

        Built-ins checked here:
            .help, .status, .modules, .reload, .config, .role, .shutdown
        """
        uid   = int(textmessage.nFromUserID)
        admin = self.is_admin(uid)
        cmd   = trigger.lstrip("./").lower()

        # ── .help ──────────────────────────────────────────────────────────────
        if cmd == "help":
            self._cmd_help(textmessage, args)
            return True

        # ── Admin-only below this line ─────────────────────────────────────────
        if not admin:
            if cmd in ("status", "modules", "reload", "shutdown"):
                self._send_response(textmessage, self.i18n.t("core.access_denied_admin"))
                return cmd in ("status", "modules", "reload", "shutdown")
            if cmd == "config" and args and args[0].lower() == "reload":
                self._send_response(textmessage, self.i18n.t("core.access_denied_admin"))
                return True
            if cmd == "role":
                self._send_response(textmessage, self.i18n.t("core.access_denied_admin"))
                return True
            return False

        if cmd == "status":
            report = self.metrics.format_status_report(self)
            self._send_response(textmessage, report)
            return True

        if cmd == "modules":
            self._cmd_modules(textmessage)
            return True

        if cmd == "reload":
            self._cmd_reload(textmessage, args)
            return True

        if cmd == "config" and args and args[0].lower() == "reload":
            self._cmd_config_reload(textmessage)
            return True

        if cmd == "role":
            self._cmd_role(textmessage, args)
            return True

        if cmd == "shutdown":
            self._send_response(textmessage, self.i18n.t("core.shutdown_msg"))
            threading.Timer(0.5, self.stop).start()
            return True

        return False

    # ═══════════════════════════════════════════════════════════════════════════
    # Built-in Command Implementations
    # ═══════════════════════════════════════════════════════════════════════════

    def _cmd_help(self, textmessage: TextMessage, args: List[str]) -> None:
        modules = self.loader.get_all_modules()
        if not modules:
            self._send_response(textmessage, self.i18n.t("core.fallback_help"))
            return

        # .help <module_name> — specific module detail
        if args:
            query = " ".join(args).lower()
            match = next(
                (m for m in modules.values() if query in m.name.lower()),
                None,
            )
            if match:
                sep  = "━" * 26
                cmds = "\n    ".join(match.commands or ["(no commands)"])
                msg  = (
                    f"{sep}\n"
                    f"📦 {match.name}  v{match.version}\n"
                    f"   by {match.manifest.get('author', 'Unknown')}\n"
                    f"{sep}\n"
                    f"{match.manifest.get('description', '')}\n\n"
                    f"Commands:\n    {cmds}\n"
                    f"{sep}"
                )
                self._send_response(textmessage, msg)
            else:
                self._send_response(textmessage, self.i18n.t("core.module_not_found", query=query))
            return

        # .help — list all
        lines = [self.i18n.t("core.available_commands")]
        for module in modules.values():
            cmds = ", ".join(module.commands) if module.commands else "(no commands)"
            desc = module.manifest.get("description", "")
            lines.append(f"▸ {module.name} v{module.version}")
            lines.append(f"  {cmds}")
            if desc:
                lines.append(f"  {desc}")
            lines.append("")
        lines.append(self.i18n.t("core.help_hint"))
        self._send_response(textmessage, "\n".join(lines))

    def _cmd_modules(self, textmessage: TextMessage) -> None:
        modules  = self.loader.get_all_modules()
        circuits = self.loader.get_circuit_status()
        if not modules:
            self._send_response(textmessage, self.i18n.t("core.no_active_modules"))
            return
        lines = [self.i18n.t("core.active_modules", count=len(modules))]
        for folder, m in modules.items():
            status = " ⚡[SUSPENDED]" if circuits.get(folder) else ""
            cmds   = ", ".join(m.commands) if m.commands else "—"
            lines.append(f"  • {m.name} v{m.version}{status}")
            lines.append(f"    Commands: {cmds}")
        self._send_response(textmessage, "\n".join(lines))

    def _cmd_reload(self, textmessage: TextMessage, args: List[str]) -> None:
        if not args:
            self._send_response(textmessage, self.i18n.t("core.usage_reload"))
            return
        target = args[0].lower()
        if target == "all":
            results = []
            for name in list(self.loader.get_all_modules().keys()):
                ok = self.loader.reload_module(name)
                results.append(f"{'✅' if ok else '❌'} {name}")
            self.loader.scan_and_load_all()  # pick up new modules
            msg = self.i18n.t("core.reload_all", results="\n".join(results))
        else:
            ok  = self.loader.reload_module(target)
            msg = (
                self.i18n.t("core.module_reloaded", module_name=target)
                if ok
                else self.i18n.t("core.module_failed", module_name=target)
            )
        self._send_response(textmessage, msg)

    def _cmd_config_reload(self, textmessage: TextMessage) -> None:
        try:
            with open(self._config_path, encoding="utf-8") as f:
                new_config = json.load(f)

            self._config      = new_config
            bot_cfg           = new_config.get("bot", {})
            self._response_mode = bot_cfg.get("response_mode", "auto")

            raw_prefix = bot_cfg.get("command_prefix", [".", "/"])
            self._prefixes = (
                [raw_prefix] if isinstance(raw_prefix, str) else list(raw_prefix)
            )

            new_admins     = new_config.get("acl", {}).get("admin_usernames", [])
            self._acl_admins = [u.lower() for u in new_admins]
            self.permissions.reload_acl(new_admins)

            self.events.emit("core.config_reloaded", new_config)
            self._send_response(textmessage, self.i18n.t("core.config_reloaded"))
            log.info("config.json reloaded via .config reload.")
        except Exception as e:
            log.exception(f"Failed to reload config.json: {e}")
            self._send_response(textmessage, self.i18n.t("core.config_reload_failed", error=str(e)))

    def _cmd_role(self, textmessage: TextMessage, args: List[str]) -> None:
        if not args:
            self._send_response(textmessage, self.i18n.t("core.role_usage"))
            return

        sub = args[0].lower()

        if sub == "list":
            assignments = self.permissions.list_assignments()
            if not assignments:
                self._send_response(textmessage, self.i18n.t("core.role_no_custom"))
                return
            lines = [self.i18n.t("core.role_assignments")]
            for uname, role_name in sorted(assignments.items()):
                lines.append(f"  {uname} → {role_name}")
            self._send_response(textmessage, "\n".join(lines))

        elif sub == "get" and len(args) >= 2:
            target = args[1].lower()
            role   = self.permissions.get_role_for_username(target)
            self._send_response(textmessage, self.i18n.t("core.role_get", target=target, role=role.display))

        elif sub == "set" and len(args) >= 3:
            target    = args[1].lower()
            role_name = args[2].lower()
            try:
                role = Role.from_name(role_name)
            except ValueError as e:
                self._send_response(textmessage, self.i18n.t("core.role_error", error=str(e)))
                return
            try:
                granter = tt_str(self.getUser(int(textmessage.nFromUserID)).szUsername)
            except Exception:
                granter = "admin"
            self.permissions.set_role(target, role, granted_by=granter)
            self._send_response(
                textmessage, self.i18n.t("core.role_set", target=target, role=role.display, granter=granter)
            )

        elif sub == "remove" and len(args) >= 2:
            target  = args[1].lower()
            removed = self.permissions.remove_role(target)
            if removed:
                self._send_response(textmessage, self.i18n.t("core.role_removed", target=target))
            else:
                self._send_response(textmessage, self.i18n.t("core.role_remove_not_found", target=target))

        else:
            self._send_response(textmessage, self.i18n.t("core.role_invalid_syntax"))

    # ═══════════════════════════════════════════════════════════════════════════
    # SDK Event Handlers
    # ═══════════════════════════════════════════════════════════════════════════

    def onConnectSuccess(self) -> None:
        log.info("✅ TCP/UDP connection established.")
        self._set_state(BotState.CONNECTED)
        self._reconnect_delay = self._BACKOFF_INITIAL   # reset backoff on success
        self._dispatch("on_connection_success")
        self._do_login()

    def onConnectFailed(self) -> None:
        log.warning("Connection attempt failed.")
        self._dispatch("on_connection_lost")
        self._schedule_reconnect()

    def onConnectionLost(self) -> None:
        log.warning("Connection lost.")
        self._set_state(BotState.RECONNECTING)
        self._dispatch("on_connection_lost")
        self._schedule_reconnect()

    def onCmdMyselfLoggedIn(self, user_id: int, useraccount: UserAccount) -> None:
        log.info(f"✅ Login successful! Bot User ID: {user_id}")
        self._dispatch("on_cmd_myself_logged_in", user_id, useraccount)
        self._do_join_channel()

    def onCmdUserLoggedIn(self, user: User) -> None:
        self._dispatch("on_user_logged_in", user)

    def onCmdUserLoggedOut(self, user: User) -> None:
        self._dispatch("on_user_logged_out", user)

    def onCmdUserJoinedChannel(self, user: User) -> None:
        if int(user.nChannelID) == self._channel_id:
            if int(user.nUserID) == self.getMyUserID():
                self._set_state(BotState.IN_CHANNEL)
                log.info(f"✅ Joined channel {self._channel_id}. Bot is fully operational.")
                
                # Setup bot status
                status_mode = self._config.get("bot", {}).get("status_mode", 0)
                status_text = self._config.get("bot", {}).get("status_text", "")
                if status_text or status_mode != 0:
                    self.doChangeStatus(status_mode, status_text)
        self._dispatch("on_user_join", user)

    def onCmdUserLeftChannel(self, channel_id: int, user: User) -> None:
        self._dispatch("on_user_left", channel_id, user)

    def onCmdUserUpdate(self, user: User) -> None:
        self._dispatch("on_user_state_change", user)

    def onCmdUserTextMessage(self, textmessage: TextMessage) -> None:
        """
        Intercepts all text messages.

        Processing order:
        1. ``_dispatch("on_text_message")`` — all modules see every message.
        2. ``ConversationManager.intercept()`` — short-circuits if user is in
           an active conversation (message is NOT routed as a command).
        3. Command prefix check → ``_route_command()``.
        """
        # Ignore messages from self
        if int(textmessage.nFromUserID) == self.getMyUserID():
            return

        # 1. Notify all modules of the raw message
        self._dispatch("on_text_message", textmessage)

        # 2. Conversation interception
        if self.conversations.intercept(textmessage):
            return

        # 3. Command routing
        raw = tt_str(textmessage.szMessage).strip()
        if any(raw.startswith(p) for p in self._prefixes):
            self._route_command(textmessage)

    def onCmdChannelNew(self, channel: Channel) -> None:
        self._dispatch("on_channel_new", channel)

    def onCmdChannelUpdate(self, channel: Channel) -> None:
        self._dispatch("on_channel_update", channel)

    def onCmdChannelRemove(self, channel: Channel) -> None:
        self._dispatch("on_channel_remove", channel)

    def onCmdServerUpdate(self, serverproperties: ServerProperties) -> None:
        self._dispatch("on_server_update", serverproperties)

    def onCmdFileNew(self, remotefile: RemoteFile) -> None:
        self._dispatch("on_file_new", remotefile)

    def onCmdFileRemove(self, remotefile: RemoteFile) -> None:
        self._dispatch("on_file_remove", remotefile)

    def onUserStateChange(self, user: User) -> None:
        self._dispatch("on_user_state_change", user)

    def onUserAudioBlock(self, user_id: int, stream_type: StreamType) -> None:
        self._dispatch("on_user_audio_block", user_id, stream_type)

    def onStreamMediaFile(self, mediafileinfo: MediaFileInfo) -> None:
        self._dispatch("on_stream_media_file", mediafileinfo)

    def onCmdError(self, cmdId: int, clienterrormsg: ClientErrorMsg) -> None:
        code  = int(clienterrormsg.nErrorNo)
        descr = tt_str(clienterrormsg.szErrorMsg)
        log.error(f"TeamTalk SDK error {code}: {descr}")

    def onClientKeepAlive(self, wait_ms: int) -> None:
        pass  # keep-alive ping — no action needed
