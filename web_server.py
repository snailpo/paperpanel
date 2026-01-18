#!/usr/bin/env python3
"""
Web Server for E-Ink Dashboard Task Management
Provides REST API and Web UI for managing tasks
"""

import json
import hashlib
import datetime
import io
import threading
import time
from pathlib import Path
from flask import Flask, request, jsonify, render_template_string, send_from_directory, send_file
from flask_cors import CORS
from werkzeug.utils import secure_filename
from typing import Dict, List, Optional

# Try to import timezone support
try:
    from zoneinfo import ZoneInfo
except ImportError:
    try:
        from pytz import timezone as ZoneInfo
    except ImportError:
        ZoneInfo = None

# Import server-side modules
import sys
sys.path.insert(0, str(Path(__file__).parent))
try:
    from server.server_weather import get_weather_data, get_timezone_from_ip
except ImportError as e:
    print(f"Error: Could not import server modules: {e}")
    print(f"Make sure server/ directory exists and contains server_weather.py")
    raise

# Define utilities locally to avoid GPIO conflicts from task_manager imports
BASE_DIR = Path("/home/snailpo/epaper_dashboard")
TASKS_JSON = BASE_DIR / "tasks.json"
DONE_JSON = BASE_DIR / "done.json"
CONFIG_JSON = BASE_DIR / "config.json"
WEATHER_CACHE = BASE_DIR / "weather_cache.json"
OUT_PNG = BASE_DIR / "out_dashboard.png"
BACKGROUND_IMAGES_DIR = BASE_DIR / "background_images"
BACKGROUND_IMAGES_DIR.mkdir(exist_ok=True)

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

app = Flask(__name__)
CORS(app)  # Enable CORS for API access

BASE_DIR = Path("/home/snailpo/epaper_dashboard")

# Dashboard image cache (updated every minute)
_dashboard_cache = {
    "image_bytes": None,
    "hash": None,
    "last_updated": None,
    "mode": "home",  # Track which mode was last cached
    "lock": threading.Lock()
}


def get_tasks_hash() -> str:
    """Calculate hash of tasks data for change detection"""
    tasks_data = safe_load_json(TASKS_JSON, {})
    done_data = safe_load_json(DONE_JSON, {})
    combined = json.dumps({**tasks_data, **done_data}, sort_keys=True)
    return hashlib.md5(combined.encode()).hexdigest()


def get_dashboard_hash() -> str:
    """Calculate hash including current minute timestamp for time-based updates"""
    tasks_hash = get_tasks_hash()
    # Include current minute timestamp so hash changes every minute
    current_minute = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    combined = f"{tasks_hash}:{current_minute}"
    return hashlib.md5(combined.encode()).hexdigest()


def cleanup_completed_tasks_at_midnight():
    """Remove completed tasks that were done yesterday or earlier at midnight"""
    done_data = safe_load_json(DONE_JSON, {"done_ids": [], "done_timestamps": {}, "last_cleanup_date": None})
    done_ids = set(done_data.get("done_ids", []))
    done_timestamps = done_data.get("done_timestamps", {})
    last_cleanup_date = done_data.get("last_cleanup_date")
    
    # Get today's date
    today = datetime.datetime.now().date()
    
    # Check if we've already cleaned up today
    if last_cleanup_date:
        try:
            last_cleanup = datetime.datetime.fromisoformat(last_cleanup_date).date()
            if last_cleanup == today:
                # Already cleaned up today, no need to do it again
                return
        except:
            pass
    
    # Find tasks that were completed yesterday or earlier
    tasks_to_remove = []
    for task_id in list(done_ids):
        if task_id in done_timestamps:
            try:
                completed_time = datetime.datetime.fromisoformat(done_timestamps[task_id])
                completed_date = completed_time.date()
                
                # If task was completed before today, mark for removal
                if completed_date < today:
                    tasks_to_remove.append(task_id)
            except:
                # If timestamp is invalid, also remove it
                tasks_to_remove.append(task_id)
        else:
            # No timestamp - assume it's old and remove it
            tasks_to_remove.append(task_id)
    
    # Remove tasks from done_ids and timestamps
    for task_id in tasks_to_remove:
        done_ids.discard(task_id)
        if task_id in done_timestamps:
            del done_timestamps[task_id]
    
    # Remove tasks from tasks.json (priority and secondary lists)
    if tasks_to_remove:
        tasks_data = safe_load_json(TASKS_JSON, {
            "title": "TODAY",
            "priority": [],
            "secondary": [],
            "notes": "",
            "qr_url": ""
        })
        
        # Remove from priority list
        tasks_data["priority"] = [
            task for task in tasks_data.get("priority", [])
            if task.get("id") not in tasks_to_remove
        ]
        
        # Remove from secondary list
        tasks_data["secondary"] = [
            task for task in tasks_data.get("secondary", [])
            if task.get("id") not in tasks_to_remove
        ]
        
        safe_save_json(TASKS_JSON, tasks_data)
    
    # Update done_data with cleaned up lists
    done_data["done_ids"] = list(done_ids)
    done_data["done_timestamps"] = done_timestamps
    done_data["last_cleanup_date"] = today.isoformat()
    safe_save_json(DONE_JSON, done_data)
    
    if tasks_to_remove:
        print(f"Cleaned up {len(tasks_to_remove)} completed task(s) from previous day(s)")


def get_dashboard_data() -> Dict:
    """Get all data needed for dashboard rendering"""
    # Clean up completed tasks from previous days at midnight
    cleanup_completed_tasks_at_midnight()
    
    tasks_data = safe_load_json(TASKS_JSON, {
        "title": "TODAY",
        "priority": [],
        "secondary": [],
        "notes": "",
        "qr_url": ""
    })
    done_data = safe_load_json(DONE_JSON, {"done_ids": []})
    
    return tasks_data, set(done_data.get("done_ids", []))


def get_dashboard_mode(timezone: Optional[str] = None, force_mode: Optional[str] = None) -> str:
    """Determine which dashboard mode to use based on time and day of week
    
    Args:
        timezone: Optional timezone string
        force_mode: Optional manual override ("day", "home", or "background"). If set, returns this value.
    
    Returns:
        "day" for 5 AM - 4 PM on weekdays, "home" otherwise (unless force_mode is set)
        "background" if background mode is enabled
    """
    # Check for manual override first
    if force_mode in ["day", "home", "background"]:
        return force_mode
    
    # Check config for manual mode setting (this is the single source of truth for manual modes)
    config = safe_load_json(CONFIG_JSON, {})
    dashboard_config = config.get("dashboard", {})
    manual_mode = dashboard_config.get("manual_mode")
    if manual_mode in ["day", "home", "background"]:
        return manual_mode
    
    # Auto-detect based on time
    try:
        if timezone and ZoneInfo:
            try:
                tz = ZoneInfo(timezone)
                now = datetime.datetime.now(tz)
            except Exception:
                now = datetime.datetime.now()
        else:
            now = datetime.datetime.now()
        
        # Check if weekend (Saturday = 5, Sunday = 6)
        if now.weekday() >= 5:  # Saturday or Sunday
            return "home"
        
        # Check time: 5 AM to 4 PM (16:00)
        hour = now.hour
        if 5 <= hour < 16:  # 5 AM to 3:59 PM
            return "day"
        else:
            return "home"
    except Exception as e:
        print(f"Error determining dashboard mode: {e}")
        return "home"


def generate_dashboard_image(dashboard_mode: Optional[str] = None) -> Optional[bytes]:
    """Generate dashboard image and return as bytes
    
    Args:
        dashboard_mode: Optional mode override ("day" or "home"). If None, auto-detects based on time.
    """
    try:
        # Get dashboard data
        tasks_data, done_ids = get_dashboard_data()
        
        # Fetch weather data
        config = safe_load_json(CONFIG_JSON, {})
        weather_config = config.get("weather", {})
        api_key = weather_config.get("api_key", "").strip()
        city = weather_config.get("city", "").strip()
        units = weather_config.get("units", "imperial")
        weather_data = None
        if api_key:
            weather_data = get_weather_data(api_key, city, units, WEATHER_CACHE)
        
        # Get timezone from config first, then fallback to IP detection
        dashboard_config = config.get("dashboard", {})
        timezone = dashboard_config.get("timezone") or get_timezone_from_ip()
        if timezone:
            print(f"Using timezone: {timezone}")
        else:
            print("Warning: No timezone configured or detected, using system time")
        
        # Determine dashboard mode if not provided
        if dashboard_mode is None:
            dashboard_mode = get_dashboard_mode(timezone, force_mode=None)
        
        print(f"Dashboard mode: {dashboard_mode}")
        
        # Render dashboard image using task_manager's DashboardRenderer
        # Import here to avoid circular dependencies
        from task_manager import DashboardRenderer, quantize_to_spectra6, WIDTH, HEIGHT
        
        renderer = DashboardRenderer(WIDTH, HEIGHT)
        # Temporarily patch get_weather_data to return our weather_data
        import task_manager
        original_get_weather = task_manager.get_weather_data
        task_manager.get_weather_data = lambda: weather_data
        
        try:
            img = renderer.render(tasks_data, done_ids, timezone=timezone, dashboard_mode=dashboard_mode)
            # Keep full-color image - let display hardware handle color conversion
            
            # Save full-color image to out_dashboard.png for web UI preview
            try:
                img.save(OUT_PNG)
                print(f"Dashboard saved to {OUT_PNG} (full-color)")
            except Exception as e:
                print(f"Warning: Could not save to {OUT_PNG}: {e}")
        finally:
            # Restore original function
            task_manager.get_weather_data = original_get_weather
        
        # Convert to bytes (full-color image - display hardware will handle conversion)
        img_bytes = io.BytesIO()
        img.save(img_bytes, format='PNG')
        img_bytes.seek(0)
        return img_bytes.read()
    except Exception as e:
        print(f"Error generating dashboard image: {e}")
        import traceback
        traceback.print_exc()
        return None


