#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
微信表情专辑合规校验器。

可独立运行：
    python check_pack.py sticker_output [--pack pack.json]
也可被 make_stickers.py 调用：
    from check_pack import run
    fails, warns = run(out_dir, pack_path)

按本工具的输出结构做合规校验
（submit/ 中文字段命名 与 根目录英文命名 均支持）。
"""
import argparse
import json
import re
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageStat

BANNED = ["微信", "wechat", "腾讯", "官方", "认证", "正版"]
GIF_SIZE = (240, 240)
MAX_GIF_KB = 500

# 中文名文件 -> (尺寸, 上限KB, 是否必须透明底, 根目录英文名)
ASSETS = [
    ("封面图.png", (240, 240), 500, True, "cover.png"),
    ("聊天面板图标.png", (50, 50), 100, True, "chat_panel_icon.png"),
    ("详情页横幅.png", (750, 400), 500, False, "banner.png"),
    ("赞赏引导图.png", (750, 560), 500, False, "reward_guide.png"),
    ("赞赏致谢图.png", (750, 750), 500, False, "reward_thanks.png"),
]

# 艺术家主页素材（可选）：文件存在才检查；主页横幅硬限 80KB，与其余素材的 500KB 不同
OPTIONAL_ASSETS = [
    ("艺术家头像.png", (640, 640), 500, False, "artist_avatar.png"),
    ("艺术家主页横幅.png", (750, 400), 80, False, "artist_banner.png"),
]


def _pick(out, cn, en):
    p = out / "submit" / cn
    return p if p.exists() else out / en


def _flat_frame(im, n):
    """取第 n 帧并压到白底，便于做帧差比较（避免透明区干扰）。"""
    im.seek(n)
    fr = im.convert("RGBA")
    base = Image.new("RGBA", fr.size, "white")
    base.alpha_composite(fr)
    return base.convert("RGB")


def _dhash(im):
    """64 位感知哈希，用于两套表情两两比对「差异是否足够」。"""
    g = im.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
    px = g.load()
    return sum(1 << (x + y * 8) for y in range(8) for x in range(8)
               if px[x, y] > px[x + 1, y])


def _diff(a, b):
    return ImageStat.Stat(ImageChops.difference(a, b).convert("L")).mean[0]


def _check_img(path, label, size, kb, want_alpha, fails, warns):
    if not path.exists():
        fails.append(f"缺 {label}（{path.name}）")
        return
    im = Image.open(path)
    if im.size != size:
        fails.append(f"{label} 尺寸 {im.size}，要 {size}")
    actual_kb = path.stat().st_size / 1024
    if actual_kb > kb:
        fails.append(f"{label} {actual_kb:.0f}KB 超过 {kb}KB")
    rgba = im.convert("RGBA")
    lo = rgba.getchannel("A").getextrema()[0]
    if want_alpha:
        if lo > 8:
            fails.append(f"{label} 不是透明底（alpha 最小值 {lo}）")
    else:
        if lo < 250:
            fails.append(f"{label} 不能用透明背景（详情页横幅/赞赏图需不透明）")
        if min(ImageStat.Stat(rgba.convert("RGB")).mean) > 235:
            warns.append(f"{label} 背景太接近白色，画面可能显得单薄")


def _check_text(pack, fails, warns):
    if not pack:
        return
    name = pack.get("name", "")
    intro = pack.get("intro", "")
    cr = pack.get("copyright", "")
    line = pack.get("reward_line", "")
    if not 1 <= len(name) <= 8 or re.search(r"[\s，。！？、,.!?]", name):
        fails.append(f"表情名称要 1–8 字、无标点无空格：{name!r}")
    if len(intro) > 80:
        fails.append(f"表情介绍超过 80 字：{len(intro)}")
    if len(cr) > 10:
        fails.append(f"版权信息超过 10 字：{cr!r}")
    if line and not 5 <= len(line) <= 15:
        fails.append(f"赞赏引导语要 5–15 字：{line!r}")
    for field, text in (("名称", name), ("介绍", intro), ("引导语", line)):
        for b in BANNED:
            if b.lower() in text.lower():
                fails.append(f"{field}里有「{b}」，容易被驳回")

    stickers = pack.get("stickers", [])
    if not 8 <= len(stickers) <= 24:
        fails.append(f"一套要 8–24 张，pack.json 里 {len(stickers)} 张")
    words = [s.get("word", "") for s in stickers]
    for w in words:
        if len(w) > 4 or re.search(r"[^\w]", w):
            fails.append(f"含义词要 ≤4 字、不带符号：{w!r}")
    for w in {x for x in words if words.count(x) > 1}:
        fails.append(f"含义词重复：{w}")
    for s in stickers:
        for b in BANNED:
            if b.lower() in (s.get("caption") or "").lower():
                fails.append(f"配字里有「{b}」：{s['caption']}")


def run(out_dir, pack_path=None, verbose=True, allow_static=False):
    """
    allow_static=True 时，单帧 GIF 只告警不判失败（用于静态宫格图的排版预览）。
    正式投稿的动态专辑应设 False。
    """
    out = Path(out_dir)
    fails, warns = [], []

    # ---- 文案层 ----
    pack = None
    if pack_path is None:
        cand = out / "pack.json"
        pack_path = cand if cand.exists() else None
    if pack_path:
        try:
            pack = json.loads(Path(pack_path).read_text(encoding="utf-8"))
        except Exception as e:
            fails.append(f"pack.json 读取失败：{e}")
    _check_text(pack, fails, warns)

    # ---- 表情图 ----
    gdir = out / "submit" / "表情图"
    if not gdir.is_dir():
        gdir = out / "main"
    gifs = sorted(gdir.glob("*.gif")) if gdir.is_dir() else []
    if not 8 <= len(gifs) <= 24:
        fails.append(f"一套要 8–24 张 GIF，实际 {len(gifs)} 张（{gdir}）")

    hashes = []
    for i, g in enumerate(gifs, 1):
        tag = f"{g.stem}"
        im = Image.open(g)
        if im.size != GIF_SIZE:
            fails.append(f"{tag} 尺寸 {im.size}，要 240×240")
        kb = g.stat().st_size / 1024
        if kb > MAX_GIF_KB:
            fails.append(f"{tag} {kb:.0f}KB 超过 500KB")
        n = getattr(im, "n_frames", 1)
        if n < 2:
            msg = f"{tag} 只有 1 帧，不是动图；微信动态表情要求 GIF ≥2 帧"
            if allow_static:
                warns.append(msg + "（源为静态宫格图，仅作排版预览）")
            else:
                fails.append(msg)
            continue
        if im.info.get("loop") != 0:
            fails.append(f"{tag} 没有设无限循环（loop=0）")
        first, mid = _flat_frame(im, 0), _flat_frame(im, n // 2)
        d = _diff(first, mid)
        if d < 1.0:
            warns.append(f"{tag} 动作太小（帧差 {d:.1f}），可能看着不动")
        last = _flat_frame(im, n - 1)
        if _diff(first, last) > 18:
            warns.append(f"{tag} 首尾帧差别大，循环可能跳一下")
        hashes.append((tag, _dhash(mid)))

    for x in range(len(hashes)):
        for y in range(x + 1, len(hashes)):
            dist = bin(hashes[x][1] ^ hashes[y][1]).count("1")
            if dist < 6:
                warns.append(f"{hashes[x][0]} 和 {hashes[y][0]} 太像（距离 {dist}），"
                             "官方要求同一套差异足够")

    # ---- 配套图 ----
    for cn, size, kb, alpha, en in ASSETS:
        _check_img(_pick(out, cn, en), cn, size, kb, alpha, fails, warns)

    # ---- 可选配套图：只在文件存在时才查（不开通艺术家主页的包没有这两张，不算缺） ----
    for cn, size, kb, alpha, en in OPTIONAL_ASSETS:
        p = _pick(out, cn, en)
        if p.exists():
            _check_img(p, cn, size, kb, alpha, fails, warns)

    if verbose:
        for w in warns:
            print("WARN", w)
        for f in fails:
            print("FAIL", f)
        print(f"结果：{len(fails)} 个必须改（FAIL），{len(warns)} 个要人看（WARN）。")
        print("机器查不了、必须人眼确认：配字错别字、角色变形、循环跳帧、"
              "横幅有无文字、深色背景白边、素材权利。")
    return fails, warns


def main():
    ap = argparse.ArgumentParser(description="微信表情专辑合规校验")
    ap.add_argument("dir", help="技能输出目录")
    ap.add_argument("--pack", help="pack.json 路径（默认找输出目录下的 pack.json）")
    a = ap.parse_args()
    fails, _ = run(a.dir, a.pack)
    sys.exit(min(len(fails), 100))


if __name__ == "__main__":
    main()
