#!/usr/bin/env python3
"""
Client polling script for E-Ink Dashboard
Polls server every 30 seconds for new dashboard image and displays it
"""

import json
import time
import requests
import hashlib
from pathlib import Path
from typing import Optional
import io

try:
    import numpy as np
    NUMPY_AVAILABLE = True
except ImportError:
    NUMPY_AVAILABLE = False
    print("Warning: numpy not available. Change detection will be disabled.")

# Don't import at module level - import only when needed to avoid GPIO conflicts
EPD_AVAILABLE = None  # Will be determined on first use
EPD_MODULE = None
EPD_ERROR = None

def check_epd_available():
    """Check if EPD is available, trying to import only when needed"""
    global EPD_AVAILABLE, EPD_MODULE, EPD_ERROR
    if EPD_AVAILABLE is not None:
        return EPD_AVAILABLE
    
    try:
        from waveshare_epd import epd7in3e
        EPD_MODULE = epd7in3e
        EPD_AVAILABLE = True
        EPD_ERROR = None
        return True
    except Exception as e:
        EPD_AVAILABLE = False
        EPD_ERROR = e
        print(f"Warning: waveshare_epd not available. Display will not update. ({type(e).__name__}: {str(e)[:100]})")
        return False

# Configuration
CLIENT_CONFIG = Path(__file__).parent / "client_config.json"
CACHE_IMAGE = Path(__file__).parent / "last_dashboard.png"

# Default configuration
DEFAULT_CONFIG = {
    "server_url": "http://localhost:5000",
    "poll_interval": 30,
    "timeout": 10
}


def safe_load_json(path: Path, default):
    """Safely load JSON file"""
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, IOError) as e:
            print(f"Warning: Could not load {path}: {e}")
            return default
    return default


def load_config() -> dict:
    """Load client configuration"""
    config = safe_load_json(CLIENT_CONFIG, DEFAULT_CONFIG)
    # Merge with defaults to ensure all keys exist
    merged = DEFAULT_CONFIG.copy()
    merged.update(config)
    return merged


def check_internet_connection(server_url: str, timeout: int = 5) -> bool:
    """Check if internet connection is available by pinging the server"""
    try:
        response = requests.get(f"{server_url}/api/dashboard/check", timeout=timeout)
        return response.status_code == 200
    except:
        return False


def wait_for_internet(server_url: str, timeout: int = 5, check_interval: int = 5):
    """Wait for internet connection to be restored"""
    print("Waiting for internet connection...")
    while not check_internet_connection(server_url, timeout):
        time.sleep(check_interval)
    print("Internet connection restored!")


def get_dashboard_hash(server_url: str, timeout: int) -> Optional[str]:
    """Get current dashboard hash from server"""
    try:
        response = requests.get(f"{server_url}/api/dashboard/check", timeout=timeout)
        if response.status_code == 200:
            data = response.json()
            return data.get("hash")
    except Exception as e:
        print(f"Error checking dashboard hash: {e}")
    return None


def download_dashboard_image(server_url: str, timeout: int) -> Optional[bytes]:
    """Download dashboard image from server"""
    try:
        response = requests.get(f"{server_url}/api/dashboard/image", timeout=timeout)
        if response.status_code == 200:
            return response.content
    except Exception as e:
        print(f"Error downloading dashboard image: {e}")
    return None


def save_cached_image(image_data: bytes):
    """Save image to cache for offline use"""
    try:
        CACHE_IMAGE.write_bytes(image_data)
        print(f"Cached image saved to {CACHE_IMAGE}")
    except Exception as e:
        print(f"Error saving cached image: {e}")


def load_cached_image() -> Optional[bytes]:
    """Load cached image if available"""
    if CACHE_IMAGE.exists():
        try:
            return CACHE_IMAGE.read_bytes()
        except Exception as e:
            print(f"Error loading cached image: {e}")
    return None


