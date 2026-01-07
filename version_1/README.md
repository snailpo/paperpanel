# E-Ink Task Manager

A beautiful task manager for the Waveshare 7.5" E-Ink display (800x480, Spectra-6 colors).

## Features

- **Priority Tasks**: High/Medium/Low priority tasks with colored badges
- **Secondary Tasks**: Additional tasks in a separate section
- **Done Tracking**: Visual checkmarks for completed tasks
- **Done Today Section**: Shows recently completed tasks
- **Notes**: Quick notes section
- **QR Codes**: Optional QR code for quick access to online task list
- **CLI Tool**: Easy command-line interface for managing tasks
- **Web UI**: Modern web interface for managing tasks from any device
- **Web Server**: REST API for remote task management
- **Auto-Sync**: E-ink display automatically polls server for updates

## Hardware Requirements

- Waveshare 7.5" E-Ink Display (epd7in3e)
- Raspberry Pi (or compatible Linux system)
- Python 3.7+

## Installation

1. Install dependencies:

```bash
pip install -r requirements.txt
```

Or manually:
```bash
pip install Flask flask-cors Pillow qrcode[pil] requests waveshare-epd
```

2. Install fonts (if not already installed):

```bash
sudo apt-get install fonts-dejavu
```

3. Make scripts executable:

```bash
chmod +x task_manager.py task_cli.py web_server.py poll_server.py
```

## Usage

### Display the Dashboard

```bash
./task_manager.py
```

This will:
- Load tasks from `tasks.json`
- Load done status from `done.json`
- Generate and save `out_dashboard.png`
- Update the e-ink display

### Managing Tasks

#### Add a Priority Task

```bash
./task_cli.py add-priority "Fix garage door" --level high
./task_cli.py add-priority "Grocery shopping" --level medium
./task_cli.py add-priority "Read book" --level low
```

#### Add a Secondary Task

```bash
./task_cli.py add-secondary "Laundry"
./task_cli.py add-secondary "Call insurance"
```

#### Mark Task as Done

```bash
./task_cli.py done p1
./task_cli.py done s2
```

#### Unmark Task

```bash
./task_cli.py undo p1
```

#### Remove a Task

```bash
./task_cli.py remove p1
```

#### List All Tasks

```bash
./task_cli.py list
```

#### Set Dashboard Title

```bash
./task_cli.py set-title "MONDAY"
```

#### Set Notes

```bash
./task_cli.py set-notes "Trash night · Gym · No sugar"
```

#### Set QR Code URL

```bash
./task_cli.py set-qr "https://example.com/my-tasks"
```

## File Structure

- `task_manager.py` - Main dashboard renderer and display updater
- `task_cli.py` - Command-line interface for task management
- `web_server.py` - Web server with REST API and web UI
- `poll_server.py` - Polling script for e-ink display to check for updates
- `tasks.json` - Task data (priority, secondary, notes, QR URL)
- `done.json` - Completed task IDs
- `config.json` - Configuration file
- `out_dashboard.png` - Generated dashboard image
- `requirements.txt` - Python dependencies

## Task JSON Format

```json
{
  "title": "TODAY",
  "qr_url": "https://example.com/my-tasks",
  "priority": [
    { "id": "p1", "text": "Fix garage door", "level": "high" },
    { "id": "p2", "text": "Finish report", "level": "medium" },
    { "id": "p3", "text": "Grocery run", "level": "low" }
  ],
  "secondary": [
    { "id": "s1", "text": "Laundry" },
    { "id": "s2", "text": "Call insurance" }
  ],
  "notes": "Trash night · Gym · No sugar"
}
```

## Priority Levels

- `high` - Red badge, "HIGH"
- `medium` - Yellow badge, "MED"
- `low` - Blue badge, "LOW"
- `normal` - Black badge, "TASK" (default)

## Display Colors

