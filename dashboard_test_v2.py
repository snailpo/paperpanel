#!/usr/bin/env python3
import json
import datetime
import time
from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageFilter

from waveshare_epd import epd7in3e

# ---------- SETTINGS ----------
TASKS_JSON = "/home/snailpo/epaper_dashboard/tasks.json"
OUT_PNG    = "/home/snailpo/epaper_dashboard/out_dashboard_v2.png"

W, H = 800, 480

# Dashboards look best with no dithering (crisp shapes/text)
DITHER = False
BLUR_RADIUS = 0.0

# ---------- COLORS (Spectra-6) ----------
WHITE  = (255, 255, 255)
BLACK  = (0, 0, 0)
RED    = (255, 0, 0)
YELLOW = (255, 255, 0)
BLUE   = (0, 0, 255)
GREEN  = (0, 255, 0)

# Softer “gray” isn’t real on Spectra-6; emulate with white + thin lines.
BORDER = BLACK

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
    base = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    bold = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    f_title = ImageFont.truetype(bold, 36)
    f_hdr   = ImageFont.truetype(bold, 22)
    f_body  = ImageFont.truetype(base, 22)
    f_small = ImageFont.truetype(base, 18)
    f_chip  = ImageFont.truetype(bold, 16)
    return f_title, f_hdr, f_body, f_small, f_chip

def text_w(draw, text, font):
    return draw.textlength(text, font=font)

def rounded_rect(draw, xy, r=14, outline=BLACK, width=2, fill=None):
    # Pillow rounded_rectangle exists in newer versions; use it directly
    draw.rounded_rectangle(xy, radius=r, outline=outline, width=width, fill=fill)

def chip(draw, x, y, label, color, font):
    pad_x, pad_y = 10, 6
    w = int(text_w(draw, label, font)) + pad_x*2
    h = int(font.size + pad_y*2 - 2)
    rounded_rect(draw, (x, y, x+w, y+h), r=10, outline=color, width=2, fill=WHITE)
    draw.text((x+pad_x, y+pad_y-1), label, font=font, fill=color)
    return w, h

def checkbox(draw, x, y, size=18):
    draw.rectangle((x, y, x+size, y+size), outline=BLACK, width=2)

def draw_header(draw, fonts, title):
    f_title, f_hdr, f_body, f_small, f_chip = fonts
    # Header bar
    rounded_rect(draw, (16, 14, W-16, 78), r=18, outline=BLACK, width=3, fill=WHITE)

    date_str = datetime.datetime.now().strftime("%a %b %d, %Y").upper()
    draw.text((30, 30), date_str, font=f_hdr, fill=BLACK)

    # Big title right-aligned
    tw = text_w(draw, title, f_title)
    draw.text((W-30-tw, 24), title, font=f_title, fill=BLACK)

def draw_card(draw, x1, y1, x2, y2, title, fonts):
    f_title, f_hdr, f_body, f_small, f_chip = fonts
    rounded_rect(draw, (x1, y1, x2, y2), r=18, outline=BLACK, width=3, fill=WHITE)
    draw.text((x1+18, y1+14), title, font=f_hdr, fill=BLACK)

def level_color(level: str):
    level = (level or "low").lower()
    if level == "high":
        return RED, "HIGH"
    if level == "medium":
        return YELLOW, "MID"
    if level == "low":
        return BLUE, "LOW"
    return BLUE, "LOW"

def draw_dashboard(data) -> Image.Image:
    img = Image.new("RGB", (W, H), WHITE)
    d = ImageDraw.Draw(img)
    fonts = load_fonts()
    f_title, f_hdr, f_body, f_small, f_chip = fonts

    title = data.get("title", "DASHBOARD")
    draw_header(d, fonts, title)

    # Layout columns
    top = 92
    margin = 16
    gap = 14

    left_x1 = margin
    left_x2 = 512  # left column width
    right_x1 = left_x2 + gap
    right_x2 = W - margin

    # Cards
    draw_card(d, left_x1, top, left_x2, H - margin, "PRIORITIES", fonts)
    draw_card(d, right_x1, top, right_x2, 300, "SECONDARY", fonts)
    draw_card(d, right_x1, 314, right_x2, H - margin, "NOTES", fonts)

    # PRIORITIES content
    y = top + 54
    x = left_x1 + 18

    priorities = data.get("priority", [])[:6]
    for item in priorities:
        text = (item.get("text") or "").strip()
        if not text:
            continue

        color, label = level_color(item.get("level"))

        # Task row background “lane”
        lane_h = 54
        rounded_rect(d, (x, y, left_x2-18, y+lane_h), r=14, outline=BLACK, width=2, fill=WHITE)

        # Checkbox
        checkbox(d, x+14, y+18, size=18)

        # Priority chip
        chip_w, chip_h = chip(d, x+48, y+14, label, color, f_chip)

        # Task text
        tx = x + 48 + chip_w + 12
        # Wrap-ish: if too long, clip with ellipsis
        max_w = (left_x2 - 26) - tx
        t = text
        while text_w(d, t, f_body) > max_w and len(t) > 3:
            t = t[:-1]
        if t != text:
            t = t[:-3] + "..."
        d.text((tx, y+15), t, font=f_body, fill=BLACK)

        y += lane_h + 10

    # SECONDARY list
    y = top + 54
    x = right_x1 + 18
    sec = data.get("secondary", [])[:9]
    for s in sec:
        s = str(s).strip()
        if not s:
            continue
        checkbox(d, x, y+4, size=16)
        # Clip if too long
        tx = x + 26
        max_w = (right_x2 - 18) - tx
        t = s
        while text_w(d, t, f_small) > max_w and len(t) > 3:
            t = t[:-1]
        if t != s:
            t = t[:-3] + "..."
        d.text((tx, y), t, font=f_small, fill=BLACK)
        y += 28

    # NOTES
    notes = (data.get("notes") or "").strip()
    if notes:
        # Simple wrapped notes (2 lines)
        x = right_x1 + 18
        y = 314 + 54
        max_w = (right_x2 - 18) - x

        words = notes.split()
        lines = []
        cur = []
        for w in words:
            test = " ".join(cur + [w])
            if text_w(d, test, f_small) <= max_w:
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
            d.text((x, y), line, font=f_small, fill=GREEN)
            y += 26
    else:
        d.text((right_x1 + 18, 314 + 54), "No notes.", font=f_small, fill=BLUE)

    return img

def main():
    with open(TASKS_JSON, "r", encoding="utf-8") as f:
        data = json.load(f)

    img = draw_dashboard(data)
    img = quantize_to_spectra6(img)
    img.save(OUT_PNG)

    epd = epd7in3e.EPD()
    epd.init()
    epd.display(epd.getbuffer(img))
    time.sleep(5)
    epd.sleep()

if __name__ == "__main__":
    main()
