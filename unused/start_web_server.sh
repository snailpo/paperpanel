#!/bin/bash
# Quick start script for the web server

cd "$(dirname "$0")"
echo "Starting E-Ink Dashboard Web Server..."
echo "Access the web UI at: http://localhost:5000"
echo "Or from other devices: http://$(hostname -I | awk '{print $1}'):5000"
echo ""
echo "Press Ctrl+C to stop the server"
echo ""

python3 web_server.py











