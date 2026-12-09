#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build WeChat sticker-pack SUBMISSION assets (表情包基本资料 images).

Specs (微信表情开放平台 · 表情包基本资料):
- 横幅 banner : 750x400, <=80KB, JPG/PNG
- 封面 cover  : 240x240, PNG
- 图标 icon   : 50x50,  PNG

Requires ONLY a directory of finished frames:
- base_clean.png  (the shared upright base frame, real transparency)

The character for banner/cover is cropped from base_clean.png; the icon is
downscaled from the generated cover (so NO artist-profile asset is needed).

Usage:
  python build_pack_assets.py <frames_dir> <out_dir> [PACK_NAME]
  PACK_NAME defaults to env WECHAT_PACK_NAME or "表情包".

Outputs into <out_dir>:
  banner_pack.jpg / cover.png / icon.png
"""
import os
import sys
from PIL import Image, ImageDraw, ImageFont

FR, OUT = sys.argv[1], sys.argv[2]
NAME = sys.argv[3] if len(sys.argv) > 3 else os.environ.get("WECHAT_PACK_NAME", "表情包")

INK = (90, 88, 86)          # soft charcoal, matches outline tone
SOFT = (170, 166, 160)


def find_font(size):
    cands = [
        "C:/Windows/Fonts/msyhbd.ttc",
        "C:/Windows/Fonts/simhei.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/System/Library/Fonts/PingFang.ttc",
    ]
    for c in cands:
        if os.path.exists(c):
            try:
                return ImageFont.truetype(c, size)
            except Exception:
                pass
    return ImageFont.load_default()


def sample_bg(im, box=(30, 30, 70, 70)):
    px = im.load()
    r = g = b = n = 0
    for x in range(box[0], box[2], 4):
        for y in range(box[1], box[3], 4):
            p = px[x, y]
            r += p[0]; g += p[1]; b += p[2]; n += 1
    return (r // n, g // n, b // n)


def draw_clock(d, cx, cy, r, ink):
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=ink, width=max(4, r // 12))
    d.line([cx, cy, cx, cy - r * 0.7], fill=ink, width=max(3, r // 16))
    d.line([cx, cy, cx + r * 0.55, cy + r * 0.2], fill=ink, width=max(3, r // 16))


def draw_cloud(d, cx, cy, r, ink, fill=(255, 255, 255)):
    for dx, dy, s in [(-1.1, 0, 0.8), (0, -0.4, 1.0), (1.1, 0, 0.8)]:
        d.ellipse([cx + dx * r - s * r, cy + dy * r - s * r,
                   cx + dx * r + s * r, cy + dy * r + s * r], fill=fill, outline=ink, width=max(3, r // 14))


def draw_sprout(d, cx, cy, h, ink, leaf=(150, 190, 150)):
    d.line([cx, cy, cx, cy - h], fill=ink, width=max(3, h // 28))
    d.ellipse([cx - h * 0.55, cy - h - h * 0.35, cx + h * 0.05, cy - h + h * 0.25],
              fill=leaf, outline=ink, width=max(3, h // 30))
    d.ellipse([cx + h * 0.05, cy - h - h * 0.35, cx + h * 0.65, cy - h + h * 0.25],
              fill=leaf, outline=ink, width=max(3, h // 30))


# ---------- cover: 240x240 (2x canvas -> downscale) ----------
base = Image.open(os.path.join(FR, "base_clean.png")).convert("RGBA")
bg = sample_bg(base.convert("RGB"), (10, 10, 40, 40))
S = 480
cov = Image.new("RGB", (S, S), bg)

scale = 330 / base.height
op = base.resize((int(base.width * scale), 330), Image.LANCZOS)
cov.paste(op, ((S - op.width) // 2, S - 330 + 10), op)

d = ImageDraw.Draw(cov)
f_title = find_font(92)
tw = d.textlength(NAME, font=f_title)
pad, ty = 26, 22
d.rounded_rectangle(
    [(S - tw) // 2 - pad, ty - 10, (S + tw) // 2 + pad, ty + 104],
    radius=30, fill=(255, 255, 255), outline=INK, width=6)
d.text(((S - tw) / 2, ty - 4), NAME, font=f_title, fill=INK)

cov = cov.resize((240, 240), Image.LANCZOS)
cov.save(os.path.join(OUT, "cover.png"))
print("cover.png", cov.size, os.path.getsize(os.path.join(OUT, "cover.png")), "bytes")

# ---------- icon: 50x50 (downscaled from cover) ----------
icon = cov.resize((50, 50), Image.LANCZOS)
icon.save(os.path.join(OUT, "icon.png"))
print("icon.png", icon.size, os.path.getsize(os.path.join(OUT, "icon.png")), "bytes")

# ---------- banner: 750x400 with pack title on the left ----------
op_full = Image.open(os.path.join(FR, "base_clean.png")).convert("RGBA")
CROP = (220, 40, 804, 1000)   # centered full-body region of the square base
char = op_full.crop(CROP)
char = char.crop(char.getbbox())  # trim transparent padding so the character fills its box

W, H = 1500, 800
CH = 700
s = CH / char.height
char = char.resize((int(char.width * s), CH), Image.LANCZOS)
canvas = Image.new("RGB", (W, H), bg)
# doodles positioned clear of title text block (x<720, y 280-570)
draw_clock(ImageDraw.Draw(canvas), 190, 165, 58, INK)
draw_cloud(ImageDraw.Draw(canvas), 620, 690, 52, INK)
draw_sprout(ImageDraw.Draw(canvas), 430, 745, 85, INK)
cx = W - char.width - 60
cy = H - 20 - CH
canvas.paste(char, (cx, cy), char)

db = ImageDraw.Draw(canvas)
f_big = find_font(150)
f_sub = find_font(56)
db.text((150, 300), NAME, font=f_big, fill=INK)
db.text((158, 500), "PROFESSIONAL SLACKER", font=f_sub, fill=SOFT)

banner = canvas.resize((750, 400), Image.LANCZOS)
bp = os.path.join(OUT, "banner_pack.jpg")
q = 85
banner.save(bp, quality=q)
while os.path.getsize(bp) > 80 * 1024 and q > 40:
    q -= 10
    banner.save(bp, quality=q)
print("banner_pack.jpg", banner.size, os.path.getsize(bp), "bytes (q=%d)" % q)