def display_image(image_data: bytes, previous_image_data: Optional[bytes] = None, 
                 last_partial_time: Optional[float] = None, last_full_time: Optional[float] = None,
                 skip_refresh: bool = False):
    """Display image on e-ink display with optimized refresh
    
    Args:
        image_data: Image bytes to display
        previous_image_data: Previous image for comparison
        last_partial_time: Timestamp of last partial refresh
        last_full_time: Timestamp of last full refresh
        skip_refresh: If True, just load image without calling any refresh method
    Returns:
        Tuple of (last_partial_time, last_full_time)
    """
    # Check if EPD is available (will try import on first call)
    if not check_epd_available():
        print("Display not available - skipping display update")
        if EPD_ERROR:
            error_msg = str(EPD_ERROR)
            if "GPIO busy" in error_msg or "busy" in error_msg.lower():
                print("  → GPIO pins are busy. Another process may be using the display.")
                print("  → Try stopping other processes that might use GPIO (e.g., web_server.py)")
        return last_partial_time, last_full_time
    
    try:
        from PIL import Image
        
        # Load image from bytes
        img = Image.open(io.BytesIO(image_data))
        
        # Ensure image is RGB
        if img.mode != "RGB":
            img = img.convert("RGB")
        
        # Resize if needed (should be 800x480 for Waveshare 7.5")
        if img.size != (800, 480):
            img = img.resize((800, 480), Image.Resampling.LANCZOS)
        
        # Initialize display (retry if GPIO busy)
        max_retries = 3
        retry_delay = 2
        epd = None
        for attempt in range(max_retries):
            try:
                epd = EPD_MODULE.EPD()
                epd.init()
                break
            except Exception as e:
                error_msg = str(e)
                if ("GPIO busy" in error_msg or "busy" in error_msg.lower()) and attempt < max_retries - 1:
                    print(f"GPIO busy (attempt {attempt + 1}/{max_retries}), waiting {retry_delay}s...")
                    time.sleep(retry_delay)
                    retry_delay *= 2  # Exponential backoff
                else:
                    raise
        
        if epd is None:
            raise Exception("Failed to initialize display after retries")
        
        current_time = time.time()
        
        # Fastest refresh every 5 minutes (300 seconds)
        REFRESH_INTERVAL = 300  # 5 minutes
        
        if skip_refresh:
            print("Loading image buffer without refresh (experimental)...")
            buffer = epd.getbuffer(img)
            print("Image buffer prepared (no refresh called)")
            epd.sleep()
            return last_partial_time, last_full_time
        
        # Check if it's time for refresh (every 5 minutes)
        if last_partial_time is None or (current_time - last_partial_time) >= REFRESH_INTERVAL:
            # Time for refresh - use fastest available method
            has_partial = hasattr(epd, 'displayPartial') or hasattr(epd, 'displayPartBaseImage')
            
            if has_partial:
                try:
                    if hasattr(epd, 'displayPartBaseImage'):
                        print(f"Fast refresh (every {REFRESH_INTERVAL}s) - displayPartBaseImage...")
                        epd.displayPartBaseImage(epd.getbuffer(img))
                        time.sleep(0.5)
                    elif hasattr(epd, 'displayPartial'):
                        print(f"Fast refresh (every {REFRESH_INTERVAL}s) - displayPartial...")
                        epd.displayPartial(epd.getbuffer(img))
                        time.sleep(0.5)
                    else:
                        raise AttributeError("No partial refresh method available")
                except Exception as e:
                    print(f"Fast refresh failed ({e}), using regular refresh...")
                    epd.display(epd.getbuffer(img))
                    time.sleep(1.5)
            else:
                # Use regular refresh (fastest available)
                print(f"Fast refresh (every {REFRESH_INTERVAL}s) - regular refresh...")
                epd.display(epd.getbuffer(img))
                time.sleep(1.5)
            
            last_partial_time = current_time
        else:
            # Not time for refresh yet - skip update
            time_since_refresh = current_time - (last_partial_time or 0)
            print(f"Skipping refresh (next in {REFRESH_INTERVAL - time_since_refresh:.0f}s)")
        
        epd.sleep()
        print("Display updated successfully")
        return last_partial_time, last_full_time
    except Exception as e:
        print(f"Error updating display: {e}")
        import traceback
        traceback.print_exc()
        return last_partial_time, last_full_time


