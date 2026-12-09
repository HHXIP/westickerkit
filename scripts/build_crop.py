# -*- coding: utf-8 -*-
"""全自动表情包 · 策略 A 批量生成 (底部裁条去水印 + 压缩成 GIF)

采用底部裁条法(人物完整), 居中裁剪 0.72 会切到人物故不采用。
对每段视频做:
  底部裁条 crop=iw-80:ih-80:(iw-(ih-80))/2:0 (960x960 -> 880x880, 底部80px水印条整条裁掉)
  -> scale 240 -> 清晰优先自适应降档 -> GIF(默认 <=500KB 微信官方主图硬上限)

★清晰优先自适应(best): 在 <=TARGET KB 内取最高色数+够用帧率, 时长取满足上限的最长值(<=2.5s)。
  --target 500 微信官方主图硬上限(最佳画质: 约2s/128色)
  --target 100 主动加严的自设优化值, 非平台要求(清晰与长循环二选一, 约1-1.5s/32-64色)
  --target 1000 兜底(几乎原画质)

若输入图预先加过白边(见 SKILL.md「已有静态图」流程), 水印落在纯白区, 本裁法人物零切割。

用法 (在项目目录, 即含 03_视频/ 的目录里运行):
  python build_crop.py --target 500 --force   # 全量重压到 500KB 最佳画质
  python build_crop.py --target 100 --force   # 全量重压到 100KB(主动加严, 非平台要求)
  python build_crop.py --force --strip 96   # 水印条高度不是 80px 时用 --strip 指定
  python build_crop.py --probe             # 只导出底部刻度对照图 _probe_strip.png，用来量水印条高度
  python build_crop.py 01_shoudao             # 只跑指定一张
"""
import os, sys, subprocess, time

BASE = os.getcwd()                       # 项目目录(含 03_视频)
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SKILL_ROOT = os.path.dirname(SCRIPT_DIR)


def asset(name):
    for d in (BASE, SKILL_ROOT, os.path.join(SKILL_ROOT, 'assets'),
              SCRIPT_DIR, os.path.join(SCRIPT_DIR, 'assets')):
        p = os.path.join(d, name)
        if os.path.exists(p):
            return p
    return os.path.join(SKILL_ROOT, 'assets', name)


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
VID = os.path.join(BASE, '03_视频')
OUT = os.path.join(BASE, '06_成品')
# ★ 兜底: 若当前 cwd 不是项目目录(03_视频 不存在), 回退到脚本所在的项目根
#   (工具根目录/scripts/.. = 工具根; 项目结构 <项目名>/03_视频)
if not os.path.isdir(VID):
    for cand in (SCRIPT_DIR, SKILL_ROOT,
                 os.path.dirname(SKILL_ROOT), os.path.dirname(SCRIPT_DIR)):
        if os.path.isdir(os.path.join(cand, '03_视频')):
            BASE = cand
            VID = os.path.join(BASE, '03_视频')
            OUT = os.path.join(BASE, '06_成品')
            break
os.makedirs(OUT, exist_ok=True)

CROP = 0.72                  # (旧参数, 保留兼容)
STRIP = 80                   # 底部裁条高度(px), --strip 可调; 不知道该裁多少时用 --probe 量
TIMEOUT = 120
TARGET = 500                 # 官方《制作规范》主图硬上限 500KB; --target 100 是主动加严(非平台要求)
PROBE = False                # --probe: 只导出底部区域带刻度的对照图, 不生成 GIF

# ★ 参数解析: 同时支持 `--key=val` 与 `--key val`(空格) 两种写法, 后者的值不能误判成文件名
FORCE = '--force' in sys.argv[1:]
only = []
_argv = sys.argv[1:]
_i = 0
while _i < len(_argv):
    a = _argv[_i]
    if a == '--force':
        _i += 1; continue
    if a == '--probe':
        PROBE = True; _i += 1; continue
    if a.startswith('--target'):
        TARGET = int(a.split('=', 1)[1]) if '=' in a else int(_argv[_i + 1]); _i += (1 if '=' in a else 2); continue
    if a.startswith('--strip'):
        STRIP = int(a.split('=', 1)[1]) if '=' in a else int(_argv[_i + 1]); _i += (1 if '=' in a else 2); continue
    if a.startswith('--crop'):
        CROP = float(a.split('=', 1)[1]) if '=' in a else float(_argv[_i + 1]); _i += (1 if '=' in a else 2); continue
    if not a.startswith('--'):
        only.append(a)
    _i += 1


