# -*- coding: utf-8 -*-
"""通用·一段视频拆 N 个表情 -> 240x240 GIF (微信动态表情包)

本脚本遵循的硬约束:
  - GIF 无限循环(-loop 0)。
  - **缩略图 = 最关键的一帧**: 微信用 GIF 第一帧当缩略图, 缺省必须是"最具代表性的定格帧",
    不能是入场/过渡帧。做法: 在每个表情片段内用「最接近该片段平均图的帧」当关键帧,
    将该帧重排到首帧(其余帧顺序不变 -> 循环仍无缝, 因原相邻帧仍相邻)。

用法(项目目录, 即含 03_视频/ 的目录; 或直接改 IN_DIR):
  python split_gif.py                       # 自动按帧差分找切换点, 每段拆 2 个表情
  python split_gif.py --parts 3             # 每段拆 3 个表情(等分兜底)
  python split_gif.py --cut 2.2,3.5         # 手动指定切换点(秒, 逗号分隔)
  python split_gif.py --only 022,024        # 只重做名字里含 022/024 的视频(局部返工, 不碰其余成品)
  python split_gif.py --target 100          # 微信上架主图硬上限(默认 500KB 聊天表情)
命名: 默认 <视频名>_1/_2...; 若配 PLAN(见下)可用中文表情名。

★定刀口必须 0.1s 精度: 0.4s 网格目检定刀口会漏, 前段尾部会串进下个
  表情 0.2~0.4s。定位切换点后, 对嫌疑段做 0.1s 间隔抽帧时间轴逐格确认; 刀口宁早勿晚。

无水印视频: 仅 scale 240(不裁条/不裁角)。若视频带右下角 AI 水印, 请改用 build_crop.py 的
底部裁条策略(crop=iw-80:ih-80:(iw-(ih-80))/2:0)或先跑策略 A。
"""
import os, sys, subprocess, time, re

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SKILL_ROOT = os.path.dirname(SCRIPT_DIR)

def _first_existing_dir(names):
    for d in (os.getcwd(), SKILL_ROOT, os.path.join(SKILL_ROOT, 'assets')):
        if os.path.isdir(os.path.join(d, names)):
            return os.path.join(d, names)
    return os.path.join(os.getcwd(), names)

IN_DIR = _first_existing_dir('03_视频')     # 源视频目录
OUT = _first_existing_dir('06_成品')         # 成品目录
WORK = os.path.join(os.path.dirname(OUT), '_work')

def find_ffmpeg():
    import shutil
    f = shutil.which('ffmpeg') or shutil.which('ffmpeg.exe')
    if f:
        return f
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        pass
    sys.exit('ffmpeg not found: install ffmpeg or pip install imageio-ffmpeg')

FF = find_ffmpeg()
os.makedirs(OUT, exist_ok=True)
os.makedirs(WORK, exist_ok=True)

TARGET = 500
PARTS = 2
FORCE = '--force' in sys.argv[1:]
ONLY = None                     # --only 022,024 只重做名字含该子串的视频(局部返工)
CUTS = None
_argv = sys.argv[1:]
for a in _argv:
    if a.startswith('--target'):
        TARGET = int(a.split('=', 1)[1])
    if a.startswith('--parts'):
        PARTS = int(a.split('=', 1)[1])
    if a.startswith('--cut'):
        CUTS = [float(x) for x in a.split('=', 1)[1].split(',')]
    if a.startswith('--only'):
        v = a.split('=', 1)[1] if '=' in a else _argv[_argv.index(a) + 1]
        ONLY = [x.strip() for x in v.split(',') if x.strip()]

TIMEOUT = 120
EXTRACT_FPS = 12
DETECT_FPS = 10
_PROBE = os.path.join(os.path.dirname(OUT), '_probe.gif')

# 可选: 显式命名/节拍表 {视频stem: [(名字, 起, 止), ...]}; 止=None 到结尾。配了就用它, 否则自动。
PLAN = {}

def bayer_of(colors):
    return 2 if colors >= 64 else 3

def dur_of(vid):
    r = subprocess.run([FF, '-hide_banner', '-i', vid], capture_output=True, text=True, timeout=TIMEOUT)
    m = re.search(r'Duration:\s*(\d+):(\d+):(\d+\.\d+)', r.stderr)
    if not m:
        return None
    h, mi, s = m.groups()
    return int(h) * 3600 + int(mi) * 60 + float(s)

def detect_cut(vid, total):
    """帧差分找最大突变峰 -> 表情切换点(秒)。落在中间 20%~85% 区间内, 避免首尾噪声。"""
    d = os.path.join(WORK, '_detect_' + str(int(time.time() * 1000)))
    os.makedirs(d, exist_ok=True)
    subprocess.run([FF, '-y', '-i', vid, '-vf', f'fps={DETECT_FPS},scale=64:64',
                    '-pix_fmt', 'gray', os.path.join(d, 'f%04d.png'),
                    '-hide_banner', '-loglevel', 'error'], timeout=TIMEOUT)
    from PIL import Image
    fs = sorted(os.path.join(d, f) for f in os.listdir(d) if f.endswith('.png'))
    pix = [list(Image.open(f).getdata()) for f in fs]
    best_t, best_d = total / 2, -1
    for i in range(1, len(pix)):
        t = i / DETECT_FPS
        if not (total * 0.20 <= t <= total * 0.85):
            continue
        a, b = pix[i - 1], pix[i]
        s = sum(abs(a[j] - b[j]) for j in range(len(a))) / len(a)
        if s > best_d:
            best_d, best_t = s, t
    return best_t

