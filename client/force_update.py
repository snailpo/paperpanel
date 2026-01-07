#!/usr/bin/env python3
"""
Force immediate client update - downloads and displays latest dashboard image
"""

import sys
from pathlib import Path

# Add parent directory to path to import client_poll functions
sys.path.insert(0, str(Path(__file__).parent))

from client_poll import (
    download_dashboard_image,
    display_image,
    load_cached_image,
    get_dashboard_hash,
    save_cached_image,
    load_config
)

def main():
    config = load_config()
    server_url = config["server_url"].rstrip('/')
    timeout = config["timeout"]
    
    print("=" * 60)
    print("Forcing Immediate Dashboard Update")
    print("=" * 60)
    print(f"Server URL: {server_url}")
    print()
    
    # Get current hash
    current_hash = get_dashboard_hash(server_url, timeout)
    if current_hash:
        print(f"Server hash: {current_hash[:8]}...")
    else:
        print("Warning: Could not get server hash")
    
    # Download latest image
    print("Downloading latest dashboard image...")
    image_data = download_dashboard_image(server_url, timeout)
    
    if image_data:
        print(f"Downloaded {len(image_data)} bytes")
        
        # Load previous image for comparison
        previous_image_data = load_cached_image()
        
        # Display the image
        print("Displaying on e-ink display...")
        display_image(image_data, previous_image_data, 0)
        
        # Save to cache
        save_cached_image(image_data)
        print("✓ Update complete!")
    else:
        print("Error: Could not download image")
        cached_image = load_cached_image()
        if cached_image:
            print("Using cached image instead...")
            display_image(cached_image, None, 0)
        else:
            print("No cached image available")

if __name__ == "__main__":
    main()












