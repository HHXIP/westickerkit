# -*- coding: utf-8 -*-
"""上架素材规格自检 + 一致性核对 + 重复检测，输出 Markdown 报告。

覆盖三类检查：
  1) 规格：尺寸 / 体积 / 透明度 / 色彩模式 / 内容触边 / 背景残留 / 空图
  2) 一致性：编号齐全；主图 == 终稿（逐像素）；缩略图 == 主图 LANCZOS 缩
  3) 重复：主图两两比对，只看双方都不透明区域（alpha>200）的 RGB 差异，
          平均差 < DUP_TOL 判疑似重复。**不要用轮廓 IoU 判重**——同一角色
          同一坐姿骨架的 IoU 可达 0.98，会大量假警报。

用法:
  python validate_assets.py --root <上架素材目录> [--final-dir <终稿目录>]
                            [--spec spec.json] [--mapping map.json]
                            [--report <输出.md>] [--tol-residue 12]

退出码：0 = 无问题；1 = 存在规格/一致性/重复问题。
"""
import argparse
import json
import os
import sys

import numpy as np
from PIL import Image
from scipy import ndimage

# ---------------- 默认规格表（微信表情开放平台） ----------------
# 匹配顺序：先按父目录名，再按文件名前缀。
DEFAULT_SPEC = [
    dict(role='主图', size=(240, 240), kb=500, alpha=True,
         parent=('主图_编号', '主图', 'main'), prefix=('main',), text='240×240 透明 PNG，≤500KB'),
    dict(role='缩略图', size=(120, 120), kb=200, alpha=True,
         parent=('缩略图_编号', '缩略图', '缩略图_120', 'thumb'), prefix=('thumb',), text='120×120 PNG，≤200KB'),
    dict(role='封面', size=(240, 240), kb=500, alpha=True,
         parent=(), prefix=('表情封面', '封面', 'cover'), text='240×240 透明'),
    dict(role='聊天图标', size=(50, 50), kb=100, alpha=True,
         parent=(), prefix=('聊天图标', '聊天面板图标', 'chaticon'), text='50×50 透明，≤100KB'),
    dict(role='形象头像', size=(240, 240), kb=500, alpha=True,
         parent=(), prefix=('形象头像',), text='240×240 透明'),
    dict(role='形象聊天图标', size=(50, 50), kb=100, alpha=True,
         parent=(), prefix=('形象聊天图标',), text='50×50 透明，≤100KB'),
    dict(role='详情页横幅', size=(750, 400), kb=500, alpha=False,
         parent=(), prefix=('详情页横幅', 'banner'), text='750×400，≤500KB，禁文字、禁白/透明底'),
    dict(role='赞赏引导图', size=(750, 560), kb=500, alpha=False,
         parent=(), prefix=('赞赏引导图',), text='750×560，≤500KB'),
    dict(role='赞赏致谢图', size=(750, 750), kb=500, alpha=False,
         parent=(), prefix=('赞赏致谢图',), text='750×750，≤500KB'),
    dict(role='艺术家头像', size=(640, 640), kb=500, alpha=False,
         parent=(), prefix=('艺术家头像',), text='640×640，≤500KB'),
    dict(role='艺术家主页横幅', size=(750, 400), kb=80, alpha=False,
         parent=(), prefix=('艺术家主页横幅',), text='750×400，≤80KB（硬限）'),
]

DUP_TOL = 8          # 共同不透明区平均 RGB 差低于此值判疑似重复
RESIDUE_TOL = 12     # 颜色与背景参考色的最大通道差
D_STROKE = 140       # 描边阈值 d = 255 - min(RGB)


def load_spec(path):
    if not path:
        return DEFAULT_SPEC
    with open(path, encoding='utf-8') as f:
        raw = json.load(f)
    spec = []
    for r in raw.get('roles', raw if isinstance(raw, list) else []):
        spec.append(dict(
            role=r['role'], size=tuple(r['size']), kb=r['kb'],
            alpha=bool(r.get('alpha', False)),
            parent=tuple(r.get('parent', ())), prefix=tuple(r.get('prefix', ())),
            text=r.get('text', '')))
    return spec


def classify(path, spec):
    parent = os.path.basename(os.path.dirname(path))
    base = os.path.basename(path)
    for r in spec:
        if parent in r['parent']:
            return r
    for r in spec:
        for p in r['prefix']:
            if base.startswith(p):
                return r
    return None


def arr(p):
    return np.array(Image.open(p).convert('RGBA')).astype(int)


