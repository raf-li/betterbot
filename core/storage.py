# Copyright (c) 2026 Rafli.
# Author: Rafli (Fli)
# Copyright: © 2026 Rafli.
# Project Philosophy: "A high-end, decoupled, skeleton framework for TeamTalk 5."

"""
core/storage.py — Persistent SQLite Storage for the BetterBot Framework.

Provides a namespaced, thread-safe key-value store backed by SQLite.
Unlike ``shared_data`` (which is in-memory only), values stored here persist
across bot restarts.

Module developers should use their module's name as the namespace to avoid
key collisions::

    # In a module:
    self.store("favorite_color", "blue")          # shortcut via BaseModule
    color = self.retrieve("favorite_color", "red") # shortcut via BaseModule

    # Or directly via bot:
    self.bot.storage.set("my_module", "key", "value")
    value = self.bot.storage.get("my_module", "key", default="fallback")

Storage location: ``data/betterbot.db`` (configurable via config.json).
"""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.logger import get_logger

log = get_logger("core.storage")

# Sentinel for detecting missing keys (distinct from a stored None value)
_MISSING = object()


class Storage:
    """
    Namespaced, thread-safe, persistent key-value store backed by SQLite.

    All values are JSON-serialised, so any JSON-compatible Python object
    (str, int, float, bool, list, dict, None) can be stored.

    The underlying table schema::

        CREATE TABLE IF NOT EXISTS kv_store (
            namespace TEXT NOT NULL,
            key       TEXT NOT NULL,
            value     TEXT NOT NULL,
            PRIMARY KEY (namespace, key)
        )

    Attributes:
        db_path (Path):              Absolute path to the SQLite database file.
        _lock   (threading.Lock):    Ensures thread-safe access to the connection.
        _conn   (sqlite3.Connection):The SQLite connection (``check_same_thread=False``).
    """

    def __init__(self, db_path: str = "data/betterbot.db") -> None:
        """
        Open (or create) the SQLite database and ensure the schema exists.

        Args:
            db_path (str): Path to the ``.db`` file. Parent directories are
                           created automatically. Default: ``"data/betterbot.db"``.
        """
        self.db_path = Path(db_path).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

        self._lock = threading.Lock()
        self._conn = sqlite3.connect(
            str(self.db_path),
            check_same_thread=False,   # We manage thread safety with _lock
        )
        self._conn.row_factory = sqlite3.Row
        self._create_schema()

        log.info(f"Storage initialised at: {self.db_path}")

    # ─── Schema ────────────────────────────────────────────────────────────────

    def _create_schema(self) -> None:
        """Create the ``kv_store`` table if it does not already exist."""
        with self._lock:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS kv_store (
                    namespace TEXT    NOT NULL,
                    key       TEXT    NOT NULL,
                    value     TEXT    NOT NULL,
                    updated_at TEXT   NOT NULL DEFAULT (datetime('now')),
                    PRIMARY KEY (namespace, key)
                )
                """
            )
            self._conn.commit()

    # ─── Core CRUD ─────────────────────────────────────────────────────────────

    def get(self, namespace: str, key: str, default: Any = None) -> Any:
        """
        Retrieve a value by namespace and key.

        Args:
            namespace (str): Logical grouping for the key (usually module name).
            key       (str): The key to look up.
            default   (Any): Value to return if the key does not exist.
                             Default: ``None``.

        Returns:
            Any: The stored value (deserialised from JSON), or ``default``
                 if the key is not found.

        Example:
            >>> volume = storage.get("music_player", "volume", default=80)
        """
        with self._lock:
            cur = self._conn.execute(
                "SELECT value FROM kv_store WHERE namespace = ? AND key = ?",
                (namespace, key),
            )
            row = cur.fetchone()

        if row is None:
            return default

        try:
            return json.loads(row["value"])
        except (json.JSONDecodeError, TypeError):
            return row["value"]  # Return raw string as fallback

    def set(self, namespace: str, key: str, value: Any) -> None:
        """
        Store or update a value.

        Args:
            namespace (str): Logical grouping for the key.
            key       (str): The storage key.
            value     (Any): Any JSON-serialisable Python object.

        Raises:
            TypeError: If ``value`` is not JSON-serialisable.

        Example:
            >>> storage.set("music_player", "volume", 80)
            >>> storage.set("greeter", "welcomed_users", ["alice", "bob"])
        """
        serialised = json.dumps(value, ensure_ascii=False)
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO kv_store (namespace, key, value, updated_at)
                VALUES (?, ?, ?, datetime('now'))
                ON CONFLICT(namespace, key) DO UPDATE SET
                    value      = excluded.value,
                    updated_at = excluded.updated_at
                """,
                (namespace, key, serialised),
            )
            self._conn.commit()

    def delete(self, namespace: str, key: str) -> bool:
        """
        Delete a single key from the store.

        Args:
            namespace (str): The namespace containing the key.
            key       (str): The key to delete.

        Returns:
            bool: ``True`` if the key existed and was deleted, ``False`` otherwise.
        """
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM kv_store WHERE namespace = ? AND key = ?",
                (namespace, key),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def get_all(self, namespace: str) -> Dict[str, Any]:
        """
        Retrieve all key-value pairs in a namespace.

        Args:
            namespace (str): The namespace to retrieve.

        Returns:
            Dict[str, Any]: All stored key-value pairs, with values deserialised.
                            Returns an empty dict if the namespace is empty.

        Example:
            >>> data = storage.get_all("music_player")
            >>> print(data)  # {"volume": 80, "playlist": [...]}
        """
        with self._lock:
            cur = self._conn.execute(
                "SELECT key, value FROM kv_store WHERE namespace = ?",
                (namespace,),
            )
            rows = cur.fetchall()

        result: Dict[str, Any] = {}
        for row in rows:
            try:
                result[row["key"]] = json.loads(row["value"])
            except (json.JSONDecodeError, TypeError):
                result[row["key"]] = row["value"]
        return result

    def clear_namespace(self, namespace: str) -> int:
        """
        Delete all keys within a namespace.

        Useful in a module's ``cleanup()`` to wipe its stored state.

        Args:
            namespace (str): The namespace to clear.

        Returns:
            int: Number of deleted rows.
        """
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM kv_store WHERE namespace = ?",
                (namespace,),
            )
            self._conn.commit()
            deleted = cur.rowcount

        log.debug(f"Storage: cleared namespace '{namespace}' ({deleted} keys deleted).")
        return deleted

    def list_keys(self, namespace: str) -> List[str]:
        """
        List all keys within a namespace without fetching their values.

        Args:
            namespace (str): The namespace to inspect.

        Returns:
            List[str]: Sorted list of key names.
        """
        with self._lock:
            cur = self._conn.execute(
                "SELECT key FROM kv_store WHERE namespace = ? ORDER BY key",
                (namespace,),
            )
            return [row["key"] for row in cur.fetchall()]

    # ─── Lifecycle ─────────────────────────────────────────────────────────────

    def close(self) -> None:
        """Close the SQLite connection cleanly."""
        with self._lock:
            try:
                self._conn.close()
                log.info("Storage connection closed.")
            except Exception as e:
                log.warning(f"Error closing storage connection: {e}")
