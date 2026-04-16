# Copyright (c) 2026 Rafli.
# Author: Rafli (Fli)
# Copyright: © 2026 Rafli.
# Project Philosophy: "A high-end, decoupled, skeleton framework for TeamTalk 5."

"""
core/logger.py — Centralized logging system for the BetterBot Framework.

Each time the bot is launched, a new log file is created with the format:
    logs/log_YYYYMMDD_HHMMSS.log

This module exposes a ``get_logger(name)`` function that any component
(core or module) can call to obtain a pre-configured logger.
"""

import logging
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional


# ─── Internal state ────────────────────────────────────────────────────────────
_initialized: bool = False
_log_file_path: Optional[Path] = None

# Consistent log format used across the entire application
_LOG_FORMAT = "[%(asctime)s] [%(levelname)-8s] [%(name)s] %(message)s"
_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


def setup_logging(
    logs_dir: str = "logs",
    level: int = logging.DEBUG,
) -> Path:
    """
    Initialize the logging system. Must be called ONCE at program startup (from main.py).

    Creates two handlers:
    1. StreamHandler  — writes to stdout, level INFO.
    2. FileHandler    — writes to ``log_YYYYMMDD_HHMMSS.log``, level DEBUG.

    Args:
        logs_dir (str): Directory where log files are stored. Default: "logs".
        level    (int): Minimum logging level for the file handler. Default: DEBUG.

    Returns:
        Path: Absolute path to the newly created log file.

    Example:
        >>> from core.logger import setup_logging
        >>> log_path = setup_logging()
        >>> print(f"Logging to: {log_path}")
    """
    global _initialized, _log_file_path

    if _initialized:
        return _log_file_path  # type: ignore[return-value]

    # Ensure the logs/ directory exists
    log_dir = Path(logs_dir)
    log_dir.mkdir(parents=True, exist_ok=True)

    # Unique log filename based on the current run timestamp
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_filename = log_dir / f"log_{timestamp}.log"
    _log_file_path = log_filename.resolve()

    # ── Root logger configuration ──────────────────────────────────────────────
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.DEBUG)  # Root accepts all; handlers do the filtering

    formatter = logging.Formatter(_LOG_FORMAT, datefmt=_DATE_FORMAT)

    # Handler 1: Console (INFO and above to avoid noise)
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.INFO)
    console_handler.setFormatter(formatter)

    # Handler 2: File (DEBUG and above — full detail for debugging)
    file_handler = logging.FileHandler(_log_file_path, encoding="utf-8")
    file_handler.setLevel(level)
    file_handler.setFormatter(formatter)

    root_logger.addHandler(console_handler)
    root_logger.addHandler(file_handler)

    _initialized = True

    # First log entry after setup completes
    startup_logger = logging.getLogger("core.logger")
    startup_logger.info("=" * 60)
    startup_logger.info("BetterBot Framework — Logging initialized")
    startup_logger.info(f"Log file : {_log_file_path}")
    startup_logger.info(f"Started  : {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    startup_logger.info("=" * 60)

    return _log_file_path


def get_logger(name: str) -> logging.Logger:
    """
    Retrieve a named logger instance.

    Ensure ``setup_logging()`` has been called beforehand.
    If it has not, this function will call setup with default configuration.

    Args:
        name (str): Logger name, typically ``__name__`` of the calling module.
                    Examples: ``"core.engine"``, ``"module.music_player"``

    Returns:
        logging.Logger: A fully configured logger instance.

    Example:
        >>> from core.logger import get_logger
        >>> log = get_logger(__name__)
        >>> log.info("Hello from my module!")
    """
    if not _initialized:
        setup_logging()
    return logging.getLogger(name)


def get_log_file_path() -> Optional[Path]:
    """
    Return the absolute path of the currently active log file.

    Returns:
        Optional[Path]: Path to the log file, or ``None`` if logging has not
                        been initialized yet.
    """
    return _log_file_path
