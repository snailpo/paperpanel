#!/usr/bin/env python3
"""
Enhanced Task Manager for Waveshare 7.5" E-Ink Display
Features: Priority tasks, secondary tasks, done tracking, QR codes, notes
"""

import json
import datetime
import time
import urllib.request
import urllib.error
from pathlib import Path
from typing import Dict, List, Set, Tuple, Optional
from dataclasses import dataclass

from PIL import Image, ImageDraw, ImageFont, ImageFilter
import qrcode

try:
    from waveshare_epd import epd7in3e
    EPD_AVAILABLE = True
except (ImportError, Exception) as e:
    EPD_AVAILABLE = False
    print(f"Warning: waveshare_epd not available or GPIO busy. Display will not update. ({type(e).__name__})")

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
                "chip": ImageFont.truetype(self.FONT_PATHS["bold"], 16),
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
        pad_x, pad_y = 10, 6
        w = int(DrawingHelper.text_width(draw, label, font)) + pad_x * 2
        h = int(font.size + pad_y * 2 - 2)
        DrawingHelper.rounded_rect(draw, (x, y, x + w, y + h), radius=10, 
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

def get_sunset_time(weather_data: Optional[Dict]) -> Optional[datetime.datetime]:
    """Get sunset time from weather data"""
    if not weather_data:
        return None
    sys_data = weather_data.get("sys", {})
    sunset_timestamp = sys_data.get("sunset")
    if sunset_timestamp:
        return datetime.datetime.fromtimestamp(sunset_timestamp)
    return None

def get_sunrise_time(weather_data: Optional[Dict]) -> Optional[datetime.datetime]:
    """Get sunrise time from weather data"""
    if not weather_data:
        return None
    sys_data = weather_data.get("sys", {})
    sunrise_timestamp = sys_data.get("sunrise")
    if sunrise_timestamp:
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

def get_day_progress_and_time_left(weather_data: Optional[Dict]) -> Tuple[float, str, Tuple[int, int, int]]:
    """
    Calculate day progress percentage, time remaining, and progress bar color.
    Returns: (progress_percentage, time_left_string, color_tuple)
    - Weekday: 8am to 5pm
    - Weekend/holiday: sunrise to sunset
    Color: green (early), purple/red dithered (mid), red (near end - 2-3 hours left)
    """
    now = datetime.datetime.now()
    is_weekend = is_weekend_or_holiday()
    
    if is_weekend:
        # Weekend/holiday: sunrise to sunset
        sunrise = get_sunrise_time(weather_data)
        sunset = get_sunset_time(weather_data)
        
        if sunrise and sunset:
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
                   qr_img: Optional[Image.Image] = None, logo_img: Optional[Image.Image] = None):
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
            logo_y = 10 + (header_height - logo_img.size[1]) // 2
            img.paste(logo_img, (logo_x, logo_y))
            logo_x = logo_x + logo_img.size[0] + 12  # Space after logo
        
        # Date (left side, after logo) - Blue color, larger font
        date_str = datetime.datetime.now().strftime("%a %b %d, %Y").upper()
        # Use header font for larger date (24px)
        date_font = self.fonts.get("header")  # Use header font for larger date
        draw.text((logo_x, 38), date_str, font=date_font, fill=BLUE)
        
        # Title (center) - Red color, with more spacing from date
        title_text = title.upper() if title else "TODAY"
        tw = self.helper.text_width(draw, title_text, self.fonts.get("title"))
        # Move title more to the right to give more space
        title_x = int((self.width - tw) // 2)
        # If date is too close, push title further right
        date_width = self.helper.text_width(draw, date_str, date_font)
        min_title_x = logo_x + date_width + 40  # At least 40px gap
        if title_x < min_title_x:
            title_x = min_title_x
        draw.text((title_x, 22), title_text, 
                 font=self.fonts.get("title"), fill=RED)
        
        # ========== DAY PROGRESS BAR ==========
        # Fetch weather data (will be reused for weather display)
        weather_data = get_weather_data()
        day_progress, time_left, progress_color = get_day_progress_and_time_left(weather_data)
        
        # Progress bar below "TODAY" - centered with "TODAY"
        progress_bar_y = 22 + 40  # Below title text
        progress_bar_height = 6
        progress_bar_width = tw  # Same width as "TODAY" text
        # Center the progress bar with "TODAY" (which is centered at title_x + tw/2)
        progress_bar_x = title_x  # Already aligned since both have same width and start at title_x
        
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
                    draw, img, progress_bar_x + 1, progress_bar_y + 1,
                    progress_fill_width - 2, progress_bar_height - 2, progress_fill_width - 2,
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
        weather_x_start = int(title_x + tw + 10)  # Position after "TODAY" with 10px spacing (moved left)
        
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
                condition_x_pos = qr_x - condition_width - 15  # 15px spacing before QR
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
            
            # Priority chip (smaller)
            color, label = get_priority_style(task.level)
            chip_x = x + 36
            chip_y = y + 12
            chip_w = self.helper.chip(draw, chip_x, chip_y, label, color, 
                                     self.fonts.get("chip"))
            
            # Task text - calculate how many lines we need
            text_x = chip_x + chip_w + 8
            max_text_w = max_x - 12 - text_x
            text_lines = self.helper.wrap_text(draw, task.text, 
                                              self.fonts.get("body"), max_text_w, max_lines=2)
            
            # Calculate actual lane height based on text
            text_height = len(text_lines) * 18
            lane_height = max(base_lane_height, text_height + 20)
            
            # Make sure we don't overflow
            if y + lane_height > max_y - 10:
                # Clip text to single line if needed
                text_lines = [self.helper.clip_text(draw, task.text, 
                                                   self.fonts.get("body"), max_text_w)]
                lane_height = base_lane_height
            
            # Task lane background
            self.helper.rounded_rect(draw, (x, y, max_x, y + lane_height), 
                                    radius=12, outline=BLACK, width=2, fill=WHITE)
            
            # Checkbox
            checkbox_x = x + 12
            checkbox_y = y + 14
            self.helper.checkbox(draw, checkbox_x, checkbox_y, size=16)
            if task.id in done_ids:
                self.helper.checkmark(draw, checkbox_x, checkbox_y, size=16, color=GREEN)
            
            # Draw text lines (black text)
            for i, line in enumerate(text_lines):
                draw.text((text_x, y + 14 + (i * 18)), line, 
                         font=self.fonts.get("body"), fill=BLACK)
            
            y += lane_height + spacing
        
        return y
    
    def draw_secondary_tasks(self, draw: ImageDraw.Draw, tasks: List, 
                            done_ids: Set[str], x: int, y: int, max_x: int, max_y: int):
        """Draw secondary tasks list with better text space"""
        line_height = 26
        
        max_text_width = max_x - 16 - x - 24  # Full width available
        
        for item in tasks[:10]:  # More tasks can fit
            if isinstance(item, dict):
                task_id = str(item.get("id", "")).strip()
                text = str(item.get("text", "")).strip()
            else:
                task_id = ""
                text = str(item).strip()
            
            if not text:
                continue
            
            # Check if we have space
            if y + line_height > max_y - 10:
                break
            
            # Checkbox
            checkbox_x = x
            checkbox_y = y + 4
            self.helper.checkbox(draw, checkbox_x, checkbox_y, size=14)
            if task_id in done_ids:
                self.helper.checkmark(draw, checkbox_x, checkbox_y, size=14, color=GREEN)
            
            # Task text (can wrap to 2 lines)
            text_x = x + 22
            text_lines = self.helper.wrap_text(draw, text, 
                                              self.fonts.get("small"), max_text_width, max_lines=2)
            for i, line in enumerate(text_lines):
                draw.text((text_x, y + (i * 18)), line, 
                         font=self.fonts.get("small"), fill=BLACK)
            
            # Adjust y based on number of lines
            y += max(line_height, len(text_lines) * 18 + 4)
        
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
    
    def draw_wow_characters(self, draw: ImageDraw.Draw, img: Image.Image, characters: List, 
                           x: int, y: int, max_x: int, max_y: int):
        """Draw World of Warcraft characters section with visual styling"""
        lane_height = 50  # Increased to accommodate XP bar
        spacing = 8
        
        for char in characters[:3]:
            if isinstance(char, dict):
                name = str(char.get("name", "")).strip()
                level = str(char.get("level", "---")).strip()
                class_name = str(char.get("class", "")).strip()
                current_xp = char.get("current_xp", 0)
                max_xp = char.get("max_xp", 1)
            else:
                name = str(char).strip()
                level = "---"
                class_name = ""
                current_xp = 0
                max_xp = 1
            
            if not name:
                continue
            
            # Check if we have space
            if y + lane_height > max_y - 10:
                break
            
            # Character card background with rounded rectangle
            self.helper.rounded_rect(draw, (x, y, max_x, y + lane_height), 
                                    radius=12, outline=BLACK, width=2, fill=WHITE)
            
            # Character name and class (left-aligned, bold and prominent)
            name_x = x + 14
            name_y = y + 10
            # Leave space for level badge (calculate based on max possible width)
            max_name_width = max_x - 14 - name_x - 90  # Reserve ~90px for level badge
            
            # Format: "Name - Class" or just "Name" if no class
            if class_name:
                display_text = f"{name} - {class_name}"
            else:
                display_text = name
            
            name_text = self.helper.clip_text(draw, display_text, 
                                             self.fonts.get("body"), max_name_width)
            draw.text((name_x, name_y), name_text, 
                     font=self.fonts.get("body"), fill=BLACK)
            
            # XP Progress Bar (below name, above level badge)
            if level != "---" and max_xp > 0:
                xp_bar_x = name_x
                xp_bar_y = name_y + 24  # Moved down a bit for better spacing from text
                xp_bar_width = max_x - 14 - xp_bar_x - 90  # Leave space for level badge
                xp_bar_height = 8  # Slightly thicker bar
                
                # Calculate XP percentage
                xp_percentage = min(1.0, max(0.0, float(current_xp) / float(max_xp)))
                xp_fill_width = int(xp_bar_width * xp_percentage)
                
                # Draw XP bar background (light gray/white)
                draw.rounded_rectangle(
                    (xp_bar_x, xp_bar_y, xp_bar_x + xp_bar_width, xp_bar_y + xp_bar_height),
                    radius=2, outline=BLACK, width=1, fill=WHITE
                )
                
                # Draw XP bar fill (WoW Classic purple/pink - dithered RED+BLUE)
                if xp_fill_width > 2:
                    # Use dithered red+blue to create purple/pink color
                    fill_x = xp_bar_x + 1
                    fill_y = xp_bar_y + 1
                    fill_w = xp_fill_width - 2
                    fill_h = xp_bar_height - 2
                    self.helper.draw_dithered_progress_bar(
                        draw, img, fill_x, fill_y, fill_w, fill_h, fill_w,
                        RED, BLUE  # Purple/pink dithering
                    )
            
            # Level badge/chip (right-aligned, colored)
            level_text = f"Lv {level}"
            # Use RED for level badge, or BLACK if level is placeholder
            level_color = RED if level != "---" else BLACK
            level_badge_y = y + 10
            
            # Calculate chip width first to position it right-aligned
            pad_x = 10
            text_w = self.helper.text_width(draw, level_text, self.fonts.get("chip"))
            level_chip_w = int(text_w) + pad_x * 2
            level_badge_x = max_x - 14 - level_chip_w
            
            # Draw the chip
            self.helper.chip(draw, level_badge_x, level_badge_y, level_text, 
                           level_color, self.fonts.get("chip"))
            
            y += lane_height + spacing
        
        return y
    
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
    
    def render(self, data: Dict, done_ids: Set[str]) -> Image.Image:
        """Render complete dashboard with priorities largest, WoW characters medium, notes below"""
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
        self.draw_header(draw, img, title, qr_img, logo_img)
        
        # Layout: Priorities (left, full height), WoW Characters (top-right, medium), Notes (bottom-right, small)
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
        
        # Calculate minimum height needed for 3 characters:
        # Title area: 48px + (3 chars * 50px) + (2 spacings * 8px) + bottom padding: 10px = 224px
        # Add extra padding for safety: 230px minimum
        min_wow_height = 230
        # Use 60% of content height or minimum, whichever is larger
        wow_height = max(int(content_height * 0.60), min_wow_height)
        notes_y1 = top_y + wow_height + gap
        notes_y2 = self.height - margin
        
        # Left: PRIORITIES (full height, largest) - Red title
        self.draw_card(draw, img, left_x1, top_y, left_x2, self.height - margin, "PRIORITIES", 
                      title_color=RED)
        priority_tasks = [Task.from_dict(item) for item in data.get("priority", [])]
        self.draw_priority_tasks(draw, priority_tasks, done_ids, 
                                 left_x1 + 14, top_y + 48, left_x2 - 14, self.height - margin - 10)
        
        # Top-right: WoW Classic (medium size) - Blue title
        self.draw_card(draw, img, right_x1, top_y, right_x2, top_y + wow_height, "WoW Classic",
                      title_color=BLUE)
        wow_characters = data.get("wow_characters", [
            {"name": "Character 1", "level": "---", "class": "", "current_xp": 0, "max_xp": 1},
            {"name": "Character 2", "level": "---", "class": "", "current_xp": 0, "max_xp": 1},
            {"name": "Character 3", "level": "---", "class": "", "current_xp": 0, "max_xp": 1}
        ])
        self.draw_wow_characters(draw, img, wow_characters, 
                                  right_x1 + 14, top_y + 48, right_x2 - 14, top_y + wow_height - 10)
        
        # Bottom-right: NOTES - Blue title
        self.draw_card(draw, img, right_x1, notes_y1, right_x2, notes_y2, "NOTES",
                      title_color=BLUE)
        notes = data.get("notes", "")
        self.draw_notes(draw, notes, right_x1 + 14, notes_y1 + 48, right_x2 - 14)
        
        return img


# ========== MAIN FUNCTION ==========
def main():
    """Main entry point"""
    # Load data
    data = safe_load_json(TASKS_JSON, {
        "title": "TODAY",
        "priority": [],
        "secondary": [],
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
    if EPD_AVAILABLE:
        try:
            epd = epd7in3e.EPD()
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

