#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Process one generated frame into a real transparent-bg sticker PNG.

1. If the image already has real alpha (some pixel a<250): keep it.
   Otherwise the "transparent" bg was baked as an opaque checkerboard:
   flood-fill from the 4 corners + edge midpoints with a tolerance that
   covers both checker tones, then mark that region alpha=0.
   The character's bold dark outline stops the bleed.
2. Defringe: opaque pixels adjacent to transparency whose color is close
   to the checker tones get wiped (removes AA halo).
3. Wipe the generator watermark region (x>0.83w, y>0.92h) entirely.

Usage: python process_frame.py in.png out.png [report.txt]
"""
import sys
from collections import Counter
from PIL import Image, ImageDraw

CHECKER_TONES = []


def border_tones(im):
    w, h = im.size
    px = im.load()
    c = Counter()
    for x in range(0, w, 7):
        c[px[x, 0][:3]] += 1
        c[px[x, h - 1][:3]] += 1
    for y in range(0, h, 7):
        c[px[0, y][:3]] += 1
        c[px[w - 1, y][:3]] += 1
    tones = [col for col, _ in c.most_common(4)]
    return tones[:2]


def diff(a, b):
    return abs(a[0] - b[0]) + abs(a[1] - b[1]) + abs(a[2] - b[2])


def process(path_in, path_out, report=None):
    im = Image.open(path_in).convert("RGBA")
    w, h = im.size
    px = im.load()
    lines = [f"in={path_in} size={w}x{h}"]

    has_alpha = any(px[x, y][3] < 250 for x in range(0, w, 13) for y in range(0, h, 13))
    lines.append(f"real_alpha={has_alpha}")

    if not has_alpha:
        CHECKER_TONES[:] = border_tones(im)
        lines.append(f"checker_tones={CHECKER_TONES}")
        t0 = CHECKER_TONES[0] if CHECKER_TONES else (255, 255, 255)
        t1 = CHECKER_TONES[1] if len(CHECKER_TONES) > 1 else t0
        thresh = max(diff(t0, t1) + 60, 120)
        lines.append(f"flood_thresh={thresh}")
        rgb = im.convert("RGB")
        magenta = (255, 0, 255)
        seeds = [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1),
                 (w // 2, 0), (w // 2, h - 1), (0, h // 2), (w - 1, h // 2)]
        for s in seeds:
            try:
                ImageDraw.floodfill(rgb, s, magenta, thresh=thresh)
            except Exception as e:
                lines.append(f"seed_fail={s}:{e}")
        rpx = rgb.load()
        cleared = 0
        for y in range(h):
            for x in range(w):
                if rpx[x, y] == magenta:
                    r, g, b, a = px[x, y]
                    px[x, y] = (r, g, b, 0)
                    cleared += 1
        lines.append(f"bg_cleared={cleared}")
        # defringe: near-checker pixels touching transparency
        fringe = 0
        for y in range(h):
            for x in range(w):
                r, g, b, a = px[x, y]
                if a == 0:
                    continue
                if (x > 0 and px[x - 1, y][3] == 0) or (x < w - 1 and px[x + 1, y][3] == 0) \
                   or (y > 0 and px[x, y - 1][3] == 0) or (y < h - 1 and px[x, y + 1][3] == 0):
                    if any(diff((r, g, b), t) < 100 for t in CHECKER_TONES):
                        px[x, y] = (r, g, b, 0)
                        fringe += 1
        lines.append(f"fringe_cleared={fringe}")

    # watermark wipe
    x0, y0 = int(w * 0.83), int(h * 0.92)
    wiped = 0
    for y in range(y0, h):
        for x in range(x0, w):
            if px[x, y][3] != 0:
                r, g, b, a = px[x, y]
                px[x, y] = (r, g, b, 0)
                wiped += 1
    lines.append(f"watermark_wiped={wiped} region=({x0},{y0})-({w},{h})")

    im.save(path_out)
    lines.append(f"out={path_out}")
    if report:
        with open(report, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
    return lines


if __name__ == "__main__":
    rep = sys.argv[3] if len(sys.argv) > 3 else None
    for ln in process(sys.argv[1], sys.argv[2], rep):
        print(ln)