def update_dashboard_cache():
    """Update the dashboard image cache (interval configurable in config.json)"""
    # Get update interval from config (default: 60 seconds)
    config = safe_load_json(CONFIG_JSON, {})
    dashboard_config = config.get("dashboard", {})
    update_interval = dashboard_config.get("update_interval_seconds", 60)
    
    print(f"Dashboard cache update interval: {update_interval} seconds")
    
    # Generate initial image immediately
    try:
        current_time = datetime.datetime.now()
        # Determine dashboard mode
        config = safe_load_json(CONFIG_JSON, {})
        dashboard_config = config.get("dashboard", {})
        timezone = dashboard_config.get("timezone") or get_timezone_from_ip()
        dashboard_mode = get_dashboard_mode(timezone)
        
        print(f"[{current_time.strftime('%Y-%m-%d %H:%M:%S')}] Generating initial dashboard image (mode: {dashboard_mode})...")
        image_bytes = generate_dashboard_image(dashboard_mode=dashboard_mode)
        if image_bytes:
            current_hash = get_dashboard_hash()
            with _dashboard_cache["lock"]:
                _dashboard_cache["image_bytes"] = image_bytes
                _dashboard_cache["hash"] = current_hash
                _dashboard_cache["last_updated"] = current_time
                _dashboard_cache["mode"] = dashboard_mode
            print(f"[{current_time.strftime('%Y-%m-%d %H:%M:%S')}] Initial dashboard image cached (mode: {dashboard_mode}, hash: {current_hash[:8]}...)")
    except Exception as e:
        print(f"Error generating initial dashboard image: {e}")
    
    # Main update loop
    while True:
        try:
            time.sleep(update_interval)
            
            current_time = datetime.datetime.now()
            # Determine dashboard mode
            config = safe_load_json(CONFIG_JSON, {})
            dashboard_config = config.get("dashboard", {})
            timezone = dashboard_config.get("timezone") or get_timezone_from_ip()
            dashboard_mode = get_dashboard_mode(timezone)
            
            print(f"[{current_time.strftime('%Y-%m-%d %H:%M:%S')}] Regenerating dashboard image (mode: {dashboard_mode})...")
            image_bytes = generate_dashboard_image(dashboard_mode=dashboard_mode)
            if image_bytes:
                # Calculate hash for the current time
                current_hash = get_dashboard_hash()
                with _dashboard_cache["lock"]:
                    _dashboard_cache["image_bytes"] = image_bytes
                    _dashboard_cache["hash"] = current_hash
                    _dashboard_cache["last_updated"] = current_time
                    _dashboard_cache["mode"] = dashboard_mode
                print(f"[{current_time.strftime('%Y-%m-%d %H:%M:%S')}] Dashboard image cached (mode: {dashboard_mode}, hash: {current_hash[:8]}...)")
            else:
                print(f"[{current_time.strftime('%Y-%m-%d %H:%M:%S')}] Failed to generate dashboard image")
        except Exception as e:
            print(f"Error in update_dashboard_cache: {e}")
            import traceback
            traceback.print_exc()
            # Wait a bit before retrying
            time.sleep(5)


def regenerate_dashboard_cache():
    """Manually trigger dashboard cache regeneration (for immediate updates)"""
    try:
        # Determine dashboard mode
        config = safe_load_json(CONFIG_JSON, {})
        dashboard_config = config.get("dashboard", {})
        timezone = dashboard_config.get("timezone") or get_timezone_from_ip()
        dashboard_mode = get_dashboard_mode(timezone)
        
        print(f"Manually regenerating dashboard image (mode: {dashboard_mode})...")
        image_bytes = generate_dashboard_image(dashboard_mode=dashboard_mode)
        if image_bytes:
            current_hash = get_dashboard_hash()
            with _dashboard_cache["lock"]:
                _dashboard_cache["image_bytes"] = image_bytes
                _dashboard_cache["hash"] = current_hash
                _dashboard_cache["last_updated"] = datetime.datetime.now()
                _dashboard_cache["mode"] = dashboard_mode
            print(f"Dashboard image regenerated (mode: {dashboard_mode}, hash: {current_hash[:8]}...)")
            return True
    except Exception as e:
        print(f"Error regenerating dashboard cache: {e}")
        import traceback
        traceback.print_exc()
    return False


def start_dashboard_cache_thread():
    """Start background thread to update dashboard cache every minute"""
    # Generate initial image immediately
    print("Generating initial dashboard image...")
    image_bytes = generate_dashboard_image()
    if image_bytes:
        current_hash = get_dashboard_hash()
        with _dashboard_cache["lock"]:
            _dashboard_cache["image_bytes"] = image_bytes
            _dashboard_cache["hash"] = current_hash
            _dashboard_cache["last_updated"] = datetime.datetime.now()
        print(f"Initial dashboard image cached (hash: {current_hash[:8]}...)")
    
    # Start background thread
    cache_thread = threading.Thread(target=update_dashboard_cache, daemon=True)
    cache_thread.start()
    print("Dashboard cache thread started (updates every minute)")


def generate_task_id(prefix: str = "t") -> str:
    """Generate unique task ID"""
    tasks_data = safe_load_json(TASKS_JSON, {})
    existing_ids = set()
    
    for task in tasks_data.get("priority", []) + tasks_data.get("secondary", []):
        if isinstance(task, dict) and "id" in task:
            existing_ids.add(task["id"])
    
    counter = 1
    while f"{prefix}{counter}" in existing_ids:
        counter += 1
    
    return f"{prefix}{counter}"


# ========== API ENDPOINTS ==========

@app.route('/api/check', methods=['GET'])
def check_updates():
    """Check if tasks have been updated (for eink dashboard polling)"""
    return jsonify({
        "hash": get_tasks_hash(),
        "timestamp": datetime.datetime.now().isoformat()
    })


@app.route('/api/tasks', methods=['GET'])
def get_tasks():
    """Get all tasks and done status"""
    tasks_data = safe_load_json(TASKS_JSON, {
        "title": "TODAY",
        "priority": [],
        "secondary": [],
        "notes": "",
        "qr_url": ""
    })
    done_data = safe_load_json(DONE_JSON, {"done_ids": []})
    
    return jsonify({
        "tasks": tasks_data,
        "done_ids": done_data.get("done_ids", []),
        "hash": get_tasks_hash()
    })


@app.route('/api/tasks/priority', methods=['POST'])
def add_priority_task():
    """Add a new priority task"""
    data = request.get_json()
    text = data.get("text", "").strip()
    level = data.get("level", "medium").lower()
    
    if not text:
        return jsonify({"error": "Task text is required"}), 400
    
    tasks_data = safe_load_json(TASKS_JSON, {
        "title": "TODAY",
        "priority": [],
        "secondary": [],
        "notes": "",
        "qr_url": ""
    })
    
    task_id = generate_task_id("p")
    new_task = {
        "id": task_id,
        "text": text,
        "level": level
    }
    
    if "category" in data:
        new_task["category"] = data["category"]
    if "due_date" in data:
        new_task["due_date"] = data["due_date"]
    
    tasks_data.setdefault("priority", []).append(new_task)
    safe_save_json(TASKS_JSON, tasks_data)
    
    # Regenerate dashboard cache immediately
    regenerate_dashboard_cache()
    
    return jsonify({"success": True, "task": new_task}), 201


@app.route('/api/tasks/secondary', methods=['POST'])
def add_secondary_task():
    """Add a new secondary task"""
    data = request.get_json()
    text = data.get("text", "").strip()
    
    if not text:
        return jsonify({"error": "Task text is required"}), 400
    
    tasks_data = safe_load_json(TASKS_JSON, {
        "title": "TODAY",
        "priority": [],
        "secondary": [],
        "notes": "",
        "qr_url": ""
    })
    
    task_id = generate_task_id("s")
    new_task = {
        "id": task_id,
        "text": text
    }
    
    if "category" in data:
        new_task["category"] = data["category"]
    if "due_date" in data:
        new_task["due_date"] = data["due_date"]
    
    tasks_data.setdefault("secondary", []).append(new_task)
    safe_save_json(TASKS_JSON, tasks_data)
    
    # Regenerate dashboard cache immediately
    regenerate_dashboard_cache()
    
    return jsonify({"success": True, "task": new_task}), 201


@app.route('/api/tasks/<task_id>/done', methods=['PUT'])
def toggle_task_done(task_id: str):
    """Toggle done status of a task"""
    done_data = safe_load_json(DONE_JSON, {"done_ids": [], "done_timestamps": {}})
    done_ids = set(done_data.get("done_ids", []))
    done_timestamps = done_data.get("done_timestamps", {})
    
    if task_id in done_ids:
        # Unmark as done
        done_ids.remove(task_id)
        if task_id in done_timestamps:
            del done_timestamps[task_id]
    else:
        # Mark as done - record timestamp
        done_ids.add(task_id)
        done_timestamps[task_id] = datetime.datetime.now().isoformat()
    
    done_data["done_ids"] = list(done_ids)
    done_data["done_timestamps"] = done_timestamps
    safe_save_json(DONE_JSON, done_data)
    
    # Regenerate dashboard cache immediately
    regenerate_dashboard_cache()
    
    return jsonify({
        "success": True,
        "done": task_id in done_ids,
        "done_ids": list(done_ids)
    })