def pick_key(frames):
    from PIL import Image
    feats = []
    for f in frames:
        feats.append(list(Image.open(f).convert('L').resize((8, 8)).getdata()))
    n = len(feats)
    avg = [sum(col) / n for col in zip(*feats)]
    bi, bd = 0, float('inf')
    for i, ft in enumerate(feats):
        d = sum((ft[j] - avg[j]) ** 2 for j in range(64))
        if d < bd:
            bd, bi = d, i
    return bi

def author(listpath, fps, colors, out):
    filt = (f"fps={fps},split[q0][q1];[q0]palettegen=max_colors={colors}:stats_mode=diff[p];"
            f"[q1][p]paletteuse=dither=bayer:bayer_scale={bayer_of(colors)}[out]")
    return subprocess.run([FF, '-y', '-f', 'concat', '-safe', '0', '-i', listpath,
                           '-filter_complex', filt, '-map', '[out]', '-loop', '0', out,
                           '-hide_banner', '-loglevel', 'error'],
                          capture_output=True, text=True, timeout=TIMEOUT)

def build(out, start, dur, vid, tag):
    d = os.path.join(WORK, f'{tag}_{int(time.time()*1000)}')
    os.makedirs(d, exist_ok=True)
    r = subprocess.run([FF, '-y', '-ss', f'{start:.3f}', '-i', vid, '-t', f'{dur:.3f}',
                        '-vf', f'fps={EXTRACT_FPS},scale=240:240', '-start_number', '0',
                        os.path.join(d, 'f%05d.png'), '-hide_banner', '-loglevel', 'error'],
                       capture_output=True, text=True, timeout=TIMEOUT)
    frames = sorted(os.path.join(d, f) for f in os.listdir(d) if f.endswith('.png'))
    if len(frames) < 2:
        return None, 'extract failed: ' + (r.stderr.strip()[-160:] or 'no frames')
    k = pick_key(frames)                      # ★关键帧置首(缩略图)
    ordered = frames[k:] + frames[:k]
    listp = os.path.join(d, 'list.txt')
    with open(listp, 'w', encoding='utf-8') as fh:
        for p in ordered:
            fh.write("file '%s'\n" % p.replace('\\', '/'))
            fh.write("duration %.5f\n" % (1.0 / EXTRACT_FPS))
    ladder = [(12,128),(12,96),(10,128),(10,96),(10,64),(8,128),(8,96),(8,64),(6,64),(5,48)]
    last = 'empty'
    for fps, colors in ladder:
        rr = author(listp, fps, colors, _PROBE)
        if rr.returncode != 0 or not os.path.exists(_PROBE) or os.path.getsize(_PROBE) < 1024:
            last = (rr.stderr.strip()[-160:] or 'empty output'); continue
        kb = os.path.getsize(_PROBE) / 1024
        if kb <= TARGET:
            os.replace(_PROBE, out)
            return out, None
        last = 'oversize %.0fKB' % kb
    return None, last

vids = sorted(f for f in os.listdir(IN_DIR) if f.lower().endswith(('.mp4', '.mov', '.webm')))
ok = skip = fail = 0
t0 = time.time()
idx = 0
print(f'拆分+压制: {len(vids)} 视频, 目标 {TARGET}KB, 模式: {"全量" if FORCE else "增量"}', flush=True)
for fn in vids:
    vid = os.path.join(IN_DIR, fn)
    stem = os.path.splitext(fn)[0]
    total = dur_of(vid)
    if total is None:
        print(f'FAIL {fn} 无法读取时长', flush=True); fail += 1; continue
    segs = PLAN.get(stem)
    if not segs:
        if CUTS:
            cuts = CUTS
        elif PARTS == 2:
            cuts = [detect_cut(vid, total)]
        else:
            cuts = [total * i / PARTS for i in range(1, PARTS)]
        bounds = [0.0] + cuts + [total]
        segs = [(f'{stem}_{i+1}', bounds[i], bounds[i + 1]) for i in range(len(bounds) - 1)]
    for name, start, end in segs:
        idx += 1
        if ONLY and not any(x in stem for x in ONLY):
            continue
        dur = (total - start) if end is None else (end - start)
        out = os.path.join(OUT, f'{idx:02d}_{name}.gif')
        if (not FORCE) and os.path.exists(out) and os.path.getsize(out) >= 1024:
            print(f'SKIP {os.path.basename(out):<20} {os.path.getsize(out)/1024:7.1f}KB', flush=True)
            skip += 1; continue
        t1 = time.time()
        o, err = build(out, start, dur, vid, f'{idx:02d}')
        if o:
            print(f'OK   {os.path.basename(o):<20} {os.path.getsize(o)/1024:7.1f}KB  {time.time()-t1:4.1f}s', flush=True)
            ok += 1
        else:
            print(f'FAIL {os.path.basename(out):<20} {err}', flush=True)
            fail += 1
print(f'\n完成: 新生成 {ok} / 跳过 {skip} / 失败 {fail}, 总耗时 {time.time()-t0:.1f}s', flush=True)