The display supports Spectra-6 colors:
- White (background)
- Black (text, borders)
- Red (high priority)
- Yellow (medium priority)
- Blue (low priority, notes)
- Green (checkmarks, done items)

## Web Server & Remote Management

### Starting the Web Server

Start the web server to access the web UI and API:

```bash
python3 web_server.py
```

The server will start on `http://localhost:5000` (or `http://0.0.0.0:5000` for network access).

**To access from other devices on your network:**
1. Find your machine's IP address: `hostname -I`
2. Access the web UI at `http://YOUR_IP:5000` from any device on the same network

### Web UI Features

- Add priority tasks with different priority levels
- Add secondary tasks
- Check/uncheck tasks with checkboxes
- Update notes and information
- Update dashboard title and QR code URL
- Delete tasks
- Real-time updates (auto-refreshes every 5 seconds)

### API Endpoints

The web server provides REST API endpoints:

- `GET /api/tasks` - Get all tasks and done status
- `GET /api/check` - Check if tasks have been updated (returns hash)
- `POST /api/tasks/priority` - Add a priority task
- `POST /api/tasks/secondary` - Add a secondary task
- `PUT /api/tasks/<id>/done` - Toggle done status of a task
- `DELETE /api/tasks/<id>` - Delete a task
- `PUT /api/tasks/notes` - Update notes
- `PUT /api/tasks/title` - Update dashboard title
- `PUT /api/tasks/qr_url` - Update QR code URL

### E-Ink Dashboard Polling

To have your e-ink display automatically check for updates from the web server:

```bash
python3 poll_server.py
```

This script will:
- Poll the web server every 30 seconds (configurable)
- Detect when tasks have changed
- Sync tasks from server to local files
- Automatically refresh the e-ink display

**Configuration:**
Edit `poll_server.py` to change:
- `SERVER_URL` - Your web server URL (default: `http://localhost:5000`)
- `POLL_INTERVAL` - How often to check for updates in seconds (default: 30)

**Running as a Background Service:**

You can run the polling script as a systemd service that starts automatically:

```bash
# Install the service (requires sudo)
sudo ./install_polling_service.sh
```

Or manually:
```bash
# Copy service file
sudo cp epaper-poll.service /etc/systemd/system/

# Reload systemd
sudo systemctl daemon-reload

# Enable service (start on boot)
sudo systemctl enable epaper-poll.service

# Start the service
sudo systemctl start epaper-poll.service
```

**Service Management:**

```bash
# Check status
sudo systemctl status epaper-poll

# View logs
sudo journalctl -u epaper-poll -f

# Stop the service
sudo systemctl stop epaper-poll

# Restart the service
sudo systemctl restart epaper-poll

# Disable auto-start on boot
sudo systemctl disable epaper-poll
```

## Automation

### Option 1: Web Server + Polling (Recommended)

1. Start the web server (runs continuously):
```bash
python3 web_server.py
```

2. Start the polling script (runs continuously):
```bash
python3 poll_server.py
```

The e-ink display will automatically update when you make changes via the web UI.

### Option 2: Cron Job (Traditional)

You can set up a cron job to refresh the display periodically:

```bash
# Edit crontab
crontab -e

# Add line to refresh every hour
0 * * * * /home/snailpo/epaper_dashboard/task_manager.py
```

## Tips

- The display updates slowly, so avoid frequent updates
- Use the CLI tool to manage tasks without manually editing JSON
- QR codes are great for linking to online task managers (Todoist, Trello, etc.)
- Priority tasks are limited to 6, secondary to 8 for best display
- Done items show in green with checkmarks

## Troubleshooting

**Display not updating:**
- Check that `waveshare-epd` is installed
- Verify GPIO connections
- Check permissions (may need to run with sudo)

**Fonts not loading:**
- Install DejaVu fonts: `sudo apt-get install fonts-dejavu`
- Check font paths in `config.json`

**Tasks not showing:**
- Verify `tasks.json` format is valid JSON
- Check that task IDs match between tasks.json and done.json

