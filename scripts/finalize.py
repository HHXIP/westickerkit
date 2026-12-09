# -*- coding: utf-8 -*-
"""抠图后处理：质检 -> 填洞填色 -> 全尺寸透明底 -> 裁切缩 240 入库。

核心难点是「内部空洞」必须拆成两类，否则会留一块背景色异物：
  a) 眼白/高光——被描边圈住、但颜色是白/浅色，需要填回；
  b) 背景凹角——被两条描边夹住、颜色就是原背景色（如手臂与身体之间的夹角），
     那是背景，不该填，必须还原 alpha=0。
分类方法：取四边像素求背景参考色，与背景色通道差 <= BG_TOL 的洞判为背景凹角。

填色取样源须「alpha>=250 且亮度 > SAMPLE_LUM_MIN」，排除深色描边；
禁止用原图坐标颜色（会混入背景色）。

用法:
  python finalize.py <抠图输出.png> <名称，如 猫_无语蔑视>
                     [--work-dir DIR] [--final-dir DIR] [--target 216]
默认 work-dir=./过程稿/打样（全尺寸透明底 + 深浅底预览），final-dir=./终稿（240 成品）。
"""
import argparse
import os
import sys

import numpy as np
from PIL import Image
from scipy import ndimage

SAMPLE_LUM_MIN = 190   # 取样源亮度下限，排除深色描边
BG_TOL = 12            # 与背景参考色的最大通道差：低于此值的空洞视为背景凹角，还原透明
TARGET = 216           # 主体 contain 尺寸（240 - 2*12）


def finalize(src, name, work_dir, final_dir, target=TARGET):
    os.makedirs(work_dir, exist_ok=True)
    os.makedirs(final_dir, exist_ok=True)

    im = Image.open(src).convert('RGBA')
    a = np.asarray(im).astype(np.float32)
    al = a[:, :, 3]
    h, w = al.shape
    print('[质检] 尺寸 %dx%d' % (w, h))
    print('[质检] alpha==0 %.2f%%  alpha>=250 %.2f%%  0<alpha<250 %.3f%%' % (
        100 * (al == 0).mean(), 100 * (al >= 250).mean(),
        100 * ((al > 0) & (al < 250)).mean()))

    lab, n = ndimage.label(al > 0)
    print('[质检] 连通块(alpha>0): %d' % n)

    wm = int((al[h - 120:, w - 120:] > 0).sum())
    print('[质检] 右下120x120 不透明像素: %d %s' % (wm, 'OK' if wm == 0 else 'FAIL'))

    # 内部空洞：alpha>=250 为屏障，从四边洪泛
    barrier = al >= 250
    free = ~barrier
    flab, _ = ndimage.label(free)
    border = set(flab[0, :]) | set(flab[-1, :]) | set(flab[:, 0]) | set(flab[:, -1])
    border.discard(0)
    outside = np.isin(flab, list(border))
    hole = free & ~outside
    print('[质检] 内部空洞像素: %d' % int(hole.sum()))

    if hole.any():
        edge_px = np.concatenate([a[0, :, :3], a[-1, :, :3], a[:, 0, :3], a[:, -1, :3]])
        bg_ref = np.median(edge_px, axis=0)
        hd = np.abs(a[:, :, :3] - bg_ref).max(axis=2)
        bg_hole = hole & (hd <= BG_TOL)
        real_hole = hole & ~bg_hole
        print('[质检] 空洞拆分：背景凹角(还原透明) %d px / 真空洞(填色) %d px  背景参考色=%s'
              % (int(bg_hole.sum()), int(real_hole.sum()), [int(v) for v in bg_ref]))
        if bg_hole.any():
            a[bg_hole, 3] = 0.0
        hole = real_hole
    if hole.any():
        lum = a[:, :, :3].mean(axis=2)
        valid = (al >= 250) & (lum > SAMPLE_LUM_MIN)
        _, idx = ndimage.distance_transform_edt(~valid, return_indices=True)
        ys, xs = np.nonzero(hole)
        a[ys, xs, :3] = a[idx[0][ys, xs], idx[1][ys, xs], :3]
        a[ys, xs, 3] = 255
        for c in range(3):                       # 3x3 平滑，只作用于原空洞
            sm = ndimage.uniform_filter(a[:, :, c], size=3)
            a[:, :, c][hole] = sm[hole]
        print('[质检] 已填洞并平滑')

    full = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    full_path = os.path.join(work_dir, '%s_全尺寸透明底.png' % name)
    full.save(full_path)
    print('[输出] %s' % full_path)

    # 深色底预览（复核用）
    bg = Image.new('RGBA', full.size, (43, 43, 43, 255))
    bg.alpha_composite(full)
    bg.convert('RGB').save(os.path.join(work_dir, '_preview_dark.png'))
    bg2 = Image.new('RGBA', full.size, (255, 255, 255, 255))
    bg2.alpha_composite(full)
    bg2.convert('RGB').save(os.path.join(work_dir, '_preview_white.png'))

    # 裁切 + contain target + 居中 240
    fa = np.asarray(full)
    ys, xs = np.nonzero(fa[:, :, 3] > 0)
    sub = full.crop((xs.min(), ys.min(), xs.max() + 1, ys.max() + 1))
    sw, sh = sub.size
    if sw >= sh:
        nw, nh = target, max(1, round(sh * target / sw))
    else:
        nh, nw = target, max(1, round(sw * target / sh))
    sub2 = sub.resize((nw, nh), Image.LANCZOS)
    canvas = Image.new('RGBA', (240, 240), (0, 0, 0, 0))
    canvas.paste(sub2, ((240 - nw) // 2, (240 - nh) // 2), sub2)
    out240 = os.path.join(final_dir, '%s_240.png' % name)
    canvas.save(out240)
    ca = np.asarray(canvas)
    cy, cx = np.nonzero(ca[:, :, 3] > 0)
    print('[输出] %s  bbox x %d-%d y %d-%d  %.1fKB' % (
        out240, cx.min(), cx.max(), cy.min(), cy.max(), os.path.getsize(out240) / 1024))
    print('[提示] 请在深色底上放大复核：无空洞 / 无缝隙 / 无背景残留。')
    # 注意：上面的「右下120x120 FAIL」只是提示，不作退出码——主体较大时本来就会占到右下角，会误报


def main():
    ap = argparse.ArgumentParser(description='抠图后处理：填洞 -> 全尺寸透明底 -> 240 成品')
    ap.add_argument('src', help='抠图输出（透明底 PNG）')
    ap.add_argument('name', help='命名，如 猫_无语蔑视')
    ap.add_argument('--work-dir', default='./过程稿/打样', help='全尺寸透明底与预览输出目录')
    ap.add_argument('--final-dir', default='./终稿', help='240 成品输出目录')
    ap.add_argument('--target', type=int, default=TARGET, help='主体 contain 尺寸，默认 216')
    a = ap.parse_args()
    finalize(a.src, a.name, a.work_dir, a.final_dir, a.target)


if __name__ == '__main__':
    sys.exit(main())