def fresh(out):
    if FORCE or not os.path.exists(out) or os.path.getsize(out) < 1024:
        return False
    t = os.path.getmtime(out)
    for dep in (__file__,):
        if os.path.exists(dep) and os.path.getmtime(dep) > t:
            return False
    return True


def bayer_of(colors):
    return 2 if colors >= 64 else 3

# ★ mp4 拼音 key -> 成品中文名 (与 make_gifs.py 产出命名一致)
NAME_MAP = {
    '01_shoudao': '01_收到', '02_jiayou': '02_加油', '03_dianzan': '03_点赞',
    '04_shengqi': '04_生气', '05_moyu': '05_摸鱼', '06_zhenjing': '06_震惊',
    '07_daoqian': '07_道歉', '08_kaixin': '08_开心', '09_bixin': '09_比心',
    '10_wanan': '10_晚安', '11_wuyu': '11_无语', '12_weiqu': '12_委屈',
}

def out_name(key):
    """成品 GIF 文件名: 优先用中文名映射, 未知 key 回落拼音。"""
    return NAME_MAP.get(key, key) + '.gif'

def vfc(fps, colors, t):
    return (f"crop=iw-{STRIP}:ih-{STRIP}:(iw-(ih-{STRIP}))/2:0,"
            f"scale=240:240,fps={fps},"
            f"split[q0][q1];[q0]palettegen=max_colors={colors}:stats_mode=diff[p];"
            f"[q1][p]paletteuse=dither=bayer:bayer_scale={bayer_of(colors)}[out]")

_PROBE = os.path.join(BASE, '_probe.gif')

def size_of(fps, colors, t, vid):
    # ★ 注意: 不删除 _PROBE, 由 ffmpeg -y 下次覆盖即可; 避免批量 os.remove 触发安全删除钩子
    r = subprocess.run([FF, '-y', '-i', vid, '-t', f'{t:.2f}', '-filter_complex', vfc(fps, colors, t),
                        '-map', '[out]', '-loop', '0', _PROBE, '-hide_banner', '-loglevel', 'error'],
                       capture_output=True, text=True, timeout=TIMEOUT)
    if r.returncode != 0 or not os.path.exists(_PROBE):
        return None
    return os.path.getsize(_PROBE) / 1024

def best(target, vid):
    """★3秒优先自适应: 用户标准=3秒最佳(微信/聊天表情)。
    先锁定时长=3.0s, 从高画质往下找能在 <=target 内装下的最高画质;
    若 3.0s 连最低画质都装不下(极罕见), 才在最高画质档里缩时长插值到恰好 target。
    避免掉到 1.5-2s 显得急促/动作不完整。"""
    CAP = 3.0
    feats = [(12,128),(12,96),(10,128),(10,96),(10,64),(8,128),(8,96),(8,64),
             (6,64),(5,48),(5,32),(4,32),(4,24),(4,16)]
    # 1) 优先 3.0s, 从高画质往下找能装下的最高画质
    for fps, colors in feats:
        s = size_of(fps, colors, CAP, vid)
        if s is not None and s <= target:
            return fps, colors, CAP
    # 2) 3.0s 最低画质也装不下 -> 在最高画质档里缩时长插值到恰好 target
    for fps, colors in feats:
        s1 = size_of(fps, colors, 1.0, vid)
        if s1 is None:
            continue
        if s1 <= target:
            sCap = size_of(fps, colors, CAP, vid)
            if sCap is None:
                return fps, colors, 1.0
            return fps, colors, 1.0 + (CAP - 1.0) * (target - s1) / (sCap - s1)
    return 4, 16, 1.0

