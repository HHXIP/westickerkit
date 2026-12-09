#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
微信表情专辑整理脚本
读取原始生成图 + manifest JSON，统一为微信表情专辑规范要求的
尺寸 / 格式 / 文件大小，并使用中文文件名输出，最后生成清单文件。

用法:
  python build_album.py --raw-dir <原始图目录> --out-dir <最终目录> \
                        --manifest <manifest.json> [--count 9] [--patch-watermark]

manifest.json 结构:
{
  "album_name": "元气小甜豆",
  "album_intro": "……",
  "copyright": "豆浆一碗",
  "appreciation_text": "小甜豆这么可爱，赏一个呗？",   # 赞赏引导语 5~15 汉字
  "count": 9,
  "stickers": [ {"name":"开心大笑","meaning":"开心"}, ... ]
}
原始图目录需包含: sticker_01.png..sticker_09.png, banner.png, cover.png,
icon.png, guide.png(赞赏引导图), thank.png(赞赏致谢图)
"""
import argparse
import json
import os
import re
import sys
from collections import deque

# ---- 自动安装 Pillow（隔离环境，失败仅提示） ----
try:
    from PIL import Image
except ImportError:
    import subprocess
    print("[build_album] 未检测到 Pillow，尝试自动安装……")
    try:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "--quiet", "Pillow"])
        from PIL import Image
    except Exception as e:  # noqa
        print(f"[build_album] 自动安装失败，请手动执行: {sys.executable} -m pip install Pillow\n错误: {e}")
        sys.exit(1)


# 规范尺寸 / 上限（详见 references/spec.md）
STICKER_SIZE = (240, 240)
STICKER_MAX_KB = 500
BANNER_SIZE = (750, 400)
BANNER_MAX_KB = 500
COVER_SIZE = (240, 240)
COVER_MAX_KB = 500
ICON_SIZE = (50, 50)
ICON_MAX_KB = 100
GUIDE_SIZE = (750, 560)        # 赞赏引导图
GUIDE_MAX_KB = 500
THANK_SIZE = (750, 750)        # 赞赏致谢图
THANK_MAX_KB = 500

# 中文文件名映射
STICKER_DIR = "表情"
BANNER_NAME = "横幅.png"
COVER_NAME = "封面.png"
ICON_NAME = "图标.png"
GUIDE_NAME = "引导图.png"
THANK_NAME = "致谢图.png"
MANIFEST_NAME = "表情清单.csv"
INFO_NAME = "专辑信息.txt"

_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def safe_name(name):
    """清洗文件名中的非法字符（Windows）。"""
    return _ILLEGAL.sub("", (name or "未命名").strip())


def _center_crop(im, target):
    """按目标宽高比中心裁剪，避免拉伸变形。"""
    tw, th = target
    w, h = im.size
    src_ratio = w / h
    dst_ratio = tw / th
    if src_ratio > dst_ratio:
        new_w = int(h * dst_ratio)
        x = (w - new_w) // 2
        im = im.crop((x, 0, x + new_w, h))
    else:
        new_h = int(w / dst_ratio)
        y = (h - new_h) // 2
        im = im.crop((0, y, w, y + new_h))
    return im.resize((tw, th), Image.LANCZOS)


def patch_corner_watermark(im, region=(0.80, 0.92, 1.0, 1.0)):
    """用左侧同行背景色填充右下角水印区域（适合纯色/渐变背景）。
    region 为相对坐标 (x0, y0, x1, y1)。"""
    w, h = im.size
    x0, y0, x1, y1 = int(w * region[0]), int(h * region[1]), int(w * region[2]), int(h * region[3])
    x0 = max(0, x0)
    px = im.load()
    sample_x = max(0, x0 - max(8, int(w * 0.06)))
    for y in range(y0, min(y1, h)):
        rs = gs = bs = as_ = n = 0
        for x in range(sample_x, x0):
            p = px[x, y]
            rs += p[0]; gs += p[1]; bs += p[2]
            as_ += p[3] if len(p) > 3 else 255
            n += 1
        if n == 0:
            continue
        fill = (rs // n, gs // n, bs // n, as_ // n)
        for x in range(x0, min(x1, w)):
            px[x, y] = fill
    return im


def keep_largest_component(im):
    """清除透明图中的杂散不透明像素（抠图边缘伪影），只保留最大连通域。"""
    w, h = im.size
    px = im.load()
    seen = [[False] * w for _ in range(h)]
    best = []
    for sy in range(h):
        for sx in range(w):
            if seen[sy][sx] or px[sx, sy][3] == 0:
                seen[sy][sx] = True
                continue
            comp = []
            q = deque([(sx, sy)])
            seen[sy][sx] = True
            while q:
                x, y = q.popleft()
                comp.append((x, y))
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    nx, ny = x + dx, y + dy
                    if 0 <= nx < w and 0 <= ny < h and not seen[ny][nx] and px[nx, ny][3] != 0:
                        seen[ny][nx] = True
                        q.append((nx, ny))
            if len(comp) > len(best):
                best = comp
    keep = set(best)
    for y in range(h):
        for x in range(w):
            if px[x, y][3] != 0 and (x, y) not in keep:
                px[x, y] = (0, 0, 0, 0)
    return im


PATCH = {"enabled": False}


def _maybe_patch(im):
    return patch_corner_watermark(im) if PATCH["enabled"] else im


def process_sticker(src, dst):
    im = Image.open(src).convert("RGBA")
    im = _maybe_patch(im)
    im = _center_crop(im, STICKER_SIZE)
    im.save(dst, "PNG")
    return dst


def process_banner(src, dst):
    # 横幅：不透明、无透明底
    im = Image.open(src).convert("RGB")
    im = _maybe_patch(im)
    im = _center_crop(im, BANNER_SIZE)
    im.save(dst, "JPEG", quality=88)
    return dst


def process_transparent(src, dst, size):
    # 封面 / 图标：保留透明底，并清理抠图杂散像素
    im = Image.open(src).convert("RGBA")
    im = _maybe_patch(im)
    im = _center_crop(im, size)
    im = keep_largest_component(im)
    im.save(dst, "PNG")
    return dst


def process_opaque(src, dst, size):
    # 引导图 / 致谢图：不透明
    im = Image.open(src).convert("RGB")
    im = _maybe_patch(im)
    im = _center_crop(im, size)
    im.save(dst, "JPEG", quality=88)
    return dst


def check_size(path, max_kb):
    kb = os.path.getsize(path) / 1024.0
    if kb > max_kb:
        print(f"  [警告] {os.path.basename(path)} 大小 {kb:.0f}KB 超出 {max_kb}KB 上限，提交前需压缩")
    else:
        print(f"  [ok] {os.path.basename(path)} {kb:.0f}KB")


def main():
    ap = argparse.ArgumentParser(description="微信表情专辑整理脚本")
    ap.add_argument("--raw-dir", required=True, help="原始生成图目录")
    ap.add_argument("--out-dir", required=True, help="最终专辑目录")
    ap.add_argument("--manifest", required=True, help="manifest JSON 路径")
    ap.add_argument("--count", type=int, default=9, help="表情图数量，默认 9")
    ap.add_argument("--patch-watermark", action="store_true",
                    help="修补图片右下角水印区域（用同行左侧背景色填充）")
    args = ap.parse_args()

    PATCH["enabled"] = args.patch_watermark

    with open(args.manifest, encoding="utf-8") as f:
        meta = json.load(f)

    count = args.count or meta.get("count", 9)
    os.makedirs(args.out_dir, exist_ok=True)
    stickers_dir = os.path.join(args.out_dir, STICKER_DIR)
    os.makedirs(stickers_dir, exist_ok=True)

    print(f"[build_album] 开始整理到: {args.out_dir}")

    # 表情图（中文文件名 = 表情名称）
    stickers = meta.get("stickers", [])
    for i in range(1, count + 1):
        src = os.path.join(args.raw_dir, f"sticker_{i:02d}.png")
        if not os.path.exists(src):
            src = os.path.join(args.raw_dir, f"sticker_{i:02d}.jpg")
        if not os.path.exists(src):
            print(f"  [缺失] 未找到 sticker_{i:02d}，跳过")
            continue
        name = safe_name(stickers[i - 1].get("name", f"表情{i}")) if i - 1 < len(stickers) else f"表情{i}"
        dst = os.path.join(stickers_dir, f"{name}.png")
        process_sticker(src, dst)
        check_size(dst, STICKER_MAX_KB)

    # 横幅
    banner_src = os.path.join(args.raw_dir, "banner.png")
    if not os.path.exists(banner_src):
        banner_src = os.path.join(args.raw_dir, "banner.jpg")
    if os.path.exists(banner_src):
        banner_dst = os.path.join(args.out_dir, BANNER_NAME)
        process_banner(banner_src, banner_dst)
        check_size(banner_dst, BANNER_MAX_KB)
    else:
        print("  [缺失] 未找到 banner")

    # 封面（透明）
    cover_src = os.path.join(args.raw_dir, "cover.png")
    if not os.path.exists(cover_src):
        cover_src = os.path.join(args.raw_dir, "cover.jpg")
    if os.path.exists(cover_src):
        cover_dst = os.path.join(args.out_dir, COVER_NAME)
        process_transparent(cover_src, cover_dst, COVER_SIZE)
        check_size(cover_dst, COVER_MAX_KB)
    else:
        print("  [缺失] 未找到 cover")

    # 图标（透明）
    icon_src = os.path.join(args.raw_dir, "icon.png")
    if not os.path.exists(icon_src):
        icon_src = os.path.join(args.raw_dir, "icon.jpg")
    if os.path.exists(icon_src):
        icon_dst = os.path.join(args.out_dir, ICON_NAME)
        process_transparent(icon_src, icon_dst, ICON_SIZE)
        check_size(icon_dst, ICON_MAX_KB)
    else:
        print("  [缺失] 未找到 icon")

    # 赞赏引导图 750×560
    guide_src = os.path.join(args.raw_dir, "guide.png")
    if not os.path.exists(guide_src):
        guide_src = os.path.join(args.raw_dir, "guide.jpg")
    if os.path.exists(guide_src):
        guide_dst = os.path.join(args.out_dir, GUIDE_NAME)
        process_opaque(guide_src, guide_dst, GUIDE_SIZE)
        check_size(guide_dst, GUIDE_MAX_KB)
    else:
        print("  [缺失] 未找到 guide")

    # 赞赏致谢图 750×750
    thank_src = os.path.join(args.raw_dir, "thank.png")
    if not os.path.exists(thank_src):
        thank_src = os.path.join(args.raw_dir, "thank.jpg")
    if os.path.exists(thank_src):
        thank_dst = os.path.join(args.out_dir, THANK_NAME)
        process_opaque(thank_src, thank_dst, THANK_SIZE)
        check_size(thank_dst, THANK_MAX_KB)
    else:
        print("  [缺失] 未找到 thank")

    # 清单：表情清单.csv
    csv_path = os.path.join(args.out_dir, MANIFEST_NAME)
    with open(csv_path, "w", encoding="utf-8-sig") as f:
        f.write("序号,文件名,表情名称,含义词\n")
        for idx, s in enumerate(stickers[:count], start=1):
            name = safe_name(s.get("name", f"表情{idx}")) if idx - 1 < len(stickers) else f"表情{idx}"
            meaning = s.get("meaning", "")
            f.write(f"{idx},{STICKER_DIR}/{name}.png,{name},{meaning}\n")
    print(f"  [ok] 已生成清单 {csv_path}")

    # 专辑信息（含赞赏引导语）
    info_path = os.path.join(args.out_dir, INFO_NAME)
    with open(info_path, "w", encoding="utf-8") as f:
        f.write(f"表情名称：{meta.get('album_name','')}\n")
        f.write(f"表情介绍：{meta.get('album_intro','')}\n")
        f.write(f"版权信息：{meta.get('copyright','')}\n")
        f.write(f"赞赏引导语：{meta.get('appreciation_text','')}\n")
    print(f"  [ok] 已生成专辑信息 {info_path}")

    print("[build_album] 完成。提交前请在微信表情开放平台再核对一次尺寸与文案。")


if __name__ == "__main__":
    main()
