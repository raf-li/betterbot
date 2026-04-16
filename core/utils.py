# Copyright (c) 2026 Rafli.
# Author: Rafli (Fli)
# Copyright: © 2026 Rafli.

"""
core/utils.py — General utility functions for the BetterBot Framework.
"""

from typing import Any


def tt_str(value: Any) -> str:
    """
    Safely converts TeamTalk SDK string properties into standard Python strings.
    
    Why this exists:
    On Windows, the SWIG bindings usually return `str` directly for char arrays.
    On Linux, SWIG often returns `bytes` for the same properties (e.g., szMessage).
    If you use `str(value)` on bytes, it becomes `"b'message'"`, effectively breaking
    commands and localization. This function provides cross-platform compatibility.
    """
    if isinstance(value, bytes):
        try:
            return value.decode("utf-8", errors="replace").strip("\x00")
        except Exception:
            return str(value).strip("\x00")
    if isinstance(value, str):
        return value.strip("\x00")
    if value is None:
        return ""
    
    return str(value).strip("\x00")
