#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build WeChat sticker REWARD (赞赏) assets.

- 赞赏引导图 guide : 750x560, character with paw extended + food bowl
- 赞赏致谢图 thanks: 750x750, eyes-closed character + thanks text + hearts

Requires transparent action frames (run them through process_frame.py
first if they came from an image generator):
- guide_frame : a "paw extended / offering" pose, real transparency
- thanks_frame: a "eyes closed / content" pose, real transparency

Usage:
  python build_reward_assets.py <frames_dir> <out_dir> [PACK_NAME] \
        [GUIDE_FRAME] [THANKS_FRAME]
  PACK_NAME defaults to env WECHAT_PACK_NAME or "表情包".
  GUIDE_FRAME / THANKS_FRAME default to frame21_t.png / frame06_t.png.

Outputs into <out_dir>:
  reward_guide.jpg / reward_thanks.jpg
"""
import os
import sys
from PIL import Image, ImageDraw, ImageFont

FR, OUT = sys.argv[1], sys.argv[2]
NAME = sys.argv[3] if len(sys.argv) > 3 else os.environ.get("WECHAT_PACK_NAME", "表情包")
GUIDE = sys.argv[4] if len(sys.argv) > 4 else "frame21_t.png"
THANKS = sys.argv[5] if len(sys.argv) > 5 else "frame06_t.png"

INK = (90, 88, 86)
SOFT = (170, 166, 160)
CREAM = (245, 242, 236)   # fallback page background; unified with pack banner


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


def draw_bowl(d, cx, cy, s, ink, rice=(255, 255, 255), bowl=(200, 198, 195)):
    d.ellipse([cx - s, cy - s * 0.75, cx + s, cy + s * 0.35], fill=rice, outline=ink, width=max(3, s // 12))
    for gx, gy in [(-0.5, -0.25), (0, -0.45), (0.5, -0.25), (-0.15, -0.05), (0.3, -0.02)]:
        d.ellipse([cx + gx * s - s * 0.08, cy + gy * s - s * 0.05,
                   cx + gx * s + s * 0.08, cy + gy * s + s * 0.05], fill=bowl)
    d.pieslice([cx - s, cy - s * 0.55, cx + s, cy + s * 1.05], 0, 180, fill=bowl, outline=ink, width=max(3, s // 12))
    d.arc([cx - s, cy - s * 0.55, cx + s, cy + s * 1.05], 20, 160, fill=rice, width=max(3, s // 14))


def draw_hearts(d, pts, col=(235, 150, 150)):
    for hx, hy, hs in pts:
        d.ellipse([hx - hs, hy - hs * 0.6, hx, hy + hs * 0.6], fill=col)
        d.ellipse([hx, hy - hs * 0.6, hx + hs, hy + hs * 0.6], fill=col)
        d.polygon([(hx - hs, hy - hs * 0.1), (hx + hs, hy - hs * 0.1), (hx, hy + hs)], fill=col)


# ---------- guide: 750x560 (2x = 1500x1120) ----------
op21 = Image.open(os.path.join(FR, GUIDE)).convert("RGBA")
W, H = 1500, 1120
cv = Image.new("RGB", (W, H), CREAM)
CH = 880
s = CH / op21.height
op = op21.resize((int(op21.width * s), CH), Image.LANCZOS)
op_x, op_y = 760, H - CH - 20
cv.paste(op, (op_x, op_y), op)

d = ImageDraw.Draw(cv)
f1 = find_font(150)
f2 = find_font(170)
f_sub = find_font(60)
d.text((140, 280), "投喂一只", font=f1, fill=INK)
d.text((140, 460), NAME, font=f2, fill=INK)
d.text((146, 690), "它已经很努力了", font=f_sub, fill=SOFT)
draw_bowl(d, 360, H - 170, 130, INK)

guide = cv.resize((750, 560), Image.LANCZOS)
gp = os.path.join(OUT, "reward_guide.jpg")
q = 88
guide.save(gp, quality=q)
while os.path.getsize(gp) > 500 * 1024 and q > 50:
    q -= 10
    guide.save(gp, quality=q)
print("reward_guide.jpg", guide.size, os.path.getsize(gp), "bytes (q=%d)" % q)

# ---------- thanks: 750x750 (2x = 1500x1500) ----------
op06 = Image.open(os.path.join(FR, THANKS)).convert("RGBA")
op06 = op06.crop(op06.getbbox())  # trim transparent padding
TH = 1500
tcv = Image.new("RGB", (TH, TH), CREAM)
CH2 = 760
s2 = CH2 / op06.height
op2 = op06.resize((int(op06.width * s2), CH2), Image.LANCZOS)
tcv.paste(op2, ((TH - op2.width) // 2, TH - CH2 - 30), op2)

dt = ImageDraw.Draw(tcv)
ft = find_font(210)
fs = find_font(76)
t1 = "谢谢投喂"
w1 = dt.textlength(t1, font=ft)
dt.text(((TH - w1) / 2, 220), t1, font=ft, fill=INK)
t2 = "来自一只%s的感谢" % NAME
w2 = dt.textlength(t2, font=fs)
dt.text(((TH - w2) / 2, 520), t2, font=fs, fill=SOFT)
draw_hearts(dt, [(330, 150, 26), (1170, 170, 30), (300, 420, 20), (1200, 400, 22)])

thanks = tcv.resize((750, 750), Image.LANCZOS)
tp = os.path.join(OUT, "reward_thanks.jpg")
q = 88
thanks.save(tp, quality=q)
while os.path.getsize(tp) > 500 * 1024 and q > 50:
    q -= 10
    thanks.save(tp, quality=q)
print("reward_thanks.jpg", thanks.size, os.path.getsize(tp), "bytes (q=%d)" % q)