def build(key):
    vid = os.path.join(VID, key + '.mp4')
    out = os.path.join(OUT, out_name(key))
    if not os.path.exists(vid):
        return None, 'missing video: ' + vid
    fps, colors, t0 = best(TARGET * 0.95, vid)   # ★ 0.95 安全余量: 插值估算有偏差, 留头防实际略超
    tmp = out[:-4] + '.tmp.gif'   # 必须 .gif 后缀, 否则 ffmpeg 认不出封装
    # ★ 必须用 -filter_complex (split/palettegen 是复杂滤镜图); 用 -vf 会让 [out] 标签+ -map 失效
    # 超限重试: 实际编码常比估算略大, 超出则缩 10% 时长 / 降 2 帧率 再试, 保证 <=TARGET
    cands = [(fps, colors, t0),
             (fps, colors, round(t0 * 0.9, 2)),
             (max(fps - 2, 4), colors, round(t0 * 0.9, 2)),
             (max(fps - 4, 4), max(colors - 32, 16), round(t0 * 0.85, 2))]
    last_err = 'empty output'
    for (fps2, colors2, t2) in cands:
        vf = vfc(fps2, colors2, t2)
        cmd = [FF, '-y', '-i', vid, '-t', f'{t2:.2f}', '-filter_complex', vf,
               '-map', '[out]', '-loop', '0', tmp,
               '-hide_banner', '-loglevel', 'error']
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, cwd=BASE, timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            if os.path.exists(tmp):
                try: os.remove(tmp)
                except OSError: pass
            return None, f'TIMEOUT>{TIMEOUT}s'
        if r.returncode != 0 or not os.path.exists(tmp) or os.path.getsize(tmp) < 1024:
            last_err = (r.stderr.strip()[-200:] or 'empty output')
            if os.path.exists(tmp):
                try: os.remove(tmp)
                except OSError: pass
            continue
        if os.path.getsize(tmp) / 1024 <= TARGET:
            os.replace(tmp, out)
            return out, None
        # 仍超: 清理, 进入下一候选
        if os.path.exists(tmp):
            try: os.remove(tmp)
            except OSError: pass
    return None, last_err


def probe_strip():
    """导出第一段视频的底部 30% 画面，叠上带刻度的横线，用来量水印条该裁多高。
    刻度是原画面的 y 坐标：找到水印上沿那条线，strip = 画面高度 - 该刻度。"""
    vids = sorted(f[:-4] for f in os.listdir(VID) if f.endswith('.mp4'))
    if not vids:
        sys.exit('没有可用的 mp4: ' + VID)
    raw = os.path.join(BASE, '_probe_frame.png')
    subprocess.run([FF, '-y', '-ss', '0.5', '-i', os.path.join(VID, vids[0] + '.mp4'),
                    '-frames:v', '1', raw, '-hide_banner', '-loglevel', 'error'], check=True)
    from PIL import Image, ImageDraw
    im = Image.open(raw).convert('RGB')
    w, h = im.size
    top = int(h * 0.70)
    cut = im.crop((0, top, w, h))
    d = ImageDraw.Draw(cut)
    step = max(10, h // 48)
    try:
        from PIL import ImageFont
        font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", max(14, h // 40))
    except Exception:
        font = None
    k = 0
    for y in range(top - top % step, h, step):
        yy = y - top
        d.line((0, yy, w, yy), fill=(255, 0, 0), width=1)
        k += 1
        if k % 2 == 1:                        # 每隔一条线标一次刻度，避免字挤在一起
            d.rectangle((0, yy + 1, 110, yy + 24), fill=(0, 0, 0))
            d.text((4, yy + 2), 'y=%d' % y, fill=(255, 255, 0), font=font)
    out = os.path.join(BASE, '_probe_strip.png')
    cut.save(out)
    print('对照图 ->', out)
    print('画面高度 %d。找到水印上沿对应的刻度 y，--strip 就填 %d - y。' % (h, h))


# 视频清单: 取 03_视频 下所有 mp4
vids = sorted(f[:-4] for f in os.listdir(VID) if f.endswith('.mp4'))
if only:
    vids = [v for v in vids if v in only]

if PROBE:
    probe_strip()
    sys.exit(0)

ok = skip = fail = 0
t0 = time.time()
print(f'策略A 底部裁条 strip={STRIP}, 目标 {len(vids)} 张, 模式: '
      f'{"全量" if FORCE else ("单张:"+",".join(only) if only else "增量")}', flush=True)
for key in vids:
    out = os.path.join(OUT, out_name(key))
    if not only and fresh(out):
        print(f'SKIP {key:<8} {os.path.getsize(out)/1024:7.1f}KB  (已是最新)', flush=True)
        skip += 1
        continue
    t1 = time.time()
    o, err = build(key)
    if o:
        print(f'OK   {key:<8} {os.path.getsize(o)/1024:7.1f}KB  {time.time()-t1:4.1f}s', flush=True)
        ok += 1
    else:
        print(f'FAIL {key:<8} {err}', flush=True)
        fail += 1
print(f'\n完成: 新生成 {ok} / 跳过 {skip} / 失败 {fail}, 总耗时 {time.time()-t0:.1f}s', flush=True)
