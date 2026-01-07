#!/usr/bin/env python3
"""
CLI tool for managing tasks
Usage:
    task_cli.py add-priority <text> [--level high|medium|low] [--id <id>]
    task_cli.py add-secondary <text> [--id <id>]
    task_cli.py remove <id>
    task_cli.py done <id>
    task_cli.py undo <id>
    task_cli.py list
    task_cli.py set-title <title>
    task_cli.py set-notes <notes>
    task_cli.py set-qr <url>
"""

import json
import sys
import argparse
from pathlib import Path
from typing import Dict, List, Optional

BASE_DIR = Path("/home/snailpo/epaper_dashboard")
TASKS_JSON = BASE_DIR / "tasks.json"
DONE_JSON = BASE_DIR / "done.json"


def load_tasks() -> Dict:
    """Load tasks from JSON"""
    if TASKS_JSON.exists():
        try:
            return json.loads(TASKS_JSON.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, IOError):
            pass
    return {
        "title": "TODAY",
        "priority": [],
        "secondary": [],
        "notes": "",
        "qr_url": ""
    }


def save_tasks(data: Dict):
    """Save tasks to JSON"""
    TASKS_JSON.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def load_done() -> Dict:
    """Load done IDs from JSON"""
    if DONE_JSON.exists():
        try:
            return json.loads(DONE_JSON.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, IOError):
            pass
    return {"done_ids": []}


def save_done(data: Dict):
    """Save done IDs to JSON"""
    DONE_JSON.write_text(json.dumps(data, indent=2), encoding="utf-8")


def find_task_by_id(data: Dict, task_id: str) -> Optional[tuple]:
    """Find task by ID, returns (list_name, index) or None"""
    for list_name in ["priority", "secondary"]:
        for idx, item in enumerate(data.get(list_name, [])):
            if isinstance(item, dict) and str(item.get("id", "")) == task_id:
                return (list_name, idx)
            elif not isinstance(item, dict) and str(item) == task_id:
                return (list_name, idx)
    return None


def add_priority(text: str, level: str = "normal", task_id: Optional[str] = None):
    """Add a priority task"""
    data = load_tasks()
    if task_id is None:
        # Generate ID
        existing_ids = set()
        for item in data.get("priority", []):
            if isinstance(item, dict):
                existing_ids.add(str(item.get("id", "")))
        task_id = f"p{len(existing_ids) + 1}"
    
    task = {
        "id": task_id,
        "text": text,
        "level": level.lower()
    }
    
    if "priority" not in data:
        data["priority"] = []
    data["priority"].append(task)
    save_tasks(data)
    print(f"Added priority task: {text} (ID: {task_id})")


def add_secondary(text: str, task_id: Optional[str] = None):
    """Add a secondary task"""
    data = load_tasks()
    if task_id is None:
        # Generate ID
        existing_ids = set()
        for item in data.get("secondary", []):
            if isinstance(item, dict):
                existing_ids.add(str(item.get("id", "")))
        task_id = f"s{len(existing_ids) + 1}"
    
    task = {
        "id": task_id,
        "text": text
    }
    
    if "secondary" not in data:
        data["secondary"] = []
    data["secondary"].append(task)
    save_tasks(data)
    print(f"Added secondary task: {text} (ID: {task_id})")


def remove_task(task_id: str):
    """Remove a task by ID"""
    data = load_tasks()
    result = find_task_by_id(data, task_id)
    
    if result:
        list_name, idx = result
        task = data[list_name].pop(idx)
        save_tasks(data)
        text = task.get("text", str(task)) if isinstance(task, dict) else str(task)
        print(f"Removed task: {text} (ID: {task_id})")
    else:
        print(f"Task not found: {task_id}")
        sys.exit(1)


def mark_done(task_id: str):
    """Mark a task as done"""
    done_data = load_done()
    done_ids = set(done_data.get("done_ids", []))
    done_ids.add(task_id)
    done_data["done_ids"] = sorted(done_ids)
    save_done(done_data)
    print(f"Marked as done: {task_id}")


def mark_undo(task_id: str):
    """Unmark a task as done"""
    done_data = load_done()
    done_ids = set(done_data.get("done_ids", []))
    done_ids.discard(task_id)
    done_data["done_ids"] = sorted(done_ids)
    save_done(done_data)
    print(f"Unmarked: {task_id}")


