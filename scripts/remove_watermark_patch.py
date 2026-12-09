# -*- coding: utf-8 -*-
"""去除生成图右下角的工具水印。

原理：取水印区正上方的等尺寸背景条带，垂直翻转后镜像贴回（纹理连续），
     上边与左边用渐变掩膜羽化，消除硬接缝。
仅适用于「水印落在右下角、且该处为连续背景纹理」的图。

用法:
  python remove_watermark.py <输入图> <输出图> [水印区宽 高] [羽化宽]
"""
import argparse
import sys

from PIL import Image

FEATHER = 12


def remove(path_in, path_out, wm_w=152, wm_h=90, feather=FEATHER, margin_r=0, margin_b=0):
    """margin_r / margin_b：水印区离画面右边缘、下边缘的距离（px）。水印贴角时为 0。"""
    im = Image.open(path_in).convert('RGB')
    W, H = im.size
    x0, y0 = W - margin_r - wm_w, H - margin_b - wm_h
    src = im.crop((x0, y0 - wm_h, x0 + wm_w, y0)).transpose(Image.FLIP_TOP_BOTTOM)

    mask = Image.new('L', (wm_w, wm_h), 255)
    px = mask.load()
    for y in range(wm_h):
        fy = min(1.0, y / feather)
        for x in range(wm_w):
            fx = min(1.0, x / feather)
            px[x, y] = int(255 * min(fx, fy))

    im.paste(src, (x0, y0), mask)
    im.save(path_out)
    return path_out


def main():
    ap = argparse.ArgumentParser(description='去除右下角工具水印（镜像贴回 + 羽化）')
    ap.add_argument('src')
    ap.add_argument('dst')
    ap.add_argument('--wm-w', type=int, default=152, help='水印区宽，默认 152')
    ap.add_argument('--wm-h', type=int, default=90, help='水印区高，默认 90')
    ap.add_argument('--feather', type=int, default=FEATHER, help='羽化宽度，默认 12')
    ap.add_argument('--margin-r', type=int, default=0, help='水印区离右边缘的距离 px，默认 0（贴右边缘）')
    ap.add_argument('--margin-b', type=int, default=0, help='水印区离下边缘的距离 px，默认 0（贴下边缘）')
    a = ap.parse_args()
    remove(a.src, a.dst, a.wm_w, a.wm_h, a.feather, a.margin_r, a.margin_b)
    print('已修复 ->', a.dst)


if __name__ == '__main__':
    sys.exit(main())
