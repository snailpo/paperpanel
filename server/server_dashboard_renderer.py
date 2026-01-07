#!/usr/bin/env python3
"""
Server-side dashboard renderer
Extracted from dashboard_v3.py and task_manager.py
Removes hardware dependencies and accepts data as parameters
"""

import json
import datetime
from pathlib import Path
from typing import Dict, List, Set, Tuple, Optional
from dataclasses import dataclass

from PIL import Image, ImageDraw, ImageFont, ImageFilter
import qrcode

# Try to import timezone support (Python 3.9+ has zoneinfo, fallback to pytz)
try:
    from zoneinfo import ZoneInfo
except ImportError:
    try:
        from pytz import timezone as ZoneInfo
    except ImportError:
        ZoneInfo = None

# Display dimensions (Waveshare 7.5")
WIDTH, HEIGHT = 800, 480

# E-ink settings
DITHER = False  # Dashboards look best crisp (no dithering)
BLUR_RADIUS = 0.0

# Spectra-6 color palette
WHITE = (255, 255, 255)
BLACK = (0, 0, 0)
RED = (255, 0, 0)
YELLOW = (255, 255, 0)
BLUE = (0, 0, 255)
GREEN = (0, 255, 0)

# Logo paths to check (in order of preference)
LOGO_PATHS = [
    "logo.png",
    "logo.jpg",
    "logo.jpeg",
    "logo.svg",
]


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
                "title": ImageFont.truetype(self.FONT_PATHS["bold"], 34),
                "h": ImageFont.truetype(self.FONT_PATHS["bold"], 22),
                "b": ImageFont.truetype(self.FONT_PATHS["base"], 22),
                "s": ImageFont.truetype(self.FONT_PATHS["base"], 18),
                "chip": ImageFont.truetype(self.FONT_PATHS["bold"], 16),
            }
        except (OSError, IOError) as e:
            print(f"Warning: Could not load fonts: {e}")
            # Fallback to default font
            self.fonts = {
                "title": ImageFont.load_default(),
                "h": ImageFont.load_default(),
                "b": ImageFont.load_default(),
                "s": ImageFont.load_default(),
                "chip": ImageFont.load_default(),
            }
    
    def get(self, name: str) -> ImageFont.FreeTypeFont:
        """Get font by name"""
        return self.fonts.get(name, self.fonts["b"])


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


def make_qr(url: str, size_px: int = 120) -> Image.Image:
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


def level_style(level: str):
    """Get color and label for priority level"""
    lvl = (level or "normal").lower()
    if lvl == "high":
        return RED, "HIGH"
    return BLACK, "TASK"


