#!/bin/bash
# Quick start script for the polling service

cd "$(dirname "$0")"

# Check if web server is running
if ! curl -s http://localhost:5000/api/check > /dev/null 2>&1; then
    echo "ERROR: Web server is not running!"
    echo "Please start the web server first with:"
    echo "  python3 web_server.py"
    echo "  OR"
    echo "  ./start_web_server.sh"
    exit 1
fi

echo "Starting E-Ink Dashboard Polling Service..."
echo "This will check the web server for updates every 5 seconds"
echo ""
echo "✓ Web server is running"
echo "Press Ctrl+C to stop"
echo ""

python3 poll_server.py

