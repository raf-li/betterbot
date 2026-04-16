# Copyright (c) 2026 Rafli.
# Author: Rafli (Fli)
# Copyright: © 2026 Rafli.
# Project Philosophy: "A high-end, decoupled, skeleton framework for TeamTalk 5."

"""
core/permissions.py — Role-Based Access Control (RBAC) for BetterBot.

Defines a 7-tier role hierarchy that extends the binary admin/user model with
named roles such as DJ, Moderator, and Owner. Role assignments are persisted
in SQLite (via the Storage sub-system) and survive bot restarts.

Role hierarchy (higher value = more privilege):

    BANNED     (0) — Cannot use any bot commands.
    GUEST      (1) — Unauthenticated or default access.
    MEMBER     (2) — Standard user (default for all users).
    DJ         (3) — Can use music/audio commands.
    MODERATOR  (4) — Can moderate channel (kick, mute, etc.).
    ADMIN      (5) — Full access to admin commands.
    OWNER      (6) — Unrestricted. Typically the bot owner.

Usage in modules (via BaseModule shortcuts)::

    # Check if user meets a minimum role threshold
    if not ctx.has_role("dj"):
        ctx.deny("🎵 DJ role required.")
        return

    # Or use the full check
    from core.permissions import Role
    if not self.require_role(ctx, Role.MODERATOR):
        return

    # Assign a role (admin only)
    self.bot.permissions.set_role("rafli", Role.DJ, granted_by="admin")

    # Read a role
    role = self.bot.permissions.get_role_for_username("rafli")
"""

from __future__ import annotations

import threading
from enum import IntEnum
from typing import TYPE_CHECKING, Dict, List, Optional

if TYPE_CHECKING:
    from core.storage import Storage


# ═══════════════════════════════════════════════════════════════════════════════
# Role Enum
# ═══════════════════════════════════════════════════════════════════════════════

class Role(IntEnum):
    """
    Ordered role hierarchy. Higher numeric value = higher privilege.

    Comparison operators work naturally::

        Role.ADMIN > Role.DJ     # True
        Role.BANNED < Role.MEMBER # True
    """
    BANNED    = 0
    GUEST     = 1
    MEMBER    = 2
    DJ        = 3
    MODERATOR = 4
    ADMIN     = 5
    OWNER     = 6

    @property
    def display(self) -> str:
        """Human-readable label for the role."""
        return {
            0: "Banned",
            1: "Guest",
            2: "Member",
            3: "DJ",
            4: "Moderator",
            5: "Admin",
            6: "Owner",
        }[self.value]

    @classmethod
    def from_name(cls, name: str) -> "Role":
        """
        Parse a role by name (case-insensitive).

        Args:
            name (str): Role name string.

        Returns:
            Role: Matching role.

        Raises:
            ValueError: If the name does not match any role.
        """
        upper = name.strip().upper()
        try:
            return cls[upper]
        except KeyError:
            valid = ", ".join(r.name.lower() for r in cls)
            raise ValueError(f"Unknown role '{name}'. Valid roles: {valid}")


# ═══════════════════════════════════════════════════════════════════════════════
# Permission Manager
# ═══════════════════════════════════════════════════════════════════════════════

_STORAGE_NAMESPACE = "betterbot.permissions"
_STORAGE_KEY       = "role_assignments"


