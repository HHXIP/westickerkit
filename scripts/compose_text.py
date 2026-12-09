#!/usr/bin/env python3
"""给表情包叠中文字。

生成图上的文字容易失真。注脚字一律生成时不带，后期用这个脚本贴，
位置、字号、描边、倾斜都可控，改字也不用重新出图。

用法：
    # 默认：每张自动找最空的地方贴，全套位置错落，不会都挤在底部一行
    python compose_text.py --dir ./out --lines ./lines.json --out ./final

    # 全部走底部字带（长注脚、主体太满时的安全牌）
    python compose_text.py --dir ./out --lines ./lines.json --layout band

    # 指定位置
    python compose_text.py --dir ./out --lines ./lines.json --pos tr --size 240

lines.json 三种写法都认：
    {"A01": "微笑", "A07": "滚"}
    [{"id": "A01", "text": "微笑"}, {"id": "A07", "text": "滚"}]
    [{"id": "A01", "text": "摸鱼中", "pos": "tr", "vertical": true, "scale": 1.1},
     {"id": "A07", "text": "滚", "layout": "band", "pos": "bl"}]

可覆盖字段（不写就用命令行参数）：
    pos       tl tc tr ml mc mr bl bc br 或 auto
    layout    auto / overlay / band
    vertical  true 竖排（右侧小字、竖幅常用）
    scale     字号倍数，默认 1.0
    tilt      倾斜角度，不写按位置自动给

文件名里包含对应编号就会被匹配上。没有编号的文件保持原样不动。

透明底的原图（抠过图、AI 直出透明 PNG）加字后仍是透明底；找主体、选字位
这些判断在一张垫白的副本上做，所以字位规则和白底完全一样。白底图输出不变。

依赖：Pillow
"""

import argparse
import colorsys
import json
import re
import sys
from pathlib import Path

try:
    from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageStat
except ImportError:
    sys.exit("需要 Pillow：pip install Pillow")

EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}

POSITIONS = ["tl", "tc", "tr", "ml", "mc", "mr", "bl", "bc", "br"]

# 位置默认倾斜：贴角的小字歪一点才像手贴上去的；居中不给歪，歪了显得没对齐
POS_TILT = {"tl": 5.0, "tc": 0.0, "tr": -5.0, "ml": 0.0, "mc": 0.0,
            "mr": 0.0, "bl": 4.0, "bc": -3.0, "br": -6.0}

# 居中上下位在自动模式里扣一点分：一套 16 张全在顶/底中间，就是这次要改掉的老毛病
POS_BIAS = {"bc": 0.05, "tc": 0.06, "mc": 0.35}

# 琥珀体首选：字面本身就粗胖，不用描边撑，笔画多的字不会糊成一团
FONT_CANDIDATES = [
    ("C:/Windows/Fonts/STHUPO.TTF", 0),
    ("C:/Windows/Fonts/SIMYOU.TTF", 0),
    ("/System/Library/Fonts/Supplemental/Yuanti.ttc", 0),
    ("/System/Library/Fonts/Hiragino Sans GB.ttc", 0),
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 0),
    ("C:/Windows/Fonts/msyhbd.ttc", 0),
    ("C:/Windows/Fonts/Deng.ttf", 0),
    ("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", 0),
]


def find_font(custom=None, rank=0):
    if custom:
        p = Path(custom)
        if not p.exists():
            sys.exit(f"字体不存在：{custom}")
        return str(p), 0
    here = Path(__file__).resolve().parent.parent / "assets" / "fonts"
    if here.is_dir():
        for f in sorted(here.glob("*.tt[fc]")):
            return str(f), 0
    order = FONT_CANDIDATES[rank:] + FONT_CANDIDATES[:rank]
    for path, idx in order:
        if Path(path).exists():
            return path, idx
    sys.exit("找不到中文字体，用 --font 指定一个 .ttf/.ttc")


def load_lines(path):
    """统一成 {编号: {text, pos, layout, vertical, scale, tilt, sfx...}}。"""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    out = {}

    if isinstance(data, dict):
        for k, v in data.items():
            if isinstance(v, str) and v.strip():
                out[str(k).upper()] = {"text": v.strip()}
        return out

    if isinstance(data, list):
        for item in data:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            text = str(item.get("text", "")).strip()
            if not text:
                continue
            ent = {"text": text}
            for key in ("pos", "layout", "vertical", "scale", "tilt", "plate",
                        "sfx", "sfx_pos", "sfx_color"):
                if item.get(key) not in (None, ""):
                    ent[key] = item[key]
            out[str(item["id"]).upper()] = ent
        return out

    sys.exit("lines.json 格式不对")