def main_loop():
    """Main polling loop"""
    config = load_config()
    server_url = config["server_url"].rstrip('/')
    poll_interval = config["poll_interval"]  # Normal poll interval (e.g., 300 seconds)
    offline_retry_interval = 5  # Fast retry when offline (5 seconds)
    timeout = config["timeout"]
    
    print("=" * 60)
    print("E-Ink Dashboard Client - Polling Script")
    print("=" * 60)
    print(f"Server URL: {server_url}")
    print(f"Poll interval (online): {poll_interval} seconds")
    print(f"Retry interval (offline): {offline_retry_interval} seconds")
    print(f"Timeout: {timeout} seconds")
    print("Press Ctrl+C to stop")
    print("=" * 60)
    
    last_hash = None
    previous_image_data = None
    last_partial_time = None
    last_full_time = None
    is_online = False
    
    # Initial connection check
    if not check_internet_connection(server_url, timeout):
        print("Warning: Cannot connect to server. Using cached image if available.")
        cached_image = load_cached_image()
        if cached_image:
            last_partial_time, last_full_time = display_image(
                cached_image, None, last_partial_time, last_full_time, skip_refresh=False
            )
            previous_image_data = cached_image
        is_online = False
    else:
        print("Connected to server. Performing initial sync...")
        # Initial sync - always do full refresh on first load
        image_data = download_dashboard_image(server_url, timeout)
        if image_data:
            last_partial_time, last_full_time = display_image(
                image_data, None, None, None, skip_refresh=False  # Always refresh on first load
            )
            save_cached_image(image_data)
            previous_image_data = image_data
            last_hash = get_dashboard_hash(server_url, timeout)
            print("Initial sync complete.")
            is_online = True
        else:
            print("Warning: Could not download initial image. Using cached image if available.")
            cached_image = load_cached_image()
            if cached_image:
                last_partial_time, last_full_time = display_image(
                    cached_image, None, None, None, skip_refresh=False  # Always refresh on first load
                )
                previous_image_data = cached_image
            is_online = False
    
    # Main polling loop
    while True:
        try:
            # Use different intervals based on online/offline status
            if is_online:
                time.sleep(poll_interval)
            else:
                time.sleep(offline_retry_interval)
            
            # Check if server has new image
            current_hash = get_dashboard_hash(server_url, timeout)
            
            if current_hash is None:
                # Server unreachable
                if is_online:
                    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] Server unreachable. Switching to offline mode (retrying every {offline_retry_interval}s)...")
                    is_online = False
                
                # Use cached image if available
                cached_image = load_cached_image()
                if cached_image:
                    # Only display if we don't have a previous image or it's different
                    if previous_image_data != cached_image:
                        last_partial_time, last_full_time = display_image(
                            cached_image, previous_image_data, last_partial_time, last_full_time, skip_refresh=False
                        )
                        previous_image_data = cached_image
                else:
                    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] No cached image available. Waiting for connection...")
                
                # Continue loop to retry quickly
                continue
            
            # Server is reachable
            if not is_online:
                print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] Connection restored! Switching to online mode.")
                is_online = True
            
            # Always download and display to catch time/weather updates
            # Refresh intervals control when actual refresh happens
            if last_hash is None or current_hash != last_hash:
                if last_hash is None:
                    print(f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}] Initializing hash, downloading dashboard...")
                else:
                    print(f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}] Dashboard changed! Downloading new image...")
            else:
                # Hash is the same, but still update to catch time/weather changes
                print(f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}] Polling for updates (hash: {current_hash[:8]}...)...")
            
            # Always download and display (refresh intervals control when refresh happens)
            image_data = download_dashboard_image(server_url, timeout)
            if image_data:
                last_partial_time, last_full_time = display_image(
                    image_data, previous_image_data, last_partial_time, last_full_time, skip_refresh=False
                )
                save_cached_image(image_data)
                previous_image_data = image_data
                last_hash = current_hash
                print("Image processed successfully!")
            else:
                print("Warning: Could not download new image. Using cached image if available.")
                cached_image = load_cached_image()
                if cached_image:
                    last_partial_time, last_full_time = display_image(
                        cached_image, previous_image_data, last_partial_time, last_full_time, skip_refresh=False
                    )
                    previous_image_data = cached_image
                
        except KeyboardInterrupt:
            print("\n\nStopping polling loop...")
            break
        except Exception as e:
            print(f"Error in polling loop: {e}")
            import traceback
            traceback.print_exc()
            time.sleep(5)  # Wait a bit before retrying


if __name__ == "__main__":
    main_loop()



