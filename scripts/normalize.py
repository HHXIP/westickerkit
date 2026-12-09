#!/usr/bin/env python3
"""统一表情包尺寸：裁白边、主体等大、居中贴到统一画布。

十几张图生成出来，主体大小往往不一致。不处理直接拼在一起，
像十六张拼贴画。这个脚本把它们拉到同一个视觉标准上。

用法：
    python normalize.py --dir ./raw --out ./out --size 240
    python normalize.py --dir ./raw --out ./out --bg transparent

依赖：Pillow
"""

import argparse
import sys
from pathlib import Path

try:
    from PIL import Image, ImageChops
except ImportError:
    sys.exit("需要 Pillow：pip install Pillow")

EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}


def find_bbox(im, thr=14):
    """找主体边界。优先用 alpha，否则按与背景色的差异算。"""
    if im.mode in ("RGBA", "LA"):
        a = im.convert("RGBA").getchannel("A")
        lo, _ = a.getextrema()
        if lo < 250:
            bb = a.getbbox()
            if bb:
                return bb

    rgb = im.convert("RGB")
    w, h = rgb.size
    corners = [
        rgb.getpixel((0, 0)),
        rgb.getpixel((w - 1, 0)),
        rgb.getpixel((0, h - 1)),
        rgb.getpixel((w - 1, h - 1)),
    ]
    bg = tuple(sorted(c[i] for c in corners)[1] for i in range(3))
    diff = ImageChops.difference(rgb, Image.new("RGB", rgb.size, bg)).convert("L")
    mask = diff.point(lambda v: 255 if v > thr else 0)

    # 缩 8 倍再找边界，压掉零星噪点
    s = 8
    small = mask.resize((max(1, w // s), max(1, h // s)), Image.BOX)
    bb = small.point(lambda v: 255 if v > 40 else 0).getbbox()
    if not bb:
        return (0, 0, w, h)
    return (bb[0] * s, bb[1] * s, min(w, bb[2] * s), min(h, bb[3] * s))


def expand(bb, w, h, ratio=0.02):
    """给边界留一点余量，别把描边切掉。"""
    pad_x = max(2, int((bb[2] - bb[0]) * ratio))
    pad_y = max(2, int((bb[3] - bb[1]) * ratio))
    return (
        max(0, bb[0] - pad_x),
        max(0, bb[1] - pad_y),
        min(w, bb[2] + pad_x),
        min(h, bb[3] + pad_y),
    )


def median(vals):
    vals = sorted(vals)
    n = len(vals)
    if n == 0:
        return 1
    return vals[n // 2] if n % 2 else (vals[n // 2 - 1] + vals[n // 2]) // 2


def whiten_background(img, min_bg=200):
    """把偏灰/偏米色的背景整体增益到纯白。

    AI 出的"白底"常是 242~251 的灰白或米色（实测极特写那张四角是 242,235,227），
    只换主体外的画布没用——主体 crop 内部的浅色底会一起带过来，缩到 240 就发脏。
    整图乘增益比抠背景稳：不切边、不让淡笔触出毛刺。背景本来就够白就原样返回。
    """
    w, h = img.size
    s = max(4, min(w, h) // 24)
    boxes = [(0, 0, s, s), (w - s, 0, w, s), (0, h - s, s, h), (w - s, h - s, w, h)]
    px = []
    for b in boxes:
        px.extend(list(img.crop(b).convert("RGB").getdata()))
    if not px:
        return img
    bg = sum(sorted(c[i] for c in px)[len(px) // 2] for i in range(3)) / 3
    if bg < min_bg or bg >= 255:
        return img
    g = 255.0 / bg
    lut = bytes(min(255, int(v * g + 0.5)) for v in range(256)) * 3
    return img.convert("RGB").point(lut)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True, help="源图目录")
    ap.add_argument("--out", required=True, help="输出目录")
    ap.add_argument("--size", type=int, default=240, help="画布边长，默认 240")
    ap.add_argument("--bg", choices=["white", "transparent"], default="white")
    ap.add_argument("--padding", type=float, default=0.08, help="四周留白比例，默认 0.08")
    ap.add_argument("--thr", type=int, default=14, help="背景判定阈值，默认 14")
    ap.add_argument("--whiten-bg", action="store_true",
                    help="把偏灰/偏米色的底整体增益到纯白。AI 出的白底常是 242~251，建议开")
    ap.add_argument("--report", action="store_true", help="打印每张的主体尺寸")
    args = ap.parse_args()

    src, dst = Path(args.dir), Path(args.out)
    files = sorted(p for p in src.iterdir() if p.suffix.lower() in EXTS)
    if not files:
        sys.exit(f"{src} 里没找到图片")

    subjects = []
    for f in files:
        im = Image.open(f)
        if im.mode != "RGBA":
            im = im.convert("RGBA")
        w, h = im.size
        bb = expand(find_bbox(im, args.thr), w, h)
        sub = im.crop(bb)
        if args.whiten_bg:
            sub = whiten_background(sub).convert("RGBA")
        subjects.append((f, sub))

    # 按主体高度中位数统一缩放，避免一张举手把整套拉小
    target_h = int(args.size * (1 - 2 * args.padding))
    base_h = median([s.size[1] for _, s in subjects])

    dst.mkdir(parents=True, exist_ok=True)
    stale = [p for p in dst.iterdir() if p.suffix.lower() in EXTS]
    if stale:
        print(f"注意：{dst} 里已有 {len(stale)} 张旧图，同名会覆盖，不同名的会留着。建议换个干净的输出目录。")

    for f, sub in subjects:
        scale = target_h / base_h
        nw, nh = max(1, int(sub.size[0] * scale)), max(1, int(sub.size[1] * scale))

        # 只有真的出画才压，压太多会让矮胖的那几张比别人小一圈
        limit = int(args.size * 0.92)
        if nw > limit:
            k = limit / nw
            nw, nh = max(1, int(nw * k)), max(1, int(nh * k))
        if nh > limit:
            k = limit / nh
            nw, nh = max(1, int(nw * k)), max(1, int(nh * k))

        sub = sub.resize((nw, nh), Image.LANCZOS)

        if args.bg == "white":
            canvas = Image.new("RGB", (args.size, args.size), (255, 255, 255))
            if sub.mode == "RGBA":
                canvas.paste(sub, ((args.size - nw) // 2, (args.size - nh) // 2), sub)
            else:
                canvas.paste(sub, ((args.size - nw) // 2, (args.size - nh) // 2))
        else:
            canvas = Image.new("RGBA", (args.size, args.size), (0, 0, 0, 0))
            canvas.paste(sub, ((args.size - nw) // 2, (args.size - nh) // 2), sub)

        out_path = dst / (f.stem + ".png")
        canvas.save(out_path)

        if args.report:
            print(f"{f.name}  主体 {sub.size[0]}x{sub.size[1]}  ->  {out_path.name}")

    print(f"完成：{len(subjects)} 张 -> {dst}")


if __name__ == "__main__":
    main()