@app.route('/api/tasks/<task_id>', methods=['DELETE'])
def delete_task(task_id: str):
    """Delete a task"""
    tasks_data = safe_load_json(TASKS_JSON, {
        "title": "TODAY",
        "priority": [],
        "secondary": [],
        "notes": "",
        "qr_url": ""
    })
    
    # Remove from priority
    tasks_data["priority"] = [
        t for t in tasks_data.get("priority", [])
        if isinstance(t, dict) and t.get("id") != task_id
    ]
    
    # Remove from secondary
    tasks_data["secondary"] = [
        t for t in tasks_data.get("secondary", [])
        if isinstance(t, dict) and t.get("id") != task_id
    ]
    
    # Remove from done_ids and timestamps
    done_data = safe_load_json(DONE_JSON, {"done_ids": [], "done_timestamps": {}})
    done_ids = set(done_data.get("done_ids", []))
    done_ids.discard(task_id)
    done_timestamps = done_data.get("done_timestamps", {})
    if task_id in done_timestamps:
        del done_timestamps[task_id]
    done_data["done_ids"] = list(done_ids)
    done_data["done_timestamps"] = done_timestamps
    safe_save_json(DONE_JSON, done_data)
    
    safe_save_json(TASKS_JSON, tasks_data)
    
    # Regenerate dashboard cache immediately
    regenerate_dashboard_cache()
    
    return jsonify({"success": True})


@app.route('/api/tasks/notes', methods=['PUT'])
def update_notes():
    """Update notes/information"""
    data = request.get_json()
    notes = data.get("notes", "").strip()
    
    tasks_data = safe_load_json(TASKS_JSON, {
        "title": "TODAY",
        "priority": [],
        "secondary": [],
        "notes": "",
        "qr_url": ""
    })
    
    tasks_data["notes"] = notes
    safe_save_json(TASKS_JSON, tasks_data)
    
    # Regenerate dashboard cache immediately
    regenerate_dashboard_cache()
    
    return jsonify({"success": True, "notes": notes})


@app.route('/api/tasks/title', methods=['PUT'])
def update_title():
    """Update dashboard title"""
    data = request.get_json()
    title = data.get("title", "TODAY").strip()
    
    tasks_data = safe_load_json(TASKS_JSON, {
        "title": "TODAY",
        "priority": [],
        "secondary": [],
        "notes": "",
        "qr_url": ""
    })
    
    tasks_data["title"] = title
    safe_save_json(TASKS_JSON, tasks_data)
    
    # Regenerate dashboard cache immediately
    regenerate_dashboard_cache()
    
    return jsonify({"success": True, "title": title})


@app.route('/api/tasks/qr_url', methods=['PUT'])
def update_qr_url():
    """Update QR code URL"""
    data = request.get_json()
    qr_url = data.get("qr_url", "").strip()
    
    tasks_data = safe_load_json(TASKS_JSON, {
        "title": "TODAY",
        "priority": [],
        "secondary": [],
        "notes": "",
        "qr_url": ""
    })
    
    tasks_data["qr_url"] = qr_url
    safe_save_json(TASKS_JSON, tasks_data)
    
    # Regenerate dashboard cache immediately
    regenerate_dashboard_cache()
    
    return jsonify({"success": True, "qr_url": qr_url})


# ========== DASHBOARD IMAGE ENDPOINTS ==========

@app.route('/api/dashboard/check', methods=['GET'])
def check_dashboard():
    """Check if dashboard has changed (returns hash of cached image)"""
    # Return the hash of the cached image, not a newly calculated one
    with _dashboard_cache["lock"]:
        cached_hash = _dashboard_cache.get("hash")
        last_updated = _dashboard_cache.get("last_updated")
    
    # If cache is not ready yet, calculate current hash
    if cached_hash is None:
        cached_hash = get_dashboard_hash()
    
    return jsonify({
        "hash": cached_hash,
        "timestamp": datetime.datetime.now().isoformat(),
        "last_updated": last_updated.isoformat() if last_updated else None
    })


@app.route('/api/dashboard/image', methods=['GET'])
def get_dashboard_image():
    """Return cached dashboard PNG image (auto-detects mode based on time)"""
    # Determine which dashboard mode to use
    config = safe_load_json(CONFIG_JSON, {})
    dashboard_config = config.get("dashboard", {})
    timezone = dashboard_config.get("timezone") or get_timezone_from_ip()
    dashboard_mode = get_dashboard_mode(timezone)
    
    with _dashboard_cache["lock"]:
        image_bytes = _dashboard_cache.get("image_bytes")
        cached_mode = _dashboard_cache.get("mode", "home")
    
    # If cached image is for wrong mode, regenerate
    if image_bytes is None or cached_mode != dashboard_mode:
        # Generate on-demand with correct mode
        print(f"Warning: Dashboard cache not ready or mode mismatch (cached: {cached_mode}, needed: {dashboard_mode}), generating on-demand...")
        image_bytes = generate_dashboard_image(dashboard_mode=dashboard_mode)
        if image_bytes is None:
            return jsonify({"error": "Failed to generate dashboard image"}), 500
        # Update cache
        with _dashboard_cache["lock"]:
            _dashboard_cache["image_bytes"] = image_bytes
            _dashboard_cache["mode"] = dashboard_mode
    
    # Return cached image
    img_bytes_io = io.BytesIO(image_bytes)
    return send_file(
        img_bytes_io,
        mimetype='image/png',
        as_attachment=False,
        download_name='dashboard.png'
    )


@app.route('/out_dashboard.png', methods=['GET'])
def serve_out_dashboard():
    """Serve out_dashboard.png file (for web UI preview)"""
    # Return the cached image, which is also saved to out_dashboard.png
    with _dashboard_cache["lock"]:
        image_bytes = _dashboard_cache.get("image_bytes")
    
    if image_bytes is None:
        # Cache not ready yet, generate on-demand
        image_bytes = generate_dashboard_image()
        if image_bytes is None:
            return jsonify({"error": "Failed to generate dashboard image"}), 500
    
    # Return cached image
    img_bytes_io = io.BytesIO(image_bytes)
    return send_file(
        img_bytes_io,
        mimetype='image/png',
        as_attachment=False,
        download_name='out_dashboard.png'
    )


@app.route('/api/dashboard/mode', methods=['GET'])
def get_dashboard_mode_api():
    """Get current dashboard mode"""
    config = safe_load_json(CONFIG_JSON, {})
    dashboard_config = config.get("dashboard", {})
    timezone = dashboard_config.get("timezone") or get_timezone_from_ip()
    current_mode = get_dashboard_mode(timezone)
    manual_mode = dashboard_config.get("manual_mode")
    
    return jsonify({
        "mode": current_mode,
        "manual_mode": manual_mode,
        "is_manual": manual_mode is not None
    })


@app.route('/api/dashboard/mode', methods=['PUT'])
def set_dashboard_mode_api():
    """Set dashboard mode manually (or clear manual mode to use auto)"""
    data = request.get_json()
    mode = data.get("mode")
    
    config = safe_load_json(CONFIG_JSON, {})
    if "dashboard" not in config:
        config["dashboard"] = {}
    
    if mode in ["day", "home", "background"]:
        # Set manual mode
        config["dashboard"]["manual_mode"] = mode
        # Also set background_mode_enabled flag for background mode
        if mode == "background":
            config["dashboard"]["background_mode_enabled"] = True
        else:
            config["dashboard"]["background_mode_enabled"] = False
        safe_save_json(CONFIG_JSON, config)
        # Regenerate dashboard with new mode
        regenerate_dashboard_cache()
        return jsonify({"success": True, "mode": mode, "is_manual": True})
    elif mode is None or mode == "auto":
        # Clear manual mode (use auto-detection)
        if "manual_mode" in config["dashboard"]:
            del config["dashboard"]["manual_mode"]
        config["dashboard"]["background_mode_enabled"] = False
        safe_save_json(CONFIG_JSON, config)
        # Regenerate dashboard with auto mode
        regenerate_dashboard_cache()
        return jsonify({"success": True, "mode": "auto", "is_manual": False})
    else:
        return jsonify({"error": "Invalid mode. Use 'day', 'home', 'background', or 'auto'."}), 400


@app.route('/api/background/upload', methods=['POST'])
def upload_background_image():
    """Upload a background image"""
    if 'file' not in request.files:
        return jsonify({"error": "No file provided"}), 400
    
    file = request.files['file']
    if file.filename == '':
        return jsonify({"error": "No file selected"}), 400
    
    # Check file extension
    allowed_extensions = {'.jpg', '.jpeg', '.png', '.bmp', '.gif'}
    filename = secure_filename(file.filename)
    if not any(filename.lower().endswith(ext) for ext in allowed_extensions):
        return jsonify({"error": "Invalid file type. Allowed: JPG, PNG, BMP, GIF"}), 400
    
    # Save file
    try:
        file_path = BACKGROUND_IMAGES_DIR / filename
        file.save(str(file_path))
        return jsonify({"success": True, "filename": filename})
    except Exception as e:
        return jsonify({"error": f"Failed to save file: {str(e)}"}), 500


@app.route('/api/background/list', methods=['GET'])
def list_background_images():
    """List all uploaded background images"""
    import os
    image_extensions = {'.jpg', '.jpeg', '.png', '.bmp', '.gif'}
    image_files = []
    
    if BACKGROUND_IMAGES_DIR.exists():
        for f in os.listdir(BACKGROUND_IMAGES_DIR):
            if Path(f).suffix.lower() in image_extensions:
                image_files.append(f)
    
    return jsonify({"images": sorted(image_files)})