def alpha_metrics(a, bg_ref, tol=RESIDUE_TOL):
    al = a[:, :, 3]
    rgb = a[:, :, :3]
    out = {}
    out['alpha_min'], out['alpha_max'] = int(al.min()), int(al.max())
    m = al > 8
    if m.sum() == 0:
        out['empty'] = True
        return out, m
    out['empty'] = False
    ys, xs = np.nonzero(m)
    out['bbox'] = (int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max()))
    out['coverage'] = round(float(m.sum()) / m.size * 100, 1)
    out['touch_edge'] = bool(xs.min() == 0 or ys.min() == 0
                             or xs.max() == al.shape[1] - 1 or ys.max() == al.shape[0] - 1)
    b0 = al >= 250
    z = al == 0
    zp = np.pad(z, 1)
    nb = zp[0:-2, 1:-1] | zp[2:, 1:-1] | zp[1:-1, 0:-2] | zp[1:-1, 2:]
    out['hard_edge'] = int((b0 & nb).sum())
    out['semi'] = int(((al > 0) & (al < 255)).sum())
    # 背景残留：alpha>=200 且颜色≈背景，膨胀 4px 是否接触外部透明背景
    trans = al < 8
    lab, n = ndimage.label(trans)
    if n:
        border = set(lab[0, :]) | set(lab[-1, :]) | set(lab[:, 0]) | set(lab[:, -1])
        border.discard(0)
        outside = np.isin(lab, list(border))
    else:
        outside = np.zeros_like(trans)
    cand = (al >= 200) & (np.abs(rgb - bg_ref).max(axis=2) <= tol) & ((255 - rgb.min(axis=2)) <= 48)
    if cand.sum():
        st = ndimage.iterate_structure(ndimage.generate_binary_structure(2, 2), 4)
        hit = ndimage.binary_dilation(cand, structure=st) & outside
        labc, _ = ndimage.label(cand, structure=np.ones((3, 3)))
        touched = set(np.unique(labc[hit])) - {0}
        out['residue_px'] = sum(int((labc == i).sum()) for i in touched)
    else:
        out['residue_px'] = 0
    return out, m


def is_texty(a):
    rgb = a[:, :, :3]
    lum = rgb.mean(axis=2)
    ext = (lum < 60) | (lum > 245)
    lab, n = ndimage.label(ext, structure=np.ones((3, 3)))
    if n == 0:
        return 0, 0
    sz = ndimage.sum(ext, lab, range(1, n + 1))
    small = int(((sz >= 3) & (sz <= 400)).sum())
    return n, small


def find_by_num(sub, num):
    d = sub
    if not os.path.isdir(d):
        return None
    hit = [f for f in os.listdir(d) if f.startswith(num + '_') and f.lower().endswith('.png')]
    return os.path.join(d, hit[0]) if len(hit) == 1 else None