class PermissionManager:
    """
    Manages role assignments for all users, backed by persistent SQLite storage.

    Role determination follows this priority order:
    1. If the username is in ``acl.admin_usernames`` → ``Role.ADMIN`` (at minimum).
    2. If the user's ``uUserType == USERTYPE_ADMIN`` → ``Role.ADMIN`` (at minimum).
    3. If a persisted role exists in storage → use it.
    4. Default → ``Role.MEMBER``.

    Thread-safe via an internal ``Lock``.

    Attributes:
        _storage     (Storage):            Persistent storage instance.
        _acl_admins  (List[str]):          Usernames that always get ADMIN+.
        _roles       (Dict[str, int]):     In-memory cache of username → Role.value.
        _lock        (threading.Lock):     Guards the role cache.
    """

    def __init__(self, storage: "Storage", acl_admins: List[str]) -> None:
        """
        Args:
            storage    (Storage):    The bot's storage instance.
            acl_admins (List[str]):  Lowercased admin usernames from config.json.
        """
        self._storage    = storage
        self._acl_admins = [u.lower() for u in acl_admins]
        self._lock       = threading.Lock()

        # Load persisted roles from storage
        raw = self._storage.get(_STORAGE_NAMESPACE, _STORAGE_KEY, default={})
        self._roles: Dict[str, int] = raw if isinstance(raw, dict) else {}

    # ─── Public API ─────────────────────────────────────────────────────────

    def get_role(self, username: str, user_type: int = 1) -> Role:
        """
        Resolve the effective ``Role`` for a user.

        Args:
            username  (str): Permanent account username (lowercased internally).
            user_type (int): TeamTalk ``uUserType``. 2 = USERTYPE_ADMIN.

        Returns:
            Role: The highest applicable role for this user.
        """
        uname = username.strip().lower()

        # Config ACL admins and server-level admins are always at least ADMIN
        if uname in self._acl_admins or user_type == 2:
            persisted = self._roles.get(uname, Role.ADMIN.value)
            return Role(max(persisted, Role.ADMIN.value))

        with self._lock:
            persisted = self._roles.get(uname, Role.MEMBER.value)

        return Role(persisted)

    def get_role_for_username(self, username: str) -> Role:
        """
        Resolve role without a ``user_type`` context (uses stored value only).

        Args:
            username (str): Account username.

        Returns:
            Role: The stored role, or ``Role.MEMBER`` if not set.
        """
        uname = username.strip().lower()
        if uname in self._acl_admins:
            return Role(max(self._roles.get(uname, Role.ADMIN.value), Role.ADMIN.value))
        with self._lock:
            return Role(self._roles.get(uname, Role.MEMBER.value))

    def set_role(self, username: str, role: Role, granted_by: str = "system") -> None:
        """
        Assign a role to a user. Persisted immediately.

        Args:
            username   (str):  Target account username.
            role       (Role): The role to assign.
            granted_by (str):  Username of the granting user (for audit trail).
        """
        uname = username.strip().lower()
        with self._lock:
            self._roles[uname] = role.value
            self._persist()

    def remove_role(self, username: str) -> bool:
        """
        Remove a custom role assignment (user reverts to default ``Role.MEMBER``).

        Args:
            username (str): Account username.

        Returns:
            bool: ``True`` if a role existed and was removed.
        """
        uname = username.strip().lower()
        with self._lock:
            if uname in self._roles:
                del self._roles[uname]
                self._persist()
                return True
        return False

    def has_role(self, username: str, min_role: Role, user_type: int = 1) -> bool:
        """
        Check whether a user meets a minimum role threshold.

        Args:
            username  (str):  Account username.
            min_role  (Role): Minimum required role.
            user_type (int):  TeamTalk uUserType.

        Returns:
            bool: ``True`` if the user's role >= ``min_role``.
        """
        return self.get_role(username, user_type) >= min_role

    def is_banned(self, username: str) -> bool:
        """
        Check whether a user is banned.

        Args:
            username (str): Account username.

        Returns:
            bool: ``True`` if the user's role is ``Role.BANNED``.
        """
        return self.get_role_for_username(username) == Role.BANNED

    def list_assignments(self) -> Dict[str, str]:
        """
        Return all explicit role assignments as a human-readable dict.

        Returns:
            Dict[str, str]: ``{username: role_display_name}``
        """
        with self._lock:
            return {uname: Role(rv).display for uname, rv in self._roles.items()}

    def reload_acl(self, acl_admins: List[str]) -> None:
        """
        Update the ACL admin list after a hot-reload of config.json.

        Args:
            acl_admins (List[str]): New list of admin usernames.
        """
        self._acl_admins = [u.lower() for u in acl_admins]

    # ─── Internal ────────────────────────────────────────────────────────────

    def _persist(self) -> None:
        """Write the current role dict to SQLite. Must be called with _lock held."""
        self._storage.set(_STORAGE_NAMESPACE, _STORAGE_KEY, dict(self._roles))