@app.route('/api/background/delete', methods=['DELETE'])
def delete_background_image():
    """Delete a background image"""
    data = request.get_json()
    filename = data.get("filename")
    
    if not filename:
        return jsonify({"error": "No filename provided"}), 400
    
    # Security: ensure filename is safe
    filename = secure_filename(filename)
    file_path = BACKGROUND_IMAGES_DIR / filename
    
    if not file_path.exists():
        return jsonify({"error": "File not found"}), 404
    
    try:
        file_path.unlink()
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"error": f"Failed to delete file: {str(e)}"}), 500


@app.route('/api/background/image/<filename>')
def get_background_image(filename):
    """Serve a background image"""
    filename = secure_filename(filename)
    file_path = BACKGROUND_IMAGES_DIR / filename
    
    if not file_path.exists():
        return jsonify({"error": "File not found"}), 404
    
    return send_file(str(file_path))


@app.route('/api/background/mode', methods=['GET'])
def get_background_image_mode():
    """Get current background image mode (static or random)"""
    config = safe_load_json(CONFIG_JSON, {})
    dashboard_config = config.get("dashboard", {})
    bg_config = dashboard_config.get("background", {})
    
    mode = bg_config.get("mode", "random")
    static_image = bg_config.get("static_image", None)
    
    return jsonify({
        "mode": mode,
        "static_image": static_image
    })


@app.route('/api/background/mode', methods=['PUT'])
def set_background_image_mode():
    """Set background image mode (static or random) and static image"""
    data = request.get_json()
    mode = data.get("mode", "random")
    static_image = data.get("static_image")
    
    if mode not in ["static", "random"]:
        return jsonify({"error": "Invalid mode. Use 'static' or 'random'."}), 400
    
    config = safe_load_json(CONFIG_JSON, {})
    if "dashboard" not in config:
        config["dashboard"] = {}
    if "background" not in config["dashboard"]:
        config["dashboard"]["background"] = {}
    
    config["dashboard"]["background"]["mode"] = mode
    if mode == "static" and static_image:
        config["dashboard"]["background"]["static_image"] = static_image
    elif mode == "random":
        # Clear static image when switching to random
        if "static_image" in config["dashboard"]["background"]:
            del config["dashboard"]["background"]["static_image"]
    
    safe_save_json(CONFIG_JSON, config)
    
    # Regenerate dashboard if in background mode
    regenerate_dashboard_cache()
    
    return jsonify({"success": True, "mode": mode, "static_image": static_image if mode == "static" else None})


