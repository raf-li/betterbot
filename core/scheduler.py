# Copyright (c) 2026 Rafli.
# Author: Rafli (Fli)
# Copyright: © 2026 Rafli.
# Project Philosophy: "A high-end, decoupled, skeleton framework for TeamTalk 5."

"""
core/scheduler.py — Task Scheduler for the BetterBot Framework.

Allows modules to register recurring tasks that run at fixed intervals
without blocking the main event loop. Think of it as a lightweight cron
system embedded inside the bot.

Usage (via BaseModule shortcuts)::

    # Register a task in on_cmd_myself_logged_in
    self.schedule(
        name="hourly_ping",
        func=self._send_ping,
        interval=3600,
        run_immediately=False,
    )

    # Remove it in cleanup()
    self.cancel("hourly_ping")

Or directly::

    self.bot.scheduler.add_job("my_task", callback, interval_seconds=60)
    self.bot.scheduler.remove_job("my_task")
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, Optional

from core.logger import get_logger

log = get_logger("core.scheduler")


@dataclass
class ScheduledJob:
    """
    Represents a single registered scheduled task.

    Attributes:
        name             (str):      Unique identifier for the job.
        func             (Callable): The callable to execute.
        interval_seconds (float):    How often to run the job, in seconds.
        run_immediately  (bool):     If ``True``, execute once right after registration.
        _next_run        (float):    Epoch timestamp of the next scheduled run.
    """
    name:             str
    func:             Callable
    interval_seconds: float
    run_immediately:  bool  = False
    _next_run:        float = field(default=0.0, init=False)

    def __post_init__(self) -> None:
        if self.run_immediately:
            self._next_run = 0.0  # Due immediately
        else:
            self._next_run = time.time() + self.interval_seconds

    def is_due(self) -> bool:
        """Return ``True`` if this job should be executed now."""
        return time.time() >= self._next_run

    def reschedule(self) -> None:
        """Advance ``_next_run`` by one interval from the current time."""
        self._next_run = time.time() + self.interval_seconds


class Scheduler:
    """
    Lightweight, thread-safe job scheduler for recurring bot tasks.

    A background thread wakes every second, checks which registered jobs
    are due, and executes them — each in its own thread to prevent one slow
    job from blocking others.

    Attributes:
        _jobs    (Dict[str, ScheduledJob]): Registered jobs by name.
        _lock    (threading.Lock):          Guards the ``_jobs`` dictionary.
        _running (bool):                    Worker loop flag.
        _thread  (threading.Thread):        The background ticker thread.
    """

    TICK_INTERVAL: float = 1.0  # How often the ticker checks for due jobs (seconds)

    def __init__(self) -> None:
        self._jobs:    Dict[str, ScheduledJob] = {}
        self._lock     = threading.Lock()
        self._running  = False
        self._thread:  Optional[threading.Thread] = None

    # ─── Lifecycle ─────────────────────────────────────────────────────────────

    def start(self) -> None:
        """
        Start the background ticker thread.

        Called automatically by ``BotEngine.run()``. Idempotent — safe to call
        multiple times.
        """
        if self._running:
            return
        self._running = True
        self._thread  = threading.Thread(
            target=self._tick, daemon=True, name="Scheduler"
        )
        self._thread.start()
        log.info("Scheduler started.")

    def stop(self) -> None:
        """
        Stop the ticker thread gracefully.

        Called automatically during ``BotEngine.stop()``. Waits up to 3
        seconds for the thread to exit.
        """
        self._running = False
        if self._thread:
            self._thread.join(timeout=3)
        log.info("Scheduler stopped.")

    # ─── Job Management ────────────────────────────────────────────────────────

    def add_job(
        self,
        name:             str,
        func:             Callable,
        interval_seconds: float,
        run_immediately:  bool = False,
    ) -> None:
        """
        Register a new recurring job, or replace an existing one with the same name.

        Args:
            name             (str):      Unique job name. Use a namespaced format
                                         such as ``"my_module.my_task"`` to avoid
                                         collisions between modules.
            func             (Callable): Zero-argument callable to execute. Wrap
                                         arguments with ``functools.partial`` if needed.
            interval_seconds (float):    Execution interval in seconds.
            run_immediately  (bool):     If ``True``, execute once right after
                                         registration without waiting one interval.
                                         Default: ``False``.

        Example:
            >>> import functools
            >>> scheduler.add_job(
            ...     "greeter.morning",
            ...     functools.partial(bot.send_channel_msg, 1, "Good morning!"),
            ...     interval_seconds=86400,
            ...     run_immediately=False,
            ... )
        """
        job = ScheduledJob(
            name=name,
            func=func,
            interval_seconds=interval_seconds,
            run_immediately=run_immediately,
        )
        with self._lock:
            if name in self._jobs:
                log.debug(f"Scheduler: replacing existing job '{name}'.")
            self._jobs[name] = job
            log.info(
                f"Scheduler: job '{name}' registered "
                f"(every {interval_seconds}s, immediate={run_immediately})."
            )

    def remove_job(self, name: str) -> bool:
        """
        Unregister a job by name.

        Args:
            name (str): The job name to remove.

        Returns:
            bool: ``True`` if the job existed and was removed, ``False`` otherwise.
        """
        with self._lock:
            if name in self._jobs:
                del self._jobs[name]
                log.info(f"Scheduler: job '{name}' removed.")
                return True
        log.debug(f"Scheduler: remove_job called for unknown job '{name}'.")
        return False

    def remove_all_jobs_for(self, prefix: str) -> int:
        """
        Remove all jobs whose name starts with ``prefix``.

        Useful in a module's ``cleanup()`` to remove all its jobs at once::

            self.bot.scheduler.remove_all_jobs_for("my_module.")

        Args:
            prefix (str): Job name prefix to match.

        Returns:
            int: Number of jobs removed.
        """
        with self._lock:
            targets = [n for n in self._jobs if n.startswith(prefix)]
            for name in targets:
                del self._jobs[name]

        if targets:
            log.info(f"Scheduler: removed {len(targets)} job(s) with prefix '{prefix}'.")
        return len(targets)

    def list_jobs(self) -> Dict[str, float]:
        """
        Return a snapshot of registered jobs and their next run timestamps.

        Returns:
            Dict[str, float]: ``{job_name: next_run_epoch_timestamp}``
        """
        with self._lock:
            return {name: job._next_run for name, job in self._jobs.items()}

    # ─── Internal ──────────────────────────────────────────────────────────────

    def _tick(self) -> None:
        """
        Background ticker loop.

        Wakes every ``TICK_INTERVAL`` seconds, checks all registered jobs,
        and fires any that are due — each in its own daemon thread.
        """
        while self._running:
            time.sleep(self.TICK_INTERVAL)
            due_jobs: list = []

            with self._lock:
                for name, job in list(self._jobs.items()):
                    if job.is_due():
                        due_jobs.append(job)

            for job in due_jobs:
                threading.Thread(
                    target=self._run_job,
                    args=(job,),
                    daemon=True,
                    name=f"Job-{job.name}",
                ).start()

    def _run_job(self, job: ScheduledJob) -> None:
        """
        Execute a single job and reschedule it.

        Args:
            job (ScheduledJob): The job to execute.
        """
        job.reschedule()  # Reschedule BEFORE executing to keep timing accurate
        try:
            log.debug(f"Scheduler: executing job '{job.name}'.")
            job.func()
        except Exception as e:
            log.exception(f"Scheduler: error in job '{job.name}': {e}")
