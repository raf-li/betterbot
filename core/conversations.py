# Copyright (c) 2026 Rafli.
# Author: Rafli (Fli)
# Copyright: © 2026 Rafli.
# Project Philosophy: "A high-end, decoupled, skeleton framework for TeamTalk 5."

"""
core/conversations.py — Multi-Step Conversation Manager for BetterBot.

Enables wizard-style, multi-turn interactions between the bot and a user.
A "conversation" is a sequence of prompts the bot sends, each waiting for
the user's reply before advancing to the next step.

Without this system, multi-step flows require error-prone manual state
management in ``shared_data``. This module encapsulates all of that.

Example flow::

    User: .register
    Bot:  Step 1/2 — Please enter your display name:
    User: Rafli Bot
    Bot:  Step 2/2 — Please enter your timezone (e.g. Asia/Jakarta):
    User: Asia/Jakarta
    Bot:  ✅ Registered! Name: Rafli Bot | TZ: Asia/Jakarta

Usage in modules::

    from core.conversations import ConversationStep

    def _cmd_register(self, ctx) -> None:
        steps = [
            ConversationStep(
                prompt    = "Step 1/2 — Enter your display name:",
                key       = "display_name",
                validator = lambda v: (len(v) >= 2, "Name must be at least 2 characters."),
            ),
            ConversationStep(
                prompt = "Step 2/2 — Enter your timezone (e.g. Asia/Jakarta):",
                key    = "timezone",
            ),
        ]
        self.bot.conversations.begin(
            user_id    = ctx.user_id,
            steps      = steps,
            on_complete = self._on_register_complete,
        )

    def _on_register_complete(self, user_id: int, data: dict) -> None:
        # data = {"display_name": "Rafli Bot", "timezone": "Asia/Jakarta"}
        self.bot.send_pm(user_id, f"✅ Registered! {data}")
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple, TYPE_CHECKING

if TYPE_CHECKING:
    from core.engine import BotEngine
from TeamTalkPy.TeamTalk5 import TextMessage
from core.logger import get_logger
from core.utils import tt_str

log = get_logger("core.conversations")


# ═══════════════════════════════════════════════════════════════════════════════
# Step Definition
# ═══════════════════════════════════════════════════════════════════════════════

@dataclass
class ConversationStep:
    """
    Defines a single step in a multi-turn conversation.

    Attributes:
        prompt    (str):                The message sent to the user asking for input.
        key       (str):               The dict key used to store the user's response
                                       in the ``data`` dict passed to ``on_complete``.
        validator (Callable, optional):A callable ``(str) -> (bool, str)`` that
                                       validates the user's reply. Returns a tuple
                                       of ``(is_valid, error_message)``. If the input
                                       is invalid, the bot re-sends the prompt with
                                       the error message.
        timeout   (float):             Seconds to wait for user input before the
                                       conversation times out. Default: 120s.
    """
    prompt:    str
    key:       str
    validator: Optional[Callable[[str], Tuple[bool, str]]] = None
    timeout:   float = 120.0


# ═══════════════════════════════════════════════════════════════════════════════
# Active Conversation
# ═══════════════════════════════════════════════════════════════════════════════

class _ActiveConversation:
    """Internal state for a single active conversation."""

    def __init__(
        self,
        user_id:    int,
        steps:      List[ConversationStep],
        on_complete: Callable[[int, Dict[str, Any]], None],
        on_cancel:   Optional[Callable[[int], None]] = None,
        on_timeout:  Optional[Callable[[int], None]] = None,
    ) -> None:
        self.user_id    = user_id
        self.steps      = steps
        self.on_complete = on_complete
        self.on_cancel  = on_cancel
        self.on_timeout = on_timeout

        self.current_step = 0
        self.data: Dict[str, Any] = {}
        self._last_activity = time.time()
        self._timeout_timer: Optional[threading.Timer] = None

    @property
    def active_step(self) -> ConversationStep:
        return self.steps[self.current_step]

    @property
    def is_last_step(self) -> bool:
        return self.current_step >= len(self.steps) - 1

    def touch(self) -> None:
        """Reset the last-activity timestamp."""
        self._last_activity = time.time()

    def advance(self, value: str) -> None:
        """Store the response and move to the next step."""
        self.data[self.active_step.key] = value
        self.current_step += 1
        self.touch()


# ═══════════════════════════════════════════════════════════════════════════════
# Conversation Manager
# ═══════════════════════════════════════════════════════════════════════════════

class ConversationManager:
    """
    Manages active multi-step conversations between the bot and users.

    Only one conversation can be active per user at a time. Starting a new
    conversation cancels any existing one for that user.

    The manager integrates into ``BotEngine.onCmdUserTextMessage`` — any
    incoming message from a user who has an active conversation is intercepted
    and routed to that conversation instead of the normal command router.

    Attributes:
        _bot     (BotEngine):                  Bot engine reference.
        _active  (Dict[int, _ActiveConversation]): Conversations keyed by user_id.
        _lock    (threading.Lock):              Thread-safety guard.
    """

    def __init__(self, bot: "BotEngine") -> None:
        self._bot    = bot
        self._active: Dict[int, _ActiveConversation] = {}
        self._lock   = threading.Lock()

    # ─── Public API ─────────────────────────────────────────────────────────

    def begin(
        self,
        user_id:     int,
        steps:       List[ConversationStep],
        on_complete: Callable[[int, Dict[str, Any]], None],
        on_cancel:   Optional[Callable[[int], None]] = None,
        on_timeout:  Optional[Callable[[int], None]] = None,
    ) -> None:
        """
        Start a multi-step conversation with a user.

        If a conversation is already active for this user, it is cancelled
        before the new one begins.

        Args:
            user_id    (int):       TeamTalk session User ID of the participant.
            steps      (List):      Ordered list of ``ConversationStep`` objects.
            on_complete(Callable):  Called with ``(user_id, data_dict)`` when all
                                    steps complete successfully.
            on_cancel  (Callable):  Called with ``(user_id,)`` if the conversation
                                    is cancelled via ``cancel()``.
            on_timeout (Callable):  Called with ``(user_id,)`` if a step times out.
                                    If ``None``, a default timeout message is sent.

        Raises:
            ValueError: If ``steps`` is empty.
        """
        if not steps:
            raise ValueError("ConversationManager.begin(): steps list cannot be empty.")

        # Cancel any existing conversation for this user
        self.cancel(user_id, silent=True)

        conv = _ActiveConversation(
            user_id     = user_id,
            steps       = steps,
            on_complete  = on_complete,
            on_cancel   = on_cancel,
            on_timeout  = on_timeout,
        )

        with self._lock:
            self._active[user_id] = conv

        log.debug(f"Conversation started for user_id={user_id} ({len(steps)} steps).")
        self._send_step_prompt(conv)
        self._arm_timeout(conv)

    def intercept(self, textmessage: TextMessage) -> bool:
        user_id = int(textmessage.nFromUserID)
        with self._lock:
            conv = self._active.get(user_id)

        if conv is None:
            return False

        # Ambil pesan asli
        raw_text = tt_str(textmessage.szMessage)
        text = raw_text.strip()

        # 1. FILTER SAMPAH SISTEM
        # Jika teks kosong, atau hanya notifikasi 'typing', atau terlalu pendek (< 2 karakter)
        # Kecuali kalau jawabannya memang cuma 1 huruf (tapi biasanya detail/kategori lebih panjang)
        if not text or "typing" in text.lower() or len(text) < 1:
            return True 

        low_text = text.lower()
        
        # 2. DINAMIS CANCEL CHECK
        prefixes = self._bot._prefixes if hasattr(self._bot, '_prefixes') else [".", "/"]
        if any(low_text == f"{p}cancel" for p in prefixes) or low_text in ("exit", "quit", "batal"):
            self.cancel(user_id)
            self._bot.send_pm(user_id, "❌ Percakapan dibatalkan.")
            return True

        # 3. PROSES JAWABAN
        # Pastikan kita tidak memproses langkah yang sama dua kali dalam sekejap
        step = conv.active_step
        
        # Eksekusi validator jika ada
        if step.validator is not None:
            is_valid, error_msg = step.validator(text)
            if not is_valid:
                self._bot.send_pm(user_id, f"⚠️  {error_msg}\n{step.prompt}")
                conv.touch()
                return True

        # Simpan jawaban dan maju ke langkah berikutnya
        conv.advance(text)
        self._disarm_timeout(conv)

        # Cek apakah ini langkah terakhir
        if conv.current_step >= len(conv.steps):
            self._finish(conv)
        else:
            # Kirim pertanyaan berikutnya
            self._send_step_prompt(conv)
            self._arm_timeout(conv)

        return True

    def cancel(self, user_id: int, silent: bool = False) -> bool:
        """
        Cancel an active conversation for a user.

        Args:
            user_id (int):  The user whose conversation to cancel.
            silent  (bool): If ``True``, do not send a cancellation message.
                            Used when overwriting with a new conversation.

        Returns:
            bool: ``True`` if a conversation was found and cancelled.
        """
        with self._lock:
            conv = self._active.pop(user_id, None)

        if conv is None:
            return False

        self._disarm_timeout(conv)

        if not silent:
            self._bot.send_pm(user_id, "❌ Conversation cancelled.")
            if conv.on_cancel:
                try:
                    conv.on_cancel(user_id)
                except Exception as e:
                    log.exception(f"Error in conversation on_cancel hook: {e}")

        log.debug(f"Conversation cancelled for user_id={user_id}.")
        return True

    def is_active(self, user_id: int) -> bool:
        """Return ``True`` if a conversation is active for this user."""
        with self._lock:
            return user_id in self._active

    def active_count(self) -> int:
        """Return the number of currently active conversations."""
        with self._lock:
            return len(self._active)

    # ─── Internal ────────────────────────────────────────────────────────────

    def _send_step_prompt(self, conv: _ActiveConversation) -> None:
        """Send the current step's prompt to the user."""
        step      = conv.active_step
        step_num  = conv.current_step + 1
        total     = len(conv.steps)
        prompt    = f"[{step_num}/{total}] {step.prompt}"
        self._bot.send_pm(conv.user_id, prompt)

    def _finish(self, conv: _ActiveConversation) -> None:
        """Mark conversation complete, remove from active, and call on_complete."""
        with self._lock:
            self._active.pop(conv.user_id, None)

        log.debug(f"Conversation complete for user_id={conv.user_id}. data={conv.data}")
        try:
            conv.on_complete(conv.user_id, conv.data)
        except Exception as e:
            log.exception(f"Error in conversation on_complete hook: {e}")

    def _arm_timeout(self, conv: _ActiveConversation) -> None:
        """Set or reset the timeout timer for the current step."""
        self._disarm_timeout(conv)
        timeout = conv.active_step.timeout
        conv._timeout_timer = threading.Timer(timeout, self._on_timeout, args=(conv,))
        conv._timeout_timer.daemon = True
        conv._timeout_timer.start()

    def _disarm_timeout(self, conv: _ActiveConversation) -> None:
        """Cancel the current timeout timer if it is running."""
        if conv._timeout_timer and conv._timeout_timer.is_alive():
            conv._timeout_timer.cancel()
        conv._timeout_timer = None

    def _on_timeout(self, conv: _ActiveConversation) -> None:
        """Called when a step times out."""
        with self._lock:
            if conv.user_id not in self._active:
                return  # Already completed or cancelled
            self._active.pop(conv.user_id, None)

        log.debug(f"Conversation timed out for user_id={conv.user_id}.")

        if conv.on_timeout:
            try:
                conv.on_timeout(conv.user_id)
            except Exception as e:
                log.exception(f"Error in conversation on_timeout hook: {e}")
        else:
            self._bot.send_pm(conv.user_id, "⏰ Conversation timed out. Please try again.")