@app.route('/api/weather/forecast', methods=['GET'])
def get_weather_forecast():
    """Get 7-day weather forecast"""
    try:
        config = safe_load_json(CONFIG_JSON, {})
        weather_config = config.get("weather", {})
        api_key = weather_config.get("api_key", "").strip()
        city = weather_config.get("city", "").strip()
        units = weather_config.get("units", "imperial")
        
        if not api_key:
            return jsonify({"error": "Weather API key not configured"}), 400
        
        # Get weather data (includes forecast)
        weather_data = get_weather_data(api_key, city, units, WEATHER_CACHE)
        
        if not weather_data:
            return jsonify({"error": "Could not fetch weather data"}), 500
        
        # Process forecast data to get daily forecasts
        forecast = weather_data.get("forecast", {})
        forecast_list = forecast.get("list", [])
        
        if not forecast_list:
            return jsonify({"error": "No forecast data available"}), 500
        
        # Group forecasts by day and get daily high/low
        daily_forecasts = {}
        for item in forecast_list:
            dt = item.get("dt")
            if not dt:
                continue
            
            # Get date for this forecast
            forecast_date = datetime.datetime.fromtimestamp(dt).date()
            date_str = forecast_date.strftime("%Y-%m-%d")
            
            # Get temperature and weather info
            main = item.get("main", {})
            temp = main.get("temp")
            temp_max = main.get("temp_max")
            temp_min = main.get("temp_min")
            weather = item.get("weather", [{}])[0]
            condition = weather.get("main", "")
            description = weather.get("description", "")
            icon = weather.get("icon", "")
            
            # Get time of forecast
            forecast_time = datetime.datetime.fromtimestamp(dt)
            
            if date_str not in daily_forecasts:
                daily_forecasts[date_str] = {
                    "date": date_str,
                    "day_name": forecast_date.strftime("%A"),
                    "temps": [],
                    "temp_max": [],
                    "temp_min": [],
                    "conditions": [],
                    "icons": []
                }
            
            if temp is not None:
                daily_forecasts[date_str]["temps"].append(temp)
            if temp_max is not None:
                daily_forecasts[date_str]["temp_max"].append(temp_max)
            if temp_min is not None:
                daily_forecasts[date_str]["temp_min"].append(temp_min)
            if condition:
                daily_forecasts[date_str]["conditions"].append(condition)
            if icon:
                daily_forecasts[date_str]["icons"].append(icon)
        
        # Convert to list and calculate daily high/low
        result = []
        today = datetime.datetime.now().date()
        
        for date_str in sorted(daily_forecasts.keys())[:7]:  # Limit to 7 days
            day_data = daily_forecasts[date_str]
            forecast_date = datetime.datetime.strptime(date_str, "%Y-%m-%d").date()
            
            # Calculate high/low from all temp_max/temp_min values
            high = int(round(max(day_data["temp_max"]))) if day_data["temp_max"] else None
            low = int(round(min(day_data["temp_min"]))) if day_data["temp_min"] else None
            
            # Get most common condition and icon
            condition = max(set(day_data["conditions"]), key=day_data["conditions"].count) if day_data["conditions"] else ""
            icon = max(set(day_data["icons"]), key=day_data["icons"].count) if day_data["icons"] else ""
            
            # Format day name
            if forecast_date == today:
                day_name = "Today"
            elif forecast_date == today + datetime.timedelta(days=1):
                day_name = "Tomorrow"
            else:
                day_name = forecast_date.strftime("%A")
            
            result.append({
                "date": date_str,
                "day_name": day_name,
                "high": high,
                "low": low,
                "condition": condition,
                "description": description,
                "icon": icon
            })
        
        return jsonify({"forecast": result})
    except Exception as e:
        print(f"Error getting weather forecast: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({"error": str(e)}), 500


# ========== WEB UI ==========

@app.route('/logo.jpg')
def serve_logo():
    """Serve the logo image"""
    return send_from_directory(BASE_DIR, 'logo.jpg')

@app.route('/')
def index():
    """Serve the web UI"""
    html_content = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=5.0, user-scalable=yes">
    <meta name="apple-mobile-web-app-capable" content="yes">
    <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
    <title>E-Ink Dashboard Task Manager</title>
    <style>
        * {
            margin: 0;
            padding: 0;
            box-sizing: border-box;
            -webkit-tap-highlight-color: transparent;
        }
        
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Oxygen, Ubuntu, Cantarell, sans-serif;
            background: #0a0e27;
            min-height: 100vh;
            padding: 10px;
            -webkit-font-smoothing: antialiased;
            -moz-osx-font-smoothing: grayscale;
            color: #ffffff;
        }
        
        .container {
            max-width: 1200px;
            margin: 0 auto;
        }
        
        .header {
            background: rgba(0, 212, 255, 0.1);
            border: 1px solid rgba(0, 212, 255, 0.3);
            border-radius: 12px;
            padding: 16px;
            margin-bottom: 12px;
            box-shadow: 0 2px 8px rgba(0, 212, 255, 0.2);
        }
        
        .header-top {
            display: flex;
            align-items: center;
            gap: 12px;
            margin-bottom: 12px;
        }
        
        .logo {
            height: 48px;
            width: auto;
            object-fit: contain;
            filter: drop-shadow(0 0 8px rgba(0, 212, 255, 0.5));
        }
        
        .header h1 {
            color: #ffffff;
            margin-bottom: 0;
            font-size: 20px;
            font-weight: 700;
            flex: 1;
        }
        
        .header-controls {
            display: flex;
            flex-direction: column;
            gap: 8px;
        }
        
        .header-controls-row {
            display: flex;
            gap: 8px;
            flex-wrap: wrap;
        }
        
        .header-controls input {
            flex: 1;
            min-width: 0;
            padding: 12px 14px;
            border: 2px solid rgba(0, 212, 255, 0.3);
            border-radius: 8px;
            font-size: 16px;
            background: rgba(0, 0, 0, 0.3);
            color: #ffffff;
            -webkit-appearance: none;
            appearance: none;
        }
        
        .header-controls input::placeholder {
            color: rgba(255, 255, 255, 0.5);
        }
        
        .header-controls input:focus {
            outline: none;
            border-color: #00d4ff;
            box-shadow: 0 0 8px rgba(0, 212, 255, 0.3);
        }
        
        .header-controls button {
            padding: 12px 16px;
            background: #ff6b35;
            color: white;
            border: none;
            border-radius: 8px;
            cursor: pointer;
            font-size: 15px;
            font-weight: 600;
            transition: all 0.2s;
            min-width: 120px;
            touch-action: manipulation;
            box-shadow: 0 2px 4px rgba(255, 107, 53, 0.3);
        }
        
        .header-controls button:active {
            background: #ff5722;
            transform: scale(0.98);
        }
        
        .mode-toggle-container {
            display: flex;
            align-items: center;
            gap: 12px;
            flex: 1;
            flex-wrap: wrap;
        }
        
        .mode-toggle-label {
            color: #ffffff;
            font-size: 14px;
            font-weight: 600;
            white-space: nowrap;
        }
        
        .mode-toggle {
            display: flex;
            gap: 4px;
            background: rgba(0, 0, 0, 0.3);
            border: 2px solid rgba(0, 212, 255, 0.3);
            border-radius: 8px;
            padding: 2px;
        }
        
        .mode-btn {
            padding: 8px 16px;
            background: transparent;
            color: rgba(255, 255, 255, 0.7);
            border: none;
            border-radius: 6px;
            cursor: pointer;
            font-size: 13px;
            font-weight: 600;
            transition: all 0.2s;
            min-width: 80px;
        }
        
        .mode-btn.active {
            background: #00d4ff;
            color: #ffffff;
            box-shadow: 0 0 8px rgba(0, 212, 255, 0.5);
        }
        
        .mode-btn:hover:not(.active) {
            background: rgba(0, 212, 255, 0.2);
            color: #ffffff;
        }
        
        .mode-status {
            color: rgba(255, 255, 255, 0.6);
            font-size: 12px;
            font-style: italic;
        }
        
        .main-content {
            display: grid;
            grid-template-columns: 1fr 1fr;
            gap: 12px;
            margin-bottom: 12px;
        }
        
        @media (max-width: 768px) {
            body {
                padding: 8px;
            }
            
            .header {
                padding: 12px;
                border-radius: 10px;
            }
            
            .header-top {
                gap: 10px;
            }
            
            .logo {
                height: 40px;
            }
            
            .header h1 {
                font-size: 18px;
                margin-bottom: 0;
            }
            
            .header-controls {
                gap: 6px;
            }
            
            .header-controls input {
                font-size: 16px;
                padding: 14px;
            }
            
            .header-controls button {
                flex: 1;
                min-width: 0;
                padding: 14px;
                font-size: 15px;
            }
            
            .main-content {
                grid-template-columns: 1fr;
                gap: 10px;
            }
        }
        
        .card {
            background: rgba(0, 212, 255, 0.05);
            border: 1px solid rgba(0, 212, 255, 0.2);
            border-radius: 12px;
            padding: 16px;
            box-shadow: 0 2px 8px rgba(0, 212, 255, 0.15);
        }
        
        .card h2 {
            color: #00d4ff;
            margin-bottom: 16px;
            display: flex;
            align-items: center;
            gap: 8px;
            font-size: 18px;
            font-weight: 700;
            text-shadow: 0 0 10px rgba(0, 212, 255, 0.5);
        }
        
        .card.priority h2 {
            color: #ff6b35;
            text-shadow: 0 0 10px rgba(255, 107, 53, 0.5);
        }
        
        .card.preview h2 {
            color: #00d4ff;
            text-shadow: 0 0 10px rgba(0, 212, 255, 0.5);
        }
        
        .preview-container {
            display: flex;
            flex-direction: column;
            gap: 12px;
        }
        
        .preview-image {
            width: 100%;
            height: auto;
            border: 2px solid rgba(0, 212, 255, 0.3);
            border-radius: 8px;
            background: rgba(0, 0, 0, 0.3);
            max-width: 100%;
        }
        
        .preview-info {
            text-align: center;
            color: rgba(255, 255, 255, 0.7);
            font-size: 14px;
        }
        
        .preview-info p {
            margin-bottom: 12px;
        }
        
        .card.forecast h2 {
            color: #00d4ff;
            text-shadow: 0 0 10px rgba(0, 212, 255, 0.5);
        }
        
        .forecast-container {
            display: flex;
            flex-direction: column;
            gap: 8px;
        }
        
        .background-controls {
            display: flex;
            flex-direction: column;
            gap: 16px;
        }
        
        .background-info {
            margin-bottom: 16px;
            padding: 12px;
            background: rgba(0, 212, 255, 0.1);
            border: 1px solid rgba(0, 212, 255, 0.3);
            border-radius: 8px;
        }
        
        .info-text {
            color: rgba(255, 255, 255, 0.8);
            font-size: 13px;
            margin: 0;
            line-height: 1.5;
        }
        
        .image-mode-toggle {
            display: flex;
            align-items: center;
            gap: 12px;
            margin-bottom: 16px;
            padding: 12px;
            background: rgba(0, 0, 0, 0.2);
            border-radius: 8px;
        }
        
        .upload-section {
            display: flex;
            flex-direction: column;
            gap: 8px;
        }
        
        .upload-hint {
            font-size: 12px;
            color: rgba(255, 255, 255, 0.6);
            margin: 0;
        }
        
        .background-images-list {
            display: grid;
            grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
            gap: 12px;
        }
        
        .background-image-item {
            position: relative;
            border: 2px solid rgba(0, 212, 255, 0.3);
            border-radius: 8px;
            overflow: hidden;
            background: rgba(0, 0, 0, 0.2);
        }
        
        .background-image-item img {
            width: 100%;
            height: 100px;
            object-fit: cover;
            display: block;
        }
        
        .background-image-item img.static-selected {
            border: 3px solid #00d4ff;
            box-shadow: 0 0 10px rgba(0, 212, 255, 0.5);
        }
        
        .image-actions {
            display: flex;
            gap: 4px;
            position: absolute;
            bottom: 4px;
            left: 4px;
            right: 4px;
        }
        
        .select-btn {
            flex: 1;
            background: rgba(0, 212, 255, 0.8);
            color: white;
            border: none;
            border-radius: 4px;
            padding: 4px 8px;
            cursor: pointer;
            font-size: 12px;
        }
        
        .select-btn:hover {
            background: rgba(0, 212, 255, 1);
        }
        
        .select-btn.active {
            background: rgba(0, 212, 255, 1);
            font-weight: bold;
        }
        
        .background-image-item .delete-btn {
            background: rgba(255, 0, 0, 0.8);
            color: white;
            border: none;
            border-radius: 4px;
            padding: 4px 8px;
            cursor: pointer;
            font-size: 12px;
        }
        
        .background-image-item .delete-btn:hover {
            background: rgba(255, 0, 0, 1);
        }
        
        .forecast-loading {
            text-align: center;
            color: rgba(255, 255, 255, 0.5);
            padding: 20px;
        }
        
        .forecast-day {
            display: flex;
            align-items: center;
            justify-content: space-between;
            padding: 12px;
            background: rgba(0, 212, 255, 0.08);
            border: 1px solid rgba(0, 212, 255, 0.15);
            border-radius: 8px;
            transition: all 0.2s;
        }
        
        .forecast-day:hover {
            background: rgba(0, 212, 255, 0.12);
            border-color: rgba(0, 212, 255, 0.3);
        }
        
        .forecast-day-info {
            display: flex;
            align-items: center;
            gap: 12px;
            flex: 1;
        }
        
        .forecast-day-name {
            font-weight: 600;
            color: #ffffff;
            min-width: 80px;
            font-size: 14px;
        }
        
        .forecast-day-name.today {
            color: #00d4ff;
            font-weight: 700;
        }
        
        .forecast-icon {
            width: 40px;
            height: 40px;
            display: flex;
            align-items: center;
            justify-content: center;
            font-size: 24px;
        }
        
        .forecast-temps {
            display: flex;
            align-items: center;
            gap: 8px;
            color: #ffffff;
            font-weight: 600;
        }
        
        .forecast-high {
            color: #ff6b35;
        }
        
        .forecast-low {
            color: rgba(255, 255, 255, 0.6);
        }
        
        @media (max-width: 768px) {
            .forecast-day {
                padding: 10px;
            }
            
            .forecast-day-name {
                min-width: 70px;
                font-size: 13px;
            }
            
            .forecast-icon {
                width: 36px;
                height: 36px;
                font-size: 20px;
            }
            
            .forecast-temps {
                font-size: 14px;
            }
        }
        
        .card.notes h2 {
            color: #00d4ff;
            text-shadow: 0 0 10px rgba(0, 212, 255, 0.5);
        }
        
        .form-group {
            margin-bottom: 14px;
        }
        
        .form-group label {
            display: block;
            margin-bottom: 6px;
            color: #ffffff;
            font-size: 14px;
            font-weight: 600;
        }
        
        .form-group input,
        .form-group textarea,
        .form-group select {
            width: 100%;
            padding: 14px;
            border: 2px solid rgba(0, 212, 255, 0.3);
            border-radius: 8px;
            font-size: 16px;
            font-family: inherit;
            transition: all 0.2s;
            background: rgba(0, 0, 0, 0.3);
            color: #ffffff;
            -webkit-appearance: none;
            appearance: none;
        }
        
        .form-group input::placeholder,
        .form-group textarea::placeholder {
            color: rgba(255, 255, 255, 0.5);
        }
        
        .form-group input:focus,
        .form-group textarea:focus,
        .form-group select:focus {
            outline: none;
            border-color: #00d4ff;
            box-shadow: 0 0 8px rgba(0, 212, 255, 0.3);
        }
        
        .form-group textarea {
            resize: vertical;
            min-height: 100px;
        }
        
        .form-group select {
            background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='12' height='12' viewBox='0 0 12 12'%3E%3Cpath fill='%23ffffff' d='M6 9L1 4h10z'/%3E%3C/svg%3E");
            background-repeat: no-repeat;
            background-position: right 14px center;
            background-size: 12px;
            padding-right: 40px;
        }
        
        .btn {
            padding: 14px 24px;
            background: #ff6b35;
            color: white;
            border: none;
            border-radius: 8px;
            cursor: pointer;
            font-size: 16px;
            font-weight: 600;
            transition: all 0.2s;
            width: 100%;
            touch-action: manipulation;
            min-height: 48px;
            box-shadow: 0 2px 4px rgba(255, 107, 53, 0.3);
        }
        
        .btn:hover {
            background: #ff5722;
            box-shadow: 0 4px 8px rgba(255, 107, 53, 0.4);
        }
        
        .btn:active {
            background: #ff5722;
            transform: scale(0.98);
        }
        
        .btn-danger {
            background: #ff6b35;
        }
        
        .btn-danger:active {
            background: #ff5722;
        }
        
        @media (max-width: 768px) {
            .card {
                padding: 14px;
                border-radius: 10px;
            }
            
            .card h2 {
                font-size: 16px;
                margin-bottom: 12px;
            }
            
            .form-group {
                margin-bottom: 12px;
            }
            
            .form-group label {
                font-size: 13px;
            }
            
            .form-group input,
            .form-group textarea,
            .form-group select {
                font-size: 16px;
                padding: 14px;
            }
            
            .btn {
                padding: 16px;
                font-size: 16px;
                min-height: 52px;
            }
        }
        
        .task-list {
            list-style: none;
            margin-top: 20px;
        }
        
        .task-item {
            display: flex;
            align-items: flex-start;
            gap: 12px;
            padding: 14px;
            margin-bottom: 8px;
            background: rgba(0, 212, 255, 0.08);
            border: 1px solid rgba(0, 212, 255, 0.15);
            border-radius: 8px;
            transition: all 0.2s;
            touch-action: manipulation;
        }
        
        .task-item:active {
            background: rgba(0, 212, 255, 0.15);
            border-color: rgba(0, 212, 255, 0.3);
        }
        
        .task-item.done {
            opacity: 0.5;
        }
        
        .task-item.done .task-text {
            color: rgba(255, 255, 255, 0.7);
        }
        
        .task-checkbox {
            width: 24px;
            height: 24px;
            min-width: 24px;
            min-height: 24px;
            cursor: pointer;
            margin-top: 2px;
            accent-color: #ff6b35;
            touch-action: manipulation;
        }
        
        .task-content {
            flex: 1;
            min-width: 0;
        }
        
        .task-text {
            color: #ffffff;
            font-size: 15px;
            margin-bottom: 6px;
            word-wrap: break-word;
            line-height: 1.4;
        }
        
        .task-meta {
            display: flex;
            gap: 6px;
            flex-wrap: wrap;
            margin-top: 4px;
        }
        
        .task-badge {
            padding: 4px 10px;
            border-radius: 12px;
            font-size: 11px;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.5px;
        }
        
        .badge-high {
            background: rgba(255, 107, 53, 0.2);
            color: #ff6b35;
            border: 1px solid rgba(255, 107, 53, 0.4);
        }
        
        .badge-medium {
            background: rgba(0, 212, 255, 0.2);
            color: #00d4ff;
            border: 1px solid rgba(0, 212, 255, 0.4);
        }
        
        .badge-low {
            background: rgba(0, 212, 255, 0.15);
            color: #00d4ff;
            border: 1px solid rgba(0, 212, 255, 0.3);
        }
        
        .task-delete {
            background: none;
            border: none;
            color: #ff6b35;
            cursor: pointer;
            font-size: 20px;
            padding: 8px;
            opacity: 0.7;
            transition: all 0.2s;
            touch-action: manipulation;
            min-width: 40px;
            min-height: 40px;
            display: flex;
            align-items: center;
            justify-content: center;
        }
        
        .task-delete:hover {
            opacity: 1;
            transform: scale(1.1);
        }
        
        .task-delete:active {
            opacity: 1;
            transform: scale(1.1);
        }
        
        @media (max-width: 768px) {
            .task-item {
                padding: 12px;
                gap: 10px;
            }
            
            .task-checkbox {
                width: 28px;
                height: 28px;
                min-width: 28px;
                min-height: 28px;
            }
            
            .task-text {
                font-size: 15px;
            }
            
            .task-delete {
                font-size: 22px;
                padding: 10px;
                min-width: 44px;
                min-height: 44px;
            }
        }
        
        .notes-card {
            grid-column: 1 / -1;
        }
        
        .status {
            padding: 12px 14px;
            background: rgba(0, 212, 255, 0.15);
            color: #00d4ff;
            border: 1px solid rgba(0, 212, 255, 0.3);
            border-radius: 8px;
            margin-bottom: 12px;
            display: none;
            font-size: 14px;
            font-weight: 500;
        }
        
        .status.error {
            background: rgba(255, 107, 53, 0.15);
            color: #ff6b35;
            border: 1px solid rgba(255, 107, 53, 0.3);
        }
        
        .status.show {
            display: block;
        }
        
        .empty-state {
            text-align: center;
            padding: 30px 20px;
            color: rgba(255, 255, 255, 0.5);
            font-size: 14px;
        }
        
        .empty-state::before {
            content: "📝";
            font-size: 40px;
            display: block;
            margin-bottom: 10px;
        }
        
        @media (max-width: 768px) {
            .status {
                padding: 10px 12px;
                font-size: 13px;
                margin-bottom: 10px;
            }
            
            .empty-state {
                padding: 24px 16px;
                font-size: 13px;
            }
            
            .empty-state::before {
                font-size: 36px;
            }
        }
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <div class="header-top">
                <img src="/logo.jpg" alt="Logo" class="logo" />
                <h1>📋 E-Ink Dashboard Task Manager</h1>
            </div>
            <div class="header-controls">
                <div class="header-controls-row">
                    <input type="text" id="titleInput" placeholder="Dashboard Title" />
                    <button onclick="updateTitle()">Update Title</button>
                </div>
                <div class="header-controls-row">
                    <input type="url" id="qrUrlInput" placeholder="QR Code URL (optional)" />
                    <button onclick="updateQrUrl()">Update QR URL</button>
                </div>
                <div class="header-controls-row">
                    <div class="mode-toggle-container">
                        <label class="mode-toggle-label">Dashboard Mode:</label>
                        <div class="mode-toggle">
                            <button id="modeWork" class="mode-btn" onclick="setDashboardMode('day')">Work Mode</button>
                            <button id="modeHome" class="mode-btn" onclick="setDashboardMode('home')">Home Mode</button>
                            <button id="modeBackground" class="mode-btn" onclick="setDashboardMode('background')">Background Mode</button>
                            <button id="modeAuto" class="mode-btn" onclick="setDashboardMode('auto')">Auto</button>
                        </div>
                        <span id="modeStatus" class="mode-status"></span>
                    </div>
                </div>
            </div>
        </div>
        
        <div class="main-content">
            <div class="card priority">
                <h2>🔴 Priority Tasks</h2>
                <div class="form-group">
                    <label>Task Text</label>
                    <input type="text" id="priorityText" placeholder="Enter priority task..." />
                </div>
                <div class="form-group">
                    <label>Priority Level</label>
                    <select id="priorityLevel">
                        <option value="high">High</option>
                        <option value="medium" selected>Medium</option>
                        <option value="low">Low</option>
                        <option value="urgent">Urgent</option>
                    </select>
                </div>
                <button class="btn" onclick="addPriorityTask()">Add Priority Task</button>
                <div class="status" id="priorityStatus"></div>
                <ul class="task-list" id="priorityList"></ul>
            </div>
            
            <div class="card preview">
                <h2>🖼️ Dashboard Preview</h2>
                <div class="preview-container">
                    <img id="dashboardPreview" src="/out_dashboard.png" alt="Dashboard Preview" class="preview-image" />
                    <div class="preview-info">
                        <p>Current generated dashboard image</p>
                        <button class="btn" onclick="refreshPreview()">Refresh Preview</button>
                    </div>
                </div>
            </div>
            
           <div class="card forecast">
               <h2>🌤️ 7-Day Forecast</h2>
               <div id="forecastContainer" class="forecast-container">
                   <div class="forecast-loading">Loading forecast...</div>
               </div>
           </div>
           
           <div class="card background">
               <h2>🖼️ Background Images</h2>
               <div class="background-controls">
                   <div class="background-info">
                       <p class="info-text">Background Mode replaces the dashboard with images and time. Enable it using the "Background Mode" button above.</p>
                   </div>
                   <div class="image-mode-toggle">
                       <label class="mode-toggle-label">Image Display Mode:</label>
                       <div class="mode-toggle">
                           <button id="imageModeStatic" class="mode-btn" onclick="setImageMode('static')">Static</button>
                           <button id="imageModeRandom" class="mode-btn" onclick="setImageMode('random')">Random</button>
                       </div>
                       <span id="imageModeStatus" class="mode-status"></span>
                   </div>
                   <div class="upload-section">
                       <input type="file" id="backgroundFileInput" accept="image/*" multiple style="display: none;" onchange="uploadBackgroundImage()" />
                       <button class="btn" onclick="document.getElementById('backgroundFileInput').click()">Upload Image(s)</button>
                       <p class="upload-hint">Upload JPG, PNG, BMP, or GIF images. In Random mode, images rotate every 5 minutes.</p>
                   </div>
                   <div id="backgroundImagesList" class="background-images-list">
                       <!-- Images will be listed here -->
                       <div class="empty-state">Loading images...</div>
                   </div>
               </div>
           </div>
           
           <div class="card notes notes-card">
                <h2>📝 Notes & Information</h2>
                <div class="form-group">
                    <label>Notes</label>
                    <textarea id="notesInput" placeholder="Enter notes or information..."></textarea>
                </div>
                <button class="btn" onclick="updateNotes()">Update Notes</button>
                <div class="status" id="notesStatus"></div>
            </div>
        </div>
    </div>
    
    <script>
        let currentHash = '';
        
        // Load tasks on page load
        async function loadTasks() {
            try {
                const response = await fetch('/api/tasks');
                const data = await response.json();
                currentHash = data.hash;
                
                // Update title and QR URL inputs
                document.getElementById('titleInput').value = data.tasks.title || '';
                document.getElementById('qrUrlInput').value = data.tasks.qr_url || '';
                document.getElementById('notesInput').value = data.tasks.notes || '';
                
                // Render tasks
                renderTasks(data.tasks.priority || [], 'priorityList', data.done_ids || []);
            } catch (error) {
                console.error('Error loading tasks:', error);
            }
        }
        
        function renderTasks(tasks, listId, doneIds) {
            const list = document.getElementById(listId);
            list.innerHTML = '';
            
            if (tasks.length === 0) {
                list.innerHTML = '<li class="empty-state">No tasks yet</li>';
                return;
            }
            
            tasks.forEach(task => {
                const li = document.createElement('li');
                li.className = 'task-item' + (doneIds.includes(task.id) ? ' done' : '');
                
                const checkbox = document.createElement('input');
                checkbox.type = 'checkbox';
                checkbox.className = 'task-checkbox';
                checkbox.checked = doneIds.includes(task.id);
                checkbox.onchange = () => toggleTaskDone(task.id);
                
                const content = document.createElement('div');
                content.className = 'task-content';
                
                const text = document.createElement('div');
                text.className = 'task-text';
                text.textContent = task.text;
                
                const meta = document.createElement('div');
                meta.className = 'task-meta';
                
                if (task.level) {
                    const badge = document.createElement('span');
                    badge.className = 'task-badge badge-' + (task.level === 'high' || task.level === 'urgent' ? 'high' : task.level === 'medium' ? 'medium' : 'low');
                    badge.textContent = task.level.toUpperCase();
                    meta.appendChild(badge);
                }
                
                if (task.category) {
                    const cat = document.createElement('span');
                    cat.className = 'task-badge';
                    cat.textContent = task.category;
                    meta.appendChild(cat);
                }
                
                const deleteBtn = document.createElement('button');
                deleteBtn.className = 'task-delete';
                deleteBtn.innerHTML = '🗑️';
                deleteBtn.onclick = () => deleteTask(task.id);
                
                content.appendChild(text);
                if (meta.children.length > 0) {
                    content.appendChild(meta);
                }
                
                li.appendChild(checkbox);
                li.appendChild(content);
                li.appendChild(deleteBtn);
                list.appendChild(li);
            });
        }
        
        async function addPriorityTask() {
            const text = document.getElementById('priorityText').value.trim();
            const level = document.getElementById('priorityLevel').value;
            const status = document.getElementById('priorityStatus');
            
            if (!text) {
                showStatus(status, 'Please enter a task', true);
                return;
            }
            
            try {
                const response = await fetch('/api/tasks/priority', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({text, level})
                });
                
                if (response.ok) {
                    document.getElementById('priorityText').value = '';
                    showStatus(status, 'Task added successfully!', false);
                    await loadTasks();
                } else {
                    showStatus(status, 'Error adding task', true);
                }
            } catch (error) {
                showStatus(status, 'Error adding task', true);
            }
        }
        
        function refreshPreview() {
            const img = document.getElementById('dashboardPreview');
            // Add timestamp to force refresh
            img.src = '/out_dashboard.png?t=' + new Date().getTime();
        }
        
        async function loadDashboardMode() {
            try {
                const response = await fetch('/api/dashboard/mode');
                const data = await response.json();
                
                // Update button states
                document.getElementById('modeWork').classList.remove('active');
                document.getElementById('modeHome').classList.remove('active');
                document.getElementById('modeBackground').classList.remove('active');
                document.getElementById('modeAuto').classList.remove('active');
                
                const statusEl = document.getElementById('modeStatus');
                
                if (data.is_manual) {
                    // Manual mode is set
                    if (data.mode === 'day') {
                        document.getElementById('modeWork').classList.add('active');
                        statusEl.textContent = '(Work Mode - Shows tasks, forecast)';
                    } else if (data.mode === 'background') {
                        document.getElementById('modeBackground').classList.add('active');
                        statusEl.textContent = '(Background Mode - Shows images with time)';
                    } else {
                        document.getElementById('modeHome').classList.add('active');
                        statusEl.textContent = '(Home Mode - Shows tasks)';
                    }
                } else {
                    // Auto mode
                    document.getElementById('modeAuto').classList.add('active');
                    if (data.mode === 'day') {
                        statusEl.textContent = '(Auto: Work Mode - 5 AM-4 PM weekdays)';
                    } else if (data.mode === 'background') {
                        statusEl.textContent = '(Auto: Background Mode)';
                    } else {
                        statusEl.textContent = '(Auto: Home Mode - Other times)';
                    }
                }
            } catch (error) {
                console.error('Error loading dashboard mode:', error);
            }
        }
        
        async function setDashboardMode(mode) {
            try {
                const response = await fetch('/api/dashboard/mode', {
                    method: 'PUT',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({mode: mode})
                });
                
                const data = await response.json();
                if (response.ok) {
                    // Update UI
                    await loadDashboardMode();
                    // Refresh preview
                    refreshPreview();
                } else {
                    alert('Error setting dashboard mode: ' + (data.error || 'Unknown error'));
                }
            } catch (error) {
                console.error('Error setting dashboard mode:', error);
                alert('Error setting dashboard mode');
            }
        }
        
        async function loadForecast() {
            try {
                const response = await fetch('/api/weather/forecast');
                const data = await response.json();
                
                if (data.error) {
                    document.getElementById('forecastContainer').innerHTML = 
                        '<div class="forecast-loading">Error: ' + data.error + '</div>';
                    return;
                }
                
                const forecast = data.forecast || [];
                const container = document.getElementById('forecastContainer');
                
                if (forecast.length === 0) {
                    container.innerHTML = '<div class="forecast-loading">No forecast data available</div>';
                    return;
                }
                
                container.innerHTML = forecast.map(day => {
                    const iconEmoji = getWeatherIcon(day.icon || day.condition);
                    const isToday = day.day_name === 'Today';
                    return `
                        <div class="forecast-day">
                            <div class="forecast-day-info">
                                <div class="forecast-day-name ${isToday ? 'today' : ''}">${day.day_name}</div>
                                <div class="forecast-icon">${iconEmoji}</div>
                            </div>
                            <div class="forecast-temps">
                                ${day.high !== null ? `<span class="forecast-high">${day.high}°</span>` : ''}
                                ${day.low !== null ? `<span class="forecast-low">${day.low}°</span>` : ''}
                            </div>
                        </div>
                    `;
                }).join('');
            } catch (error) {
                console.error('Error loading forecast:', error);
                document.getElementById('forecastContainer').innerHTML = 
                    '<div class="forecast-loading">Error loading forecast</div>';
            }
        }
        
        async function loadDashboardMode() {
            try {
                const response = await fetch('/api/dashboard/mode');
                const data = await response.json();
                
                // Update button states
                document.getElementById('modeWork').classList.remove('active');
                document.getElementById('modeHome').classList.remove('active');
                document.getElementById('modeBackground').classList.remove('active');
                document.getElementById('modeAuto').classList.remove('active');
                
                const statusEl = document.getElementById('modeStatus');
                
                if (data.is_manual) {
                    // Manual mode is set
                    if (data.mode === 'day') {
                        document.getElementById('modeWork').classList.add('active');
                        statusEl.textContent = '(Work Mode - Shows tasks, forecast)';
                    } else if (data.mode === 'background') {
                        document.getElementById('modeBackground').classList.add('active');
                        statusEl.textContent = '(Background Mode - Shows images with time)';
                    } else {
                        document.getElementById('modeHome').classList.add('active');
                        statusEl.textContent = '(Home Mode - Shows tasks)';
                    }
                } else {
                    // Auto mode
                    document.getElementById('modeAuto').classList.add('active');
                    if (data.mode === 'day') {
                        statusEl.textContent = '(Auto: Work Mode - 5 AM-4 PM weekdays)';
                    } else if (data.mode === 'background') {
                        statusEl.textContent = '(Auto: Background Mode)';
                    } else {
                        statusEl.textContent = '(Auto: Home Mode - Other times)';
                    }
                }
            } catch (error) {
                console.error('Error loading dashboard mode:', error);
            }
        }
        
        async function setDashboardMode(mode) {
            try {
                const response = await fetch('/api/dashboard/mode', {
                    method: 'PUT',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({mode: mode})
                });
                
                const data = await response.json();
                if (response.ok) {
                    // Update UI
                    await loadDashboardMode();
                    // Refresh preview
                    refreshPreview();
                } else {
                    alert('Error setting dashboard mode: ' + (data.error || 'Unknown error'));
                }
            } catch (error) {
                console.error('Error setting dashboard mode:', error);
                alert('Error setting dashboard mode');
            }
        }
        
        function getWeatherIcon(iconOrCondition) {
            if (!iconOrCondition) return '🌤️';
            
            // OpenWeatherMap icon codes
            if (iconOrCondition.includes('01d') || iconOrCondition.includes('01n')) return '☀️';
            if (iconOrCondition.includes('02d') || iconOrCondition.includes('02n')) return '⛅';
            if (iconOrCondition.includes('03') || iconOrCondition.includes('04')) return '☁️';
            if (iconOrCondition.includes('09') || iconOrCondition.includes('10')) return '🌧️';
            if (iconOrCondition.includes('11')) return '⛈️';
            if (iconOrCondition.includes('13')) return '❄️';
            if (iconOrCondition.includes('50')) return '🌫️';
            
            // Condition text fallback
            const condition = iconOrCondition.toLowerCase();
            if (condition.includes('clear') || condition.includes('sun')) return '☀️';
            if (condition.includes('cloud')) return '☁️';
            if (condition.includes('rain')) return '🌧️';
            if (condition.includes('storm') || condition.includes('thunder')) return '⛈️';
            if (condition.includes('snow')) return '❄️';
            if (condition.includes('mist') || condition.includes('fog')) return '🌫️';
            
            return '🌤️';
        }
        
        async function toggleTaskDone(taskId) {
            try {
                const response = await fetch(`/api/tasks/${taskId}/done`, {
                    method: 'PUT'
                });
                
                if (response.ok) {
                    await loadTasks();
                }
            } catch (error) {
                console.error('Error toggling task:', error);
            }
        }
        
        async function deleteTask(taskId) {
            // Mobile-friendly: delete immediately without confirmation for better UX
            // The task can be re-added if deleted by mistake
            try {
                const response = await fetch(`/api/tasks/${taskId}`, {
                    method: 'DELETE'
                });
                
                if (response.ok) {
                    await loadTasks();
                }
            } catch (error) {
                console.error('Error deleting task:', error);
            }
        }
        
        async function updateNotes() {
            const notes = document.getElementById('notesInput').value.trim();
            const status = document.getElementById('notesStatus');
            
            try {
                const response = await fetch('/api/tasks/notes', {
                    method: 'PUT',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({notes})
                });
                
                if (response.ok) {
                    showStatus(status, 'Notes updated successfully!', false);
                } else {
                    showStatus(status, 'Error updating notes', true);
                }
            } catch (error) {
                showStatus(status, 'Error updating notes', true);
            }
        }
        
        async function updateTitle() {
            const title = document.getElementById('titleInput').value.trim() || 'TODAY';
            const status = document.getElementById('priorityStatus');
            
            try {
                const response = await fetch('/api/tasks/title', {
                    method: 'PUT',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({title})
                });
                
                if (response.ok) {
                    showStatus(status, 'Title updated successfully!', false);
                } else {
                    showStatus(status, 'Error updating title', true);
                }
            } catch (error) {
                showStatus(status, 'Error updating title', true);
            }
        }
        
        async function updateQrUrl() {
            const qrUrl = document.getElementById('qrUrlInput').value.trim();
            const status = document.getElementById('secondaryStatus');
            
            try {
                const response = await fetch('/api/tasks/qr_url', {
                    method: 'PUT',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({qr_url: qrUrl})
                });
                
                if (response.ok) {
                    showStatus(status, 'QR URL updated successfully!', false);
                } else {
                    showStatus(status, 'Error updating QR URL', true);
                }
            } catch (error) {
                showStatus(status, 'Error updating QR URL', true);
            }
        }
        
        async function loadBackgroundImages() {
            try {
                const response = await fetch('/api/background/list');
                const data = await response.json();
                
                const container = document.getElementById('backgroundImagesList');
                if (!container) return;
                
                // Get current image mode and static image
                const modeResponse = await fetch('/api/background/mode');
                const modeData = await modeResponse.json();
                const currentMode = modeData.mode || 'random';
                const staticImage = modeData.static_image || null;
                
                if (data.images && data.images.length > 0) {
                    container.innerHTML = '';
                    data.images.forEach(filename => {
                        const item = document.createElement('div');
                        item.className = 'background-image-item';
                        const isStatic = currentMode === 'static' && staticImage === filename;
                        item.innerHTML = `
                            <img src="/api/background/image/${encodeURIComponent(filename)}" alt="${filename}" 
                                 class="${isStatic ? 'static-selected' : ''}" />
                            <div class="image-actions">
                                ${currentMode === 'static' ? `
                                    <button class="select-btn ${isStatic ? 'active' : ''}" 
                                            onclick="setStaticImage('${filename.replace(/'/g, "\\'")}')">
                                        ${isStatic ? '✓ Selected' : 'Set Static'}
                                    </button>
                                ` : ''}
                                <button class="delete-btn" onclick="deleteBackgroundImage('${filename.replace(/'/g, "\\'")}')">Delete</button>
                            </div>
                        `;
                        container.appendChild(item);
                    });
                } else {
                    container.innerHTML = '<div class="empty-state">No background images uploaded yet.</div>';
                }
            } catch (error) {
                console.error('Error loading background images:', error);
            }
        }
        
        async function uploadBackgroundImage() {
            const fileInput = document.getElementById('backgroundFileInput');
            const files = fileInput.files;
            
            if (!files || files.length === 0) return;
            
            let successCount = 0;
            let errorCount = 0;
            
            for (let i = 0; i < files.length; i++) {
                const file = files[i];
                const formData = new FormData();
                formData.append('file', file);
                
                try {
                    const response = await fetch('/api/background/upload', {
                        method: 'POST',
                        body: formData
                    });
                    
                    const data = await response.json();
                    if (response.ok) {
                        successCount++;
                    } else {
                        errorCount++;
                        console.error('Error uploading', file.name, ':', data.error);
                    }
                } catch (error) {
                    errorCount++;
                    console.error('Error uploading', file.name, ':', error);
                }
            }
            
            if (successCount > 0) {
                alert(`${successCount} image(s) uploaded successfully${errorCount > 0 ? `, ${errorCount} failed` : ''}`);
                loadBackgroundImages();
                refreshPreview();
            } else {
                alert(`Error uploading images: ${errorCount} failed`);
            }
            
            // Reset file input
            fileInput.value = '';
        }
        
        async function loadImageMode() {
            try {
                const response = await fetch('/api/background/mode');
                const data = await response.json();
                
                const mode = data.mode || 'random';
                document.getElementById('imageModeStatic').classList.remove('active');
                document.getElementById('imageModeRandom').classList.remove('active');
                
                if (mode === 'static') {
                    document.getElementById('imageModeStatic').classList.add('active');
                    document.getElementById('imageModeStatus').textContent = data.static_image ? 
                        `(Static: ${data.static_image})` : '(Static: No image selected)';
                } else {
                    document.getElementById('imageModeRandom').classList.add('active');
                    document.getElementById('imageModeStatus').textContent = '(Random rotation)';
                }
                
                // Reload images to show selection UI
                loadBackgroundImages();
            } catch (error) {
                console.error('Error loading image mode:', error);
            }
        }
        
        async function setImageMode(mode) {
            try {
                const response = await fetch('/api/background/mode', {
                    method: 'PUT',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({mode: mode})
                });
                
                const data = await response.json();
                if (response.ok) {
                    await loadImageMode();
                    refreshPreview();
                } else {
                    alert('Error setting image mode: ' + (data.error || 'Unknown error'));
                }
            } catch (error) {
                console.error('Error setting image mode:', error);
                alert('Error setting image mode');
            }
        }
        
        async function setStaticImage(filename) {
            try {
                const response = await fetch('/api/background/mode', {
                    method: 'PUT',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({mode: 'static', static_image: filename})
                });
                
                const data = await response.json();
                if (response.ok) {
                    await loadImageMode();
                    refreshPreview();
                } else {
                    alert('Error setting static image: ' + (data.error || 'Unknown error'));
                }
            } catch (error) {
                console.error('Error setting static image:', error);
                alert('Error setting static image');
            }
        }
        
        async function deleteBackgroundImage(filename) {
            if (!confirm(`Delete ${filename}?`)) return;
            
            try {
                const response = await fetch('/api/background/delete', {
                    method: 'DELETE',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({filename: filename})
                });
                
                const data = await response.json();
                if (response.ok) {
                    loadBackgroundImages();
                    refreshPreview();
                } else {
                    alert('Error deleting image: ' + (data.error || 'Unknown error'));
                }
            } catch (error) {
                console.error('Error deleting image:', error);
                alert('Error deleting image');
            }
        }
        
        function showStatus(element, message, isError) {
            element.textContent = message;
            element.className = 'status' + (isError ? ' error' : '') + ' show';
            setTimeout(() => {
                element.className = 'status';
            }, 3000);
        }
        
        // Allow Enter key to submit forms
        document.getElementById('priorityText').addEventListener('keypress', (e) => {
            if (e.key === 'Enter') addPriorityTask();
        });
        
        // Load tasks, forecast, dashboard mode, background images, and image mode on page load
        loadTasks();
        loadForecast();
        loadDashboardMode();
        loadBackgroundImages();
        loadImageMode();
        
        // Poll for updates every 5 seconds
        setInterval(async () => {
            try {
                const response = await fetch('/api/check');
                const data = await response.json();
                if (data.hash !== currentHash) {
                    loadTasks();
                }
            } catch (error) {
                console.error('Error checking for updates:', error);
            }
        }, 5000);
    </script>
