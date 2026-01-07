#!/usr/bin/env python3
"""
Polling script for E-Ink Dashboard
Checks web server for task updates and refreshes display
"""

import json
import time
import requests
from pathlib import Path

# Import task_manager utilities without triggering display initialization
# We'll import main() only when we need to update the display
BASE_DIR = Path("/home/snailpo/epaper_dashboard")
TASKS_JSON = BASE_DIR / "tasks.json"
DONE_JSON = BASE_DIR / "done.json"

def safe_load_json(path: Path, default):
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
    except IOError as e:
        print(f"Error: Could not save {path}: {e}")

def update_display():
    """Update the e-ink display by calling task_manager.main()"""
    try:
        # Import here to avoid GPIO initialization during module import
        from task_manager import main
        main()
    except Exception as e:
        print(f"Warning: Could not update display: {e}")
        print("This is normal if the display hardware is not available.")

# Configuration
# Change SERVER_URL to your server's IP address if running on a different machine
# Example: SERVER_URL = "http://192.168.1.100:5000"
SERVER_URL = "http://localhost:5000"  # Change to your server IP if needed
POLL_INTERVAL = 5  # Check every 5 seconds (adjust as needed)
LAST_HASH = None


def fetch_tasks_from_server():
    """Fetch tasks from web server"""
    try:
        response = requests.get(f"{SERVER_URL}/api/tasks", timeout=5)
        response.raise_for_status()
        return response.json()
    except requests.exceptions.RequestException as e:
        print(f"Error fetching from server: {e}")
        return None


def sync_tasks_to_local(data):
    """Sync tasks from server to local JSON files"""
    if not data:
        return False
    
    tasks_data = data.get("tasks", {})
    done_ids = data.get("done_ids", [])
    
    # Save tasks
    safe_save_json(TASKS_JSON, tasks_data)
    
    # Save done status
    done_data = {"done_ids": done_ids}
    safe_save_json(DONE_JSON, done_data)
    
    return True


def check_for_updates():
    """Check if tasks have been updated on server"""
    try:
        response = requests.get(f"{SERVER_URL}/api/check", timeout=5)
        response.raise_for_status()
        data = response.json()
        return data.get("hash")
    except requests.exceptions.RequestException as e:
        print(f"Error checking for updates: {e}")
        return None


def main_loop():
    """Main polling loop"""
    global LAST_HASH
    
    print(f"Starting polling loop...")
    print(f"Server URL: {SERVER_URL}")
    print(f"Poll interval: {POLL_INTERVAL} seconds")
    print("Press Ctrl+C to stop")
    
    # Initial sync
    print("\nPerforming initial sync...")
    data = fetch_tasks_from_server()
    if data:
        sync_tasks_to_local(data)
        LAST_HASH = data.get("hash")
        print("Initial sync complete. Rendering dashboard...")
        update_display()
    else:
        print("Warning: Could not connect to server. Using local files.")
        update_display()
    
    # Polling loop
    while True:
        try:
            time.sleep(POLL_INTERVAL)
            
            current_hash = check_for_updates()
            if current_hash is None:
                print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] Error checking for updates (server unreachable?)")
                continue
            
            # If LAST_HASH is None (initial state or error), always fetch and update
            if LAST_HASH is None or current_hash != LAST_HASH:
                if LAST_HASH is None:
                    print(f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}] Initializing hash, fetching tasks...")
                else:
                    print(f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}] Changes detected! Updating...")
                
                data = fetch_tasks_from_server()
                if data:
                    sync_tasks_to_local(data)
                    LAST_HASH = data.get("hash")
                    print("Tasks synced. Rendering dashboard...")
                    update_display()
                    print("Dashboard updated successfully!")
                else:
                    print("Warning: Could not fetch updated tasks.")
            else:
                print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] No changes detected (hash: {current_hash[:8]}...)")
                
        except KeyboardInterrupt:
            print("\n\nStopping polling loop...")
            break
        except Exception as e:
            print(f"Error in polling loop: {e}")
            time.sleep(5)  # Wait a bit before retrying


if __name__ == "__main__":
    main_loop()

