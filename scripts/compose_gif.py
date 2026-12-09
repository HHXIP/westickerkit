#!/usr/bin/env python3
"""给动态表情 GIF 逐帧叠注脚字。

静态图用 compose_text.py；动图用它。视频生成的画面主体往往占满画布，
没有预留字带，所以本脚本先把每帧主体等比压进上方 72%，底部腾出字带，
再逐帧叠同一句话，最后导出为可循环 GIF 并压到指定大小以内。

用法：
    python compose_gif.py --video ./raw.mp4 --text "甲方来了" --out ./out.gif
    python compose_gif.py --gif ./raw.gif --text "甲方来了" --out ./out.gif --max-kb 1024

ffmpeg 只在 --video 输入时需要；--gif 输入纯 Pillow 即可。
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageFont, ImageSequence
except ImportError:
    sys.exit("需要 Pillow：pip install Pillow")

FONT_CANDIDATES = [
    ("C:/Windows/Fonts/STHUPO.TTF", 0),
    ("C:/Windows/Fonts/SIMYOU.TTF", 0),
    ("/System/Library/Fonts/Supplemental/Yuanti.ttc", 0),
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 0),
    ("C:/Windows/Fonts/msyhbd.ttc", 0),
]
INK = (43, 31, 24)      # 深暖棕，和描边呼应
EDGE = (255, 255, 255)  # 白边在白底上隐形，只撑开笔画缝，四字也不粘


def find_ffmpeg(explicit=None):
    if explicit and Path(explicit).exists():
        return explicit
    found = shutil.which("ffmpeg")
    if found:
        return found
    # 常见 Windows 位置：剪映自带
    base = Path(os.environ.get("LOCALAPPDATA", "")) / "JianyingPro" / "Apps"
    if base.is_dir():
        for exe in sorted(base.glob("*/ffmpeg.exe"), reverse=True):
            return str(exe)
    # 兜底：imageio-ffmpeg 自带的 ffmpeg 二进制（pip install imageio-ffmpeg）
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def find_font():
    for path, idx in FONT_CANDIDATES:
        if Path(path).exists():
            return path, idx
    sys.exit("找不到中文字体，装一个 Noto Sans CJK 或修改 FONT_CANDIDATES")


def fit_font(text, size, font_path, index, max_ratio=0.30, width_ratio=0.84):
    probe = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    avail = size * width_ratio
    for fs in range(max(10, int(size * max_ratio)), 9, -2):
        font = ImageFont.truetype(font_path, fs, index=index)
        box = probe.textbbox((0, 0), text, font=font)
        if box[2] - box[0] <= avail:
            return font, fs
    return ImageFont.truetype(font_path, 10, index=index), 10


def video_to_raw_gif(video, ffmpeg, fps, size, tmpdir):
    """视频 → 原始 GIF（无字），返回 GIF 路径。"""
    raw = Path(tmpdir) / "raw.gif"
    vf = (f"fps={fps},scale={size}:{size}:flags=lanczos,"
          "split[s0][s1];[s0]palettegen=max_colors=128[p];[s1][p]paletteuse=dither=bayer:bayer_scale=3")
    cmd = [ffmpeg, "-v", "error", "-i", str(video), "-vf", vf, "-loop", "0", "-y", str(raw)]
    subprocess.run(cmd, check=True)
    return raw


def whiten_background(img, min_bg=200):
    """把偏灰的背景拉成纯白。

    视频生成出来的底色常常是灰白（230~245），和静态图 PSNG 的纯白摆在一起
    会明显发脏。做法是取四角中位色当背景色，再整体乘一个增益把它顶到 255。
    比起"抠背景"，整图乘增益不会切边、不会让淡墨笔触出现毛刺。
    背景本来就够白（< min_bg 说明背景偏暗，不是白底）时原样返回。
    """
    w, h = img.size
    s = max(4, min(w, h) // 24)
    boxes = [(0, 0, s, s), (w - s, 0, w, s), (0, h - s, s, h), (w - s, h - s, w, h)]
    px = []
    for b in boxes:
        px.extend(list(img.crop(b).getdata()))
    bg = sum(sorted(c[i] for c in px)[len(px) // 2] for i in range(3)) / 3
    if bg < min_bg or bg >= 255:
        return img
    g = 255.0 / bg
    lut = bytes(min(255, int(v * g + 0.5)) for v in range(256)) * 3
    return img.point(lut)


def relayout_and_caption(src_gif, text, size, band_ratio, font_path, index,
                         subject_ratio=1.0, whiten_bg=False):
    """逐帧：主体压进上方、底部留字带、叠字。"""
    src = Image.open(src_gif)
    frames = []
    band_top = int(size * (1 - band_ratio))
    frame_h = band_top
    font, fs = fit_font(text, size, font_path, index)

    probe = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    box = probe.textbbox((0, 0), text, font=font, stroke_width=max(2, fs // 12))
    tw = box[2] - box[0]
    tx = (size - tw) // 2 - box[0]
    ty = band_top + (size - band_top - (box[3] - box[1])) // 2 - box[1]

    body_side = max(48, int(frame_h * subject_ratio))
    off_x = (size - body_side) // 2
    off_y = max(0, (frame_h - body_side) // 2)

    for frame in ImageSequence.Iterator(src):
        rgb = frame.convert("RGB").resize((size, size), Image.LANCZOS)
        if whiten_bg:
            rgb = whiten_background(rgb)
        # 主体等比压进上方字带以上的区域，水平居中
        body = rgb.resize((body_side, body_side), Image.LANCZOS)
        canvas = Image.new("RGB", (size, size), (255, 255, 255))
        canvas.paste(body, (off_x, off_y))
        d = ImageDraw.Draw(canvas)
        sw = max(2, fs // 12)
        d.text((tx, ty), text, font=font, fill=INK,
               stroke_width=sw, stroke_fill=EDGE)
        frames.append(canvas)

    durations = []
    src.seek(0)
    for fr in ImageSequence.Iterator(src):
        durations.append(fr.info.get("duration", 100))
    return frames, durations


def save_limited(frames, durations, out, max_kb, loop=0):
    """导出 GIF，超限时依次降帧、减色。"""
    def write(fr, dur, colors):
        fr[0].save(out, save_all=True, append_images=fr[1:], duration=dur,
                   loop=loop, optimize=True, disposal=2,
                   **({"colors": colors} if colors else {}))

    write(frames, durations, 256)
    size_kb = out.stat().st_size / 1024
    if size_kb <= max_kb:
        return size_kb

    # 隔帧抽帧
    step = 2
    while step < 8:
        fr = frames[::step]
        dur = [durations[0] * step] * len(fr)
        write(fr, dur, 128)
        size_kb = out.stat().st_size / 1024
        if size_kb <= max_kb:
            return size_kb
        step += 1

    write(frames[::8], [durations[0] * 8] * len(frames[::8]), 64)
    return out.stat().st_size / 1024


def main():
    ap = argparse.ArgumentParser(description="给动态表情 GIF 逐帧叠字")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--video", help="输入 mp4（需要 ffmpeg）")
    src.add_argument("--gif", help="输入 GIF（纯 Pillow）")
    ap.add_argument("--text", help="注脚字，直接给字符串")
    ap.add_argument("--lines", help="或给 lines.json：{\"D08\": \"甲方来了\"}")
    ap.add_argument("--id", help="配合 --lines 指定用哪条注脚")
    ap.add_argument("--out", required=True, help="输出 GIF 路径")
    ap.add_argument("--size", type=int, default=240, help="画布边长")
    ap.add_argument("--band-ratio", type=float, default=0.28, help="底部字带占比")
    ap.add_argument("--subject-ratio", type=float, default=1.0,
                    help="主体在字带上方区域内的占比，<1 时四周多留白（半身特写类视频调到 0.82~0.88 更透气）")
    ap.add_argument("--whiten-bg", action="store_true",
                    help="把偏灰背景提成纯白（视频生成的底色常是灰白，与静态纯白图不统一时用）")
    ap.add_argument("--fps", type=int, default=12, help="视频转 GIF 的帧率")
    ap.add_argument("--start-frame", type=int, default=0, help="从第几帧开始（用于裁掉视频开头的静止/背影段）")
    ap.add_argument("--end-frame", type=int, default=0, help="到第几帧结束（0=全部；配合下项做循环）")
    ap.add_argument("--pingpong", action="store_true", help="正放接倒放，首尾无缝循环（适合一次转身类动作）")
    ap.add_argument("--max-kb", type=int, default=1024, help="输出大小上限 KB")
    ap.add_argument("--ffmpeg", help="ffmpeg 路径（自动探测时可省）")
    args = ap.parse_args()

    text = args.text
    if not text and args.lines:
        lines = json.loads(Path(args.lines).read_text(encoding="utf-8"))
        text = lines.get(args.id) if args.id else (list(lines.values())[0] if lines else None)
    if not text:
        sys.exit("要给 --text，或给 --lines + --id")

    font_path, index = find_font()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp:
        if args.video:
            ffmpeg = find_ffmpeg(args.ffmpeg)
            if not ffmpeg:
                sys.exit("找不到 ffmpeg，用 --ffmpeg 指定路径")
            src_gif = video_to_raw_gif(args.video, ffmpeg, args.fps, args.size, tmp)
        else:
            src_gif = args.gif

        frames, durations = relayout_and_caption(
            src_gif, text, args.size, args.band_ratio, font_path, index,
            subject_ratio=args.subject_ratio, whiten_bg=args.whiten_bg)

        # 裁掉开头静止段 / 结尾段
        end = args.end_frame if args.end_frame else len(frames)
        frames = frames[args.start_frame:end]
        durations = durations[args.start_frame:end]

        # 正放接倒放：回头类动作首尾自然接上，循环无跳帧
        if args.pingpong and len(frames) > 1:
            frames = frames + frames[-2:0:-1]
            durations = durations + durations[-2:0:-1]

        final_kb = save_limited(frames, durations, out, args.max_kb)

    print(f"完成：{len(frames)} 帧 → {out}（{final_kb:.0f}KB，上限 {args.max_kb}KB）")


if __name__ == "__main__":
    main()
