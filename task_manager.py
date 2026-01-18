#!/usr/bin/env python3
"""
Enhanced Task Manager for Waveshare 7.5" E-Ink Display
Features: Priority tasks, done tracking, QR codes, notes
"""

import json
import datetime
import time
import urllib.request
import urllib.error
import subprocess
import os
import shutil
from pathlib import Path
from typing import Dict, List, Set, Tuple, Optional
from dataclasses import dataclass

from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageEnhance
import qrcode

# Try to import timezone support (Python 3.9+ has zoneinfo, fallback to pytz)
try:
    from zoneinfo import ZoneInfo
except ImportError:
    try:
        from pytz import timezone as ZoneInfo
    except ImportError:
        ZoneInfo = None

# Don't import EPD at module level - import only when needed to avoid GPIO conflicts
# This allows web_server.py to import task_manager without locking GPIO pins
EPD_AVAILABLE = None
EPD_MODULE = None
EPD_ERROR = None

def _check_epd_available():
    """Lazy check if EPD is available (only when actually needed)"""
    global EPD_AVAILABLE, EPD_MODULE, EPD_ERROR
    if EPD_AVAILABLE is not None:
        return EPD_AVAILABLE
    
    try:
        from waveshare_epd import epd7in3e
        EPD_MODULE = epd7in3e
        EPD_AVAILABLE = True
        EPD_ERROR = None
        return True
    except (ImportError, Exception) as e:
        EPD_AVAILABLE = False
        EPD_ERROR = e
        # Only print warning if we're actually trying to use the display
        return False

# ========== CONFIGURATION ==========
BASE_DIR = Path("/home/snailpo/epaper_dashboard")
TASKS_JSON = BASE_DIR / "tasks.json"
DONE_JSON = BASE_DIR / "done.json"
CONFIG_JSON = BASE_DIR / "config.json"
OUT_PNG = BASE_DIR / "out_dashboard.png"
WEATHER_CACHE = BASE_DIR / "weather_cache.json"
# Logo paths to check (in order of preference)
LOGO_PATHS = [
    BASE_DIR / "logo.png",
    BASE_DIR / "logo.jpg",
    BASE_DIR / "logo.jpeg",
    BASE_DIR / "logo.svg",
]

# Display dimensions (Waveshare 7.5")
WIDTH, HEIGHT = 800, 480

# E-ink settings
DITHER = True  # Enable dithering to create color gradients (purple from red+blue)
BLUR_RADIUS = 0.0

# Emoji font path (for emoji rendering)
EMOJI_FONT_PATH = "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf"

# Spectra-6 color palette
WHITE = (255, 255, 255)
BLACK = (0, 0, 0)
RED = (255, 0, 0)
YELLOW = (255, 255, 0)
BLUE = (0, 0, 255)
GREEN = (0, 255, 0)

# ========== DATA CLASSES ==========
@dataclass
class Task:
    """Represents a task item"""
    id: str
    text: str
    level: str = "normal"
    category: Optional[str] = None
    due_date: Optional[str] = None

    @classmethod
    def from_dict(cls, data: dict) -> 'Task':
        """Create Task from dictionary"""
        return cls(
            id=str(data.get("id", "")),
            text=str(data.get("text", "")).strip(),
            level=str(data.get("level", "normal")).lower(),
            category=data.get("category"),
            due_date=data.get("due_date")
        )


# ========== UTILITY FUNCTIONS ==========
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


def spectra6_palette_image() -> Image.Image:
    """Create Spectra-6 palette image for quantization"""
    colors = [WHITE, BLACK, RED, YELLOW, BLUE, GREEN]
    pal = []
    for r, g, b in colors:
        pal.extend([r, g, b])
    pal.extend([0, 0, 0] * (256 - len(colors)))
    pimg = Image.new("P", (1, 1))
    pimg.putpalette(pal)
    return pimg


def quantize_to_spectra6(img: Image.Image) -> Image.Image:
    """Quantize image to Spectra-6 color palette"""
    pal_img = spectra6_palette_image()
    dither_mode = Image.Dither.FLOYDSTEINBERG if DITHER else Image.Dither.NONE
    if BLUR_RADIUS and BLUR_RADIUS > 0:
        img = img.filter(ImageFilter.GaussianBlur(radius=BLUR_RADIUS))
    q = img.quantize(palette=pal_img, dither=dither_mode)
    return q.convert("RGB")


# ========== FONT MANAGEMENT ==========
class FontManager:
    """Manages font loading and caching"""
    
    FONT_PATHS = {
        "base": "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "bold": "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    }
    
    def __init__(self):
        self.fonts = {}
        self._load_fonts()
    
    def _load_fonts(self):
        """Load all fonts"""
        try:
            self.fonts = {
                "title": ImageFont.truetype(self.FONT_PATHS["bold"], 36),
                "header": ImageFont.truetype(self.FONT_PATHS["bold"], 24),
                "body": ImageFont.truetype(self.FONT_PATHS["base"], 22),
                "small": ImageFont.truetype(self.FONT_PATHS["base"], 18),
                "chip": ImageFont.truetype(self.FONT_PATHS["bold"], 12),
                "tiny": ImageFont.truetype(self.FONT_PATHS["base"], 14),
            }
        except (OSError, IOError) as e:
            print(f"Warning: Could not load fonts: {e}")
            # Fallback to default font
            self.fonts = {
                "title": ImageFont.load_default(),
                "header": ImageFont.load_default(),
                "body": ImageFont.load_default(),
                "small": ImageFont.load_default(),
                "chip": ImageFont.load_default(),
                "tiny": ImageFont.load_default(),
            }
    
    def get(self, name: str) -> ImageFont.FreeTypeFont:
        """Get font by name"""
        return self.fonts.get(name, self.fonts["body"])


