#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
微信表情开放平台素材生成器 (WeChat Sticker Maker)

按最新上传规范一次性产出 6 类素材：
  1. 表情图        GIF 240x240, 8~24 张, 单张 <= 500KB
  2. 详情页横幅    PNG 750x400, 画面严禁任何文字
  3. 封面图        PNG 240x240, 透明底
  4. 聊天面板图标  PNG 50x50,   透明底, <= 100KB
  5. 赞赏引导图    PNG 750x560
  6. 赞赏致谢图    PNG 750x750

支持两种输入：
  - 宫格拼图（--image + --layout），如 4x4 的雪碧图
  - 已做好的单张素材目录（--frames），目录内 01.gif ... / *.png
"""

import argparse
import html
import io
import json
import os
import re
import shutil
import sys
import zipfile
from collections import deque

from PIL import Image, ImageDraw, ImageFilter, ImageSequence

try:
    from rembg import remove

    REMBG_AVAILABLE = True
except ImportError:
    REMBG_AVAILABLE = False

try:
    from check_pack import run as check_run
except ImportError:
    check_run = None


# ============================ 微信规范常量 ============================
STICKER_SIZE = 240          # 表情图边长
STICKER_MAX_KB = 500        # 表情图单张上限
MIN_STICKERS = 8            # 一套最少 8 张
MAX_STICKERS = 24           # 一套最多 24 张
COVER_SIZE = 240            # 封面图边长（透明底）
PANEL_ICON_SIZE = 50        # 聊天面板图标边长（透明底）
PANEL_ICON_MAX_KB = 100     # 聊天面板图标上限
BANNER_SIZE = (750, 400)    # 详情页横幅（禁止文字）
REWARD_GUIDE_SIZE = (750, 560)   # 赞赏引导图
REWARD_THANKS_SIZE = (750, 750)  # 赞赏致谢图

KEY_COLOR = (1, 254, 1)     # GIF 透明占位色（画面中几乎不会出现的荧光绿）


# ============================ 通用图像工具 ============================
def pad_square(img, bg=(255, 255, 255, 0)):
    """等比补边成正方形，避免把长方形直接 resize 成 240x240 导致拉伸变形。"""
    img = img.convert("RGBA")
    w, h = img.size
    if w == h:
        return img
    s = max(w, h)
    canvas = Image.new("RGBA", (s, s), bg)
    # 不传 mask：直接复制 RGBA 像素（含原 alpha），避免二次相乘导致半透明
    canvas.paste(img, ((s - w) // 2, (s - h) // 2))
    return canvas


def has_any_alpha(img):
    """是否存在任意透明像素（GIF 编码时决定要不要开透明索引）。"""
    return img.convert("RGBA").getextrema()[3][0] < 250


def alpha_ratio(img):
    """透明像素占比。"""
    hist = img.convert("RGBA").getchannel("A").histogram()
    return sum(hist[:250]) / max(1, sum(hist))


def is_transparent(img, threshold=0.05):
    """是否算「透明底」：必须有一定比例的透明像素，仅几个透明点不算。"""
    return alpha_ratio(img) >= threshold


def white_to_alpha(img, tol=32, feather=0.5):
    """
    背景转透明：从四角采样背景色，只清除「与边缘连通」且接近背景色的区域。
    连通域而非全局阈值，避免误伤主体内部的白色（白猫毛、白描边字等）。
    """
    img = img.convert("RGBA")
    w, h = img.size
    px = img.load()

    corners = [px[2, 2], px[w - 3, 2], px[2, h - 3], px[w - 3, h - 3]]
    bg = tuple(sorted(c[i] for c in corners)[len(corners) // 2] for i in range(3))

    def near_bg(x, y):
        r, g, b, a = px[x, y]
        return (a > 0 and abs(r - bg[0]) < tol
                and abs(g - bg[1]) < tol and abs(b - bg[2]) < tol)

    visited = bytearray(w * h)
    queue = deque()

    def seed(x, y):
        i = y * w + x
        if not visited[i] and near_bg(x, y):
            visited[i] = 1
            queue.append((x, y))

    for x in range(w):
        seed(x, 0)
        seed(x, h - 1)
    for y in range(h):
        seed(0, y)
        seed(w - 1, y)

    cleared = 0
    while queue:
        x, y = queue.popleft()
        px[x, y] = (255, 255, 255, 0)
        cleared += 1
        for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            if 0 <= nx < w and 0 <= ny < h:
                i = ny * w + nx
                if not visited[i] and near_bg(nx, ny):
                    visited[i] = 1
                    queue.append((nx, ny))

    if cleared and feather:
        alpha = img.getchannel("A").filter(ImageFilter.GaussianBlur(feather))
        img.putalpha(alpha)
    return img, cleared


def make_transparent(img, use_rembg=False):
    """产出透明底图像。已有 alpha 则直接返回；否则按指定方式抠底。"""
    img = img.convert("RGBA")
    if is_transparent(img):
        return img, "源图已透明"
    if use_rembg:
        if not REMBG_AVAILABLE:
            print("  [warn] rembg 未安装，回退到白底连通域抠图")
        else:
            try:
                out = remove(img, alpha_matting=True,
                             alpha_matting_foreground_threshold=240,
                             alpha_matting_background_threshold=10,
                             alpha_matting_erode_size=5)
                return out.convert("RGBA"), "rembg AI 抠图"
            except Exception as e:
                print(f"  [warn] rembg 失败({e})，回退到白底连通域抠图")
    out, cleared = white_to_alpha(img)
    if cleared == 0:
        return out, "未检测到白底（可能是深/彩色背景），请改用 --remove-bg 或提供透明源图"
    return out, "白底连通域抠图"


def fit(img, size):
    """等比补边 + 缩放。"""
    return pad_square(img).resize((size, size), Image.Resampling.LANCZOS)


# ============================ GIF 编码 ============================
def _encode_gif(frames, duration, colors, has_alpha):
    """把 RGBA 帧列表编码为 GIF 字节流（统一调色板 + 可选 1-bit 透明）。"""
    prepared = []
    for f in frames:
        f = f.convert("RGBA")
        if has_alpha:
            solid = Image.new("RGBA", f.size, KEY_COLOR + (255,))
            mask = f.getchannel("A").point(lambda a: 255 if a >= 128 else 0)
            solid.paste(f, (0, 0), mask)
            prepared.append(solid.convert("RGB"))
        else:
            prepared.append(f.convert("RGB"))

    sheet_w = prepared[0].width
    sheet_h = prepared[0].height
    sheet = Image.new("RGB", (sheet_w, sheet_h * len(prepared)))
    for i, f in enumerate(prepared):
        sheet.paste(f, (0, sheet_h * i))

    n_colors = max(2, colors - (1 if has_alpha else 0))
    pal_img = sheet.quantize(colors=n_colors, method=Image.Quantize.MEDIANCUT)
    if has_alpha:
        palette = bytearray(pal_img.getpalette()[: 3 * 256])
        palette[0:3] = bytes(KEY_COLOR)
        pal_img.putpalette(bytes(palette))

    q_frames = []
    for f, src in zip(prepared, frames):
        q = f.quantize(palette=pal_img, dither=Image.Dither.NONE)
        if has_alpha:
            mask = src.convert("RGBA").getchannel("A").point(lambda a: 255 if a < 128 else 0)
            q.paste(0, (0, 0, q.width, q.height), mask)
        q_frames.append(q)

    buf = io.BytesIO()
    kw = {"transparency": 0} if has_alpha else {}
    if len(q_frames) == 1:
        q_frames[0].save(buf, format="GIF", optimize=True, **kw)
    else:
        q_frames[0].save(buf, format="GIF", save_all=True,
                         append_images=q_frames[1:], duration=duration,
                         loop=0, disposal=2, optimize=True, **kw)
    return buf.getvalue()


def save_gif_under_limit(frames, duration, path, max_kb=STICKER_MAX_KB):
    """
    写 GIF 并保证 <= max_kb：优先降色数，仍超则抽帧，最后强制最小配置。
    返回 (字节数, 色数, 抽帧步长, 是否达标)。
    """
    has_alpha = any(has_any_alpha(f) for f in frames)
    best = None
    for colors in (256, 192, 128, 96, 64, 48, 32, 16):
        for step in (1, 2, 3, 4):
            subset = frames[::step] if step > 1 else frames
            if not subset:
                continue
            data = _encode_gif(subset, duration * step, colors, has_alpha)
            if len(data) <= max_kb * 1024:
                with open(path, "wb") as f:
                    f.write(data)
                return len(data), colors, step, True
            if best is None or len(data) < best[0]:
                best = (len(data), colors, step)
    # 兜底：写入最小的那一版，并明确报告不达标
    data, colors, step = best
    with open(path, "wb") as f:
        f.write(data)
    return data, colors, step, False


def save_png_under_limit(img, path, max_kb=None):
    """写 PNG；若限制体积则逐步降色（保留 alpha）。"""
    img = img.convert("RGBA")
    with open(path, "wb") as f:
        img.save(f, "PNG", optimize=True)
    if max_kb is None:
        return os.path.getsize(path), True
    size = os.path.getsize(path)
    if size <= max_kb * 1024:
        return size, True
    for colors in (256, 128, 64, 32, 16):
        q = img.quantize(colors=colors, method=Image.Quantize.FASTOCTREE).convert("RGBA")
        buf = io.BytesIO()
        q.save(buf, "PNG", optimize=True)
        if buf.tell() <= max_kb * 1024:
            with open(path, "wb") as f:
                f.write(buf.getvalue())
            return buf.tell(), True
    return size, False


# ============================ 无字拼贴（横幅 / 赞赏图） ============================
def gradient_bg(size, top, bottom):
    w, h = size
    bg = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(bg)
    for y in range(h):
        t = y / max(1, h - 1)
        d.line([(0, y), (w, y)],
               fill=tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)))
    return bg.convert("RGBA")


def make_collage(first_frames, size, top, bottom, columns=None, margin_ratio=0.06):
    """
    生成纯图无字拼贴。重要：详情页横幅严禁任何文字，此函数不绘制任何文本。
    """
    w, h = size
    bg = gradient_bg(size, top, bottom)
    imgs = list(first_frames)
    if not imgs:
        return bg
    n = len(imgs)
    cols = columns or min(n, 4 if w >= h else 3)
    rows = (n + cols - 1) // cols
    margin = int(min(w, h) * margin_ratio)
    gap = int(min(w, h) * 0.03)
    cell_w = (w - 2 * margin - gap * (cols - 1)) // cols
    cell_h = (h - 2 * margin - gap * (rows - 1)) // rows
    tile = min(cell_w, cell_h)
    if tile <= 0:
        return bg
    block_w = cols * tile + gap * (cols - 1)
    block_h = rows * tile + gap * (rows - 1)
    x0 = (w - block_w) // 2
    y0 = (h - block_h) // 2
    for i, src in enumerate(imgs[: cols * rows]):
        t = fit(src, tile)
        x = x0 + (i % cols) * (tile + gap)
        y = y0 + (i // cols) * (tile + gap)
        bg.paste(t, (x, y), t)
    return bg


def make_plain_banner(size, top, bottom):
    """
    默认详情页横幅：渐变 + 柔和圆形 + 金色四角星。
    绝对不绘制任何文字（微信规定详情页横幅画面不能有字）。
    """
    import math
    w, h = size
    bg = gradient_bg(size, top, bottom)
    # 用独立透明层再 alpha_composite，保证半透明圆弧真正混合而非画成纯白块
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)

    for fx, fy, fr, col in (
        (0.10, 0.18, 0.26, (255, 255, 255, 70)),
        (0.90, 0.82, 0.34, (255, 255, 255, 55)),
        (0.62, 0.10, 0.16, (255, 255, 255, 45)),
        (0.30, 0.90, 0.20, (255, 255, 255, 42)),
    ):
        cx, cy, r = fx * w, fy * h, fr * h
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=col)

    for fx, fy, fr in ((0.22, 0.35, 0.010), (0.78, 0.30, 0.014),
                       (0.45, 0.78, 0.012), (0.58, 0.22, 0.009),
                       (0.85, 0.55, 0.011), (0.15, 0.68, 0.013)):
        cx, cy, r = fx * w, fy * h, fr * h
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(255, 255, 255, 130))

    def sparkle(cx, cy, R, fill):
        r, pts = R * 0.34, []
        for i in range(8):
            a = math.radians(i * 45 - 90)
            rad = R if i % 2 == 0 else r
            pts.append((cx + rad * math.cos(a), cy + rad * math.sin(a)))
        d.polygon(pts, fill=fill)

    for fx, fy, fr in ((0.38, 0.30, 0.055), (0.70, 0.62, 0.040), (0.90, 0.25, 0.030)):
        sparkle(fx * w, fy * h, fr * h, (255, 190, 70, 210))
    return Image.alpha_composite(bg, layer)


# ============================ 投稿包 / 预览 / 交付 ============================
def fit_alpha_center(img, size):
    """按 alpha 裁掉空白边，等比居中铺满画布，让主体在封面/图标里尽量大。"""
    img = img.convert("RGBA")
    bbox = img.getchannel("A").point(lambda a: 255 if a > 8 else 0).getbbox()
    if not bbox:
        return fit(img, size)
    cropped = img.crop(bbox)
    # 源若是「上下透明条 + 中间实底」，裁完会丢掉全部透明区，反而破坏透明底
    if alpha_ratio(cropped) < 0.05:
        return fit(img, size)
    w, h = cropped.size
    side = max(w, h)
    canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    canvas.paste(cropped, ((side - w) // 2, (side - h) // 2))
    return canvas.resize((size, size), Image.Resampling.LANCZOS)


def make_contact_sheet(gif_paths, dst):
    """取每张 GIF 的中间帧拼一张总览图。"""
    if not gif_paths:
        return
    cols = min(4, len(gif_paths))
    rows = (len(gif_paths) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * STICKER_SIZE, rows * STICKER_SIZE), "#e9ecef")
    for i, g in enumerate(gif_paths):
        im = Image.open(g)
        im.seek(max(0, getattr(im, "n_frames", 1) // 2))
        fr = im.convert("RGBA")
        x, y = (i % cols) * STICKER_SIZE, (i // cols) * STICKER_SIZE
        sheet.paste(fr, (x, y), fr)
    sheet.save(dst)


def make_preview_html(out, name, count, words):
    cells = "".join(
        f'<figure><img src="submit/表情图/{i:02d}.gif">'
        f'<figcaption>{html.escape(str(words[i - 1] if i <= len(words) else i))}</figcaption></figure>'
        for i in range(1, count + 1)
    )
    doc = f"""<!doctype html><meta charset="utf-8"><title>{html.escape(name or '表情包预览')}</title>
