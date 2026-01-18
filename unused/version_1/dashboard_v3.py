#!/usr/bin/env python3
import json
import datetime
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageFilter
import qrcode

from waveshare_epd import epd7in3e

# ---------- PATHS ----------
BASE      = Path("/home/snailpo/epaper_dashboard")
TASKS_JSON = BASE / "tasks.json"
DONE_JSON  = BASE / "done.json"
OUT_PNG    = BASE / "out_dashboard_v3.png"

W, H = 800, 480

# ---------- E-INK SETTINGS ----------
# Dashboards look best crisp (no dithering).
DITHER = False
BLUR_RADIUS = 0.0

# ---------- SPECTRA-6 COLORS ----------
WHITE  = (255, 255, 255)
BLACK  = (0, 0, 0)
RED    = (255, 0, 0)
YELLOW = (255, 255, 0)
BLUE   = (0, 0, 255)
GREEN  = (0, 255, 0)

def load_fonts():
    base = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    bold = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    return {
        "title": ImageFont.truetype(bold, 34),
        "h":     ImageFont.truetype(bold, 22),
        "b":     ImageFont.truetype(base,  22),
        "s":     ImageFont.truetype(base,  18),
        "chip":  ImageFont.truetype(bold,  16),
    }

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

def text_w(draw, text, font):
    return draw.textlength(text, font=font)

def rounded(draw, xy, r=16, outline=BLACK, width=3, fill=WHITE):
    draw.rounded_rectangle(xy, radius=r, outline=outline, width=width, fill=fill)

def chip(draw, x, y, label, color, font):
    pad_x, pad_y = 10, 6
    w = int(text_w(draw, label, font)) + pad_x*2
    h = int(font.size + pad_y*2 - 2)
    rounded(draw, (x, y, x+w, y+h), r=10, outline=color, width=2, fill=WHITE)
    draw.text((x+pad_x, y+pad_y-1), label, font=font, fill=color)
    return w

def checkbox(draw, x, y, size=18):
    draw.rectangle((x, y, x+size, y+size), outline=BLACK, width=2)

def checkmark(draw, x, y, size=18, color=GREEN):
    # simple check ✓
    draw.line((x+3, y+10, x+8, y+15), fill=color, width=3)
    draw.line((x+8, y+15, x+16, y+4), fill=color, width=3)

def level_style(level: str):
    lvl = (level or "normal").lower()
    if lvl == "high":
        return RED, "HIGH"
    return BLACK, "TASK"
def safe_load_json(path: Path, default):
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return default

def clip_text(draw, txt, font, max_w):
    t = txt
    while text_w(draw, t, font) > max_w and len(t) > 3:
        t = t[:-1]
    if t != txt:
        t = t[:-3] + "..."
    return t

def make_qr(url: str, size_px: int = 120) -> Image.Image:
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=3,
        border=1,
    )
    qr.add_data(url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
    return img.resize((size_px, size_px), Image.Resampling.NEAREST)

def draw_dashboard(data, done_ids):
    fonts = load_fonts()
    img = Image.new("RGB", (W, H), WHITE)
    d = ImageDraw.Draw(img)

    # Header bar
    rounded(d, (16, 14, W-16, 78), r=18, outline=BLACK, width=3, fill=WHITE)
    date_str = datetime.datetime.now().strftime("%a %b %d, %Y").upper()
    d.text((30, 30), date_str, font=fonts["h"], fill=BLACK)

    title = data.get("title", "TODAY")
    tw = text_w(d, title, fonts["title"])
    d.text((W-30-tw, 24), title, font=fonts["title"], fill=BLACK)

    # Columns
    top = 92
    margin = 16
    gap = 14

    left_x1 = margin
    left_x2 = 520
    right_x1 = left_x2 + gap
    right_x2 = W - margin

    # Cards
    rounded(d, (left_x1, top, left_x2, H-margin), r=18, outline=BLACK, width=3, fill=WHITE)
    d.text((left_x1+18, top+14), "PRIORITIES", font=fonts["h"], fill=BLACK)

    # WoW Characters section (where SECONDARY was)
    wow_section_height = 200
    rounded(d, (right_x1, top, right_x2, top + wow_section_height), r=18, outline=BLACK, width=3, fill=WHITE)
    d.text((right_x1+18, top+14), "WOW CHARACTERS", font=fonts["h"], fill=BLACK)

    # NOTES section (below WoW section)
    notes_y1 = top + wow_section_height + gap
    rounded(d, (right_x1, notes_y1, right_x2, H-margin), r=18, outline=BLACK, width=3, fill=WHITE)
    d.text((right_x1+18, notes_y1+14), "NOTES", font=fonts["h"], fill=BLACK)

    # QR (top-right corner inside WoW Characters card)
    qr_url = (data.get("qr_url") or "").strip()
    if qr_url:
        qr_img = make_qr(qr_url, size_px=112)
        img.paste(qr_img, (right_x2 - 18 - 112, top + 18))
        d.text((right_x2 - 18 - 112, top + 18 + 112 + 6), "OPEN LIST", font=fonts["s"], fill=BLUE)

    # PRIORITIES list with colored chips + checkbox + optional done checkmark
    y = top + 54
    x = left_x1 + 18
    for item in data.get("priority", [])[:6]:
        tid = str(item.get("id") or "").strip()
        text = (item.get("text") or "").strip()
        if not text:
            continue

        lane_h = 54
        rounded(d, (x, y, left_x2-18, y+lane_h), r=14, outline=BLACK, width=2, fill=WHITE)

        checkbox(d, x+14, y+18, size=18)
        if tid and tid in done_ids:
            checkmark(d, x+14, y+18, size=18, color=GREEN)

        color, label = level_style(item.get("level"))
        cw = chip(d, x+48, y+14, label, color, fonts["chip"])

        tx = x + 48 + cw + 12
        max_w = (left_x2 - 26) - tx
        d.text((tx, y+15), clip_text(d, text, fonts["b"], max_w), font=fonts["b"], fill=BLACK)

        y += lane_h + 10

    # WoW CHARACTERS section (placeholder)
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
        d.text((x, y), clip_text(d, name, fonts["b"], max_text_right - 60), font=fonts["b"], fill=BLACK)
        
        # Level (right-aligned)
        level_text = f"Lv {level}"
        level_w = text_w(d, level_text, fonts["s"])
        d.text((right_x2 - 18 - level_w, y), level_text, font=fonts["s"], fill=BLUE)
        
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
            if text_w(d, test, fonts["s"]) <= max_w:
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
            d.text((x, y), line, font=fonts["s"], fill=BLUE)
            y += 24
    else:
        d.text((x, y), "No notes.", font=fonts["s"], fill=BLUE)

    return img

def main():
    data = safe_load_json(TASKS_JSON, {})
    done = safe_load_json(DONE_JSON, {"done_ids": []})
    done_ids = set(done.get("done_ids", []))

    img = draw_dashboard(data, done_ids)
    img = quantize_to_spectra6(img)
    img.save(OUT_PNG)

    epd = epd7in3e.EPD()
    epd.init()
    epd.display(epd.getbuffer(img))
    time.sleep(5)
    epd.sleep()

if __name__ == "__main__":
    main()
