#!/usr/bin/env python3
"""把一套表情拼成一张预览图。

十六张单独看，看不出哪张废了。拼在一起，问题一眼就跳出来：
哪张主体偏小、哪张画风不一样、哪张动作看不出。

用法：
    python contact_sheet.py --dir ./out --out ./preview.png
    python contact_sheet.py --dir ./out --out ./preview.png --cols 4 --label

依赖：Pillow
"""

import argparse
import math
import sys
from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:
    sys.exit("需要 Pillow：pip install Pillow")

EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}

FONT_CANDIDATES = [
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "C:/Windows/Fonts/Deng.ttf",
    "/System/Library/Fonts/PingFang.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
]


def load_font(size):
    for p in FONT_CANDIDATES:
        if Path(p).exists():
            try:
                return ImageFont.truetype(p, size)
            except OSError:
                continue
    return ImageFont.load_default()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True, help="图片目录")
    ap.add_argument("--out", default="preview.png")
    ap.add_argument("--cols", type=int, default=4)
    ap.add_argument("--cell", type=int, default=200, help="单格边长")
    ap.add_argument("--label", action="store_true", help="在格子下方标文件名")
    ap.add_argument("--thread", type=int, default=0, help="每格描边粗细，0 为不描")
    args = ap.parse_args()

    src = Path(args.dir)
    files = sorted(p for p in src.iterdir() if p.suffix.lower() in EXTS)
    if not files:
        sys.exit(f"{src} 里没找到图片")

    gap, label_h = 14, 22 if args.label else 0
    rows = math.ceil(len(files) / args.cols)
    cw = args.cell
    W = args.cols * cw + (args.cols + 1) * gap
    H = rows * (cw + label_h) + (rows + 1) * gap

    sheet = Image.new("RGB", (W, H), (245, 245, 243))
    draw = ImageDraw.Draw(sheet)
    font = load_font(14) if args.label else None

    for i, f in enumerate(files):
        r, c = divmod(i, args.cols)
        x = gap + c * (cw + gap)
        y = gap + r * (cw + label_h + gap)

        draw.rectangle([x, y, x + cw, y + cw], fill=(255, 255, 255))

        im = Image.open(f).convert("RGBA")
        im.thumbnail((cw - 8, cw - 8), Image.LANCZOS)
        sheet.paste(im, (x + (cw - im.width) // 2, y + (cw - im.height) // 2), im)

        if args.thread > 0:
            draw.rectangle(
                [x, y, x + cw, y + cw],
                outline=(200, 200, 196), width=args.thread,
            )

        if args.label:
            text = f.stem
            box = draw.textbbox((0, 0), text, font=font)
            tw = box[2] - box[0]
            draw.text(
                (x + (cw - tw) // 2, y + cw + 4),
                text, font=font, fill=(90, 90, 88),
            )

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out)
    print(f"完成：{len(files)} 张拼成 {args.cols} 列 -> {out}  ({W}x{H})")


if __name__ == "__main__":
    main()
