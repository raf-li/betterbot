#!/usr/bin/env python3
# Copyright (c) 2026 Rafli.
# Author: Rafli (Fli)
# Copyright: © 2026 Rafli.
# Project Philosophy: "A high-end, decoupled, skeleton framework for TeamTalk 5."

"""
scripts/extract_locales.py — Automated i18n Key Extractor.

Scans all Python (.py) files in a given directory, finds occurrences of
self.t("key") or ctx.t("key"), and generates a structured JSON locales file.

Usage:
  python scripts/extract_locales.py <target_folder> [--lang <lang_code>]

Example:
  python scripts/extract_locales.py modules/example_module --lang en
"""

import argparse
import json
import os
import re
from pathlib import Path

# Regex explanation:
# (?:\b(?:self|ctx|i18n)\.t\(\s*)
# Look for 'self.t(', 'ctx.t(', or 'i18n.t(' with optional spaces
# (["'])(.*?)(?<!\\)\1
# Match a quote (single or double), capture the string lazily up to the matching quote
REGEX = re.compile(r'(?:\b(?:self|ctx|i18n)\.t\(\s*)(["\'])(.*?)(?<!\\)\1')


def scan_file(filepath: Path) -> set[str]:
    """Scans a single Python file for translation keys."""
    keys = set()
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            content = f.read()
    except Exception as e:
        print(f"❌ Error reading {filepath}: {e}")
        return keys

    for match in REGEX.finditer(content):
        # match.group(1) is the quote char, match.group(2) is the key
        key = match.group(2)
        if key:
            keys.add(key)
    return keys


def main():
    parser = argparse.ArgumentParser(description="Extract i18n keys from modules into JSON files.")
    parser.add_argument("folder", help="Target directory (e.g., modules/example_module)")
    parser.add_argument("--lang", default="en", help="Language code (default: en)")
    args = parser.parse_args()

    target_dir = Path(args.folder).resolve()
    if not target_dir.is_dir():
        print(f"❌ Target directory not found: {target_dir}")
        return

    print(f"Scanning directory: {target_dir} for keys...")

    all_keys: set[str] = set()
    file_count = 0

    # 1. Walk through all .py files
    for root, _, files in os.walk(target_dir):
        for file in files:
            if file.endswith(".py"):
                filepath = Path(root) / file
                file_count += 1
                keys_found = scan_file(filepath)
                all_keys.update(keys_found)

    print(f"Scanned {file_count} Python files. Found {len(all_keys)} translation keys.")

    if not all_keys:
        print("No keys found. Exiting.")
        return

    # 2. Output directory handling (locales/ folder)
    locales_dir = target_dir / "locales"
    locales_dir.mkdir(exist_ok=True)

    json_path = locales_dir / f"{args.lang}.json"

    # 3. Load existing translations
    existing_data = {}
    if json_path.exists():
        print(f"Found existing {json_path.name}. Merging...")
        try:
            with open(json_path, "r", encoding="utf-8") as f:
                existing_data = json.load(f)
        except Exception as e:
            print(f"Error reading existing JSON (corrupt?): {e}")

    # 4. Merge
    new_data = {}
    added_count = 0
    
    # We want to keep existing keys in the order they map, and append new ones at the end
    # First, transfer existing keys even if they aren't found in code anymore (prevents data loss)
    for k, v in existing_data.items():
        new_data[k] = v
        
    # Then add any missing keys discovered in code
    for k in sorted(all_keys):
        if k not in new_data:
            # We prefix with [TODO] so developers know it's a new empty key needing translation
            new_data[k] = f"[TODO: {k}]"
            added_count += 1

    # 5. Write back out
    try:
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(new_data, f, indent=4, ensure_ascii=False)
            # Add newline at EOF
            f.write("\n")
        print(f"Successfully wrote to {json_path.relative_to(target_dir.parent.parent)}!")
        if added_count > 0:
            print(f"   Added {added_count} new keys.")
        else:
            print("   No new keys were added (everything is up to date).")
    except Exception as e:
        print(f"Failed to write {json_path}: {e}")

if __name__ == "__main__":
    main()