def find_bbox(im, thr=14):
    """找主体边界，用来在 band 模式下重排、在 auto 模式下避让。"""
    rgb = im.convert("RGB")
    w, h = rgb.size
    corners = [
        rgb.getpixel((0, 0)), rgb.getpixel((w - 1, 0)),
        rgb.getpixel((0, h - 1)), rgb.getpixel((w - 1, h - 1)),
    ]
    bg = tuple(sorted(c[i] for c in corners)[1] for i in range(3))
    diff = ImageChops.difference(rgb, Image.new("RGB", rgb.size, bg)).convert("L")
    mask = diff.point(lambda v: 255 if v > thr else 0)
    s = 8
    small = mask.resize((max(1, w // s), max(1, h // s)), Image.BOX)
    bb = small.point(lambda v: 255 if v > 40 else 0).getbbox()
    if not bb:
        return (0, 0, w, h)
    return (bb[0] * s, bb[1] * s, min(w, bb[2] * s), min(h, bb[3] * s))


def split_alpha(src_img):
    """把原图拆成两份：画布（保留透明，用来出图）和分析图（垫白，用来找主体、选字位）。

    带透明的图直接 convert("RGB") 会把透明区变成纯黑：主体包围盒撑满整张、
    透明底也丢了。所以有透明通道的图一律返回画布；没有的返回 (None, RGB 图)。
    """
    has_alpha = src_img.mode in ("RGBA", "LA") or (
        src_img.mode == "P" and "transparency" in src_img.info)
    if not has_alpha:
        return None, src_img.convert("RGB")
    canvas = src_img.convert("RGBA")
    white = Image.new("RGBA", canvas.size, (255, 255, 255, 255))
    flat = Image.alpha_composite(white, canvas).convert("RGB")
    return canvas, flat


def layout_band(img, band_ratio=0.28, canvas=None):
    """主体缩到上方，底部留出一条干净的字带。返回新图和字带起点。

    传了 canvas（透明底原图）时，字带也是透明的，不会把透明底变成白底。
    """
    bb = find_bbox(img)
    top_h = int(img.height * (1 - band_ratio))
    if canvas is not None:
        sub = canvas.crop(bb)
        sub.thumbnail((canvas.width - 6, top_h - 6), Image.LANCZOS)
        out = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        out.paste(sub, ((canvas.width - sub.width) // 2, (top_h - sub.height) // 2), sub)
        return out, top_h
    sub = img.crop(bb)
    sub.thumbnail((img.width - 6, top_h - 6), Image.LANCZOS)
    canvas = Image.new("RGB", img.size, (255, 255, 255))
    canvas.paste(sub, ((img.width - sub.width) // 2, (top_h - sub.height) // 2))
    return canvas, top_h


def region_ink_ratio(img, box, thr=236):
    """框里"非空白"的比例。0=全空，1=全被主体占住。"""
    x0, y0, x1, y1 = [int(v) for v in box]
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(img.width, x1), min(img.height, y1)
    if x1 <= x0 or y1 <= y0:
        return 1.0
    g = img.crop((x0, y0, x1, y1)).convert("L")
    hist = g.histogram()
    blank = sum(hist[thr:])
    total = max(1, g.width * g.height)
    return 1.0 - blank / total


def pick_ink(img, box):
    """按贴字区域明暗决定黑字还是白字。"""
    x0, y0, x1, y1 = [int(v) for v in box]
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(img.width, max(x0 + 1, x1)), min(img.height, max(y0 + 1, y1))
    mean = ImageStat.Stat(img.crop((x0, y0, x1, y1)).convert("L")).mean[0]
    return (0, 0, 0) if mean > 140 else (255, 255, 255)


def fit_font(text, size, font_path, index, max_ratio=0.22, width_ratio=0.86,
             vertical=False, scale=1.0, avail_h=None):
    """字号自适应：从上限往下试，直到放得下。竖排只卡单字宽度和总高。"""
    probe = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    avail_w = size * width_ratio
    start = max(10, int(size * max_ratio * scale))
    if vertical:
        avail_h = avail_h or size * 0.92
        for fs in range(start, 9, -2):
            font = ImageFont.truetype(font_path, fs, index=index)
            box = probe.textbbox((0, 0), "国", font=font)
            if (box[2] - box[0]) <= avail_w * 0.42 and fs * len(text) <= avail_h:
                return font, fs
        return ImageFont.truetype(font_path, 10, index=index), 10
    for fs in range(start, 9, -2):
        font = ImageFont.truetype(font_path, fs, index=index)
        box = probe.textbbox((0, 0), text, font=font)
        if box[2] - box[0] <= avail_w:
            return font, fs
    return ImageFont.truetype(font_path, 10, index=index), 10


def pick_entry(text_map, stem):
    """先精确匹配编号，再按编号长度从长到短包含匹配，避开 B1 抢 B10。"""
    if stem in text_map:
        return text_map[stem]
    for key in sorted(text_map, key=len, reverse=True):
        for m in re.finditer(re.escape(key), stem):
            end = m.end()
            if end >= len(stem) or not stem[end].isdigit():
                return text_map[key]
    return None


def as_rgba(color):
    return color + (255,) if len(color) == 3 else color


def text_size(text, font, sw, vertical=False):
    probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    if not vertical:
        box = probe.textbbox((0, 0), text, font=font, stroke_width=sw)
        return box[2] - box[0], box[3] - box[1], box
    # 竖排：一个字一行的外框
    w = h = 0
    for ch in text:
        b = probe.textbbox((0, 0), ch, font=font, stroke_width=sw)
        w = max(w, b[2] - b[0])
        h += b[3] - b[1]
    return w, h, (0, 0, w, h)


def draw_cute(img, text, font, fs, cx, cy, ink, edge, tilt, sw=None, vertical=False, plate=None):
    """胖字：描边撑出圆胖轮廓，整块轻微倾斜，像手写贴上去的。"""
    if sw is None:
        sw = max(1, fs // 10)
    margin = sw * 2 + 6
    tw, th, _ = text_size(text, font, sw, vertical)
    layer = Image.new("RGBA", (tw + margin * 2, th + margin * 2), (0, 0, 0, 0))

    if plate:
        pd = ImageDraw.Draw(layer)
        padx, pady = int(fs * 0.34), int(fs * 0.20)
        rect = (max(0, margin - padx), max(0, margin - pady),
                min(layer.width, margin + tw + padx), min(layer.height, margin + th + pady))
        w, h = rect[2] - rect[0], rect[3] - rect[1]
        radius = h // 2 if len(text) <= 3 else int(min(w, h) * 0.28)
        pd.rounded_rectangle(rect, radius=radius, fill=as_rgba(plate)[:3] + (240,))

    d = ImageDraw.Draw(layer)

    if vertical:
        probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
        y = margin
        for ch in text:
            b = probe.textbbox((0, 0), ch, font=font, stroke_width=sw)
            cw = b[2] - b[0]
            x = margin + (tw - cw) // 2 - b[0]
            d.text((x, y - b[1]), ch, font=font, fill=as_rgba(ink),
                   stroke_width=sw, stroke_fill=as_rgba(edge))
            y += b[3] - b[1]
    else:
        probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
        box = probe.textbbox((0, 0), text, font=font, stroke_width=sw)
        d.text((margin - box[0], margin - box[1]), text, font=font,
               fill=as_rgba(ink), stroke_width=sw, stroke_fill=as_rgba(edge))

    if tilt:
        layer = layer.rotate(tilt, resample=Image.BICUBIC, expand=True)
    img.paste(layer, (cx - layer.width // 2, cy - layer.height // 2), layer)


def auto_plate_color(img):
    """从主体身上取一个鲜亮的主色当字底衬，跟这套图一个调子。"""
    bb = find_bbox(img)
    sub = img.crop(bb).convert("RGB").resize((32, 32), Image.BOX)
    raw = sub.tobytes()
    px = [(raw[i], raw[i + 1], raw[i + 2]) for i in range(0, len(raw), 3)
          if not (min(raw[i:i + 3]) > 225) and not (max(raw[i:i + 3]) < 55)]
    if not px:
        return (245, 186, 74)
    avg = tuple(sum(c[i] for c in px) // len(px) for i in range(3))
    h, s, v = colorsys.rgb_to_hsv(*[x / 255 for x in avg])
    s = min(0.88, max(0.55, s * 1.7))
    r, g, b = colorsys.hsv_to_rgb(h, s, 0.97)
    return (int(r * 255), int(g * 255), int(b * 255))


def anchor_box(pos, tw, th, W, H, pad):
    """按九宫格位算文字框 (x0,y0,x1,y1)。"""
    row = {"t": pad, "m": (H - th) // 2, "b": H - pad - th}
    x = {"l": pad, "c": (W - tw) // 2, "r": W - pad - tw}
    x0, y0 = x[pos[1]], row[pos[0]]
    return (x0, y0, x0 + tw, y0 + th)


def find_head(img, bb):
    """用五官的深色像素定位脸，而不是把主体整个上半都当脸。

    主体的上半身常含耳朵、肩膀、举起的手，按整块避让会把侧边留白全否掉
    （实测 C4 贴右的图，右侧明明空着却判压脸）。五官（眼睛/鼻子/嘴）是
    深色成团的，取上半身深色像素的紧凑包围盒，才是真正不能压的地方。
    """
    if not bb:
        return None
    x0, y0, x1, y1 = bb
    top = y0 + int((y1 - y0) * 0.62)
    sub = img.crop((x0, y0, x1, top)).convert("RGB")
    w, h = sub.size
    px = sub.load()
    pts = []
    for yy in range(h):
        for xx in range(w):
            r, g, b = px[xx, yy]
            if max(r, g, b) < 92:  # 深色五官/墨线
                pts.append((xx, yy))
    if len(pts) < 12:
        # 找不到深色五官（浅色角色/白描），退回居中窄框，宽度只取主体一半
        wd = max(1, (x1 - x0) // 2)
        cx = (x0 + x1) // 2
        return (cx - wd // 2, y0, cx + wd // 2, top)
    xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
    xs.sort(); ys.sort()
    lo = lambda a: a[max(0, int(len(a) * 0.04))]
    hi = lambda a: a[min(len(a) - 1, int(len(a) * 0.96))]
    hx0, hx1 = x0 + lo(xs), x0 + hi(xs)
    hy0, hy1 = y0 + lo(ys), y0 + hi(ys)
    # 向外留一圈，别贴着眼睛边缘
    pad = max(6, int((y1 - y0) * 0.05))
    return (max(0, hx0 - pad), max(0, hy0 - pad),
            min(img.width, hx1 + pad), min(img.height, hy1 + pad))


def head_ratio(box, head):
    """文字框压到头部区域的比例。压脸是表情包第一忌讳，比压身体严重得多。"""
    if not head:
        return 0.0
    x0 = max(box[0], head[0]); y0 = max(box[1], head[1])
    x1 = min(box[2], head[2]); y1 = min(box[3], head[3])
    if x1 <= x0 or y1 <= y0:
        return 0.0
    area = max(1, (box[2] - box[0]) * (box[3] - box[1]))
    return ((x1 - x0) * (y1 - y0)) / area


def box_overlap(box, other):
    """box 被 other 盖住的比例：0=不挨着，1=完全重叠。"""
    x0 = max(box[0], other[0]); y0 = max(box[1], other[1])
    x1 = min(box[2], other[2]); y1 = min(box[3], other[3])
    if x1 <= x0 or y1 <= y0:
        return 0.0
    area = max(1, (box[2] - box[0]) * (box[3] - box[1]))
    return ((x1 - x0) * (y1 - y0)) / area


def choose_pos(img, tw, th, last_pos, pad, head=None, usage=None, avoid=None):
    """在九个位里找落点：先保证不压脸，再挑最空的，最后躲开上一张用过的那一位。

    240 的表情主体本来就占七八成，字压到身上是常态（白边描边一撑就清楚），
    所以真正的红线只有一条——不压脸。空不空只用来排序，不用来否决。
    avoid 里放已经有字的框（比如注脚），落点压到它们要重罚，字叠字等于白贴。
    """
    usage = usage or {}
    W, H = img.size
    cands = []
    for p in POSITIONS:
        box = anchor_box(p, tw, th, W, H, pad)
        if box[0] < 0 or box[1] < 0 or box[2] > W or box[3] > H:
            continue
        ratio = region_ink_ratio(img, box)
        hr = head_ratio(box, head)
        ov = max((box_overlap(box, b) for b in (avoid or [])), default=0.0)
        cands.append((ratio + 2.2 * hr + 6.0 * ov + POS_BIAS.get(p, 0.0), p, ratio, hr))
    if not cands:
        return "bc", 1.0
    cands.sort()

    pool = [c for c in cands if c[3] <= 0.10 and c[1] != last_pos]
    if not pool:
        pool = [c for c in cands if c[3] <= 0.10]
    if not pool:
        pool = [c for c in cands if c[1] != last_pos] or cands

    floor = pool[0][2]
    near = [c for c in pool if c[2] <= floor + 0.20]
    # 差不太多的几个位里，挑全套用得最少的那个——一套 16 张要的是错落，不是每张都最空
    near.sort(key=lambda c: (usage.get(c[1], 0), c[0]))
    return near[0][1], near[0][2]



def draw_sfx(img, text, pos, font_path, findex, size, color=None, head=None, tilt=-8.0,
             avoid=None, target=None):
    """叠拟声词：比注脚小、粗描边、贴在动作发生处，同样不许压脸。

    拟声词是画面的一部分（"咚""唰""呼"），不是注脚。AI 不可靠地写字，
    所以和注脚一样走后期。返回实际用的位置，方便打印给用户看。
    avoid 传注脚占的框：拟声词落上去会被注脚盖住，等于没贴，所以会挪开。
    img 用来找位置；target 是真正画上去的那张（不传就画在 img 上）。
    """
    font, fs = fit_font(text, size, font_path, findex, max_ratio=0.13,
                        width_ratio=0.30)
    sw = max(2, fs // 7)
    tw, th, _ = text_size(text, font, sw)
    pad = int(size * 0.045)
    box = anchor_box(pos, tw, th, img.width, img.height, pad)
    covered = max((box_overlap(box, b) for b in (avoid or [])), default=0.0)
    if pos != "auto" and (covered > 0.25 or (head and head_ratio(box, head) > 0.12)):
        alt, _ = choose_pos(img, tw, th, None, pad, head, avoid=avoid)
        box = anchor_box(alt, tw, th, img.width, img.height, pad)
        pos = alt
    cx, cy = (box[0] + box[2]) // 2, (box[1] + box[3]) // 2
    ink = tuple(int(color.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)) if color else (43, 31, 24)
    edge = (255, 255, 255) if sum(ink) < 380 else (0, 0, 0)
    draw_cute(target if target is not None else img, text, font, fs, cx, cy, ink, edge, tilt, sw)
    return pos


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True, help="图片目录")
    ap.add_argument("--lines", required=True, help="注脚字 json")
    ap.add_argument("--out", help="输出目录，默认在源目录下建 _text")
    ap.add_argument("--layout", choices=["auto", "overlay", "band"], default="auto",
                    help="auto=每张找最空的角贴字（默认，位置错落）；overlay=字叠在图上指定位；"
                         "band=主体上移、底部留字带（字绝不压主体，长注脚安全牌）")
    ap.add_argument("--band-ratio", type=float, default=0.28, help="字带占画布高度的比例，默认 0.28")
    ap.add_argument("--pos", default="auto", choices=POSITIONS + ["auto", "top", "bottom"],
                    help="字位：tl/tc/tr/ml/mc/mr/bl/bc/br，auto=自动。band 模式下 l/c/r 决定左右对齐")
    ap.add_argument("--vertical", choices=["auto", "on", "off"], default="auto",
                    help="竖排：auto=左右两侧且 2~3 字时竖排（默认）；on/off 强制")
    ap.add_argument("--size", type=int, default=240, help="画布边长，用于算字号")
    ap.add_argument("--font", help="指定字体文件")
    ap.add_argument("--style", choices=["cute", "plain"], default="cute",
                    help="cute=圆体胖字带倾斜（默认）；plain=普通直排")
    ap.add_argument("--tilt", type=float, default=None, help="cute 模式的倾斜角度，不填按字位自动")
    ap.add_argument("--color", help="强制字色，如 #4B372B。不填则按背景自动")
    ap.add_argument("--scheme", choices=["dark", "light"], default="dark",
                    help="配色：dark=白边深字（默认，白底上最清晰）；light=深边白字")
    ap.add_argument("--force-pos", action="store_true",
                    help="死守 --pos 指定的位置，即使压到脸也不挪。默认会顺移到最近的不压脸位")
    ap.add_argument("--plate", default="none",
                    help="字底衬块：none=不加（默认）；auto=按角色主色自动配色；也可直接给 #F5C542。"
                         "加不加要全套统一，别一半有一半没有")
    args = ap.parse_args()

    src = Path(args.dir)
    dst = Path(args.out) if args.out else src / "_text"
    dst.mkdir(parents=True, exist_ok=True)

    lines = load_lines(args.lines)
    # 全套只用一款字体：风格统一比个别字好看更重要。清晰度靠对比描边解决，不靠换字体。
    font_path, findex = find_font(args.font, rank=0)

    files = sorted(p for p in src.iterdir() if p.suffix.lower() in EXTS)
    if not files:
        sys.exit(f"{src} 里没找到图片")

    stale = [p for p in dst.iterdir() if p.suffix.lower() in EXTS]
    if stale:
        print(f"注意：{dst} 里已有 {len(stale)} 张旧图，会被同名覆盖，不同名的会留着。建议换个干净的输出目录。")

    hit = 0
    last_pos = None
    used = {}
    kept_alpha = 0
    for f in files:
        canvas, img = split_alpha(Image.open(f))
        ent = pick_entry(lines, f.stem.upper())

        if not ent:
            (canvas if canvas is not None else img).save(dst / (f.stem + ".png"))
            continue

        text = ent["text"]
        layout = str(ent.get("layout") or args.layout)
        pos = str(ent.get("pos") or args.pos)
        pos = {"top": "tc", "bottom": "bc"}.get(pos, pos)
        scale = float(ent.get("scale") or 1.0)

        # 竖排：显式给了就听，没给则看字位——左右两栏的短词竖着贴更有海报味
        vflag = ent.get("vertical")
        if vflag is None:
            vmode = args.vertical
        else:
            vmode = "on" if vflag else "off"

        if layout == "band":
            banded, top_h = layout_band(
                img, float(ent.get("band_ratio") or args.band_ratio), canvas)
            canvas, img = split_alpha(banded)
        else:
            top_h = None
        # 出图一律画在 out_img 上：透明底走画布，白底走分析图本身
        out_img = canvas if canvas is not None else img
        if canvas is not None:
            kept_alpha += 1

        vertical = vmode == "on" and len(text) >= 2

        pad = int(args.size * 0.045)
        # 脸 = 五官深色像素的紧凑包围盒，不是主体整个上半身。
        # 字可以压身子，不能压脸。
        bb = find_bbox(img)
        head = find_head(img, bb)

        # 版面太满就缩一档字再找位置，别硬把字压在脸上
        tries = 0
        chosen = pos
        while True:
            font, fs = fit_font(text, args.size, font_path, findex, vertical=vertical,
                                scale=scale,
                                avail_h=(img.height - top_h) * 0.82 if top_h is not None else None)
            sw = max(2, fs // 9)
            tw, th, _ = text_size(text, font, sw, vertical)
            chosen = pos
            if pos == "auto" and top_h is None:
                chosen, ratio = choose_pos(img, tw, th, last_pos, pad, head, used)
                if ratio > 0.62 and tries < 2:
                    scale *= 0.85
                    tries += 1
                    continue
            break

        # 竖排决策放在字位定了之后：落在左右两栏的短词竖着贴，才有海报味
        if vmode == "auto" and not vertical and chosen in ("ml", "mr") and 2 <= len(text) <= 3:
            vertical = True
            font, fs = fit_font(text, args.size, font_path, findex,
                                vertical=True, scale=scale)
            sw = max(2, fs // 9)
            tw, th, _ = text_size(text, font, sw, vertical)

        # 字底衬块：全套统一开关，颜色可指定，auto 取角色主色
        plate = None
        p = str(ent.get("plate", args.plate) or "none").strip().lower()
        if p == "auto":
            plate = auto_plate_color(img)
        elif p.startswith("#"):
            plate = tuple(int(p.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))

        if top_h is not None:
            # 字带模式：字只出现在下方带子里，位置用 l/c/r 调左右
            x = {"l": pad, "c": (img.width - tw) // 2, "r": img.width - pad - tw}
            # 对齐只看左右：bl/bc/br 和帮助里写的 l/c/r 都认
            col = "c" if pos in ("auto", "mc", "tc", "bc") else (pos[1] if len(pos) == 2 else pos[0])
            cx = x[col] + tw // 2
            cy = top_h + (img.height - top_h) // 2
            if args.scheme == "light":
                ink, edge = (255, 255, 255), (43, 31, 24)
            else:
                ink, edge = (43, 31, 24), (255, 255, 255)
            if args.color:
                ink = tuple(int(args.color.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
            tilt = POS_TILT.get(pos, POS_TILT["bc"]) if pos in POSITIONS else POS_TILT["bc"]
            cap_box = (x[col], cy - th // 2, x[col] + tw, cy - th // 2 + th)
        else:
            if pos != "auto":
                chosen = pos
                box0 = anchor_box(chosen, tw, th, img.width, img.height, pad)
                if not args.force_pos and head_ratio(box0, head) > 0.06:
                    alt, _ = choose_pos(img, tw, th, None, pad, head, used)
                    print(f"   {f.stem}: 指定的 {chosen} 会压脸，顺移到 {alt}")
                    chosen = alt
                    pos = alt
            box = anchor_box(chosen, tw, th, img.width, img.height, pad)
            cap_box = box
            cx, cy = (box[0] + box[2]) // 2, (box[1] + box[3]) // 2
            if args.color:
                ink = tuple(int(args.color.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
                edge = (255, 255, 255) if sum(ink) < 380 else (0, 0, 0)
            else:
                ink = pick_ink(img, box)
                edge = (255, 255, 255) if sum(ink) < 380 else (0, 0, 0)
            tilt = POS_TILT[chosen] if chosen in POS_TILT else -3.0
            last_pos = chosen
            used[chosen] = used.get(chosen, 0) + 1

        # 有底衬块时按块色定字色，别再按背景取
        if plate:
            lum = 0.299 * plate[0] + 0.587 * plate[1] + 0.114 * plate[2]
            if lum > 150:
                ink, edge = (43, 31, 24), (255, 255, 255)
            else:
                ink, edge = (255, 255, 255), (43, 31, 24)

        if args.tilt is not None:
            tilt = args.tilt
        elif ent.get("tilt") is not None:
            tilt = float(ent["tilt"])

        if args.style == "cute":
            draw_cute(out_img, text, font, fs, cx, cy, ink, edge,
                      tilt, sw, vertical, plate)
        else:
            d = ImageDraw.Draw(out_img)
            if vertical:
                y = cy - th // 2
                for ch in text:
                    b = d.textbbox((0, 0), ch, font=font)
                    d.text((cx - (b[2] - b[0]) // 2 - b[0], y - b[1]), ch, font=font,
                           fill=as_rgba(ink), stroke_width=max(1, fs // 12), stroke_fill=as_rgba(edge))
                    y += b[3] - b[1]
            else:
                probe = ImageDraw.Draw(Image.new("RGB", (10, 10)))
                box = probe.textbbox((0, 0), text, font=font)
                d.text(
                    (cx - tw // 2 - box[0], cy - th // 2 - box[1]), text, font=font,
                    fill=as_rgba(ink), stroke_width=max(1, fs // 12), stroke_fill=as_rgba(edge),
                )

        # 拟声词：逐张在 lines.json 里写 {"sfx":"咚","sfx_pos":"tr"}
        sfx = ent.get("sfx")
        if sfx:
            sfx_pos = str(ent.get("sfx_pos") or "tr")
            sfx_pos = {"top": "tc", "bottom": "bc"}.get(sfx_pos, sfx_pos)
            # 注脚实际画出来比字框大一圈（描边和倾斜），让的时候多让一点
            m = max(2, fs // 4)
            cap = (cap_box[0] - m, cap_box[1] - m, cap_box[2] + m, cap_box[3] + m)
            real = draw_sfx(img, str(sfx), sfx_pos, font_path, findex, args.size,
                            color=ent.get("sfx_color"), head=head, avoid=[cap],
                            target=out_img)
            print(f"   {f.stem}: 拟声词「{sfx}」落在 {real}")

        out_img.save(dst / (f.stem + ".png"))
        hit += 1

    print(f"完成：{hit} 张贴字，{len(files) - hit} 张原样保留 -> {dst}")
    if kept_alpha:
        print(f"透明底已保留：{kept_alpha} 张（输出为带透明通道的 PNG）")
    if used:
        spread = " ".join(f"{p}×{n}" for p, n in sorted(used.items(), key=lambda kv: -kv[1]))
        print(f"字位分布：{spread}")
        if len(used) == 1 and hit > 2:
            print("提醒：全套字位只有一种。要么图太满，要么用了固定 --pos。改 --layout auto 或逐张指定 pos。")


if __name__ == "__main__":
    main()
