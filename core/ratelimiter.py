# Copyright (c) 2026 Rafli.
# Author: Rafli (Fli)
# Copyright: © 2026 Rafli.
# Project Philosophy: "A high-end, decoupled, skeleton framework for TeamTalk 5."

"""
core/ratelimiter.py — Message Rate Limiter for the BetterBot Framework.

TeamTalk servers can kick clients that send messages too rapidly (flood).
This module provides a thread-safe FIFO queue that enforces a minimum delay
between outgoing messages, protecting the bot from being kicked.

Usage (internal, handled automatically by BotEngine)::

    limiter = RateLimiter(delay_ms=300, max_queue=50)
    limiter.enqueue(bot.doTextMessage, msg)
    # ... on shutdown:
    limiter.stop()
"""

from __future__ import annotations

import queue
import threading
import time
from typing import Any, Callable, Tuple

from core.logger import get_logger

log = get_logger("core.ratelimiter")


class RateLimiter:
    """
    Thread-safe FIFO message queue that enforces a minimum inter-message delay.

    A dedicated background worker thread drains the queue one item at a time,
    sleeping ``delay_ms`` milliseconds between each send. If the queue is full,
    new items are silently dropped and a warning is logged.

    Attributes:
        _delay     (float):              Minimum delay between sends, in seconds.
        _max_queue (int):                Maximum number of pending items.
        _queue     (queue.Queue):        The internal FIFO queue.
        _worker    (threading.Thread):   Background drain thread.
        _running   (bool):              Worker loop flag.
    """

    def __init__(self, delay_ms: int = 300, max_queue: int = 50) -> None:
        """
        Args:
            delay_ms  (int): Minimum milliseconds between consecutive sends.
                             Default: 300ms.
            max_queue (int): Maximum items in the queue before new items are
                             dropped. Default: 50.
        """
        self._delay     = delay_ms / 1000.0
        self._max_queue = max_queue
        self._queue: queue.Queue[Tuple[Callable, tuple, dict]] = queue.Queue(
            maxsize=max_queue
        )
        self._running = True
        self._worker  = threading.Thread(target=self._process, daemon=True, name="RateLimiter")
        self._worker.start()
        log.debug(f"RateLimiter started (delay={delay_ms}ms, max_queue={max_queue})")

    # ─── Public API ────────────────────────────────────────────────────────────

    def enqueue(self, func: Callable, *args: Any, **kwargs: Any) -> bool:
        """
        Add a callable to the send queue.

        The callable is executed by the background worker after the configured
        delay. If the queue is already full, the item is dropped.

        Args:
            func     (Callable): The function to call (e.g. ``bot.doTextMessage``).
            *args:               Positional arguments forwarded to ``func``.
            **kwargs:            Keyword arguments forwarded to ``func``.

        Returns:
            bool: ``True`` if the item was queued, ``False`` if it was dropped.
        """
        try:
            self._queue.put_nowait((func, args, kwargs))
            return True
        except queue.Full:
            log.warning(
                f"RateLimiter queue full ({self._max_queue} items) — message dropped."
            )
            return False

    def stop(self) -> None:
        """
        Signal the worker thread to stop after draining remaining items.

        Blocks for up to 2 seconds waiting for the thread to finish.
        """
        self._running = False
        # Unblock the worker if it is waiting on an empty queue
        try:
            self._queue.put_nowait((None, (), {}))
        except queue.Full:
            pass
        self._worker.join(timeout=2)
        log.debug("RateLimiter stopped.")

    @property
    def queue_size(self) -> int:
        """Current number of items waiting in the queue."""
        return self._queue.qsize()

    # ─── Internal ──────────────────────────────────────────────────────────────

    def _process(self) -> None:
        """
        Background worker loop.

        Continuously dequeues items and executes them, sleeping ``_delay``
        seconds between each execution. Exits when ``_running`` is False
        and a sentinel ``None`` function is dequeued.
        """
        while self._running:
            try:
                func, args, kwargs = self._queue.get(timeout=1.0)
            except queue.Empty:
                continue

            if func is None:
                break  # Sentinel — stop signal

            try:
                func(*args, **kwargs)
            except Exception as e:
                log.exception(f"RateLimiter: error executing queued call: {e}")
            finally:
                self._queue.task_done()

            if self._running:
                time.sleep(self._delay)
