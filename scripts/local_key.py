#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
本地抠图 / 重构图工具（无需云端 matting，适用于「棋盘格背景」或纯色背景的生成图）。

背景说明：图像生成工具传 background=transparent 常常不生效——返回的仍是 RGB，
并把「透明棋盘格」直接画进画面。此时最省事、最锐利的做法是：
让提示词显式要求「灰白棋盘格背景」，再用本脚本从四边 flood fill 抠掉。

用法示例：
  # 表情图：修水印 + 抠透明 + 按主体裁切后贴到正方形画布（留白少）
  python local_key.py --in s.png --out s_key.png --patch-watermark --square-pad 1.05

  # 图标：抠透明 + 只取主体上部 60%（仅头部）
  python local_key.py --in ref.png --out icon.png --patch-watermark --head-crop 0.60 --square-pad 1.02

  # 只抠图不改构图（保留原始画幅）
  python local_key.py --in s.png --out s_key.png --square-pad 0

依赖：Pillow
"""
import argparse
import os
from collections import deque

from PIL import Image, ImageFilter

WM_BOX = (0.775, 0.895, 1.0, 1.0)   # 右下角水印角标相对区域


def patch_watermark(im, box=WM_BOX, blur=6):
    """按行用左侧背景色平滑填补右下角水印区域。"""
    im = im.convert("RGB").copy()
    w, h = im.size
    px = im.load()
    x0, y0 = int(w * box[0]), int(h * box[1])
    x1, y1 = int(w * box[2]), int(h * box[3])
    for y in range(y0, min(y1, h)):
        xs = max(0, x0 - 34)
        rs = gs = bs = n = 0
        for x in range(xs, x0):
            p = px[x, y]
            rs += p[0]; gs += p[1]; bs += p[2]; n += 1
        fill = (rs // n, gs // n, bs // n) if n else (255, 255, 255)
        for x in range(x0, min(x1, w)):
            px[x, y] = fill
    if blur:
        region = im.crop((max(0, x0 - 12), max(0, y0 - 12), x1, y1))
        region = region.filter(ImageFilter.GaussianBlur(blur))
        im.paste(region, (max(0, x0 - 12), max(0, y0 - 12)))
    return im


def key_background(im, tol=26, erode=True):
    """从四边 flood fill 抠背景：把与边缘同色的连通区域设为透明。"""
    im = im.convert("RGB")
    w, h = im.size
    px = im.load()

    refs = set()
    ring = 2
    for x in range(w):
        for y in list(range(ring)) + list(range(h - ring, h)):
            refs.add(px[x, y])
    for y in range(h):
        for x in list(range(ring)) + list(range(w - ring, w)):
            refs.add(px[x, y])
    refs = list(refs)

    t2 = tol * tol
    cache = {}

    def is_bg(p):
        key = (p[0] >> 2, p[1] >> 2, p[2] >> 2)
        v = cache.get(key)
        if v is None:
            v = any((p[0] - r[0]) ** 2 + (p[1] - r[1]) ** 2 + (p[2] - r[2]) ** 2 <= t2 for r in refs)
            cache[key] = v
        return v

    bg = bytearray(w * h)
    q = deque()
    for x in range(w):
        for y in (0, h - 1):
            if not bg[y * w + x] and is_bg(px[x, y]):
                bg[y * w + x] = 1; q.append((x, y))
    for y in range(h):
        for x in (0, w - 1):
            if not bg[y * w + x] and is_bg(px[x, y]):
                bg[y * w + x] = 1; q.append((x, y))
    while q:
        x, y = q.popleft()
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nx, ny = x + dx, y + dy
            if 0 <= nx < w and 0 <= ny < h and not bg[ny * w + nx] and is_bg(px[nx, ny]):
                bg[ny * w + nx] = 1; q.append((nx, ny))

    alpha = Image.frombytes("L", (w, h), bytes(0 if b else 255 for b in bg))
    if erode:
        alpha = alpha.filter(ImageFilter.MinFilter(3))   # 收缩 1px，去抗锯齿暗边
    alpha = alpha.filter(ImageFilter.GaussianBlur(0.7))
    out = im.convert("RGBA")
    out.putalpha(alpha)
    return out


def square_canvas(rgba, pad=1.05):
    """按主体包围盒裁切，贴到透明正方形画布中央（减少留白）。pad<=0 表示不改构图。"""
    if pad <= 0:
        return rgba
    bbox = rgba.getchannel("A").getbbox()
    if not bbox:
        return rgba
    sub = rgba.crop(bbox)
    w, h = sub.size
    side = int(max(w, h) * pad)
    canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    canvas.paste(sub, ((side - w) // 2, (side - h) // 2), sub)
    return canvas


def main():
    ap = argparse.ArgumentParser(description="本地棋盘格/纯色背景抠图与重构图")
    ap.add_argument("--in-file", "--in", dest="in_file", required=True)
    ap.add_argument("--out", dest="out", required=True)
    ap.add_argument("--tol", type=int, default=26, help="背景色匹配容差，默认 26")
    ap.add_argument("--patch-watermark", action="store_true", help="先修掉水印角标（位置见 --wm-box）")
    ap.add_argument("--wm-box", default="%.3f,%.3f,%.3f,%.3f" % WM_BOX,
                    help="水印角标的相对位置 x0,y0,x1,y1（0~1），默认右下角 0.775,0.895,1.0,1.0；"
                         "水印在别处或大小不同时按实际改")
    ap.add_argument("--square-pad", type=float, default=1.05,
                    help="按主体裁切后贴到正方形画布的留白系数，0/负数=保持原画幅")
    ap.add_argument("--head-crop", type=float, default=0.0,
                    help=">0 时只保留主体上部的该比例（做聊天面板图标用，如 0.6）")
    args = ap.parse_args()

    try:
        box = tuple(float(v) for v in args.wm_box.split(","))
        assert len(box) == 4 and all(0 <= v <= 1 for v in box) and box[0] < box[2] and box[1] < box[3]
    except Exception:
        ap.error("--wm-box 要写成 x0,y0,x1,y1 四个 0~1 的数，如 0.775,0.895,1.0,1.0")
    im = Image.open(args.in_file)
    if args.patch_watermark:
        im = patch_watermark(im, box=box)
    rgba = key_background(im, tol=args.tol)

    if args.head_crop > 0:
        bb = rgba.getchannel("A").getbbox()
        if bb:
            cut = int((bb[3] - bb[1]) * args.head_crop)
            rgba = rgba.crop((bb[0], bb[1], bb[2], bb[1] + cut))

    rgba = square_canvas(rgba, pad=args.square_pad)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    rgba.save(args.out, "PNG")
    print("ok -> %s  %s  alpha=%s" % (args.out, rgba.size, rgba.getchannel("A").getextrema()))


if __name__ == "__main__":
    main()