# ========== DRAWING HELPERS ==========
class DrawingHelper:
    """Helper functions for drawing UI elements"""
    
    @staticmethod
    def text_width(draw: ImageDraw.Draw, text: str, font: ImageFont.FreeTypeFont) -> float:
        """Get text width"""
        return draw.textlength(text, font=font)
    
    @staticmethod
    def rounded_rect(draw: ImageDraw.Draw, xy: Tuple[int, int, int, int], 
                    radius: int = 16, outline=BLACK, width: int = 3, fill=WHITE):
        """Draw rounded rectangle"""
        draw.rounded_rectangle(xy, radius=radius, outline=outline, width=width, fill=fill)
    
    @staticmethod
    def chip(draw: ImageDraw.Draw, x: int, y: int, label: str, color: Tuple, 
             font: ImageFont.FreeTypeFont) -> int:
        """Draw a colored chip/badge"""
        pad_x, pad_y = 6, 4  # Reduced padding for smaller chip
        w = int(DrawingHelper.text_width(draw, label, font)) + pad_x * 2
        h = int(font.size + pad_y * 2 - 2)
        DrawingHelper.rounded_rect(draw, (x, y, x + w, y + h), radius=8, 
                                   outline=color, width=2, fill=WHITE)
        draw.text((x + pad_x, y + pad_y - 1), label, font=font, fill=color)
        return w
    
    @staticmethod
    def checkbox(draw: ImageDraw.Draw, x: int, y: int, size: int = 18):
        """Draw checkbox"""
        draw.rectangle((x, y, x + size, y + size), outline=BLACK, width=2)
    
    @staticmethod
    def checkmark(draw: ImageDraw.Draw, x: int, y: int, size: int = 18, color=GREEN):
        """Draw checkmark"""
        draw.line((x + 3, y + 10, x + 8, y + 15), fill=color, width=3)
        draw.line((x + 8, y + 15, x + 16, y + 4), fill=color, width=3)
    
    @staticmethod
    def clip_text(draw: ImageDraw.Draw, text: str, font: ImageFont.FreeTypeFont, 
                  max_width: float) -> str:
        """Clip text to fit width with ellipsis"""
        if DrawingHelper.text_width(draw, text, font) <= max_width:
            return text
        
        t = text
        while DrawingHelper.text_width(draw, t, font) > max_width and len(t) > 3:
            t = t[:-1]
        if t != text:
            t = t[:-3] + "..."
        return t
    
    @staticmethod
    def wrap_text(draw: ImageDraw.Draw, text: str, font: ImageFont.FreeTypeFont, 
                  max_width: float, max_lines: int = 3) -> List[str]:
        """Wrap text into multiple lines"""
        words = text.split()
        lines = []
        current_line = []
        
        for word in words:
            test_line = " ".join(current_line + [word])
            if DrawingHelper.text_width(draw, test_line, font) <= max_width:
                current_line.append(word)
            else:
                if current_line:
                    lines.append(" ".join(current_line))
                current_line = [word]
                if len(lines) >= max_lines:
                    break
        
        if current_line and len(lines) < max_lines:
            lines.append(" ".join(current_line))
        
        return lines
    
    @staticmethod
    def draw_dithered_text(draw: ImageDraw.Draw, img: Image.Image, x: int, y: int, 
                          text: str, font: ImageFont.FreeTypeFont, color1: Tuple, color2: Tuple):
        """Draw text with a dithered pattern using two colors (checkerboard pattern)"""
        # Get text bbox for size estimate
        bbox = draw.textbbox((0, 0), text, font=font)
        text_width = bbox[2] - bbox[0]
        text_height = bbox[3] - bbox[1]
        
        # Use very generous padding - textbbox often underestimates both top and bottom extent
        # Make padding proportional to font size to handle both large and small fonts
        font_size = font.size if hasattr(font, 'size') else 20
        padding_x = 12
        # Use smaller top padding - we'll account for bbox[1] in paste position
        # For small fonts, use less padding to prevent clipping in header
        if font_size <= 18:
            padding_y_top = 4  # Reduced top padding for small fonts
            padding_y_bottom = max(15, int(font_size * 0.8))  # Reduced bottom padding for small fonts
        else:
            padding_y_top = 8  # Standard top padding for larger fonts
            padding_y_bottom = max(25, int(font_size * 1.2))  # At least 25px, or 120% of font size
        
        temp_width = text_width + padding_x * 2
        temp_height = text_height + padding_y_top + padding_y_bottom
        temp_img = Image.new("RGB", (temp_width, temp_height), WHITE)
        temp_draw = ImageDraw.Draw(temp_img)
        
        # Draw text in temp image - baseline at y=padding_y_top + bbox[1]
        # This accounts for text extending above baseline
        # Text will extend from y=padding_y_top + bbox[1] - bbox[1] = padding_y_top (top) 
        # to y=padding_y_top + bbox[1] + (bbox[3] - bbox[1]) = padding_y_top + bbox[3] (bottom)
        text_x = padding_x
        text_y = padding_y_top + bbox[1]  # Adjust baseline to account for top offset
        temp_draw.text((text_x, text_y), text, font=font, fill=color1)
        
        # Create mask to identify text pixels
        mask_img = Image.new("L", (temp_width, temp_height), 0)
        mask_draw = ImageDraw.Draw(mask_img)
        mask_draw.text((text_x, text_y), text, font=font, fill=255)
        
        # Apply checkerboard dithering pattern
        pixels = temp_img.load()
        mask_pixels = mask_img.load()
        for py in range(temp_height):
            for px in range(temp_width):
                if mask_pixels[px, py] > 128:  # Text pixel
                    if (px + py) % 2 == 0:
                        pixels[px, py] = color1
                    else:
                        pixels[px, py] = color2
        
        # Paste onto main image using mask to avoid white background
        # Baseline in temp image is at y=padding_y_top + bbox[1], baseline on main should be at y
        # So paste at y - (padding_y_top + bbox[1]) to align baselines
        paste_y = y - padding_y_top - bbox[1]
        # Use mask so only text pixels are pasted, not white background
        img.paste(temp_img, (x - padding_x, paste_y), mask=mask_img)
    
    @staticmethod
    def draw_dithered_progress_bar(draw: ImageDraw.Draw, img: Image.Image, 
                                   x: int, y: int, width: int, height: int,
                                   fill_width: int, color1: Tuple, color2: Tuple):
        """Draw a progress bar with dithered fill using two colors (checkerboard pattern)"""
        if fill_width <= 0:
            return
        
        # Create temporary image for the filled portion
        temp_img = Image.new("RGB", (fill_width, height), WHITE)
        pixels = temp_img.load()
        
        # Apply checkerboard dithering pattern
        for py in range(height):
            for px in range(fill_width):
                if (px + py) % 2 == 0:
                    pixels[px, py] = color1
                else:
                    pixels[px, py] = color2
        
        # Paste onto main image
        img.paste(temp_img, (x, y))
    
    @staticmethod
    def draw_orange_text(draw: ImageDraw.Draw, img: Image.Image, x: int, y: int, 
                         text: str, font: ImageFont.FreeTypeFont):
        """Draw text with orange color using red-yellow dithering (more red than yellow)"""
        # Get text bbox for size estimate
        bbox = draw.textbbox((0, 0), text, font=font)
        text_width = bbox[2] - bbox[0]
        text_height = bbox[3] - bbox[1]
        
        # Use very generous padding - textbbox often underestimates both top and bottom extent
        font_size = font.size if hasattr(font, 'size') else 20
        padding_x = 12
        if font_size <= 18:
            padding_y_top = 4
            padding_y_bottom = max(15, int(font_size * 0.8))
        else:
            padding_y_top = 8
            padding_y_bottom = max(25, int(font_size * 1.2))
        
        temp_width = text_width + padding_x * 2
        temp_height = text_height + padding_y_top + padding_y_bottom
        temp_img = Image.new("RGB", (temp_width, temp_height), WHITE)
        temp_draw = ImageDraw.Draw(temp_img)
        
        text_x = padding_x
        text_y = padding_y_top + bbox[1]
        temp_draw.text((text_x, text_y), text, font=font, fill=RED)
        
        # Create mask to identify text pixels
        mask_img = Image.new("L", (temp_width, temp_height), 0)
        mask_draw = ImageDraw.Draw(mask_img)
        mask_draw.text((text_x, text_y), text, font=font, fill=255)
        
        # Apply orange dithering pattern: 3:1 ratio of red to yellow (75% red, 25% yellow)
        # Using a 2x2 pattern where 3 pixels are red and 1 is yellow
        pixels = temp_img.load()
        mask_pixels = mask_img.load()
        for py in range(temp_height):
            for px in range(temp_width):
                if mask_pixels[px, py] > 128:  # Text pixel
                    # Use a 2x2 pattern: position (0,0), (0,1), (1,0) = red, (1,1) = yellow
                    pattern_x = px % 2
                    pattern_y = py % 2
                    if (pattern_x == 0 and pattern_y == 0) or (pattern_x == 0 and pattern_y == 1) or (pattern_x == 1 and pattern_y == 0):
                        pixels[px, py] = RED  # 3 out of 4 pixels = red
                    else:
                        pixels[px, py] = YELLOW  # 1 out of 4 pixels = yellow
        
        # Paste onto main image using mask
        paste_y = y - padding_y_top - bbox[1]
        img.paste(temp_img, (x - padding_x, paste_y), mask=mask_img)


# ========== WEATHER FUNCTIONS ==========
def get_location_from_ip() -> Optional[Tuple[float, float]]:
    """Get location (lat, lon) from IP address using free IP geolocation service"""
    try:
        # Use ip-api.com (free, no API key required, 45 requests/minute)
        url = "http://ip-api.com/json/?fields=status,lat,lon"
        with urllib.request.urlopen(url, timeout=5) as response:
            data = json.loads(response.read().decode())
            if data.get("status") == "success":
                lat = data.get("lat")
                lon = data.get("lon")
                if lat and lon:
                    print(f"📍 Location detected from IP: {lat}, {lon}")
                    return (lat, lon)
    except Exception as e:
        print(f"Warning: Could not get location from IP: {e}")
    return None

def get_weather_data() -> Optional[Dict]:
    """Fetch weather data from OpenWeatherMap API"""
    config = safe_load_json(CONFIG_JSON, {})
    weather_config = config.get("weather", {})
    
    api_key = weather_config.get("api_key", "").strip()
    city = weather_config.get("city", "").strip()
    units = weather_config.get("units", "imperial")  # imperial for Fahrenheit
    
    if not api_key:
        return None
    
    # Check cache first (weather updates every 10 minutes)
    if WEATHER_CACHE.exists():
        try:
            cache_data = json.loads(WEATHER_CACHE.read_text(encoding="utf-8"))
            cache_time = cache_data.get("timestamp", 0)
            # Use cached data if less than 10 minutes old
            if time.time() - cache_time < 600:
                return cache_data.get("data")
        except:
            pass
    
    try:
        from urllib.parse import quote_plus
        
        # Build API URL - use city if provided, otherwise use IP geolocation
        if city:
            # Use city name
            city_encoded = quote_plus(city)
            url = f"http://api.openweathermap.org/data/2.5/weather?q={city_encoded}&appid={api_key}&units={units}"
        else:
            # Use IP-based geolocation
            location = get_location_from_ip()
            if not location:
                print("Warning: No city configured and could not get location from IP")
                return None
            lat, lon = location
            url = f"http://api.openweathermap.org/data/2.5/weather?lat={lat}&lon={lon}&appid={api_key}&units={units}"
        
        # Get current weather
        with urllib.request.urlopen(url, timeout=5) as response:
            current_data = json.loads(response.read().decode())
            
            # Get coordinates from current weather response
            coord = current_data.get("coord", {})
            lat = coord.get("lat")
            lon = coord.get("lon")
            
            # Get forecast for daily high/low temperatures
            forecast_data = None
            if lat and lon:
                try:
                    forecast_url = f"http://api.openweathermap.org/data/2.5/forecast?lat={lat}&lon={lon}&appid={api_key}&units={units}"
                    with urllib.request.urlopen(forecast_url, timeout=5) as forecast_response:
                        forecast_data = json.loads(forecast_response.read().decode())
                except Exception as e:
                    print(f"Warning: Could not fetch forecast: {e}")
            
            # Combine current weather with forecast data
            combined_data = current_data.copy()
            if forecast_data:
                combined_data["forecast"] = forecast_data
            
            # Cache the result
            cache_data = {
                "timestamp": time.time(),
                "data": combined_data
            }
            WEATHER_CACHE.write_text(json.dumps(cache_data, indent=2), encoding="utf-8")
            
            return combined_data
    except Exception as e:
        print(f"Warning: Could not fetch weather: {e}")
        return None

def get_weather_condition(weather_data: Dict) -> str:
    """Get weather condition text (sunny, cloudy, rain, etc.)"""
    if not weather_data:
        return ""
    
    weather_main = weather_data.get("weather", [{}])[0].get("main", "").lower()
    condition_map = {
        "clear": "SUNNY",
        "clouds": "CLOUDY",
        "rain": "RAIN",
        "drizzle": "RAIN",
        "thunderstorm": "RAIN",
        "snow": "SNOW",
        "mist": "CLOUDY",
        "fog": "CLOUDY",
        "haze": "CLOUDY"
    }
    return condition_map.get(weather_main, "CLOUDY")

def get_temperature(weather_data: Dict) -> Optional[int]:
    """Get current temperature"""
    if not weather_data:
        return None
    temp = weather_data.get("main", {}).get("temp")
    if temp is not None:
        return int(round(temp))
    return None

def get_high_low_temps(weather_data: Dict) -> Tuple[Optional[int], Optional[int]]:
    """Get high and low temperatures for the day from forecast data"""
    if not weather_data:
        return (None, None)
    
    # Try to get daily high/low from forecast data (more accurate)
    forecast = weather_data.get("forecast", {})
    forecast_list = forecast.get("list", [])
    
    if forecast_list:
        # Get today's date
        today = datetime.datetime.now().date()
        
        # Find all forecasts for today
        today_temps = []
        for item in forecast_list:
            # Forecast items have dt (timestamp)
            dt = item.get("dt")
            if dt:
                forecast_date = datetime.datetime.fromtimestamp(dt).date()
                if forecast_date == today:
                    main = item.get("main", {})
                    temp = main.get("temp")
                    if temp is not None:
                        today_temps.append(temp)
        
        # If we have enough data points for today (at least 3), use them
        # Otherwise, if it's late in the day, we might not have enough forecasts left
        if len(today_temps) >= 3:
            high = int(round(max(today_temps)))
            low = int(round(min(today_temps)))
            print(f"📊 Daily forecast: High={high}°F, Low={low}°F (from {len(today_temps)} forecast points)")
            return (high, low)
        elif len(today_temps) > 0:
            # We have some data but not much - still use it but warn
            high = int(round(max(today_temps)))
            low = int(round(min(today_temps)))
            print(f"📊 Daily forecast (partial): High={high}°F, Low={low}°F (only {len(today_temps)} points available)")
            return (high, low)
    
    # Fallback to current weather temp_min/temp_max (less accurate, but better than nothing)
    # Note: These are min/max for the observation period, not the full day
    main_data = weather_data.get("main", {})
    temp_max = main_data.get("temp_max")
    temp_min = main_data.get("temp_min")
    
    high = int(round(temp_max)) if temp_max is not None else None
    low = int(round(temp_min)) if temp_min is not None else None
    
    if high and low:
        print(f"⚠️  Using observation period temps: High={high}°F, Low={low}°F (not full daily forecast)")
    
    return (high, low)

