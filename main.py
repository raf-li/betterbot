# Copyright (c) 2026 Rafli.
# Author: Rafli (Fli)
# Copyright: © 2026 Rafli.
# Project Philosophy: "A high-end, decoupled, skeleton framework for TeamTalk 5."

"""
main.py — BetterBot Framework Bootstrapper.

Entry point. Responsibilities are kept minimal:
1. Resolve and validate ``config.json``
2. Initialise logging
3. Register OS signal handlers for graceful shutdown
4. Instantiate and run ``BotEngine``

© 2026 Rafli. All rights reserved.
"""

import os
import sys
import json
import logging
import signal
from pathlib import Path
from typing import Optional

# ═══════════════════════════════════════════════════════════════════════════════
# Bootstrapper Updater System
# ═══════════════════════════════════════════════════════════════════════════════
if os.path.exists(".update_pending"):
    print("🔄 [Bootstrapper] System Update requested. Pulling from Github...")
    import subprocess
    try:
        subprocess.run(["git", "pull", "origin", "main"], check=True)
        print("✅ [Bootstrapper] Core script updated successfully!")
    except Exception as e:
        print(f"❌ [Bootstrapper] Failed to pull updates: {e}")
    finally:
        try:
            os.remove(".update_pending")
        except OSError:
            pass

_ROOT = Path(__file__).parent.resolve()
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.logger import setup_logging, get_log_file_path
from core.engine import BotEngine

_bot_instance: Optional[BotEngine] = None


def load_config(config_path: str = "config.json") -> dict:
    """
    Read and perform a minimal structural validation of the config file.

    Args:
        config_path (str): Path to ``config.json``. Default: ``"config.json"``.

    Returns:
        dict: Validated configuration dictionary.

    Raises:
        SystemExit: On missing file, invalid JSON, or missing required sections.
    """
    path = Path(config_path)
    if not path.exists():
        print(
            f"[ERROR] Configuration file not found: {path.resolve()}\n"
            f"Edit config.json with your server details before running.",
            file=sys.stderr,
        )
        sys.exit(1)

    try:
        with open(path, encoding="utf-8") as f:
            config = json.load(f)
    except json.JSONDecodeError as e:
        print(f"[ERROR] config.json is invalid JSON: {e}", file=sys.stderr)
        sys.exit(1)

    required = ("server", "auth", "channel", "acl", "bot")
    missing  = [s for s in required if s not in config]
    if missing:
        print(
            f"[ERROR] config.json is missing required sections: {missing}",
            file=sys.stderr,
        )
        sys.exit(1)

    return config


def _signal_handler(signum: int, frame) -> None:
    """
    SIGINT / SIGTERM handler — calls ``bot.stop()`` for graceful shutdown.

    Args:
        signum (int): Signal number.
        frame:        Current stack frame (unused).
    """
    global _bot_instance
    sig_name = signal.Signals(signum).name
    print(f"\n[Signal: {sig_name}] Initiating graceful shutdown…")
    if _bot_instance is not None:
        _bot_instance.stop()
    sys.exit(0)


def main() -> None:
    """
    Bootstrap sequence:

    1. Resolve config path (argv[1] or default ``"config.json"``)
    2. Initialise logging (must be first — everything else logs)
    3. Load and validate config
    4. Register signal handlers
    5. Instantiate ``BotEngine`` (passing config_path for hot-reload support)
    6. Run the bot (blocking)
    """
    global _bot_instance

    config_path = sys.argv[1] if len(sys.argv) > 1 else "config.json"

    # ── Logging FIRST ──────────────────────────────────────────────────────────
    log_path = setup_logging(logs_dir="logs")
    log      = logging.getLogger("main")

    log.info("BetterBot Framework v1.0.0 — © 2026 Rafli")
    log.info(f"Python {sys.version}")
    log.info(f"Working directory: {Path.cwd()}")
    log.info(f"Log file: {log_path}")

    # ── Config ─────────────────────────────────────────────────────────────────
    log.info(f"Reading configuration from: {config_path}")
    config = load_config(config_path)
    log.info(
        f"Target server : {config['server']['host']}:{config['server']['tcp_port']}\n"
        f"Bot nickname  : {config['auth']['nickname']}"
    )

    # ── Signal Handlers ────────────────────────────────────────────────────────
    signal.signal(signal.SIGINT,  _signal_handler)
    signal.signal(signal.SIGTERM, _signal_handler)

    # ── BotEngine ──────────────────────────────────────────────────────────────
    try:
        # Pass config_path so the engine can hot-reload it via .config reload
        _bot_instance = BotEngine(config, config_path=config_path)
    except Exception as e:
        log.critical(f"Failed to initialise BotEngine: {e}", exc_info=True)
        sys.exit(1)

    # ── Run (blocking) ─────────────────────────────────────────────────────────
    log.info("Handing control to BotEngine…")
    try:
        _bot_instance.run()
    except Exception as e:
        log.critical(f"Unhandled exception in main loop: {e}", exc_info=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
