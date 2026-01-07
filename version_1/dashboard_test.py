#!/usr/bin/env python3
import json
import datetime
import time
from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageEnhance, ImageFilter

from waveshare_epd import epd7in3e

# ---------- SETTINGS ----------
TASKS_JSON = "/home/snailpo/epaper_dashboard/tasks.json"
OUT_PNG    = "/home/snailpo/epaper_dashboard/out_dashboard.png"

W, H = 800, 480

# Dithering: photos usually True. For clean dashboards, try False first.
DITHER = False

# If DITHER=True and it gets grainy, raise this to 0.6–1.2
BLUR_RADIUS = 0.0

# ---------- COLORS (Spectra-6) ----------
WHITE  = (255, 255, 255)
BLACK  = (0, 0, 0)
RED    = (255, 0, 0)
YELLOW = (255, 255, 0)
BLUE   = (0, 0, 255)
GREEN  = (0, 255, 0)

def spectra6_palette_image():
    colors = [WHITE, BLACK, RED, YELLOW, BLUE, GREEN]
    pal = []
    for r, g, b in colors:
        pal.extend([r, g, b])
    pal.extend([0, 0, 0] * (256 - len(colors)))
    pimg = Image.new("P", (1, 1))
    pimg.putpalette(pal)
    return pimg

def quantize_to_spectra6(img: Image.Image) -> Image.Image:
    pal_img = spectra6_palette_image()
    dither_mode = Image.Dither.FLOYDSTEINBERG if DITHER else Image.Dither.NONE

    if BLUR_RADIUS and BLUR_RADIUS > 0:
        img = img.filter(ImageFilter.GaussianBlur(radius=BLUR_RADIUS))

    q = img.quantize(palette=pal_img, dither=dither_mode)
    return q.convert("RGB")

def load_fonts():
    # DejaVu is usually present on Raspberry Pi OS after installing fonts-dejavu
    base = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    bold = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    f_title = ImageFont.truetype(bold, 42)
    f_hdr   = ImageFont.truetype(bold, 26)
    f_body  = ImageFont.truetype(base, 24)
    f_small = ImageFont.truetype(base, 20)
    return f_title, f_hdr, f_body, f_small

def draw_dashboard(data) -> Image.Image:
    img = Image.new("RGB", (W, H), WHITE)
    d = ImageDraw.Draw(img)

    f_title, f_hdr, f_body, f_small = load_fonts()

    # Header
    today = datetime.datetime.now().strftime("%a %b %d, %Y").upper()
    d.text((24, 16), today, font=f_hdr, fill=BLACK)

    title = data.get("title", "DASHBOARD")
    tw = d.textlength(title, font=f_title)
    d.text((W - 24 - tw, 8), title, font=f_title, fill=BLACK)

    # Divider
    d.line((20, 64, W - 20, 64), fill=BLACK, width=2)

    # Sections layout
    x_left = 28
    y = 82

    # Priority tasks
    d.text((x_left, y), "TOP PRIORITIES", font=f_hdr, fill=BLACK)
    y += 38

    for item in data.get("priority", [])[:6]:
        level = (item.get("level") or "low").lower()
        text = item.get("text", "").strip()
        if not text:
            continue

        color = BLACK
        if level == "high":
            color = RED
        elif level == "medium":
            color = YELLOW
        elif level == "low":
            color = BLACK

        # Checkbox
        box = (x_left, y + 6, x_left + 18, y + 24)
        d.rectangle(box, outline=BLACK, width=2)

        d.text((x_left + 28, y), text, font=f_body, fill=color)
        y += 34

    # Divider
    y += 6
    d.line((20, y, W - 20, y), fill=BLACK, width=2)
    y += 18

    # Secondary tasks
    d.text((x_left, y), "SECONDARY", font=f_hdr, fill=BLACK)
    y += 36

    for s in data.get("secondary", [])[:8]:
        s = str(s).strip()
        if not s:
            continue
        d.text((x_left, y), f"• {s}", font=f_body, fill=BLACK)
        y += 30

    # Footer notes
    notes = (data.get("notes") or "").strip()
    if notes:
        d.rectangle((20, H - 70, W - 20, H - 20), outline=BLACK, width=2)
        d.text((32, H - 62), "NOTES", font=f_small, fill=BLACK)
        d.text((32, H - 40), notes, font=f_body, fill=BLUE)

    return img

def main():
    with open(TASKS_JSON, "r", encoding="utf-8") as f:
        data = json.load(f)

    img = draw_dashboard(data)

    # Convert to Spectra-6 (keeps it crisp)
    img = quantize_to_spectra6(img)

    img.save(OUT_PNG)

    # Push to display
    epd = epd7in3e.EPD()
    epd.init()

    epd.display(epd.getbuffer(img))
    time.sleep(5)
    epd.sleep()

if __name__ == "__main__":
    main()