def draw_dashboard(data: Dict, done_ids: Set[str], base_dir: Optional[Path] = None, timezone: Optional[str] = None) -> Image.Image:
    """
    Draw the dashboard image
    
    Args:
        data: Dictionary containing tasks, title, notes, qr_url, wow_characters
        done_ids: Set of task IDs that are marked as done
        base_dir: Optional base directory for loading logo/weather icons
        timezone: Optional timezone string (e.g., "America/New_York") for time display
    
    Returns:
        PIL Image object (RGB, not quantized)
    """
    fonts = FontManager()
    helper = DrawingHelper()
    img = Image.new("RGB", (WIDTH, HEIGHT), WHITE)
    d = ImageDraw.Draw(img)

    # Header bar
    helper.rounded_rect(d, (16, 14, WIDTH-16, 78), radius=18, outline=BLACK, width=3, fill=WHITE)
    
    # Use timezone parameter if provided, otherwise try from data, otherwise use system time
    tz_str = timezone or data.get("timezone")
    if tz_str and ZoneInfo:
        try:
            tz = ZoneInfo(tz_str)
            now = datetime.datetime.now(tz)
        except Exception as e:
            print(f"Warning: Could not use timezone {tz_str}: {e}, using system time")
            now = datetime.datetime.now()
    else:
        now = datetime.datetime.now()
    
    date_str = now.strftime("%a %b %d, %Y").upper()
    time_str = now.strftime("%I:%M %p").upper()  # 12-hour format with AM/PM
    
    # Draw date (Blue color, matching task_manager.py)
    d.text((30, 30), date_str, font=fonts.get("h"), fill=BLUE)
    
    # Draw time below date (Blue color)
    time_font = fonts.get("small")
    time_y = 30 + int(fonts.get("h").size) + 4  # 4px spacing between date and time
    d.text((30, time_y), time_str, font=time_font, fill=BLUE)

    title = data.get("title", "TODAY")
    tw = helper.text_width(d, title, fonts.get("title"))
    d.text((WIDTH-30-tw, 24), title, font=fonts.get("title"), fill=BLACK)

    # Columns
    top = 92
    margin = 16
    gap = 14

    left_x1 = margin
    left_x2 = 520
    right_x1 = left_x2 + gap
    right_x2 = WIDTH - margin

    # Cards
    helper.rounded_rect(d, (left_x1, top, left_x2, HEIGHT-margin), radius=18, outline=BLACK, width=3, fill=WHITE)
    d.text((left_x1+18, top+14), "PRIORITIES", font=fonts.get("h"), fill=BLACK)

    # WoW Characters section
    wow_section_height = 200
    helper.rounded_rect(d, (right_x1, top, right_x2, top + wow_section_height), radius=18, outline=BLACK, width=3, fill=WHITE)
    d.text((right_x1+18, top+14), "WOW CHARACTERS", font=fonts.get("h"), fill=BLACK)

    # NOTES section (below WoW section)
    notes_y1 = top + wow_section_height + gap
    helper.rounded_rect(d, (right_x1, notes_y1, right_x2, HEIGHT-margin), radius=18, outline=BLACK, width=3, fill=WHITE)
    d.text((right_x1+18, notes_y1+14), "NOTES", font=fonts.get("h"), fill=BLACK)

    # QR (top-right corner inside WoW Characters card)
    qr_url = (data.get("qr_url") or "").strip()
    qr_img = None
    if qr_url:
        qr_img = make_qr(qr_url, size_px=112)
        if qr_img:
            img.paste(qr_img, (right_x2 - 18 - 112, top + 18))
            d.text((right_x2 - 18 - 112, top + 18 + 112 + 6), "OPEN LIST", font=fonts.get("s"), fill=BLUE)

    # PRIORITIES list with colored chips + checkbox + optional done checkmark
    y = top + 54
    x = left_x1 + 18
    for item in data.get("priority", [])[:6]:
        tid = str(item.get("id") or "").strip()
        text = (item.get("text") or "").strip()
        if not text:
            continue

        lane_h = 54
        helper.rounded_rect(d, (x, y, left_x2-18, y+lane_h), radius=14, outline=BLACK, width=2, fill=WHITE)

        helper.checkbox(d, x+14, y+18, size=18)
        if tid and tid in done_ids:
            helper.checkmark(d, x+14, y+18, size=18, color=GREEN)

        color, label = level_style(item.get("level"))
        cw = helper.chip(d, x+48, y+14, label, color, fonts.get("chip"))

        tx = x + 48 + cw + 12
        max_w = (left_x2 - 26) - tx
        d.text((tx, y+15), helper.clip_text(d, text, fonts.get("b"), max_w), font=fonts.get("b"), fill=BLACK)

        y += lane_h + 10

    # WoW CHARACTERS section
    wow_characters = data.get("wow_characters", [
        {"name": "Character 1", "level": "---"},
        {"name": "Character 2", "level": "---"},
        {"name": "Character 3", "level": "---"}
    ])
    
    y = top + 54
    x = right_x1 + 18
    max_text_right = right_x2 - 18 - x
    if qr_url:
        max_text_right = (right_x2 - 18 - 112 - 14) - x  # avoid QR area

    for char in wow_characters[:3]:
        name = str(char.get("name", "")).strip()
        level = str(char.get("level", "---")).strip()
        
        if not name:
            continue

        # Character name
        d.text((x, y), helper.clip_text(d, name, fonts.get("b"), max_text_right - 60), font=fonts.get("b"), fill=BLACK)
        
        # Level (right-aligned)
        level_text = f"Lv {level}"
        level_w = helper.text_width(d, level_text, fonts.get("s"))
        d.text((right_x2 - 18 - level_w, y), level_text, font=fonts.get("s"), fill=BLUE)
        
        y += 32

    # NOTES
    notes = (data.get("notes") or "").strip()
    x = right_x1 + 18
    y = notes_y1 + 54
    if notes:
        # simple wrap (3 lines)
        max_w = (right_x2 - 18) - x
        words = notes.split()
        lines, cur = [], []
        for w in words:
            test = " ".join(cur + [w])
            if helper.text_width(d, test, fonts.get("s")) <= max_w:
                cur.append(w)
            else:
                if cur:
                    lines.append(" ".join(cur))
                cur = [w]
            if len(lines) >= 3:
                break
        if cur and len(lines) < 3:
            lines.append(" ".join(cur))
        for line in lines[:3]:
            d.text((x, y), line, font=fonts.get("s"), fill=BLUE)
            y += 24
    else:
        d.text((x, y), "No notes.", font=fonts.get("s"), fill=BLUE)

    return img


def render_dashboard_image(tasks_data: Dict, done_ids: Set[str], base_dir: Optional[Path] = None, timezone: Optional[str] = None) -> Image.Image:
    """
    Render dashboard image and quantize to Spectra-6 colors
    
    Args:
        tasks_data: Dictionary containing tasks, title, notes, qr_url, wow_characters
        done_ids: Set of task IDs that are marked as done
        base_dir: Optional base directory for loading logo/weather icons
        timezone: Optional timezone string (e.g., "America/New_York") for time display
    
    Returns:
        PIL Image object (RGB, quantized to Spectra-6)
    """
    img = draw_dashboard(tasks_data, done_ids, base_dir, timezone=timezone)
    img = quantize_to_spectra6(img)
    return img

