#!/bin/bash
# Script to delete unused folder and push changes to GitHub

cd /home/snailpo/epaper_dashboard

# Delete unused folder
echo "Deleting unused folder..."
rm -rf unused

# Check git status
echo ""
echo "Git status:"
git status --short

# Add all changes
echo ""
echo "Adding all changes..."
git add -A

# Commit
echo ""
echo "Committing changes..."
git commit -m "Remove unused folder, add system monitoring, add midnight cleanup for completed tasks"

# Push to GitHub
echo ""
echo "Pushing to GitHub..."
git push origin main

echo ""
echo "Done!"