def list_tasks():
    """List all tasks"""
    data = load_tasks()
    done_data = load_done()
    done_ids = set(done_data.get("done_ids", []))
    
    print(f"\nTitle: {data.get('title', 'TODAY')}")
    print(f"QR URL: {data.get('qr_url', '')}")
    print(f"Notes: {data.get('notes', '')}")
    print("\n" + "="*60)
    
    print("\nPRIORITY TASKS:")
    for item in data.get("priority", []):
        if isinstance(item, dict):
            task_id = str(item.get("id", ""))
            text = item.get("text", "")
            level = item.get("level", "normal")
            status = "✓" if task_id in done_ids else " "
            print(f"  [{status}] {task_id:6} [{level:6}] {text}")
        else:
            print(f"  [ ] {str(item)}")
    
    print("\nSECONDARY TASKS:")
    for item in data.get("secondary", []):
        if isinstance(item, dict):
            task_id = str(item.get("id", ""))
            text = item.get("text", "")
            status = "✓" if task_id in done_ids else " "
            print(f"  [{status}] {task_id:6} {text}")
        else:
            print(f"  [ ] {str(item)}")
    
    print("\n" + "="*60)


def set_title(title: str):
    """Set dashboard title"""
    data = load_tasks()
    data["title"] = title
    save_tasks(data)
    print(f"Title set to: {title}")


def set_notes(notes: str):
    """Set notes"""
    data = load_tasks()
    data["notes"] = notes
    save_tasks(data)
    print(f"Notes updated")


def set_qr(url: str):
    """Set QR code URL"""
    data = load_tasks()
    data["qr_url"] = url
    save_tasks(data)
    print(f"QR URL set to: {url}")


def main():
    parser = argparse.ArgumentParser(description="Task Manager CLI")
    subparsers = parser.add_subparsers(dest="command", help="Command to execute")
    
    # Add priority task
    add_prio = subparsers.add_parser("add-priority", help="Add priority task")
    add_prio.add_argument("text", help="Task text")
    add_prio.add_argument("--level", choices=["high", "medium", "low", "normal"], 
                         default="normal", help="Priority level")
    add_prio.add_argument("--id", help="Task ID (auto-generated if not provided)")
    
    # Add secondary task
    add_sec = subparsers.add_parser("add-secondary", help="Add secondary task")
    add_sec.add_argument("text", help="Task text")
    add_sec.add_argument("--id", help="Task ID (auto-generated if not provided)")
    
    # Remove task
    remove = subparsers.add_parser("remove", help="Remove task")
    remove.add_argument("task_id", help="Task ID to remove")
    
    # Mark done
    done = subparsers.add_parser("done", help="Mark task as done")
    done.add_argument("task_id", help="Task ID")
    
    # Mark undo
    undo = subparsers.add_parser("undo", help="Unmark task as done")
    undo.add_argument("task_id", help="Task ID")
    
    # List tasks
    subparsers.add_parser("list", help="List all tasks")
    
    # Set title
    set_title_parser = subparsers.add_parser("set-title", help="Set dashboard title")
    set_title_parser.add_argument("title", help="Title text")
    
    # Set notes
    set_notes_parser = subparsers.add_parser("set-notes", help="Set notes")
    set_notes_parser.add_argument("notes", help="Notes text")
    
    # Set QR
    set_qr_parser = subparsers.add_parser("set-qr", help="Set QR code URL")
    set_qr_parser.add_argument("url", help="URL for QR code")
    
    args = parser.parse_args()
    
    if not args.command:
        parser.print_help()
        sys.exit(1)
    
    try:
        if args.command == "add-priority":
            add_priority(args.text, args.level, getattr(args, "id", None))
        elif args.command == "add-secondary":
            add_secondary(args.text, getattr(args, "id", None))
        elif args.command == "remove":
            remove_task(args.task_id)
        elif args.command == "done":
            mark_done(args.task_id)
        elif args.command == "undo":
            mark_undo(args.task_id)
        elif args.command == "list":
            list_tasks()
        elif args.command == "set-title":
            set_title(args.title)
        elif args.command == "set-notes":
            set_notes(args.notes)
        elif args.command == "set-qr":
            set_qr(args.url)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()

