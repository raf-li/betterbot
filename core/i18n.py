# Copyright (c) 2026 Rafli.
# Author: Rafli (Fli)
# Copyright: © 2026 Rafli.

"""
core/i18n.py — Internationalization (i18n) Manager

Manages localization files for both the Bot Core and its loaded modules.
Follows the fallback pattern: if a requested string isn't found in the target
language, it falls back to the configured fallback_language.
"""

from __future__ import annotations

import json
import logging
import os
from typing import TYPE_CHECKING, Any, Dict

if TYPE_CHECKING:
    from core.engine import BotEngine


class I18nManager:
    """
    Manages loading and formatting of translations.
    """

    def __init__(self, bot: "BotEngine") -> None:
        self.bot = bot
        self.log = logging.getLogger("core.i18n")
        
        # Determine language from config
        bot_cfg = self.bot._config.get("bot", {})
        self.language = bot_cfg.get("language", "en").lower()
        self.fallback = bot_cfg.get("fallback_language", "en").lower()

        # Dictionaries to store language data: 
        # Structure: {"en": {"core": {"access_denied": "..."}, "example_module": {"greeting": "..."}}}
        self.translations: Dict[str, Dict[str, Dict[str, str]]] = {}
        
    def _get_or_create_lang(self, lang: str) -> Dict[str, Dict[str, str]]:
        if lang not in self.translations:
            self.translations[lang] = {}
        return self.translations[lang]

    def load_core_locales(self) -> None:
        """
        Loads core bot locales from core/locales/ directory.
        """
        core_locales_dir = os.path.join(os.path.dirname(__file__), "locales")
        self._load_from_dir("core", core_locales_dir)

    def load_module_locales(self, module_name: str, module_dir: str) -> None:
        """
        Loads locales for a specific module from its locales/ folder.
        """
        locales_dir = os.path.join(module_dir, "locales")
        if os.path.isdir(locales_dir):
            self._load_from_dir(module_name, locales_dir)

    def unload_module_locales(self, module_name: str) -> None:
        """
        Unloads locales for a module (called when the module is unloaded).
        """
        for lang, namespaces in self.translations.items():
            namespaces.pop(module_name, None)
        self.log.debug(f"Unloaded locales for namespace: {module_name}")

    def _load_from_dir(self, namespace: str, directory: str) -> None:
        if not os.path.exists(directory):
            return

        loaded_count = 0
        for filename in os.listdir(directory):
            if not filename.endswith(".json"):
                continue
            
            lang_code = filename[:-5].lower()  # e.g., "en.json" -> "en"
            filepath = os.path.join(directory, filename)
            
            try:
                with open(filepath, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    
                lang_store = self._get_or_create_lang(lang_code)
                lang_store[namespace] = data
                loaded_count += 1
            except Exception as e:
                self.log.error(f"Failed to load locale file {filepath}: {e}")

        if loaded_count > 0:
            self.log.debug(f"Loaded {loaded_count} locale file(s) for namespace: '{namespace}'")

    def t(self, key: str, **kwargs: Any) -> str:
        """
        Retrieve and format a translated string.
        
        Args:
            key: Format "namespace.message_key" (e.g. "core.access_denied")
            kwargs: Variables to inject into the format string.
            
        Returns:
            The translated string, or the raw key if not found.
        """
        if "." not in key:
            # Fallback if no namespace provided
            namespace, msg_key = "core", key
        else:
            parts = key.split(".", 1)
            namespace, msg_key = parts[0], parts[1]

        # 1. Try Target Language
        text = self._get_string(self.language, namespace, msg_key)
        
        # 2. Try Fallback Language
        if text is None and self.language != self.fallback:
            text = self._get_string(self.fallback, namespace, msg_key)
            
        # 3. Fail gracefully
        if text is None:
            return f"[{key}]"

        # Apply formatting if kwargs are provided
        if kwargs:
            try:
                text = text.format(**kwargs)
            except KeyError as e:
                self.log.error(f"Translation key error for '{key}': missing {e}")
            except Exception as e:
                self.log.error(f"Translation format error for '{key}': {e}")
                
        return text

    def _get_string(self, lang: str, namespace: str, key: str) -> str | None:
        """Internal lookup for a specific string."""
        lang_store = self.translations.get(lang)
        if not lang_store:
            return None
        
        ns_store = lang_store.get(namespace)
        if not ns_store:
            return None
            
        return ns_store.get(key)