def get_temperature_color(temp: int) -> Tuple[int, int, int]:
    """Get color based on temperature"""
    if temp >= 86:
        return RED  # Hot - red
    elif temp >= 75:
        return YELLOW  # Warm - orange/yellow (will appear orange-ish)
    elif temp >= 70:
        # Return a special marker for dithering (we'll handle this separately)
        return (255, 254, 253)  # Special marker for blue-green dithering (70-74)
    else:
        return BLUE  # Cold - blue

def get_sunset_time(weather_data: Optional[Dict], timezone: Optional[str] = None) -> Optional[datetime.datetime]:
    """Get sunset time from weather data"""
    if not weather_data:
        return None
    sys_data = weather_data.get("sys", {})
    sunset_timestamp = sys_data.get("sunset")
    if sunset_timestamp:
        if timezone and ZoneInfo:
            try:
                tz = ZoneInfo(timezone)
                return datetime.datetime.fromtimestamp(sunset_timestamp, tz=tz)
            except Exception:
                pass
        return datetime.datetime.fromtimestamp(sunset_timestamp)
    return None

def get_sunrise_time(weather_data: Optional[Dict], timezone: Optional[str] = None) -> Optional[datetime.datetime]:
    """Get sunrise time from weather data"""
    if not weather_data:
        return None
    sys_data = weather_data.get("sys", {})
    sunrise_timestamp = sys_data.get("sunrise")
    if sunrise_timestamp:
        if timezone and ZoneInfo:
            try:
                tz = ZoneInfo(timezone)
                return datetime.datetime.fromtimestamp(sunrise_timestamp, tz=tz)
            except Exception:
                pass
        return datetime.datetime.fromtimestamp(sunrise_timestamp)
    return None

def is_weekend_or_holiday() -> bool:
    """Check if today is a weekend or holiday"""
    now = datetime.datetime.now()
    # Check if weekend (Saturday=5, Sunday=6)
    if now.weekday() >= 5:
        return True
    # TODO: Add holiday checking if needed
    # For now, just check weekends
    return False

