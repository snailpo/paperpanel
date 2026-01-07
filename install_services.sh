#!/bin/bash
# Script to install both web server and polling service as systemd services

set -e

SERVICE_DIR="/etc/systemd/system"
WEB_SERVICE="epaper-web.service"
POLL_SERVICE="epaper-poll.service"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

# Check if running as root
if [ "$EUID" -ne 0 ]; then
    echo "This script needs to be run with sudo to install the systemd services."
    echo "Usage: sudo $0"
    exit 1
fi

echo "Installing E-Ink Dashboard systemd services..."
echo ""

# Stop any existing nohup processes
echo "Stopping any existing processes..."
pkill -f "web_server.py" 2>/dev/null || true
pkill -f "poll_server.py" 2>/dev/null || true
sleep 2

# Copy service files
echo "Installing $WEB_SERVICE..."
cp "$SCRIPT_DIR/$WEB_SERVICE" "$SERVICE_DIR/$WEB_SERVICE"
chmod 644 "$SERVICE_DIR/$WEB_SERVICE"

echo "Installing $POLL_SERVICE..."
cp "$SCRIPT_DIR/$POLL_SERVICE" "$SERVICE_DIR/$POLL_SERVICE"
chmod 644 "$SERVICE_DIR/$POLL_SERVICE"

# Reload systemd
echo "Reloading systemd daemon..."
systemctl daemon-reload

# Enable services to start on boot
echo "Enabling services to start on boot..."
systemctl enable "$WEB_SERVICE"
systemctl enable "$POLL_SERVICE"

# Start services
echo "Starting services..."
systemctl start "$WEB_SERVICE"
systemctl start "$POLL_SERVICE"

# Wait a moment for services to start
sleep 3

# Check status
echo ""
echo "Service status:"
echo "==============="
systemctl status "$WEB_SERVICE" --no-pager -l | head -10
echo ""
systemctl status "$POLL_SERVICE" --no-pager -l | head -10

echo ""
echo "✓ Services installed and started!"
echo ""
echo "Useful commands:"
echo "  sudo systemctl status $WEB_SERVICE    # Check web server status"
echo "  sudo systemctl status $POLL_SERVICE   # Check polling service status"
echo "  sudo systemctl restart $WEB_SERVICE   # Restart web server"
echo "  sudo systemctl restart $POLL_SERVICE  # Restart polling service"
echo "  sudo journalctl -u $WEB_SERVICE -f    # Follow web server logs"
echo "  sudo journalctl -u $POLL_SERVICE -f    # Follow polling service logs"