def main():
    ap = argparse.ArgumentParser(description='上架素材规格自检')
    ap.add_argument('--root', default='./上架素材', help='上架素材目录')
    ap.add_argument('--final-dir', default=None, help='终稿目录（做一致性核对时给）')
    ap.add_argument('--spec', default=None, help='规格 JSON（默认内置平台规格表）')
    ap.add_argument('--mapping', default=None, help='编号->终稿名 JSON，如 {"01":"猫_仰躺"}')
    ap.add_argument('--report', default=None, help='Markdown 报告输出路径')
    ap.add_argument('--tol-residue', type=int, default=RESIDUE_TOL)
    ap.add_argument('--bg', default=None, help='背景参考色 R,G,B（默认取图像四边中位数）')
    ap.add_argument('--touch-edge-ok', default=None, help='触边白名单文件名，逗号分隔')
    a = ap.parse_args()

    root = os.path.abspath(a.root)
    spec = load_spec(a.spec)
    touch_ok = set((a.touch_edge_ok or '').split(',')) - {''}

    files = []
    for dp, _, names in os.walk(root):
        for nm in sorted(names):
            if nm.startswith('_') or nm.startswith('.'):
                continue
            files.append(os.path.join(dp, nm))
    files.sort()

    rows, problems = [], []
    for p in files:
        r = classify(p, spec)
        im = Image.open(p)
        size, mode = im.size, im.mode
        kb = os.path.getsize(p) / 1024
        A = arr(p)
        if a.bg:
            bg_ref = np.array([int(x) for x in a.bg.split(',')])
        else:
            e = np.concatenate([A[0, :, :3], A[-1, :, :3], A[:, 0, :3], A[:, -1, :3]])
            bg_ref = np.median(e, axis=0)
        am, _ = alpha_metrics(A, bg_ref, a.tol_residue)
        issues = []

        if r is None:
            issues.append('未在规格表内（无法判定类别）')
        else:
            if size != r['size']:
                issues.append('尺寸 %s ≠ %s' % (size, r['size']))
            if kb > r['kb']:
                issues.append('体积 %.1fKB > %dKB' % (kb, r['kb']))
            if r['alpha'] and 'A' not in mode:
                issues.append('缺 alpha 通道（mode=%s）' % mode)
        if mode not in ('RGBA', 'P', 'RGB', 'LA'):
            issues.append('异常色彩模式 %s' % mode)
        if not am.get('empty', True):
            if am['residue_px'] > 0:
                issues.append('背景残留 %dpx' % am['residue_px'])
            if r and r['alpha'] and am['touch_edge']:
                if os.path.basename(p) in touch_ok:
                    am['touch_edge_ok'] = True
                else:
                    issues.append('内容触及画布边缘（需目视确认是否被裁）')
        else:
            issues.append('图像全透明（空图）')

        rows.append(dict(cat=(r['role'] if r else '未分类'), rel=os.path.relpath(p, root),
                         size=size, mode=mode, kb=round(kb, 1), am=am, issues=issues))
        if issues:
            problems.append((os.path.relpath(p, root), issues))

    # ---- 一致性 ----
    consist = []
    mapping = {}
    if a.mapping and os.path.isfile(a.mapping):
        with open(a.mapping, encoding='utf-8') as f:
            mapping = json.load(f)
    if a.final_dir and mapping:
        final_dir = os.path.abspath(a.final_dir)
        sub_main = os.path.join(root, '主图_编号')
        sub_thumb = os.path.join(root, '缩略图_编号')
        for num in sorted(mapping):
            stem = mapping[num]
            pm = find_by_num(sub_main, num)
            pt = find_by_num(sub_thumb, num)
            pf = os.path.join(final_dir, stem + '_240.png')
            if not (pm and pt and os.path.exists(pf)):
                consist.append((num, '缺文件 主图=%s 缩略图=%s 终稿=%s'
                                % (bool(pm), bool(pt), os.path.exists(pf))))
                continue
            # 尺寸不一致时不做逐像素相减（形状不同会直接崩溃），改为明确报出尺寸差异
            ma, fa = arr(pm), arr(pf)
            msg = []
            if ma.shape == fa.shape:
                d1 = int(np.abs(ma - fa).max())
                if d1:
                    msg.append('主图≠终稿(diff=%d)' % d1)
            else:
                msg.append('主图≠终稿（尺寸 %d×%d vs %d×%d）'
                           % (ma.shape[1], ma.shape[0], fa.shape[1], fa.shape[0]))
            main = Image.open(pm).convert('RGBA').resize((120, 120), Image.LANCZOS)
            ta = arr(pt)
            if ta.shape == (120, 120, 4):
                d2 = int(np.abs(np.array(main).astype(int) - ta).max())
                if d2:
                    msg.append('缩略图≠主图缩(diff=%d)' % d2)
            else:
                msg.append('缩略图尺寸 %d×%d，应为 120×120' % (ta.shape[1], ta.shape[0]))
            if msg:
                consist.append((num, ' | '.join(msg)))

    # ---- 重复 ----
    mains = []
    sub_main = os.path.join(root, '主图_编号')
    if os.path.isdir(sub_main):
        for f in sorted(os.listdir(sub_main)):
            if f.startswith('_') or not f.lower().endswith('.png'):
                continue
            mains.append((os.path.splitext(f)[0], arr(os.path.join(sub_main, f))))
    dup = []
    for i in range(len(mains)):
        for j in range(i + 1, len(mains)):
            n1, A = mains[i]
            n2, B = mains[j]
            if A.shape != B.shape:   # 尺寸不一致的主图缩到同一尺寸再比，避免形状不同崩溃
                B = np.array(Image.fromarray(B.astype(np.uint8), 'RGBA')
                             .resize((A.shape[1], A.shape[0]), Image.LANCZOS)).astype(int)
            m = (A[:, :, 3] > 200) & (B[:, :, 3] > 200)
            if m.sum() < 500:
                continue
            rgbdiff = float(np.abs(A[:, :, :3][m] - B[:, :, :3][m]).mean())
            if rgbdiff < DUP_TOL:
                dup.append('%s vs %s 共同不透明区 %dpx 平均RGB差 %.1f'
                           % (n1, n2, int(m.sum()), rgbdiff))

    # 主体高度离散度（风格一致性）
    heights = [r['am']['bbox'][3] - r['am']['bbox'][1] + 1
               for r in rows if r['cat'] == '主图' and r['am'].get('bbox')]

    # ---- 报告 ----
    L = ['# 上架素材规格自检报告\n',
         '扫描范围：`%s`，共 %d 个文件。\n' % (a.root, len(files)),
         '---\n', '## 一、结论\n',
         '- 规格不符项：**%d**' % len(problems),
         '- 一致性异常：**%d**' % len(consist),
         '- 疑似重复：**%d**' % len(dup)]
    if heights:
        L.append('- 主图主体高度范围：%d–%d px（离散度 %.1f%%）'
                 % (min(heights), max(heights), (max(heights) - min(heights)) / max(heights) * 100))
    L.append('')
    L.append('---\n## 二、规格与技术指标\n')
    L.append('| 类别 | 文件 | 尺寸 | 模式 | 体积KB | 限值 | 主体占比% | 硬边 | 残留px | 判定 |')
    L.append('|---|---|---|---|---|---|---|---|---|---|')
    smap = {r['role']: r for r in spec}
    for r in rows:
        s = smap.get(r['cat'])
        lim = '%dKB' % s['kb'] if s else '—'
        cov = r['am'].get('coverage', '') if not r['am'].get('empty', True) else ''
        he = r['am'].get('hard_edge', '') if not r['am'].get('empty', True) else ''
        rs = r['am'].get('residue_px', '') if not r['am'].get('empty', True) else ''
        verdict = '✅' if not r['issues'] else '⚠ ' + '；'.join(r['issues'])
        L.append('| %s | %s | %s | %s | %.1f | %s | %s | %s | %s | %s |'
                 % (r['cat'], os.path.basename(r['rel']), '×'.join(map(str, r['size'])),
                    r['mode'], r['kb'], lim, cov, he, rs, verdict))
    L.append('')
    L.append('---\n## 三、一致性\n')
    if not (a.final_dir and mapping):
        L.append('- （未提供 `--final-dir` + `--mapping`，跳过一致性核对）')
    elif consist:
        for num, msg in consist:
            L.append('- ⚠ **%s**：%s' % (num, msg))
    else:
        L.append('- ✅ 编号齐全，「主图 = 终稿」「缩略图 = 主图 LANCZOS 缩」逐像素一致。')
    L.append('')
    L.append('## 四、主图重复检测\n')
    if dup:
        for x in dup:
            L.append('- ⚠ %s' % x)
    else:
        L.append('- ✅ 主图两两比对（共同不透明区平均 RGB 差 ≥ %d），无重复图。' % DUP_TOL)
    L.append('')
    L.append('## 五、附属素材「疑似文字」启发式\n')
    L.append('> 检测极暗/极亮细碎连通块（文字笔画特征），仅作参考，以目视为准。\n')
    L.append('| 文件 | 极值连通块 | 笔画级小块(3–400px) |')
    L.append('|---|---|---|')
    for r in rows:
        if r['cat'] in ('详情页横幅', '赞赏引导图', '赞赏致谢图', '艺术家主页横幅', '艺术家头像', '封面'):
            n, small = is_texty(arr(os.path.join(root, r['rel'])))
            L.append('| %s | %d | %d |' % (os.path.basename(r['rel']), n, small))
    L.append('')

    rp = a.report or os.path.join(root, '..', '文档', '提审前审核报告.md')
    rp = os.path.abspath(rp)
    os.makedirs(os.path.dirname(rp), exist_ok=True)
    with open(rp, 'w', encoding='utf-8') as f:
        f.write('\n'.join(L))
    print('报告 ->', rp)

    print('\n== 摘要 ==')
    print('文件数 %d | 规格问题 %d | 一致性异常 %d | 疑似重复 %d'
          % (len(files), len(problems), len(consist), len(dup)))
    for p, iss in problems:
        print('  ⚠', p, '→', '；'.join(iss))
    for num, msg in consist:
        print('  ⚠', num, msg)
    for x in dup:
        print('  ⚠ dup', x)
    return 1 if (problems or consist or dup) else 0


if __name__ == '__main__':
    sys.exit(main())
