# Copyright (c) 2026 Rafli.
# Author: Rafli (Fli)
# Copyright: © 2026 Rafli.
# Project Philosophy: "A high-end, decoupled, skeleton framework for TeamTalk 5."

"""
core/context.py — Command Context Object for the BetterBot Framework.

Instead of passing the raw TeamTalk ``TextMessage`` SDK object to module
command handlers, BetterBot wraps it in a rich ``Context`` object that:

  - Pre-parses the trigger, args, and prefix.
  - Lazily resolves the sender's full ``User`` object on demand.
  - Caches the admin check result (single SDK call, not repeated).
  - Exposes one-liner reply helpers (``ctx.reply()``, ``ctx.reply_pm()``,
    ``ctx.reply_channel()``).
  - Carries metadata slots for middleware to attach custom data.

Module developers should type-hint their handler parameter as ``Context``::

    from core.context import Context

    class MyModule(BaseModule):
        def on_command(self, ctx: Context) -> None:
            name = ctx.user_display
            ctx.reply(f"Hello, {name}!")
            if ctx.is_admin:
                ctx.reply_pm("You are an admin — secret info here.")
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, List, Optional

from TeamTalkPy.TeamTalk5 import TextMessage, TextMsgType, User
from core.utils import tt_str

if TYPE_CHECKING:
    from core.engine import BotEngine


class Context:
    """
    Rich command context object passed to ``BaseModule.on_command()``.

    Wraps a raw ``TextMessage`` and adds pre-parsed fields, lazy resolution
    of the sender's ``User`` object, a cached admin check, reply helpers,
    and an open metadata dict for middleware use.

    Attributes:
        bot         (BotEngine)          : The bot engine instance.
        trigger     (str)                : Full command trigger, e.g. ``".play"``.
        command     (str)                : Trigger without prefix, e.g. ``"play"``.
        prefix      (str)                : The prefix that was used: ``"."`` or ``"/"``.
        args        (List[str])          : Space-split arguments after the trigger.
        raw_args    (str)                : Everything after the trigger as one string.
        message     (str)                : Full original message text.
        user_id     (int)                : Sender's session User ID (ephemeral).
        username    (str)                : Sender's permanent account username.
        channel_id  (int)                : Source channel ID (0 for PMs).
        msg_type    (int)                : 1 = PM, 2 = Channel message.
        meta        (Dict[str, Any])     : Open dict for middleware to attach data.
    """

    def __init__(
        self,
        bot:         "BotEngine",
        textmessage: TextMessage,
        trigger:     str,
        args:        List[str],
        prefix:      str,
    ) -> None:
        self.bot     = bot
        self._msg    = textmessage   # Raw SDK object (kept for reply routing)

        # ── Command decomposition ──────────────────────────────────────────────
        self.trigger    = trigger                   # ".play"
        self.prefix     = prefix                    # "."
        self.command    = trigger[len(prefix):]     # "play"
        self.args       = args                      # ["song.mp3", "80"]
        self.raw_args   = " ".join(args)            # "song.mp3 80"

        # ── Message fields ─────────────────────────────────────────────────────
        self.message    = tt_str(textmessage.szMessage).strip()
        self.user_id    = int(textmessage.nFromUserID)
        self.username   = tt_str(textmessage.szFromUsername).strip()
        self.channel_id = int(textmessage.nChannelID)
        self.msg_type   = int(textmessage.nMsgType)

        # ── Lazy-resolved fields (computed on first access) ────────────────────
        self._user:     Optional[User] = None
        self._is_admin: Optional[bool] = None

        # ── Middleware metadata slot ───────────────────────────────────────────
        self.meta: Dict[str, Any] = {}

    # ═══════════════════════════════════════════════════════════════════════════
    # Lazy Properties
    # ═══════════════════════════════════════════════════════════════════════════

    @property
    def user(self) -> Optional[User]:
        """
        The sender's full ``User`` SDK object (lazily resolved on first access).

        Returns ``None`` if the SDK cannot resolve the user (e.g. user logged
        out between message receipt and property access).

        Example:
            >>> nickname = str(ctx.user.szNickname) if ctx.user else ctx.username
        """
        if self._user is None:
            try:
                self._user = self.bot.getUser(self.user_id)
            except Exception:
                pass
        return self._user

    @property
    def user_display(self) -> str:
        """
        The sender's display nickname. Falls back to account username if the
        ``User`` object cannot be resolved.
        """
        if self.user is not None:
            nick = tt_str(self.user.szNickname).strip()
            if nick:
                return nick
        return self.username

    @property
    def is_admin(self) -> bool:
        """
        Whether the sender has administrator privileges (cached after first check).

        Combines whitelist check (``acl.admin_usernames``) and server-level
        admin type check (``uUserType == USERTYPE_ADMIN``).
        """
        if self._is_admin is None:
            self._is_admin = self.bot.is_admin(self.user_id)
        return self._is_admin

    @property
    def is_pm(self) -> bool:
        """``True`` if the command arrived as a private message."""
        return self.msg_type == TextMsgType.MSGTYPE_USER

    @property
    def is_channel_msg(self) -> bool:
        """``True`` if the command arrived as a channel message."""
        return self.msg_type == TextMsgType.MSGTYPE_CHANNEL

    # ═══════════════════════════════════════════════════════════════════════════
    # Argument Helpers
    # ═══════════════════════════════════════════════════════════════════════════

    def arg(self, index: int, default: str = "") -> str:
        """
        Safely get an argument by index.

        Args:
            index   (int): Zero-based argument index.
            default (str): Value returned if the index is out of range.

        Returns:
            str: The argument value, or ``default``.

        Example:
            >>> trigger = ".volume 80"
            >>> ctx.arg(0)   # "80"
            >>> ctx.arg(1)   # "" (default)
        """
        return self.args[index] if index < len(self.args) else default

    def require_args(self, count: int, usage: str) -> bool:
        """
        Assert that at least ``count`` arguments were provided.
        If not, send a usage hint and return ``False``.

        Args:
            count (int): Minimum required argument count.
            usage (str): Usage hint sent to the user on failure.

        Returns:
            bool: ``True`` if sufficient args are present, ``False`` otherwise.

        Example:
            >>> if not ctx.require_args(1, "Usage: .play <filename>"):
            ...     return
        """
        if len(self.args) < count:
            self.reply(f"📋 {usage}")
            return False
        return True

    # ═══════════════════════════════════════════════════════════════════════════
    # Reply Helpers
    # ═══════════════════════════════════════════════════════════════════════════

    def reply(self, text: str) -> None:
        """
        Send a response, automatically matching the source message context.

        - If the original was a PM       → sends a PM back to the sender.
        - If the original was a channel   → sends to the same channel.
        - Respects the bot's ``response_mode`` setting.

        Args:
            text (str): Response text.
        """
        self.bot._send_response(self._msg, text)

    def reply_pm(self, text: str) -> None:
        """
        Always send a private message to the sender, ignoring ``response_mode``.

        Args:
            text (str): Message text.
        """
        self.bot.send_pm(self.user_id, text)

    def reply_channel(self, channel_id: Optional[int] = None, text: str = "") -> None:
        """
        Always send a channel message, ignoring ``response_mode``.

        Args:
            channel_id (int, optional): Target channel. Defaults to the bot's
                                         current channel.
            text       (str):           Message text.
        """
        target = channel_id if channel_id is not None else self.bot.getMyChannelID()
        if target > 0:
            self.bot.send_channel_msg(target, text)
        else:
            self.reply_pm(text)  # Fallback if bot is not in a channel

    def deny(self, reason: Optional[str] = None) -> None:
        """
        Send a standardised access-denied message to the sender.

        Args:
            reason (str, optional): Denial message. Defaults to translation of core.access_denied.
        """
        if reason is None:
            reason = self.t("core.access_denied")
        self.reply(reason)

    def t(self, key: str, **kwargs: Any) -> str:
        """Translate a string via BotEngine I18nManager."""
        return self.bot.i18n.t(key, **kwargs)

    # ═══════════════════════════════════════════════════════════════════════════
    # Dunder
    # ═══════════════════════════════════════════════════════════════════════════

    def __repr__(self) -> str:
        return (
            f"<Context trigger='{self.trigger}' "
            f"user='{self.username}' "
            f"args={self.args} "
            f"{'PM' if self.is_pm else 'CH'}>"
        )
