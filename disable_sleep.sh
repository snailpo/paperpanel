#!/bin/bash
# Script to disable sleep/suspend on the system

set -e

if [ "$EUID" -ne 0 ]; then
    echo "This script needs to be run with sudo to modify system settings."
    echo "Usage: sudo $0"
    exit 1
fi

echo "Disabling sleep/suspend on the system..."
echo ""

# Disable sleep targets
echo "Disabling sleep targets..."
systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target

# Configure logind to ignore idle actions
LOGIND_CONF="/etc/systemd/logind.conf"
if [ -f "$LOGIND_CONF" ]; then
    echo "Configuring logind.conf..."
    
    # Backup original
    cp "$LOGIND_CONF" "$LOGIND_CONF.backup"
    
    # Set idle action to ignore
    sed -i 's/^#*IdleAction=.*/IdleAction=ignore/' "$LOGIND_CONF"
    sed -i 's/^#*HandleLidSwitch=.*/HandleLidSwitch=ignore/' "$LOGIND_CONF"
    sed -i 's/^#*HandlePowerKey=.*/HandlePowerKey=ignore/' "$LOGIND_CONF"
    
    # Reload logind
    systemctl restart systemd-logind
    
    echo "✓ logind.conf configured"
else
    echo "Warning: $LOGIND_CONF not found, skipping logind configuration"
fi

# Disable screen blanking (if X11 is running)
if [ -n "$DISPLAY" ] || pgrep -x "Xorg" > /dev/null; then
    echo "Disabling X11 screen blanking..."
    xset s off 2>/dev/null || echo "  (xset not available, skipping)"
    xset -dpms 2>/dev/null || echo "  (xset not available, skipping)"
    xset s noblank 2>/dev/null || echo "  (xset not available, skipping)"
fi

echo ""
echo "✓ Sleep/suspend disabled!"
echo ""
echo "Note: To re-enable sleep, run:"
echo "  sudo systemctl unmask sleep.target suspend.target hibernate.target hybrid-sleep.target"


