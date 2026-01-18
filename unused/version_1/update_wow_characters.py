#!/usr/bin/env python3
"""
Update WoW character levels in tasks.json from the addon's export file.
This script reads wow_characters.json (created by the WoW addon) and merges
it into tasks.json.
"""

import json
from pathlib import Path
from typing import Dict, Optional

BASE_DIR = Path("/home/snailpo/epaper_dashboard")
TASKS_JSON = BASE_DIR / "tasks.json"
WOW_CHARACTERS_JSON = BASE_DIR / "wow_characters.json"


def safe_load_json(path: Path, default=None):
    """Safely load JSON file"""
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, IOError) as e:
            print(f"Warning: Could not load {path}: {e}")
            return default
    return default


def safe_save_json(path: Path, data):
    """Safely save JSON file"""
    try:
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        return True
    except IOError as e:
        print(f"Error: Could not save {path}: {e}")
        return False


def update_wow_characters():
    """Read wow_characters.json and update tasks.json"""
    # Load the character data from addon
    wow_data = safe_load_json(WOW_CHARACTERS_JSON, {})
    wow_characters = wow_data.get("wow_characters", [])
    
    if not wow_characters:
        print(f"No character data found in {WOW_CHARACTERS_JSON}")
        print("Make sure the WoW addon has exported data and the file is accessible.")
        return False
    
    # Load current tasks.json
    tasks_data = safe_load_json(TASKS_JSON, {
        "title": "TODAY",
        "priority": [],
        "secondary": [],
        "notes": "",
        "qr_url": ""
    })
    
    # Update wow_characters field
    tasks_data["wow_characters"] = wow_characters
    
    # Save updated tasks.json
    if safe_save_json(TASKS_JSON, tasks_data):
        print(f"Updated tasks.json with {len(wow_characters)} character(s):")
        for char in wow_characters:
            print(f"  - {char.get('name', 'Unknown')} (Level {char.get('level', '---')})")
        return True
    else:
        print("Failed to save tasks.json")
        return False


if __name__ == "__main__":
    update_wow_characters()

