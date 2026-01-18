#!/bin/bash
# Script to install the polling service as a systemd service

set -e

SERVICE_NAME="epaper-poll"
SERVICE_FILE="epaper-poll.service"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
SERVICE_PATH="$SCRIPT_DIR/$SERVICE_FILE"

echo "Installing E-Ink Dashboard Polling Service..."
echo ""

# Check if running as root
if [ "$EUID" -ne 0 ]; then 
    echo "This script needs to be run with sudo to install the systemd service."
    echo "Please run: sudo $0"
    exit 1
fi

# Check if service file exists
if [ ! -f "$SERVICE_PATH" ]; then
    echo "Error: Service file not found at $SERVICE_PATH"
    exit 1
fi

# Copy service file to systemd directory
echo "Copying service file to /etc/systemd/system/..."
cp "$SERVICE_PATH" "/etc/systemd/system/$SERVICE_NAME.service"

# Reload systemd
echo "Reloading systemd daemon..."
systemctl daemon-reload

# Enable service (start on boot)
echo "Enabling service to start on boot..."
systemctl enable "$SERVICE_NAME.service"

echo ""
echo "✓ Service installed successfully!"
echo ""
echo "To start the service now, run:"
echo "  sudo systemctl start $SERVICE_NAME"
echo ""
echo "To check the status, run:"
echo "  sudo systemctl status $SERVICE_NAME"
echo ""
echo "To view logs, run:"
echo "  sudo journalctl -u $SERVICE_NAME -f"
echo ""
echo "To stop the service, run:"
echo "  sudo systemctl stop $SERVICE_NAME"
echo ""
echo "To disable auto-start on boot, run:"
echo "  sudo systemctl disable $SERVICE_NAME"