def get_day_progress_and_time_left(weather_data: Optional[Dict], timezone: Optional[str] = None) -> Tuple[float, str, Tuple[int, int, int]]:
    """
    Calculate day progress percentage, time remaining, and progress bar color.
    Returns: (progress_percentage, time_left_string, color_tuple)
    - Weekday: 8am to 5pm
    - Weekend/holiday: sunrise to sunset
    Color: green (early), purple/red dithered (mid), red (near end - 2-3 hours left)
    """
    # Use timezone-aware datetime if timezone provided, otherwise use system time
    if timezone and ZoneInfo:
        try:
            tz = ZoneInfo(timezone)
            now = datetime.datetime.now(tz)
        except Exception as e:
            print(f"Warning: Could not use timezone {timezone}: {e}, using system time")
            now = datetime.datetime.now()
    else:
        now = datetime.datetime.now()
    
    is_weekend = is_weekend_or_holiday()
    
    if is_weekend:
        # Weekend/holiday: sunrise to sunset
        sunrise = get_sunrise_time(weather_data, timezone=timezone)
        sunset = get_sunset_time(weather_data, timezone=timezone)
        
        if sunrise and sunset:
            # Ensure sunrise/sunset have same timezone awareness as now
            if now.tzinfo is not None:
                # If now is timezone-aware, ensure sunrise/sunset are too
                if sunrise.tzinfo is None:
                    if timezone and ZoneInfo:
                        try:
                            tz = ZoneInfo(timezone)
                            sunrise = sunrise.replace(tzinfo=tz)
                            sunset = sunset.replace(tzinfo=tz)
                        except Exception:
                            # Fallback: make now timezone-naive for comparison
                            now = now.replace(tzinfo=None)
                today_start = sunrise
                today_end = sunset
            else:
                # If now is timezone-naive, ensure sunrise/sunset are too
                if sunrise.tzinfo is not None:
                    sunrise = sunrise.replace(tzinfo=None)
                    sunset = sunset.replace(tzinfo=None)
                today_start = sunrise
                today_end = sunset
        else:
            # Fallback: use 6am to 8pm if no weather data
            today_start = now.replace(hour=6, minute=0, second=0, microsecond=0)
            today_end = now.replace(hour=20, minute=0, second=0, microsecond=0)
        
        # If before sunrise, show 0% progress
        if now < today_start:
            progress = 0.0
            time_left_seconds = (today_end - today_start).total_seconds()
            hours = int(time_left_seconds // 3600)
            minutes = int((time_left_seconds % 3600) // 60)
            time_left_str = f"{hours}h {minutes}m"
            return progress, time_left_str, (GREEN, GREEN)  # Green when day hasn't started
        
        # If after sunset, show 100% progress
        if now > today_end:
            progress = 1.0
            time_left_str = "0h 0m"
            return progress, time_left_str, (RED, RED)  # Solid red when day is over
    else:
        # Weekday: 8am to 5pm
        today_start = now.replace(hour=8, minute=0, second=0, microsecond=0)
        today_end = now.replace(hour=17, minute=0, second=0, microsecond=0)
        
        # If before 8am, show 0% progress
        if now < today_start:
            progress = 0.0
            time_left_seconds = (today_end - today_start).total_seconds()
            hours = int(time_left_seconds // 3600)
            minutes = int((time_left_seconds % 3600) // 60)
            time_left_str = f"{hours}h {minutes}m"
            return progress, time_left_str, (GREEN, GREEN)  # Green when day hasn't started
        
        # If after 5pm, show 100% progress
        elif now > today_end:
            progress = 1.0
            time_left_str = "0h 0m"
            return progress, time_left_str, (RED, RED)  # Solid red when day is over
    
    # Calculate progress
    total_seconds = (today_end - today_start).total_seconds()
    if total_seconds <= 0:
        progress = 1.0
        time_left_str = "0h 0m"
        return progress, time_left_str, (RED, RED)
    
    elapsed_seconds = (now - today_start).total_seconds()
    progress = min(1.0, max(0.0, elapsed_seconds / total_seconds))
    
    # Calculate time remaining
    time_left = today_end - now
    if time_left.total_seconds() <= 0:
        time_left_str = "0h 0m"
        progress_color = (RED, RED)  # Solid red
    else:
        hours = int(time_left.total_seconds() // 3600)
        minutes = int((time_left.total_seconds() % 3600) // 60)
        time_left_str = f"{hours}h {minutes}m"
        
        # Color logic: green (early), purple/red dithered (mid), red (2-3 hours left)
        hours_left = time_left.total_seconds() / 3600.0
        total_hours = total_seconds / 3600.0
        
        if hours_left <= 3:
            # Near end (2-3 hours left): solid red
            progress_color = (RED, RED)
        elif hours_left <= total_hours * 0.5:
            # Later in day (past 50%): purple/red dithered
            progress_color = (RED, BLUE)  # Dithered purple
        else:
            # Early in day: solid green
            progress_color = (GREEN, GREEN)
    
    return progress, time_left_str, progress_color


# ========== EMOJI/SYMBOL HELPERS ==========
# Using Unicode symbols that work well with standard fonts instead of color emojis
def get_seasonal_symbol() -> str:
    """Get seasonal symbol based on current month (using simple Unicode that works with fonts)"""
    month = datetime.datetime.now().month
    if month == 12:
        return "✦"  # Sparkle for December/Christmas
    elif month in [11, 12, 1, 2]:
        return "*"  # Star for winter (simple ASCII)
    elif month in [3, 4, 5]:
        return "✿"  # Flower for spring
    elif month in [6, 7, 8]:
        return "☀"  # Sun for summer
    else:
        return "•"  # Bullet for fall (simple Unicode)

def get_emoji_symbol(emoji_name: str) -> str:
    """Get Unicode symbol equivalent for common emojis"""
    symbol_map = {
        "calendar": "📅",
        "fire": "⚡",  # Lightning bolt instead of fire
        "clipboard": "☑",  # Checkbox instead of clipboard
        "checkmark": "✓",  # Checkmark symbol
    }
    return symbol_map.get(emoji_name, "")

def render_symbol(symbol: str, size: int = 24, color=BLACK) -> Optional[Image.Image]:
    """Render a Unicode symbol as an image using standard fonts"""
    try:
        # Use bold font for symbols, make them larger for visibility
        symbol_size = max(size, 18)  # Ensure minimum size
        symbol_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", symbol_size)
        
        # Create a temporary image to measure symbol size
        temp_img = Image.new("RGB", (symbol_size * 3, symbol_size * 3), WHITE)
        temp_draw = ImageDraw.Draw(temp_img)
        
        # Get bounding box
        bbox = temp_draw.textbbox((0, 0), symbol, font=symbol_font)
        symbol_width = bbox[2] - bbox[0]
        symbol_height = bbox[3] - bbox[1]
        
        if symbol_width == 0 or symbol_height == 0:
            # Try rendering directly in the text instead
            return None
        
        # Create image for symbol with padding
        symbol_img = Image.new("RGB", (symbol_width + 6, symbol_height + 6), WHITE)
        symbol_draw = ImageDraw.Draw(symbol_img)
        
        # Draw symbol centered
        symbol_draw.text((3, 3), symbol, font=symbol_font, fill=color)
        
        return symbol_img
    except Exception as e:
        # If rendering fails, return None and we'll just skip the symbol
        return None

def render_emoji_text(text: str, size: int = 24) -> Optional[Image.Image]:
    """Render text with emojis as an image"""
    try:
        emoji_font = ImageFont.truetype(EMOJI_FONT_PATH, size)
        # Create image to measure
        temp_img = Image.new("RGBA", (800, size + 10), (255, 255, 255, 0))
        temp_draw = ImageDraw.Draw(temp_img)
        bbox = temp_draw.textbbox((0, 0), text, font=emoji_font)
        width = bbox[2] - bbox[0]
        height = bbox[3] - bbox[1]
        
        # Create final image
        emoji_img = Image.new("RGBA", (width + 4, height + 4), (255, 255, 255, 0))
        emoji_draw = ImageDraw.Draw(emoji_img)
        emoji_draw.text((2, 2), text, font=emoji_font, embedded_color=True)
        
        # Convert to RGB
        rgb_img = Image.new("RGB", emoji_img.size, WHITE)
        rgb_img.paste(emoji_img, mask=emoji_img.split()[3] if emoji_img.mode == "RGBA" else None)
        
        return rgb_img
    except Exception as e:
        print(f"Warning: Could not render emoji text: {e}")
        return None


# ========== PRIORITY & COLOR MAPPING ==========
def get_priority_style(level: str) -> Tuple[Tuple[int, int, int], str]:
    """Get color and label for priority level"""
    level = (level or "normal").lower()
    mapping = {
        "high": (RED, "HIGH"),
        "medium": (BLUE, "MED"),  # Changed from YELLOW to BLUE
        "low": (BLUE, "LOW"),
        "urgent": (RED, "URGENT"),
    }
    return mapping.get(level, (BLUE, "TASK"))  # Default to BLUE instead of BLACK


# ========== WEATHER ICON LOADING ==========
# Weather icons should be placed in the BASE_DIR directory with these filenames:
#   - weather_sunny.png   (for SUNNY conditions)
#   - weather_cloudy.png  (for CLOUDY conditions)
#   - weather_rain.png   (for RAIN conditions)
#   - weather_snow.png   (for SNOW conditions)
# Icons will be automatically resized to 48x48 pixels. If an icon file doesn't exist,
# the condition text will still be displayed without an icon.
def load_weather_icon(condition: str) -> Optional[Image.Image]:
    """Load weather icon image based on condition"""
    if not condition:
        return None
    
    # Map weather conditions to icon filenames
    icon_map = {
        "SUNNY": "weather_sunny.png",
        "CLOUDY": "weather_cloudy.png",
        "RAIN": "weather_rain.png",
        "SNOW": "weather_snow.png",
    }
    
    icon_filename = icon_map.get(condition.upper(), "weather_cloudy.png")
    icon_path = BASE_DIR / icon_filename
    
    if icon_path.exists():
        try:
            icon = Image.open(icon_path)
            # Preserve RGBA if present, otherwise convert to RGB
            if icon.mode == "RGBA":
                # Keep RGBA for transparency
                return icon
            elif icon.mode != "RGB":
                icon = icon.convert("RGB")
            return icon
        except Exception as e:
            print(f"Warning: Could not load weather icon {icon_path}: {e}")
            return None
    else:
        # Icon file doesn't exist yet - return None (placeholder for user to add)
        return None


# ========== QR CODE GENERATION ==========
def make_qr_code(url: str, size_px: int = 120) -> Image.Image:
    """Generate QR code image"""
    if not url or not url.strip():
        return None
    
    try:
        qr = qrcode.QRCode(
            version=None,
            error_correction=qrcode.constants.ERROR_CORRECT_M,
            box_size=3,
            border=1,
        )
        qr.add_data(url.strip())
        qr.make(fit=True)
        img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
        return img.resize((size_px, size_px), Image.Resampling.NEAREST)
    except Exception as e:
        print(f"Warning: Could not generate QR code: {e}")
        return None


# ========== DASHBOARD RENDERING ==========
class DashboardRenderer:
    """Renders the task dashboard"""
    
    def __init__(self, width: int, height: int):
        self.width = width
        self.height = height
        self.fonts = FontManager()
        self.helper = DrawingHelper()
    
    def load_logo(self) -> Optional[Image.Image]:
        """Load logo from common paths and remove any white borders"""
        for logo_path in LOGO_PATHS:
            if logo_path.exists():
                try:
                    logo = Image.open(logo_path)
                    # Convert to RGBA if not already
                    if logo.mode != "RGBA":
                        logo = logo.convert("RGBA")
                    
                    # Remove white/transparent borders by finding content bounds
                    # Get bounding box of non-transparent/non-white pixels
                    bbox = logo.getbbox()
                    if bbox:
                        # Crop to content
                        logo = logo.crop(bbox)
                    
                    # Convert to RGB for final use
                    rgb_logo = Image.new("RGB", logo.size, WHITE)
                    if logo.mode == "RGBA":
                        rgb_logo.paste(logo, mask=logo.split()[3])
                    else:
                        rgb_logo.paste(logo)
                    
                    return rgb_logo
                except Exception as e:
                    print(f"Warning: Could not load logo from {logo_path}: {e}")
        return None
    
    def draw_header(self, draw: ImageDraw.Draw, img: Image.Image, title: str, 
                   qr_img: Optional[Image.Image] = None, logo_img: Optional[Image.Image] = None,
                   timezone: Optional[str] = None):
        """Draw compact header bar with date, title, and optional QR code"""
        # Compact header bar (increased to 95px to accommodate progress bar)
        header_height = 95
        self.helper.rounded_rect(draw, (12, 10, self.width - 12, 10 + header_height), 
                                radius=16, outline=BLACK, width=2, fill=WHITE)
        
        # Logo (left side, if provided)
        logo_size = 50
        logo_x = 24
        logo_y = 10
        if logo_img:
            # Resize logo to fit
            logo_img = logo_img.copy()
            logo_img.thumbnail((logo_size, logo_size), Image.Resampling.LANCZOS)
            # Center vertically in header
            logo_y = int(10 + (header_height - logo_img.size[1]) // 2)
            img.paste(logo_img, (int(logo_x), int(logo_y)))
            logo_x = int(logo_x + logo_img.size[0] + 12)  # Space after logo (ensure int)
        
        # Date and time (left side, after logo) - Blue color, larger font
        # Use timezone if provided, otherwise use system time
        if timezone and ZoneInfo:
            try:
                tz = ZoneInfo(timezone)
                now = datetime.datetime.now(tz)
            except Exception as e:
                print(f"Warning: Could not use timezone {timezone}: {e}, using system time")
                now = datetime.datetime.now()
        else:
            now = datetime.datetime.now()
        date_str = now.strftime("%a %b %d, %Y").upper()
        time_str = now.strftime("%I:%M %p").upper()  # 12-hour format with AM/PM
        
        # Use header font for date (24px)
        date_font = self.fonts.get("header")  # Use header font for larger date
        # Use small font for time (18px)
        time_font = self.fonts.get("small")
        
        # Draw date
        date_y = 32  # Slightly higher to make room for time below
        draw.text((logo_x, date_y), date_str, font=date_font, fill=BLUE)
        
        # Draw time below date
        time_y = date_y + int(date_font.size) + 4  # 4px spacing between date and time
        draw.text((logo_x, time_y), time_str, font=time_font, fill=BLUE)
        
        # Title (center) - Red color, with more spacing from date
        title_text = title.upper() if title else "TODAY"
        tw = self.helper.text_width(draw, title_text, self.fonts.get("title"))
        # Move title more to the right to give more space
        title_x = int((self.width - tw) // 2)
        # If date is too close, push title further right
        date_width = self.helper.text_width(draw, date_str, date_font)
        min_title_x = int(logo_x + date_width + 40)  # At least 40px gap (ensure int)
        if title_x < min_title_x:
            title_x = min_title_x
        draw.text((title_x, 22), title_text, 
                 font=self.fonts.get("title"), fill=RED)
        
        # ========== DAY PROGRESS BAR ==========
        # Fetch weather data (will be reused for weather display)
        weather_data = get_weather_data()
        day_progress, time_left, progress_color = get_day_progress_and_time_left(weather_data, timezone=timezone)
        
        # Progress bar below "TODAY" - centered with "TODAY"
        progress_bar_y = 22 + 40  # Below title text
        progress_bar_height = 6
        progress_bar_width = int(tw)  # Same width as "TODAY" text (convert float to int)
        # Center the progress bar with "TODAY" (which is centered at title_x + tw/2)
        progress_bar_x = int(title_x)  # Already aligned since both have same width and start at title_x (convert float to int)
        
        # Draw progress bar background
        draw.rounded_rectangle(
            (progress_bar_x, progress_bar_y, progress_bar_x + progress_bar_width, progress_bar_y + progress_bar_height),
            radius=2, outline=BLACK, width=1, fill=WHITE
        )
        
        # Draw progress bar fill with appropriate color
        progress_fill_width = int(progress_bar_width * day_progress)
        if progress_fill_width > 2:
            color1, color2 = progress_color
            if color1 == color2:
                # Solid color (green or red)
                draw.rounded_rectangle(
                    (progress_bar_x + 1, progress_bar_y + 1, progress_bar_x + progress_fill_width - 1, progress_bar_y + progress_bar_height - 1),
                    radius=1, fill=color1
                )
            else:
                # Dithered color (purple/red - red + blue)
                self.helper.draw_dithered_progress_bar(
                    draw, img, int(progress_bar_x + 1), int(progress_bar_y + 1),
                    int(progress_fill_width - 2), int(progress_bar_height - 2), int(progress_fill_width - 2),
                    color1, color2
                )
        
        # Progress text (percentage and time left) - centered with progress bar
        progress_percent = int(day_progress * 100)
        progress_text = f"{progress_percent}% · {time_left}"
        progress_text_font = self.fonts.get("tiny")
        progress_text_width = int(self.helper.text_width(draw, progress_text, progress_text_font))
        # Center the text with the progress bar (which is centered with "TODAY")
        progress_text_x = progress_bar_x + (progress_bar_width - progress_text_width) // 2
        progress_text_y = progress_bar_y + progress_bar_height + 4
        draw.text((progress_text_x, progress_text_y), progress_text,
                 font=progress_text_font, fill=BLACK)
        
        # ========== WEATHER DISPLAY - COMPLETELY REWRITTEN ==========
        # THIS IS THE NEW WEATHER CODE - IF YOU SEE YELLOW, THIS ISN'T RUNNING!
        print("=" * 50)
        print("NEW WEATHER CODE IS EXECUTING!")
        print("=" * 50)
        # Calculate weather position based on title_x to ensure proper spacing from "TODAY"
        # This uses title_x which may shift with date size, but ensures no overlap with "TODAY"
        weather_x_start = int(title_x + tw + 5)  # Position after "TODAY" with 5px spacing (moved left)
        
        if weather_data:
            current_temp = get_temperature(weather_data)
            temp_high, temp_low = get_high_low_temps(weather_data)
            weather_condition = get_weather_condition(weather_data)
            
            # Calculate left edge of QR code (if it exists) - needed for positioning
            if qr_img:
                qr_size = 60
                qr_x = self.width - 2 - qr_size  # Moved QR code even further left to give maximum room for condition
            else:
                # If no QR code, use right edge of screen
                qr_x = self.width - 2
            
            # Calculate where CLOUDY should be positioned (before we position high/low)
            small_font = self.fonts.get("small")  # Use small font, independent of date_font
            if weather_condition:
                condition_width = int(self.helper.text_width(draw, weather_condition, small_font))
                # Position condition text near QR code (with some spacing)
                condition_x_pos = qr_x - condition_width - 25  # 25px spacing before QR (increased from 15px)
            else:
                condition_x_pos = qr_x
            
            # Draw current temperature with NEW COLOR LOGIC
            if current_temp is not None:
                temp_str = f"{current_temp}°"
                title_font = self.fonts.get("title")
                temp_text_width = int(self.helper.text_width(draw, temp_str, title_font))
                
                # NEW TEMPERATURE COLOR RULES:
                # Below 70°F = BLUE
                # 70-74°F = DITHERED BLUE-GREEN
                # 75-85°F = ORANGE (dithered red-yellow, 75% red, 25% yellow)
                # 86+°F = RED
                
                current_temp_int = int(current_temp)
                print(f"=== WEATHER DEBUG: Current temp = {current_temp_int}°F ===")
                
                # Restore original position (y=22, same as "TODAY" title)
                # Header height increased to 75px (y=10 to y=85) to prevent clipping
                temp_y = 22
                
                if current_temp_int < 70:
                    # COLD - Use BLUE
                    print(f"  -> Using BLUE color (temp < 70)")
                    draw.text((weather_x_start, temp_y), temp_str, font=title_font, fill=BLUE)
                elif current_temp_int >= 70 and current_temp_int <= 74:
                    # COOL-MODERATE - Use dithered blue-green
                    print(f"  -> Using DITHERED blue-green (70-74 range)")
                    self.helper.draw_dithered_text(draw, img, weather_x_start, temp_y, temp_str,
                                                  title_font, BLUE, GREEN)
                elif current_temp_int >= 75 and current_temp_int <= 85:
                    # WARM - Use ORANGE (dithered red-yellow, more red)
                    print(f"  -> Using ORANGE color (75-85 range, dithered red-yellow)")
                    self.helper.draw_orange_text(draw, img, weather_x_start, temp_y, temp_str, title_font)
                else:
                    # HOT - Use RED
                    print(f"  -> Using RED color (temp >= 86)")
                    draw.text((weather_x_start, temp_y), temp_str, font=title_font, fill=RED)
                
                # Calculate where current temp ends
                current_temp_right_edge = weather_x_start + temp_text_width
                
                # Center high/low temps between current temp end and CLOUDY start
                # Calculate the center point, then subtract half the width of high/low to center them
                center_point = (current_temp_right_edge + condition_x_pos) // 2
                
                # Calculate width of high/low temps to center them properly
                if temp_high is not None and temp_low is not None:
                    w1 = int(self.helper.text_width(draw, f"H:{temp_high}°", small_font))
                    w2 = int(self.helper.text_width(draw, f"L:{temp_low}°", small_font))
                    max_w = max(w1, w2)
                elif temp_high is not None:
                    max_w = int(self.helper.text_width(draw, f"H:{temp_high}°", small_font))
                elif temp_low is not None:
                    max_w = int(self.helper.text_width(draw, f"L:{temp_low}°", small_font))
                else:
                    max_w = 0
                
                # Position high/low at center, accounting for their width
                high_low_x_pos = center_point - (max_w // 2)
            else:
                high_low_x_pos = weather_x_start
            
            # Draw high and low temperatures with same color logic
            # Align with current temp (y=22)
            high_low_y_pos = 22  # Aligned with current temp
            if not weather_data or not current_temp:
                small_font = self.fonts.get("small")  # Use small font, independent of date_font
            
            if temp_high is not None:
                high_str = f"H:{temp_high}°"
                high_temp_int = int(temp_high)
                print(f"  High temp = {high_temp_int}°F")
                
                if high_temp_int < 70:
                    draw.text((high_low_x_pos, high_low_y_pos), high_str, font=small_font, fill=BLUE)
                elif high_temp_int >= 70 and high_temp_int <= 74:
                    self.helper.draw_dithered_text(draw, img, high_low_x_pos, high_low_y_pos, high_str,
                                                  small_font, BLUE, GREEN)
                elif high_temp_int >= 75 and high_temp_int <= 85:
                    self.helper.draw_orange_text(draw, img, high_low_x_pos, high_low_y_pos, high_str, small_font)
                else:
                    draw.text((high_low_x_pos, high_low_y_pos), high_str, font=small_font, fill=RED)
                
                high_low_y_pos += int(small_font.size) + 4  # Spacing for Low
            
            if temp_low is not None:
                low_str = f"L:{temp_low}°"
                low_temp_int = int(temp_low)
                print(f"  Low temp = {low_temp_int}°F")
                
                if low_temp_int < 70:
                    draw.text((high_low_x_pos, high_low_y_pos), low_str, font=small_font, fill=BLUE)
                elif low_temp_int >= 70 and low_temp_int <= 74:
                    self.helper.draw_dithered_text(draw, img, high_low_x_pos, high_low_y_pos, low_str,
                                                  small_font, BLUE, GREEN)
                elif low_temp_int >= 75 and low_temp_int <= 85:
                    self.helper.draw_orange_text(draw, img, high_low_x_pos, high_low_y_pos, low_str, small_font)
                else:
                    draw.text((high_low_x_pos, high_low_y_pos), low_str, font=small_font, fill=RED)
            
            # Draw weather condition text
            if weather_condition:
                
                # Align condition text to top of header border
                condition_y_pos = 20
                
                # Draw condition text at top of header
                draw.text((condition_x_pos, condition_y_pos), weather_condition, 
                         font=small_font, fill=BLACK)
                
                # Load and draw weather icon directly BELOW the condition text
                weather_icon = load_weather_icon(weather_condition)
                icon_size = 60  # Size for weather icon (25% bigger than 48px)
                
                if weather_icon:
                    # Resize icon if needed
                    weather_icon = weather_icon.copy()
                    weather_icon.thumbnail((icon_size, icon_size), Image.Resampling.LANCZOS)
                    
                    # Create mask to remove white background if no alpha channel
                    if weather_icon.mode == "RGBA":
                        # Use alpha channel as mask
                        mask = weather_icon.split()[3]
                        # Convert to RGB for pasting
                        weather_icon_rgb = Image.new("RGB", weather_icon.size, WHITE)
                        weather_icon_rgb.paste(weather_icon, mask=mask)
                        weather_icon = weather_icon_rgb
                    else:
                        # Create mask by treating white/near-white pixels as transparent
                        mask = weather_icon.convert("L")
                        # Invert: white becomes transparent (0), non-white becomes opaque (255)
                        mask_data = mask.load()
                        for y in range(mask.size[1]):
                            for x in range(mask.size[0]):
                                # If pixel is white or near-white (threshold 240), make it transparent
                                if mask_data[x, y] > 240:
                                    mask_data[x, y] = 0
                                else:
                                    mask_data[x, y] = 255
                        mask = mask
                    
                    # Position icon directly below condition text, centered horizontally
                    icon_x = condition_x_pos + (int(self.helper.text_width(draw, weather_condition, small_font)) - weather_icon.size[0]) // 2
                    icon_y = condition_y_pos + int(small_font.size) - 8  # Moved down slightly from previous position
                    img.paste(weather_icon, (icon_x, icon_y), mask=mask)
        
        # QR code (small, top-right corner if provided)
        if qr_img:
            qr_size = 60
            qr_x = self.width - 15 - qr_size  # Moved slightly left to match weather section
            qr_y = 15
            # Resize QR if needed
            if qr_img.size[0] != qr_size:
                qr_img = qr_img.resize((qr_size, qr_size), Image.Resampling.NEAREST)
            img.paste(qr_img, (qr_x, qr_y))
            # Removed "QR" text label - QR code is self-explanatory
    
    def draw_card(self, draw: ImageDraw.Draw, img: Image.Image, x1: int, y1: int, x2: int, y2: int, 
                  title: str, title_color=BLACK):
        """Draw a card container with colored title"""
        self.helper.rounded_rect(draw, (x1, y1, x2, y2), radius=18, 
                                outline=BLACK, width=3, fill=WHITE)
        
        # Clip title if too long
        max_title_width = (x2 - x1) - 36  # Leave padding
        clipped_title = self.helper.clip_text(draw, title, 
                                             self.fonts.get("header"), max_title_width)
        draw.text((x1 + 18, y1 + 16), clipped_title, font=self.fonts.get("header"), fill=title_color)
    
    def draw_priority_tasks(self, draw: ImageDraw.Draw, tasks: List[Task], 
                           done_ids: Set[str], x: int, y: int, max_x: int, max_y: int):
        """Draw priority tasks list with better text wrapping"""
        base_lane_height = 44
        spacing = 6
        
        for task in tasks[:6]:  # Limit to 6 tasks to ensure they fit
            if not task.text:
                continue
            
            # Check if we have space
            if y + base_lane_height > max_y - 10:
                break
            
            # Calculate chip width first (without drawing) to get accurate text width
            color, label = get_priority_style(task.level)
            chip_font = self.fonts.get("chip")
            # Calculate chip width: text width + padding (6px on each side = 12px total)
            chip_text_width = self.helper.text_width(draw, label, chip_font)
            chip_w = int(chip_text_width) + 12  # 6px padding on each side
            
            # Calculate text position - first line starts after chip, subsequent lines wrap under chip
            # Move chip closer to checkbox
            chip_x = x + 30  # Reduced from 36 to 30
            
            # First line of text starts after chip to avoid overlap
            # Subsequent lines will naturally wrap and can use space under chip
            text_x_first_line = chip_x + chip_w + 8  # First line starts after chip
            text_x_wrapped = x + 36  # Wrapped lines can start earlier (under chip area)
            
            # Calculate max width for wrapping - use first line width to ensure no overflow
            # First line has less space (starts after chip), so use that for wrapping to be safe
            # This ensures the first line fits, and subsequent lines will also fit since they have more space
            first_line_max_w = max_x - text_x_first_line - 12
            max_text_w = first_line_max_w
            
            # Calculate available vertical space for this task
            available_height = max_y - y - 10
            # Calculate maximum lines that can fit (18px per line + 20px padding)
            max_possible_lines = max(1, (available_height - 20) // 18)
            
            # Wrap text to fit available width - allow as many lines as needed
            text_lines = self.helper.wrap_text(draw, task.text, 
                                              self.fonts.get("body"), max_text_w, 
                                              max_lines=max_possible_lines)
            
            # Calculate box height based on actual number of text lines
            # Each line is 18px tall, plus 20px total padding (14px top + 6px bottom)
            line_height = 18
            text_height = len(text_lines) * line_height
            lane_height = max(base_lane_height, text_height + 20)
            
            # Ensure we don't exceed available vertical space
            if y + lane_height > max_y - 10:
                # Recalculate with stricter limit
                max_fit_lines = max(1, (available_height - 20) // line_height)
                if len(text_lines) > max_fit_lines:
                    # Re-wrap with the limited number of lines
                    text_lines = self.helper.wrap_text(draw, task.text, 
                                                      self.fonts.get("body"), max_text_w, 
                                                      max_lines=max_fit_lines)
                    # Recalculate height
                    text_height = len(text_lines) * line_height
                    lane_height = max(base_lane_height, text_height + 20)
            
            # Draw task lane background (height adapts to text content)
            self.helper.rounded_rect(draw, (x, y, max_x, y + lane_height), 
                                    radius=12, outline=BLACK, width=2, fill=WHITE)
            
            # Checkbox
            checkbox_x = x + 12
            checkbox_y = y + 14
            self.helper.checkbox(draw, checkbox_x, checkbox_y, size=16)
            if task.id in done_ids:
                self.helper.checkmark(draw, checkbox_x, checkbox_y, size=16, color=GREEN)
            
            # Priority chip (drawn AFTER background so it's visible)
            chip_y = y + 12
            self.helper.chip(draw, chip_x, chip_y, label, color, chip_font)
            
            # Draw text lines (black text, left-aligned)
            # First line starts after chip to avoid overlap, subsequent lines wrap under chip
            for i, line in enumerate(text_lines):
                if i == 0:
                    # First line starts after chip to avoid overlap
                    first_line_x = chip_x + chip_w + 8
                    # Calculate max width for first line (from first_line_x to right edge minus padding)
                    first_line_max_w = max_x - first_line_x - 12
                    # Clip line to ensure it fits within box
                    clipped_line = self.helper.clip_text(draw, line, self.fonts.get("body"), first_line_max_w)
                    draw.text((first_line_x, y + 14 + (i * line_height)), clipped_line, 
                             font=self.fonts.get("body"), fill=BLACK)
                else:
                    # Subsequent lines can start earlier (under chip area) for better space usage
                    # Calculate max width for wrapped lines (from text_x_wrapped to right edge minus padding)
                    wrapped_line_max_w = max_x - text_x_wrapped - 12
                    # Clip line to ensure it fits within box
                    clipped_line = self.helper.clip_text(draw, line, self.fonts.get("body"), wrapped_line_max_w)
                    draw.text((text_x_wrapped, y + 14 + (i * line_height)), clipped_line, 
                             font=self.fonts.get("body"), fill=BLACK)
            
            y += lane_height + spacing
        
        return y
    
    def draw_done_today(self, draw: ImageDraw.Draw, done_items: List[str], 
                       x: int, y: int, max_x: int, max_y: int):
        """Draw completed tasks section with better text space"""
        if not done_items:
            draw.text((x, y), "Nothing checked off yet.", 
                     font=self.fonts.get("small"), fill=BLUE)
            return
        
        line_height = 24
        max_text_width = max_x - 16 - x - 24
        
        for task_text in done_items[:4]:  # Limit for small section
            if not task_text:
                continue
            
            # Check if we have space
            if y + line_height > max_y - 10:
                break
            
            # Checkbox with checkmark
            checkbox_x = x
            checkbox_y = y + 4
            self.helper.checkbox(draw, checkbox_x, checkbox_y, size=14)
            self.helper.checkmark(draw, checkbox_x, checkbox_y, size=14, color=GREEN)
            
            # Task text (green, can wrap)
            text_x = x + 22
            text_lines = self.helper.wrap_text(draw, task_text, 
                                              self.fonts.get("small"), max_text_width, max_lines=2)
            for i, line in enumerate(text_lines):
                draw.text((text_x, y + (i * 18)), line, 
                         font=self.fonts.get("small"), fill=GREEN)
            
            y += max(line_height, len(text_lines) * 18 + 4)
    
    def draw_forecast(self, draw: ImageDraw.Draw, img: Image.Image, weather_data: Optional[Dict],
                     x: int, y: int, max_x: int, max_y: int):
        """Draw 7-day weather forecast"""
        if not weather_data:
            draw.text((x, y), "No weather data", font=self.fonts.get("small"), fill=BLUE)
            return
        
        forecast = weather_data.get("forecast", {})
        forecast_list = forecast.get("list", [])
        
        if not forecast_list:
            draw.text((x, y), "No forecast data", font=self.fonts.get("small"), fill=BLUE)
            return
        
        # Group forecasts by day
        daily_forecasts = {}
        for item in forecast_list:
            dt = item.get("dt")
            if not dt:
                continue
            
            forecast_date = datetime.datetime.fromtimestamp(dt).date()
            date_str = forecast_date.strftime("%Y-%m-%d")
            
            main = item.get("main", {})
            temp_max = main.get("temp_max")
            temp_min = main.get("temp_min")
            weather = item.get("weather", [{}])[0]
            condition = weather.get("main", "")
            icon = weather.get("icon", "")
            
            if date_str not in daily_forecasts:
                daily_forecasts[date_str] = {
                    "date": forecast_date,
                    "temp_max": [],
                    "temp_min": [],
                    "conditions": [],
                    "icons": []
                }
            
            if temp_max is not None:
                daily_forecasts[date_str]["temp_max"].append(temp_max)
            if temp_min is not None:
                daily_forecasts[date_str]["temp_min"].append(temp_min)
            if condition:
                daily_forecasts[date_str]["conditions"].append(condition)
            if icon:
                daily_forecasts[date_str]["icons"].append(icon)
        
        # Draw forecast days (up to 7)
        line_height = 38
        current_y = y
        today = datetime.datetime.now().date()
        
        for i, date_str in enumerate(sorted(daily_forecasts.keys())[:7]):
            if current_y + line_height > max_y - 10:
                break
            
            day_data = daily_forecasts[date_str]
            forecast_date = day_data["date"]
            
            # Calculate high/low
            high = int(round(max(day_data["temp_max"]))) if day_data["temp_max"] else None
            low = int(round(min(day_data["temp_min"]))) if day_data["temp_min"] else None
            
            # Get most common condition/icon
            condition = max(set(day_data["conditions"]), key=day_data["conditions"].count) if day_data["conditions"] else ""
            icon = max(set(day_data["icons"]), key=day_data["icons"].count) if day_data["icons"] else ""
            
            # Day name
            if forecast_date == today:
                day_name = "Today"
            elif forecast_date == today + datetime.timedelta(days=1):
                day_name = "Tomorrow"
            else:
                day_name = forecast_date.strftime("%a")  # Short day name
            
            # Draw day name (left)
            draw.text((x, current_y + 8), day_name, font=self.fonts.get("small"), fill=BLACK)
            
            # Calculate temperature text width first (needed for spacing calculations)
            temp_x = max_x - 20  # Moved closer to right edge (was 60)
            temp_text = ""
            text_width = 0
            if high is not None and low is not None:
                temp_text = f"{high}°/{low}°"
                # Measure text to right-align
                bbox = draw.textbbox((0, 0), temp_text, font=self.fonts.get("small"))
                text_width = bbox[2] - bbox[0]
            
            # Draw weather icon/condition (moved further right)
            icon_x = x + 120  # Increased from 70 to give more space
            weather_icon = self.get_weather_icon_emoji(icon or condition)
            
            # Calculate available width for condition text (between icon and temperatures)
            condition_start_x = icon_x + 30 if weather_icon else icon_x
            available_width = temp_x - text_width - condition_start_x - 10 if text_width > 0 else max_x - condition_start_x - 20
            
            if weather_icon:
                # Try to draw emoji if emoji font available
                try:
                    emoji_font = ImageFont.truetype(EMOJI_FONT_PATH, 20)
                    draw.text((icon_x, current_y + 6), weather_icon, font=emoji_font, fill=BLACK)
                    # Show full condition text next to icon
                    if condition:
                        condition_text = self.helper.clip_text(draw, condition, self.fonts.get("small"), available_width)
                        draw.text((condition_start_x, current_y + 8), condition_text, 
                                 font=self.fonts.get("small"), fill=BLUE)
                except:
                    # Fallback to text (show full condition, clipped if needed)
                    condition_text = self.helper.clip_text(draw, condition if condition else "---", self.fonts.get("small"), available_width)
                    draw.text((icon_x, current_y + 8), condition_text, 
                             font=self.fonts.get("small"), fill=BLUE)
            else:
                # No icon, show full condition text (clipped if needed)
                condition_text = self.helper.clip_text(draw, condition if condition else "---", self.fonts.get("small"), available_width)
                draw.text((icon_x, current_y + 8), condition_text, 
                         font=self.fonts.get("small"), fill=BLUE)
            
            # Draw temperatures (right-aligned)
            if text_width > 0:
                draw.text((temp_x - text_width, current_y + 8), temp_text, 
                         font=self.fonts.get("small"), fill=BLACK)
            
            current_y += line_height
    
    def get_weather_icon_emoji(self, icon_or_condition: str) -> Optional[str]:
        """Get emoji for weather icon/condition"""
        if not icon_or_condition:
            return None
        
        # OpenWeatherMap icon codes
        if '01d' in icon_or_condition or '01n' in icon_or_condition:
            return '☀'
        if '02d' in icon_or_condition or '02n' in icon_or_condition:
            return '⛅'
        if '03' in icon_or_condition or '04' in icon_or_condition:
            return '☁'
        if '09' in icon_or_condition or '10' in icon_or_condition:
            return '🌧'
        if '11' in icon_or_condition:
            return '⛈'
        if '13' in icon_or_condition:
            return '❄'
        if '50' in icon_or_condition:
            return '🌫'
        
        # Condition text fallback
        condition = icon_or_condition.lower()
        if 'clear' in condition or 'sun' in condition:
            return '☀'
        if 'cloud' in condition:
            return '☁'
        if 'rain' in condition:
            return '🌧'
        if 'storm' in condition or 'thunder' in condition:
            return '⛈'
        if 'snow' in condition:
            return '❄'
        if 'mist' in condition or 'fog' in condition:
            return '🌫'
        
        return '🌤'
    
    def render_background_mode(self, timezone: Optional[str] = None) -> Image.Image:
        """Render background image mode with time overlay"""
        import os
        
        # Get background images directory
        bg_dir = BASE_DIR / "background_images"
        bg_dir.mkdir(exist_ok=True)
        
        # Get list of image files
        image_extensions = {'.jpg', '.jpeg', '.png', '.bmp', '.gif'}
        image_files = [f for f in os.listdir(bg_dir) if Path(f).suffix.lower() in image_extensions]
        
        if not image_files:
            # No background images, show default with time
            img = Image.new("RGB", (self.width, self.height), BLACK)
            draw = ImageDraw.Draw(img)
            self.draw_time_overlay(draw, img, timezone)
            return img
        
        # Check config for image mode (static or random)
        config = safe_load_json(CONFIG_JSON, {})
        dashboard_config = config.get("dashboard", {})
        bg_config = dashboard_config.get("background", {})
        image_mode = bg_config.get("mode", "random")
        static_image = bg_config.get("static_image")
        
        # Select image based on mode
        if image_mode == "static" and static_image:
            # Use static image if specified and exists
            if static_image in image_files:
                selected_image_file = static_image
            else:
                # Fallback to first image if static image doesn't exist
                selected_image_file = sorted(image_files)[0]
        else:
            # Random mode: Select image based on current 5-minute interval (rotates every 5 minutes)
            current_time = datetime.datetime.now()
            if timezone and ZoneInfo:
                try:
                    tz = ZoneInfo(timezone)
                    current_time = datetime.datetime.now(tz)
                except:
                    pass
            
            # Calculate which image to show (changes every 5 minutes)
            minutes_since_midnight = current_time.hour * 60 + current_time.minute
            image_index = (minutes_since_midnight // 5) % len(image_files)
            selected_image_file = sorted(image_files)[image_index]
        
        # Load and resize background image
        try:
            bg_path = bg_dir / selected_image_file
            bg_img = Image.open(bg_path)
            
            # Handle EXIF orientation if present (fixes images taken with phone cameras)
            # Use ImageOps.exif_transpose to automatically handle all EXIF orientations correctly
            try:
                from PIL import ImageOps
                bg_img = ImageOps.exif_transpose(bg_img)
            except Exception as e:
                print(f"EXIF orientation handling failed: {e}")
                # If exif_transpose fails, continue without rotation - image will display as-is
                pass
            
            # Convert to RGB if needed
            if bg_img.mode != "RGB":
                bg_img = bg_img.convert("RGB")
            
            # DO NOT force rotate portrait images - let them display naturally
            # Just resize and crop to fit the landscape display
            
            # Resize to fill display (maintain aspect ratio, crop to eliminate borders)
            # Calculate scaling to fill entire display area (landscape: 800x480)
            scale_w = self.width / bg_img.width
            scale_h = self.height / bg_img.height
            scale = max(scale_w, scale_h)  # Use larger scale to fill entire display
            
            new_width = int(bg_img.width * scale)
            new_height = int(bg_img.height * scale)
            
            # Resize image (will be larger than display in one dimension)
            bg_img = bg_img.resize((new_width, new_height), Image.Resampling.LANCZOS)
            
            # Crop to exact display dimensions (centered crop)
            left = (new_width - self.width) // 2
            top = (new_height - self.height) // 2
            right = left + self.width
            bottom = top + self.height
            
            # Crop and create final image (no borders)
            img = bg_img.crop((left, top, right, bottom))
            
            # Draw time overlay
            draw = ImageDraw.Draw(img)
            self.draw_time_overlay(draw, img, timezone)
            
            return img
        except Exception as e:
            print(f"Error loading background image {selected_image_file}: {e}")
            # Fallback to black background with time
            img = Image.new("RGB", (self.width, self.height), BLACK)
            draw = ImageDraw.Draw(img)
            self.draw_time_overlay(draw, img, timezone)
            return img
    
    def draw_time_overlay(self, draw: ImageDraw.Draw, img: Image.Image, timezone: Optional[str] = None):
        """Draw large time overlay on background image with good visibility"""
        # Get current time
        if timezone and ZoneInfo:
            try:
                tz = ZoneInfo(timezone)
                now = datetime.datetime.now(tz)
            except:
                now = datetime.datetime.now()
        else:
            now = datetime.datetime.now()
        
        # Format time
        time_str = now.strftime("%I:%M %p")  # 12-hour format with AM/PM
        date_str = now.strftime("%A, %B %d")  # Day, Month Day
        
        # Use large font for time
        try:
            bold_font_path = self.fonts.font_paths.get("bold")
            if bold_font_path:
                time_font = ImageFont.truetype(bold_font_path, 120)
                date_font = ImageFont.truetype(bold_font_path, 48)
            else:
                raise Exception("Bold font not found")
        except:
            # Fallback to default fonts
            try:
                time_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 120)
                date_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 48)
            except:
                time_font = ImageFont.load_default()
                date_font = ImageFont.load_default()
        
        # Calculate text positions (bottom-right corner with padding)
        padding = 30
        time_bbox = draw.textbbox((0, 0), time_str, font=time_font)
        time_width = time_bbox[2] - time_bbox[0]
        time_height = time_bbox[3] - time_bbox[1]
        
        date_bbox = draw.textbbox((0, 0), date_str, font=date_font)
        date_width = date_bbox[2] - date_bbox[0]
        date_height = date_bbox[3] - date_bbox[1]
        
        # Position at bottom-right with spacing between time and date
        spacing = 25  # Space between time and date
        time_x = self.width - time_width - padding
        time_y = self.height - time_height - date_height - padding - spacing
        
        date_x = self.width - date_width - padding
        date_y = self.height - date_height - padding
        
        # Draw text with outline/shadow for visibility
        # Draw multiple times with slight offsets to create outline effect
        outline_color = BLACK
        text_color = WHITE
        
        # Draw outline/shadow (8 directions) - thicker for better visibility
        for dx, dy in [(-3,-3), (-3,0), (-3,3), (0,-3), (0,3), (3,-3), (3,0), (3,3)]:
            draw.text((time_x + dx, time_y + dy), time_str, font=time_font, fill=outline_color)
            draw.text((date_x + dx, date_y + dy), date_str, font=date_font, fill=outline_color)
        
        # Draw main text
        draw.text((time_x, time_y), time_str, font=time_font, fill=text_color)
        draw.text((date_x, date_y), date_str, font=date_font, fill=text_color)
    
    def draw_notes(self, draw: ImageDraw.Draw, notes: str, x: int, y: int, max_x: int):
        """Draw notes section with better text wrapping"""
        if not notes or not notes.strip():
            draw.text((x, y), "No notes.", font=self.fonts.get("small"), fill=BLUE)
            return
        
        max_width = max_x - 16 - x
        lines = self.helper.wrap_text(draw, notes.strip(), 
                                      self.fonts.get("small"), max_width, max_lines=5)
        
        line_height = 22
        for line in lines:
            draw.text((x, y), line, font=self.fonts.get("small"), fill=BLUE)
            y += line_height
    
    def get_system_stats(self) -> Dict:
        """Get Raspberry Pi system statistics"""
        stats = {}
        
        # CPU usage - try reading from /proc/stat
        try:
            with open('/proc/stat', 'r') as f:
                line = f.readline()
                if line.startswith('cpu '):
                    parts = line.split()
                    total = sum(int(x) for x in parts[1:])
                    idle = int(parts[4])
                    if total > 0:
                        stats['cpu'] = round((1 - idle / total) * 100, 1)
        except:
            stats['cpu'] = 0.0
        
        # Memory usage
        try:
            with open('/proc/meminfo', 'r') as f:
                meminfo = f.read()
                mem_total = int([line for line in meminfo.split('\n') if 'MemTotal' in line][0].split()[1])
                mem_available = int([line for line in meminfo.split('\n') if 'MemAvailable' in line][0].split()[1])
                mem_used = mem_total - mem_available
                stats['memory_percent'] = round((mem_used / mem_total) * 100, 1)
                stats['memory_used_gb'] = round(mem_used / 1024 / 1024, 1)
                stats['memory_total_gb'] = round(mem_total / 1024 / 1024, 1)
        except:
            stats['memory_percent'] = 0.0
            stats['memory_used_gb'] = 0.0
            stats['memory_total_gb'] = 0.0
        
        # Disk usage
        try:
            statvfs = os.statvfs('/')
            total_bytes = statvfs.f_frsize * statvfs.f_blocks
            free_bytes = statvfs.f_frsize * statvfs.f_bavail
            used_bytes = total_bytes - free_bytes
            stats['disk_percent'] = round((used_bytes / total_bytes) * 100, 1)
            stats['disk_used_gb'] = round(used_bytes / 1024 / 1024 / 1024, 1)
            stats['disk_total_gb'] = round(total_bytes / 1024 / 1024 / 1024, 1)
        except:
            stats['disk_percent'] = 0.0
            stats['disk_used_gb'] = 0.0
            stats['disk_total_gb'] = 0.0
        
        # Uptime
        try:
            with open('/proc/uptime', 'r') as f:
                uptime_seconds = float(f.read().split()[0])
                days = int(uptime_seconds // 86400)
                hours = int((uptime_seconds % 86400) // 3600)
                minutes = int((uptime_seconds % 3600) // 60)
                if days > 0:
                    stats['uptime'] = f"{days}d {hours}h"
                elif hours > 0:
                    stats['uptime'] = f"{hours}h {minutes}m"
                else:
                    stats['uptime'] = f"{minutes}m"
        except:
            stats['uptime'] = "N/A"
        
        # Temperature (Raspberry Pi specific)
        try:
            with open('/sys/class/thermal/thermal_zone0/temp', 'r') as f:
                temp_millidegrees = int(f.read().strip())
                temp_celsius = temp_millidegrees / 1000.0
                temp_fahrenheit = (temp_celsius * 9/5) + 32
                stats['temp_c'] = round(temp_celsius, 1)
                stats['temp_f'] = round(temp_fahrenheit, 1)
        except:
            stats['temp_c'] = 0.0
            stats['temp_f'] = 0.0
        
        # Network - get IP address
        try:
            result = subprocess.run(['hostname', '-I'], capture_output=True, text=True, timeout=1)
            if result.returncode == 0:
                ip = result.stdout.strip().split()[0] if result.stdout.strip() else "N/A"
                stats['ip'] = ip
            else:
                stats['ip'] = "N/A"
        except:
            stats['ip'] = "N/A"
        
        return stats
    
    def draw_system_stats(self, draw: ImageDraw.Draw, img: Image.Image, 
                         x: int, y: int, max_x: int, max_y: int):
        """Draw Raspberry Pi system monitoring stats"""
        stats = self.get_system_stats()
        
        line_height = 28
        spacing = 6
        current_y = y
        
        # Helper to draw a stat line with label and value
        def draw_stat_line(label: str, value: str, color=BLACK, show_bar=False, bar_percent=None):
            nonlocal current_y
            if current_y + line_height > max_y - 10:
                return
            
            # Label (left-aligned)
            draw.text((x, current_y), label, font=self.fonts.get("small"), fill=BLACK)
            
            # Value (right-aligned)
            value_width = self.helper.text_width(draw, value, self.fonts.get("small"))
            value_x = max_x - value_width
            draw.text((value_x, current_y), value, font=self.fonts.get("small"), fill=color)
            
            # Optional progress bar
            if show_bar and bar_percent is not None:
                bar_y = current_y + 18
                bar_width = max_x - x
                bar_height = 4
                bar_fill_width = int(bar_width * (bar_percent / 100))
                
                # Bar background
                draw.rounded_rectangle(
                    (x, bar_y, x + bar_width, bar_y + bar_height),
                    radius=1, outline=BLACK, width=1, fill=WHITE
                )
                
                # Bar fill with color based on percentage
                if bar_percent < 50:
                    bar_color = GREEN
                elif bar_percent < 80:
                    bar_color = BLUE
                else:
                    bar_color = RED
                
                if bar_fill_width > 2:
                    draw.rounded_rectangle(
                        (x + 1, bar_y + 1, x + bar_fill_width - 1, bar_y + bar_height - 1),
                        radius=1, fill=bar_color
                    )
            
            current_y += line_height + spacing
        
        # CPU Usage
        cpu_val = stats.get('cpu', 0.0)
        cpu_color = RED if cpu_val > 80 else (BLUE if cpu_val > 50 else BLACK)
        draw_stat_line("CPU", f"{cpu_val:.1f}%", cpu_color, show_bar=True, bar_percent=cpu_val)
        
        # Memory Usage
        mem_percent = stats.get('memory_percent', 0.0)
        mem_used = stats.get('memory_used_gb', 0.0)
        mem_total = stats.get('memory_total_gb', 0.0)
        mem_color = RED if mem_percent > 80 else (BLUE if mem_percent > 50 else BLACK)
        # Show used/available instead of used/total for clarity
        mem_available = mem_total - mem_used
        draw_stat_line("Memory", f"{mem_percent:.1f}% ({mem_used:.1f}/{mem_total:.1f}GB)", 
                      mem_color, show_bar=True, bar_percent=mem_percent)
        
        # Disk Usage
        disk_percent = stats.get('disk_percent', 0.0)
        disk_used = stats.get('disk_used_gb', 0.0)
        disk_total = stats.get('disk_total_gb', 0.0)
        disk_color = RED if disk_percent > 80 else (BLUE if disk_percent > 50 else BLACK)
        draw_stat_line("Disk", f"{disk_percent:.1f}% ({disk_used:.1f}/{disk_total:.1f}GB)", 
                      disk_color, show_bar=True, bar_percent=disk_percent)
        
        current_y += spacing
        
        # Temperature
        temp_c = stats.get('temp_c', 0.0)
        temp_f = stats.get('temp_f', 0.0)
        temp_color = RED if temp_c > 70 else (BLUE if temp_c > 50 else BLACK)
        draw_stat_line("Temp", f"{temp_c:.1f}°C ({temp_f:.1f}°F)", temp_color)
        
        # Uptime
        uptime = stats.get('uptime', 'N/A')
        draw_stat_line("Uptime", uptime, BLACK)
        
        # IP Address
        ip = stats.get('ip', 'N/A')
        # Truncate long IPs if needed
        if len(ip) > 20:
            ip = ip[:17] + "..."
        draw_stat_line("IP", ip, BLUE)
    
    def render(self, data: Dict, done_ids: Set[str], timezone: Optional[str] = None, 
               dashboard_mode: str = "home") -> Image.Image:
        """Render complete dashboard
        
        Args:
            data: Dashboard data dictionary
            done_ids: Set of completed task IDs
            timezone: Optional timezone string
            dashboard_mode: "home" (with system stats), "day" (with 7-day forecast), or "background" (background images with time)
        """
        # Background mode - show background images with time overlay
        if dashboard_mode == "background":
            return self.render_background_mode(timezone)
        
        img = Image.new("RGB", (self.width, self.height), WHITE)
        draw = ImageDraw.Draw(img)
        
        # Prepare QR code if needed
        qr_url = (data.get("qr_url") or "").strip()
        qr_img = None
        if qr_url:
            qr_img = make_qr_code(qr_url, size_px=60)  # Smaller QR for header
        
        # Load logo if available
        logo_img = self.load_logo()
        
        # Compact header
        title = data.get("title", "TODAY")
        self.draw_header(draw, img, title, qr_img, logo_img, timezone=timezone)
        
        # Layout: Priorities (left, full height), System Stats (right, full height)
        header_bottom = 115  # Updated to match increased header height (95px + 20px margin)
        margin = 12
        gap = 10
        
        # Calculate column positions
        # Left column for priorities (wider)
        left_col_width = int((self.width - (margin * 2) - gap) * 0.55)  # 55% of width
        right_col_width = (self.width - (margin * 2) - gap) - left_col_width  # Remaining width
        
        left_x1 = margin
        left_x2 = left_x1 + left_col_width
        right_x1 = left_x2 + gap
        right_x2 = self.width - margin
        
        # Calculate row positions for right column
        content_height = self.height - header_bottom - margin
        top_y = header_bottom
        
        # Calculate minimum height needed for top-right section
        if dashboard_mode == "day":
            # Forecast needs more space - use full height (no notes section)
            # Use full content height for forecast
            top_height = content_height
        else:
            # System stats section in home mode - use full height
            notes_y1 = top_y
            notes_y2 = self.height - margin
        
        # Left: PRIORITIES (full height, largest) - Red title
        self.draw_card(draw, img, left_x1, top_y, left_x2, self.height - margin, "PRIORITIES", 
                      title_color=RED)
        priority_tasks = [Task.from_dict(item) for item in data.get("priority", [])]
        self.draw_priority_tasks(draw, priority_tasks, done_ids, 
                                 left_x1 + 14, top_y + 48, left_x2 - 14, self.height - margin - 10)
        
        # Top-right: Either 7-Day Forecast or System Stats
        if dashboard_mode == "day":
            # 7-Day Forecast (full height)
            self.draw_card(draw, img, right_x1, top_y, right_x2, self.height - margin, "7-DAY FORECAST",
                          title_color=BLUE)
            weather_data = get_weather_data()
            self.draw_forecast(draw, img, weather_data,
                              right_x1 + 14, top_y + 48, right_x2 - 14, self.height - margin - 10)
        else:
            # SYSTEM STATS - Blue title (home mode)
            self.draw_card(draw, img, right_x1, notes_y1, right_x2, notes_y2, "SYSTEM",
                          title_color=BLUE)
            self.draw_system_stats(draw, img, right_x1 + 14, notes_y1 + 48, right_x2 - 14, notes_y2 - 10)
        
        return img


# ========== MAIN FUNCTION ==========
def main():
    """Main entry point"""
    # Load data
    data = safe_load_json(TASKS_JSON, {
        "title": "TODAY",
        "priority": [],
        "notes": "",
        "qr_url": ""
    })
    
    done_data = safe_load_json(DONE_JSON, {"done_ids": []})
    done_ids = set(done_data.get("done_ids", []))
    
    # Render dashboard
    renderer = DashboardRenderer(WIDTH, HEIGHT)
    img = renderer.render(data, done_ids)
    
    # Quantize to Spectra-6
    img = quantize_to_spectra6(img)
    
    # Save PNG
    img.save(OUT_PNG)
    print(f"Dashboard saved to {OUT_PNG}")
    
    # Update display
    if _check_epd_available():
        try:
            epd = EPD_MODULE.EPD()
            epd.init()
            
            # Aggressive full refresh to clear ghosting and stuck pixels
            print("Performing aggressive full refresh to clear artifacts...")
            white_img = Image.new("RGB", (WIDTH, HEIGHT), WHITE)
            black_img = Image.new("RGB", (WIDTH, HEIGHT), BLACK)
            
            # Quantize refresh images to Spectra-6 (required for display)
            white_img = quantize_to_spectra6(white_img)
            black_img = quantize_to_spectra6(black_img)
            
            # Multiple refresh cycles to clear stuck pixels
            try:
                # First, try library clear method
                epd.Clear()
                time.sleep(2)
            except (AttributeError, Exception):
                pass
            
            # Cycle 1: Display white to clear everything
            print("  Cycle 1: Clearing with white...")
            epd.display(epd.getbuffer(white_img))
            time.sleep(3)  # Longer wait for full refresh
            
            # Cycle 2: Display black then white to force pixel reset
            print("  Cycle 2: Black/white reset...")
            epd.display(epd.getbuffer(black_img))
            time.sleep(2)
            epd.display(epd.getbuffer(white_img))
            time.sleep(3)
            
            # Cycle 3: Final white clear
            print("  Cycle 3: Final white clear...")
            epd.display(epd.getbuffer(white_img))
            time.sleep(2)
            
            # Now display the actual image
            print("Displaying dashboard...")
            epd.display(epd.getbuffer(img))
            time.sleep(5)  # Wait for display to complete
            epd.sleep()
            print("Display updated successfully")
        except Exception as e:
            print(f"Error updating display: {e}")
    else:
        print("Display not available (waveshare_epd import failed - check GPIO or library installation)")


if __name__ == "__main__":
    main()

