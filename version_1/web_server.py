#!/usr/bin/env python3
"""
Web Server for E-Ink Dashboard Task Management
Provides REST API and Web UI for managing tasks
"""

import json
import hashlib
import datetime
from pathlib import Path
from flask import Flask, request, jsonify, render_template_string, send_from_directory
from flask_cors import CORS
from typing import Dict, List, Optional

# Define utilities locally to avoid GPIO conflicts from task_manager imports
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

app = Flask(__name__)
CORS(app)  # Enable CORS for API access

BASE_DIR = Path("/home/snailpo/epaper_dashboard")


def get_tasks_hash() -> str:
    """Calculate hash of tasks data for change detection"""
    tasks_data = safe_load_json(TASKS_JSON, {})
    done_data = safe_load_json(DONE_JSON, {})
    combined = json.dumps({**tasks_data, **done_data}, sort_keys=True)
    return hashlib.md5(combined.encode()).hexdigest()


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
    
    return jsonify({"success": True, "task": new_task}), 201


@app.route('/api/tasks/<task_id>/done', methods=['PUT'])
def toggle_task_done(task_id: str):
    """Toggle done status of a task"""
    done_data = safe_load_json(DONE_JSON, {"done_ids": []})
    done_ids = set(done_data.get("done_ids", []))
    
    if task_id in done_ids:
        done_ids.remove(task_id)
    else:
        done_ids.add(task_id)
    
    done_data["done_ids"] = list(done_ids)
    safe_save_json(DONE_JSON, done_data)
    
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
    
    # Remove from done_ids
    done_data = safe_load_json(DONE_JSON, {"done_ids": []})
    done_ids = set(done_data.get("done_ids", []))
    done_ids.discard(task_id)
    done_data["done_ids"] = list(done_ids)
    safe_save_json(DONE_JSON, done_data)
    
    safe_save_json(TASKS_JSON, tasks_data)
    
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
    
    return jsonify({"success": True, "qr_url": qr_url})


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
        
        .card.secondary h2 {
            color: #00d4ff;
            text-shadow: 0 0 10px rgba(0, 212, 255, 0.5);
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
            
            <div class="card secondary">
                <h2>🔵 Secondary Tasks</h2>
                <div class="form-group">
                    <label>Task Text</label>
                    <input type="text" id="secondaryText" placeholder="Enter secondary task..." />
                </div>
                <button class="btn" onclick="addSecondaryTask()">Add Secondary Task</button>
                <div class="status" id="secondaryStatus"></div>
                <ul class="task-list" id="secondaryList"></ul>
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
                renderTasks(data.tasks.secondary || [], 'secondaryList', data.done_ids || []);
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
        
        async function addSecondaryTask() {
            const text = document.getElementById('secondaryText').value.trim();
            const status = document.getElementById('secondaryStatus');
            
            if (!text) {
                showStatus(status, 'Please enter a task', true);
                return;
            }
            
            try {
                const response = await fetch('/api/tasks/secondary', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({text})
                });
                
                if (response.ok) {
                    document.getElementById('secondaryText').value = '';
                    showStatus(status, 'Task added successfully!', false);
                    await loadTasks();
                } else {
                    showStatus(status, 'Error adding task', true);
                }
            } catch (error) {
                showStatus(status, 'Error adding task', true);
            }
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
        
        document.getElementById('secondaryText').addEventListener('keypress', (e) => {
            if (e.key === 'Enter') addSecondaryTask();
        });
        
        // Load tasks on page load
        loadTasks();
        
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
    
    app.run(host='0.0.0.0', port=5000, debug=True)

