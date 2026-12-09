# -*- coding: utf-8 -*-
"""成品 GIF 客观核验（通用版，不绑定目录名和 240×240）。
判定: 尺寸统一 / 无限循环(loop==0) / 有动效 / <=TARGET KB
      / 可选底部白块(彩色包, --colored-bg) / 可选底部文案带左右留白(仅 --text-band)。
默认 TARGET=500 (微信官方《制作规范》主图硬上限: ≤500KB);
--target=100 是主动加严的自设优化值, 非平台要求, 详见 references/spec.md 冲突裁决记录。
任一文件不达标时退出码为 1，方便批量脚本判断。

用法 (在项目目录运行):
  python verify_all.py                        # 核验 ./06_成品/*.gif
  python verify_all.py --dir ./pack/表情图     # 指定目录
  python verify_all.py --size 240             # 要求每张都是 240×240；不给则只要求整套尺寸一致
  python verify_all.py --target=100           # 主动加严优化值, 非平台要求
  python verify_all.py --colored-bg           # 彩色底包: 底部不应出现白块
  python verify_all.py --text-band            # 额外校验底部文案带左右留白, 仅"底部一条文案带"的包用
"""
from PIL import Image, ImageChops
import argparse
import glob
import os
import sys

# 阈值按 240×240 标定，其他尺寸按像素面积等比换算
REF_AREA = 240 * 240
REF_ANIM_PX = 200          # 相邻帧至少要有这么多像素在动
BAND_RATIO = 40 / 240      # "底部区域"高度占画面高度的比例
WHITE_T = 235              # 三通道都高于此值算白块
DARK_T = 70                # 三通道都低于此值算深色文字
CHANGE_T = 30              # 相邻帧 RGB 差之和超过此值算"在动"


def changed_px(a, b):
    """相邻帧差异像素数：RGB 三通道差之和 > CHANGE_T。用 PIL 整图运算，避免逐像素循环。"""
    r, g, b = ImageChops.difference(a, b).split()
    s = ImageChops.add(ImageChops.add(r, g), b)        # 单步封顶 255，不影响 >30 的判定
    return s.point(lambda v: 255 if v > CHANGE_T else 0).histogram()[255]


def white_px(im):
    """近白像素数（三通道都 > WHITE_T）。"""
    m = None
    for c in im.split():
        c = c.point(lambda v: 255 if v > WHITE_T else 0)
        m = c if m is None else ImageChops.darker(m, c)
    return m.histogram()[255]


def dark_x_range(im):
    """深色像素（三通道都 < DARK_T）的左右范围；没有则返回 None。"""
    m = None
    for c in im.split():
        c = c.point(lambda v: 255 if v < DARK_T else 0)
        m = c if m is None else ImageChops.darker(m, c)
    box = m.getbbox()
    return (box[0], box[2] - 1) if box else None


def main():
    ap = argparse.ArgumentParser(description='成品 GIF 客观核验')
    ap.add_argument('--dir', default='06_成品', help='放成品 GIF 的目录，默认 ./06_成品')
    ap.add_argument('--size', type=int, default=0, help='要求每张都是 size×size；不给则只要求整套一致')
    ap.add_argument('--target', type=int, default=500, help='体积上限 KB，默认 500（官方上限）')
    ap.add_argument('--colored-bg', action='store_true', help='彩色底包：检查底部不应有白块')
    ap.add_argument('--text-band', action='store_true', help='校验底部文案带左右留白')
    a = ap.parse_args()

    d = a.dir if os.path.isabs(a.dir) else os.path.join(os.getcwd(), a.dir)
    files = sorted(glob.glob(os.path.join(d, '*.gif')))
    if not files:
        print('目录里没有 GIF:', d)
        return 1

    print('%-20s %-9s %-4s %-8s %-7s %-6s %-7s %-7s %s' % ('file', 'size', 'f', 'KB', 'dur_s', 'white', 'anim', 'loop', 'text_x'))
    bad = []
    expect = (a.size, a.size) if a.size else None
    anim_min = None
    for f in files:
        g = Image.open(f)
        W, H = g.size
        n = getattr(g, 'n_frames', 1)
        loop = g.info.get('loop', None)        # 微信要求无限循环: loop==0（None 视为不循环）
        fr, dur = [], 0
        for i in range(n):
            g.seek(i)
            dur += g.info.get('duration', 100)
            fr.append(g.convert('RGB').copy())
        if expect is None:
            expect = (W, H)                    # 第一张定基准，后面必须一致
        if anim_min is None:
            anim_min = max(50, round(W * H * REF_ANIM_PX / REF_AREA))

        bh = max(1, round(H * BAND_RATIO))
        white = 0
        for i in sorted({0, n // 3, 2 * n // 3, n - 1}):
            white = max(white, white_px(fr[i].crop((0, H - bh, W, H))))
        # anim = 相邻帧最大变化像素数（包括末帧→首帧，循环跳帧也会被算进去）
        anim = 0
        for i in range(n):
            if n > 1:
                anim = max(anim, changed_px(fr[i], fr[(i + 1) % n]))
        # text_x 只对"底部一条文案带"的包有意义；留白按 240 宽时的 28~212 等比换算
        if a.text_band:
            xr = dark_x_range(fr[0].crop((0, H - bh, W, H)))
            lo, hi = round(W * 28 / 240), round(W * 212 / 240)
            text_ok = xr is None or (xr[0] >= lo and xr[1] <= hi)
            xs = ('-', '-') if xr is None else xr
        else:
            text_ok, xs = True, ('-', '-')
        kb = os.path.getsize(f) / 1024
        name = os.path.basename(f)
        ok = ((W, H) == expect and anim > anim_min and kb <= a.target and loop == 0
              and (not a.colored_bg or white == 0) and text_ok)
        if not ok:
            bad.append(name)
        print('%-20s %-9s %-4d %-8.1f %-7.2f %-6d %-7d %-7s %s %s' %
              (name, '%dx%d' % (W, H), n, kb, dur / 1000, white, anim, str(loop), str(xs), '' if ok else 'CHECK'))
    print()
    print('整套基准尺寸 %dx%d，动效阈值 >%d px' % (expect[0], expect[1], anim_min))
    print('ALL OK' if not bad else ('CHECK: ' + ', '.join(bad)))
    return 0 if not bad else 1


if __name__ == '__main__':
    sys.exit(main())