<style>body{{font:14px -apple-system,"Microsoft YaHei",sans-serif;margin:24px;background:#ededed;color:#222}}
main{{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:16px}}
figure{{margin:0;text-align:center}}img{{width:120px;height:120px;background:#fff;border-radius:8px}}
.dark body{{background:#191919;color:#eee}}.dark img{{background:#191919}}
button{{margin-bottom:16px;padding:6px 14px;cursor:pointer}}</style>
<h2>{html.escape(name or '表情包预览')}</h2>
<button onclick="document.documentElement.classList.toggle('dark')">切换深色聊天背景（查白边）</button>
<p style="color:#888">逐张看：配字错别字 / 角色变形 / 循环跳帧 / 深色底白边</p>
<main>{cells}</main>"""
    with open(os.path.join(out, "预览.html"), "w", encoding="utf-8") as f:
        f.write(doc)


def make_listing(out, pack, words):
    p = pack or {}
    lines = [
        f"# {p.get('name') or '（待填专辑名）'} 上架文案\n",
        f"- 表情名称：{p.get('name') or '（≤8 字，无标点空格）'}",
        f"- 表情介绍：{p.get('intro') or '（≤80 字）'}",
        f"- 版权信息：{p.get('copyright') or '（≤10 字）'}",
        f"- 赞赏引导语：{p.get('reward_line') or '（5–15 字）'}\n",
        "| 序号 | 含义词 |", "|---|---|",
    ]
    lines += [f"| {i:02d} | {html.escape(str(w))} |"
              for i, w in enumerate(words, 1)]
    lines += ["", "上传字段与常见驳回原因见 references/spec.md。"]
    with open(os.path.join(out, "上架文案.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def make_deliverables(out, gif_paths, cover, panel, banner, guide, thanks, words, pack):
    """生成 submit/（按微信字段中文命名）+ 预览 + 上架文案 + 客户交付包。"""
    sub = os.path.join(out, "submit")
    gdir = os.path.join(sub, "表情图")
    os.makedirs(gdir, exist_ok=True)
    for src in gif_paths:
        shutil.copy(src, os.path.join(gdir, os.path.basename(src)))
    for cn, im, alpha in (
        ("封面图.png", cover, True),
        ("聊天面板图标.png", panel, True),
        ("详情页横幅.png", banner, False),
        ("赞赏引导图.png", guide, False),
        ("赞赏致谢图.png", thanks, False),
    ):
        (im if alpha else im.convert("RGB")).save(
            os.path.join(sub, cn), "PNG", optimize=True)

    make_contact_sheet(gif_paths, os.path.join(out, "预览.png"))
    make_preview_html(out, (pack or {}).get("name"), len(gif_paths), words)
    make_listing(out, pack, words)
    with zipfile.ZipFile(os.path.join(out, "交付给客户.zip"), "w", zipfile.ZIP_STORED) as z:
        for i, src in enumerate(gif_paths, 1):
            word = str(words[i - 1]) if i <= len(words) else f"{i:02d}"
            safe = re.sub(r'[\\/:*?"<>|]', "_", word) or f"{i:02d}"
            z.write(src, f"{i:02d}_{safe}.gif")
    return sub


# ============================ 输入加载 ============================
def determine_layout(width, height):
    ratio = width / height
    if 0.9 < ratio < 1.1:
        return 3, 3
    if 0.6 < ratio < 0.75:
        return 3, 2
    if 1.3 < ratio < 1.6:
        return 2, 3
    if 0.7 < ratio < 0.8:
        return 4, 3
    if 1.25 < ratio < 1.4:
        return 3, 4
    print(f"  [warn] 无法按宽高比 {ratio:.2f} 推断布局，默认 3x3，建议用 --layout 指定")
    return 3, 3


def load_from_grid(path, layout_str):
    img = Image.open(path).convert("RGBA")
    w, h = img.size
    print(f"源图尺寸: {w}x{h}")
    if layout_str:
        rows, cols = map(int, layout_str.lower().split("x"))
    else:
        rows, cols = determine_layout(w, h)
    print(f"布局: {rows} 行 x {cols} 列 = {rows * cols} 张")
    cw, ch = w / cols, h / rows
    stickers = []
    for r in range(rows):
        for c in range(cols):
            box = (round(c * cw), round(r * ch), round((c + 1) * cw), round((r + 1) * ch))
            stickers.append(([img.crop(box)], 100))
    return stickers


def load_from_dir(path):
    exts = (".gif", ".png", ".jpg", ".jpeg", ".webp")
    skip_words = ("总览", "预览", "封面", "overview", "preview", "contact", "sheet")
    names = sorted(f for f in os.listdir(path) if f.lower().endswith(exts))
    if not names:
        sys.exit(f"错误: 目录内没有图片 {path}")

    kept = []
    for name in names:
        if any(w in name.lower() for w in skip_words):
            print(f"  [skip] {name} (总览/预览图)")
            continue
        kept.append(name)
    # 面积远超中位数的当作拼图总览图排除
    if len(kept) > 2:
        areas = []
        for name in kept:
            with Image.open(os.path.join(path, name)) as im:
                areas.append(im.width * im.height)
        median = sorted(areas)[len(areas) // 2]
        kept = [n for n, a in zip(kept, areas) if a <= median * 4]

    stickers = []
    for name in kept:
        im = Image.open(os.path.join(path, name))
        duration = im.info.get("duration", 100) or 100
        frames = [f.convert("RGBA") for f in ImageSequence.Iterator(im)]
        if not frames:
            frames = [im.convert("RGBA")]
        stickers.append((frames, duration))
        print(f"  {name}: {len(frames)} 帧, {duration}ms/帧")
    return stickers, kept


# ============================ 主流程 ============================
def process(args):
    out = args.output
    os.makedirs(os.path.join(out, "main"), exist_ok=True)
    os.makedirs(os.path.join(out, "icon"), exist_ok=True)

    print("\n[1/5] 读取素材")
    if args.frames:
        stickers, source_names = load_from_dir(args.frames)
    else:
        stickers = load_from_grid(args.image, args.layout)
        source_names = []

    n = len(stickers)
    if n < MIN_STICKERS or n > MAX_STICKERS:
        print(f"  [!] 规范警告: 一套表情需 {MIN_STICKERS}~{MAX_STICKERS} 张，当前 {n} 张，上传会被拒")
    else:
        print(f"  共 {n} 张，数量合规 ({MIN_STICKERS}~{MAX_STICKERS})")

    print("\n[2/5] 生成表情图 GIF (240x240, <=500KB) 与聊天面板图标 (50x50)")
    first_frames = []
    gif_report = []
    for i, (frames, duration) in enumerate(stickers, 1):
        frames_240 = [fit(f, STICKER_SIZE) for f in frames]
        if args.transparent and not args.remove_bg:
            frames_240, _ = zip(*[white_to_alpha(f) if not is_transparent(f) else (f, 0)
                                  for f in frames_240])
            frames_240 = list(frames_240)
        elif args.remove_bg and REMBG_AVAILABLE:
            frames_240 = [remove(f, alpha_matting=True).convert("RGBA") for f in frames_240]
        first_frames.append(frames_240[0])

        gif_path = os.path.join(out, "main", f"{i:02d}.gif")
        size, colors, step, ok = save_gif_under_limit(frames_240, duration, gif_path)
        gif_report.append((f"{i:02d}.gif", size, colors, step, ok))
        icon_path = os.path.join(out, "icon", f"{i:02d}.png")
        save_png_under_limit(fit(frames_240[0], PANEL_ICON_SIZE), icon_path)

    failed = [r for r in gif_report if not r[4]]
    print(f"  GIF 完成: {len(gif_report)} 张, 最大 {max(r[1] for r in gif_report)/1024:.0f}KB"
          + (f", [!] {len(failed)} 张超过 500KB" if failed else ", 全部 <=500KB"))

    print("\n[3/5] 生成封面图与聊天面板图标（透明底）")
    if args.cover_image:
        base = Image.open(args.cover_image).convert("RGBA")
        base, why = make_transparent(base, use_rembg=args.remove_bg)
        reason = f"--cover-image 指定 ({why})"
    else:
        base, reason = make_transparent(fit(first_frames[0], COVER_SIZE),
                                       use_rembg=args.remove_bg)
    cover_src = fit_alpha_center(base, COVER_SIZE)
    panel_src = fit_alpha_center(base, PANEL_ICON_SIZE)
    cover_size, _ = save_png_under_limit(cover_src, os.path.join(out, "cover.png"))
    panel_size, panel_ok = save_png_under_limit(
        panel_src, os.path.join(out, "chat_panel_icon.png"), PANEL_ICON_MAX_KB)
    print(f"  抠底方式: {reason}")
    print(f"  cover.png 240x240: {cover_size/1024:.1f}KB, 透明占比 {alpha_ratio(cover_src):.0%}")
    print(f"  chat_panel_icon.png 50x50: {panel_size/1024:.1f}KB, "
          f"透明占比 {alpha_ratio(panel_src):.0%}, "
          f"{'<=100KB 合规' if panel_ok else '[!] 超过 100KB'}")
    if alpha_ratio(cover_src) < 0.15:
        print("  [!] 透明占比偏低，背景可能未抠净；建议加 --remove-bg "
              "或直接提供透明背景源图后重跑")

    print("\n[4/5] 生成详情页横幅（严禁文字）+ 赞赏图")
    # 避免近白背景（微信横幅/赞赏图要求有色彩，太白会显得单薄）
    top, bottom = (255, 238, 222), (255, 210, 224)
    if args.banner_from_stickers:
        banner = make_collage(first_frames[:4], BANNER_SIZE, top, bottom, columns=4)
        print("  [!] --banner-from-stickers: 表情自带文案会出现在横幅上，"
              "微信规定横幅不能有字，上传前请自行确认")
    else:
        banner = make_plain_banner(BANNER_SIZE, top, bottom)
    # 横幅/赞赏图必须不透明：统一存成 RGB，避免残留 alpha 通道
    banner.convert("RGB").save(os.path.join(out, "banner.png"), "PNG")
    guide = make_collage(first_frames[:4], REWARD_GUIDE_SIZE, top, bottom, columns=4)
    guide.convert("RGB").save(os.path.join(out, "reward_guide.png"), "PNG")
    thanks = make_collage(first_frames[:9], REWARD_THANKS_SIZE, top, bottom, columns=3)
    thanks.convert("RGB").save(os.path.join(out, "reward_thanks.png"), "PNG")
    print(f"  banner.png       750x400  {'表情拼贴(含文案)' if args.banner_from_stickers else '纯装饰、绝对无字'}")
    print("  reward_guide.png 750x560  表情拼贴")
    print("  reward_thanks.png 750x750 表情拼贴")

    print("\n[5/5] 生成投稿包 / 上架文案 / 预览 / 交付包，并跑合规校验")
    pack = None
    if args.pack:
        try:
            with open(args.pack, "r", encoding="utf-8") as f:
                pack = json.load(f)
            shutil.copy(args.pack, os.path.join(out, "pack.json"))
            print(f"  已读取配置: {args.pack}")
        except Exception as e:
            print(f"  [warn] pack.json 读取失败: {e}")
    stale = os.path.join(out, "pack.json")
    if not pack and os.path.exists(stale):
        os.remove(stale)  # 复用输出目录时不残留旧配置

    meanings = [s.get("word", "") for s in (pack or {}).get("stickers", [])] if pack else []
    if not meanings:
        meanings = [os.path.splitext(f)[0].split("_", 1)[-1] for f in source_names]
    words = [meanings[i - 1] if i <= len(meanings) and meanings[i - 1]
             else "[请输入表情含义]" for i in range(1, n + 1)]
    with open(os.path.join(out, "meta.txt"), "w", encoding="utf-8") as f:
        for i, word in enumerate(words, 1):
            f.write(f"{i:02d}.gif\t{word}\n")

    info = """=== 微信表情专辑信息模板 ===
【表情名称】 (必填, 1~8个汉字, 无标点无空格):
【表情介绍】 (必填, 不超80个汉字):
【一句话简介】 (必填, 不超11个汉字, 无标点):
【版权信息】 (不超10个汉字):
【赞赏引导语】 (5~15个汉字):

=== 上传素材清单（按 submit/ 里的中文文件名逐项上传）===
1. 表情图        GIF 240x240  8~24张  单张<=500KB  -> submit/表情图/01.gif ...
2. 详情页横幅    PNG 750x400  1张  画面不能有字   -> submit/详情页横幅.png
3. 封面图        PNG 240x240  1张  透明底         -> submit/封面图.png
4. 聊天面板图标  PNG 50x50    1张  透明底 <=100KB -> submit/聊天面板图标.png
5. 赞赏引导图    PNG 750x560  1张                -> submit/赞赏引导图.png
6. 赞赏致谢图    PNG 750x750  1张                -> submit/赞赏致谢图.png

文案直接照 上架文案.md 填；规格与常见驳回原因见 references/spec.md。
写好 pack.json 后重跑，上架文案.md 会自动填好，check_pack 也会校验文案。
"""
    with open(os.path.join(out, "info.txt"), "w", encoding="utf-8") as f:
        f.write(info)

    gif_paths = [os.path.join(out, "main", f"{i:02d}.gif") for i in range(1, n + 1)]
    sub = make_deliverables(out, gif_paths, cover_src, panel_src,
                            banner, guide, thanks, words, pack)
    print(f"  submit/ 按微信字段中文命名: {sub}")
    print("  预览.html(可切深色背景查白边) / 预览.png / 上架文案.md / 交付给客户.zip")

    check_spec(out, n, gif_report, panel_ok, cover_src, banner)
    if check_run:
        print("\n  ---- 合规校验 check_pack ----")
        fails, warns = check_run(out, None, allow_static=(args.frames is None))
        if fails:
            verdict = "；上传前必须把 FAIL 清零"
        elif args.frames is None:
            verdict = ("；但源为静态宫格图，产出是单帧 GIF，仅作排版预览，"
                       "正式投稿请改用 --frames 提供动态 GIF")
        else:
            verdict = "；可提交（仍需人眼复核）"
        print(f"  => {len(fails)} 个 FAIL / {len(warns)} 个 WARN{verdict}")
    else:
        print("  [warn] 未找到 check_pack.py，跳过严格校验")
    print(f"\n完成! 输出目录: {os.path.abspath(out)}")


def check_spec(out, n, gif_report, panel_ok, cover, banner):
    print("\n  ---- 规格自检 ----")
    rows = []
    rows.append(("表情数量", f"{n} 张 (需 8~24)", MIN_STICKERS <= n <= MAX_STICKERS))
    over = [r for r in gif_report if not r[4]]
    rows.append(("表情图 GIF <=500KB", f"最大 {max(r[1] for r in gif_report)/1024:.0f}KB", not over))
    cov_ratio = alpha_ratio(cover)
    rows.append(("封面 240x240 透明底",
                 f"{cover.size}, 透明占比 {cov_ratio:.0%}",
                 cover.size == (COVER_SIZE, COVER_SIZE) and cov_ratio >= 0.05))
    pi = Image.open(os.path.join(out, "chat_panel_icon.png")).convert("RGBA")
    pi_path = os.path.join(out, "chat_panel_icon.png")
    pi_ratio = alpha_ratio(pi)
    rows.append(("聊天面板图标 50x50 透明底 <=100KB",
                 f"{pi.size}, {os.path.getsize(pi_path)/1024:.1f}KB, 透明占比 {pi_ratio:.0%}",
                 pi.size == (PANEL_ICON_SIZE, PANEL_ICON_SIZE)
                 and panel_ok and pi_ratio >= 0.05))
    for name, size in (("banner.png", BANNER_SIZE),
                       ("reward_guide.png", REWARD_GUIDE_SIZE),
                       ("reward_thanks.png", REWARD_THANKS_SIZE)):
        im = Image.open(os.path.join(out, name))
        rows.append((f"{name} {size[0]}x{size[1]}", str(im.size), im.size == size))
    for label, detail, ok in rows:
        print(f"  [{'OK' if ok else '!!'}] {label:38s} {detail}")
    # 方形底块残留检测：中心 60% 区域几乎全不透明时，可能仍是方形色底
    w, h = cover.size
    center = cover.crop((int(w * .2), int(h * .2), int(w * .8), int(h * .8)))
    if 1 - alpha_ratio(center) > 0.95:
        print("  [提示] 封面中心区几乎全不透明，若仍是方形色底，"
              "请加 --remove-bg 或用 --cover-image 提供干净透明封面")
    print("  -------------------")


def main():
    p = argparse.ArgumentParser(description="微信表情开放平台素材生成器")
    p.add_argument("image", nargs="?", help="宫格拼图路径（位置参数，等价 --image，兼容旧用法）")
    p.add_argument("--image", dest="image_opt", help="宫格拼图路径")
    p.add_argument("--frames", help="已做好的单张素材目录（GIF/PNG），与 --image 二选一")
    p.add_argument("--layout", help="宫格布局，如 4x4 / 3x3；不填则按宽高比推断")
    p.add_argument("--output", default="sticker_output", help="输出目录")
    p.add_argument("--transparent", action="store_true", default=True,
                   help="白底自动转透明（默认开启，仅抠边缘连通的白，不伤主体内部白色）")
    p.add_argument("--no-transparent", dest="transparent", action="store_false",
                   help="关闭白底转透明")
    p.add_argument("--remove-bg", action="store_true",
                   help="用 rembg AI 抠图（复杂背景，需已安装 rembg 及模型）")
    p.add_argument("--banner-from-stickers", action="store_true",
                   help="横幅改用表情拼贴；注意表情自带文案会出现在画面，默认纯装饰无字横幅")
    p.add_argument("--cover-image",
                   help="单独指定已抠好的透明封面图(PNG)，同时用于生成聊天面板图标；"
                        "不填则取第1张表情并尝试自动抠底")
    p.add_argument("--pack",
                   help="pack.json 配置（名称/介绍/版权/赞赏引导语/每张含义词），"
                        "用于自动填 上架文案.md 并参与合规校验；格式见 references/pack.example.json")
    args = p.parse_args()
    args.image = args.image_opt or args.image
    if bool(args.frames) == bool(args.image):
        p.error("请在「宫格拼图」与「--frames 素材目录」中任选一种输入")
    if args.remove_bg and not REMBG_AVAILABLE:
        print("[warn] rembg 未安装，将回退到白底连通域抠图")
    process(args)


if __name__ == "__main__":
    main()