</body>
</html>
    """
    return render_template_string(html_content)


if __name__ == '__main__':
    import socket
    
    print("=" * 60)
    print("Starting E-Ink Dashboard Web Server...")
    print("=" * 60)
    
    # Get local IP addresses
    hostname = socket.gethostname()
    local_ip = socket.gethostbyname(hostname)
    
    # Try to get all IP addresses
    try:
        import subprocess
        result = subprocess.run(['hostname', '-I'], capture_output=True, text=True, timeout=2)
        if result.returncode == 0:
            ips = result.stdout.strip().split()
            print(f"\n📍 Access the web UI from:")
            print(f"   • This machine: http://localhost:5000")
            print(f"   • Network access:")
            for ip in ips:
                if ip and not ip.startswith('127.'):
                    print(f"     - http://{ip}:5000")
        else:
            print(f"\n📍 Access the web UI at:")
            print(f"   • http://localhost:5000")
            print(f"   • http://{local_ip}:5000")
    except Exception:
        print(f"\n📍 Access the web UI at:")
        print(f"   • http://localhost:5000")
        print(f"   • http://{local_ip}:5000")
    
    print(f"\n📡 API endpoints available at: http://<your-ip>:5000/api/*")
    print("=" * 60)
    print("\nPress Ctrl+C to stop the server\n")
    
    # Start background thread to update dashboard cache every minute
    start_dashboard_cache_thread()
    
    app.run(host='0.0.0.0', port=5000, debug=True)

