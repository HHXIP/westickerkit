# -*- coding: utf-8 -*-
"""本地抠图：针对「纯色背景 + 深色完整描边」的扁平矢量插画。

原理：
1. 以到背景色的 L∞ 距离 d = 255 - min(R,G,B) 判定「疑似背景」像素（d < THR）。
   纯白底 THR=48；浅米色底可略调小，深色底不适用本脚本。
2. 从图像四边对疑似背景做连通域洪泛，只有与画布边缘连通的才是真背景
   —— 主体内部的白眼白、白高光被深色描边隔断，不会被误伤。
3. 真背景 alpha=0；其余 alpha=255。
4. 边缘 1px 环按 d 估算覆盖率做抗锯齿，避免硬切留下的白边。
5. 清除 < CLEAN_MIN 像素的孤立噪点（保留爱心、问号等设计元素：它们远大于该阈值）。

仅适用于：背景为单一纯色、主体有完整闭合深色描边、主体本身非纯白。

用法:
  python matting_local.py <输入.png> <输出.png> [--thr 48] [--edge-hi 140] [--clean-min 20]
"""
import argparse
import sys

import numpy as np
from PIL import Image
from scipy import ndimage

THR = 48          # 判定为背景的 L∞ 距离阈值（背景≈0，深色描边≈150）
EDGE_LO = 6       # 抗锯齿下界：d 低于此视为纯背景（覆盖率 0）
EDGE_HI = 140     # 抗锯齿上界：d 高于此视为完全不透明（覆盖率 1）
EDGE_RING = 2     # 边缘过渡带宽度（像素）
CLEAN_MIN = 20    # 小于该像素数的孤立块视为噪点清除


def matting(src, dst, thr=THR, edge_hi=EDGE_HI, clean_min=CLEAN_MIN):
    im = Image.open(src).convert('RGB')
    a = np.asarray(im).astype(np.int16)
    h, w, _ = a.shape
    d = 255 - a.min(axis=2)

    bg = d < thr
    lab, n = ndimage.label(bg)
    edge_labels = set(lab[0, :]) | set(lab[-1, :]) | set(lab[:, 0]) | set(lab[:, -1])
    edge_labels.discard(0)
    outside = np.isin(lab, list(edge_labels))

    alpha = np.where(outside, 0.0, 255.0)

    # 边缘抗锯齿：仅对紧邻背景的过渡带（EDGE_RING 像素宽）按覆盖率给 alpha
    inside = ~outside
    core = ndimage.binary_erosion(inside, np.ones((3, 3), bool), iterations=EDGE_RING)
    ring = inside & ~core
    cov = np.clip((d.astype(np.float32) - EDGE_LO) / (edge_hi - EDGE_LO), 0, 1)
    alpha[ring] = 255.0 * cov[ring]

    # 清理孤立小噪点（保留爱心、问号等设计元素：它们远大于该阈值）
    al_u8 = np.clip(alpha, 0, 255).astype(np.uint8)
    lab2, n2 = ndimage.label(al_u8 > 0)
    if n2:
        sizes = ndimage.sum(np.ones_like(lab2), lab2, range(1, n2 + 1))
        for i, s in enumerate(sizes, 1):
            if s < clean_min:
                al_u8[lab2 == i] = 0

    out = np.dstack([a.astype(np.uint8), al_u8])
    Image.fromarray(out, 'RGBA').save(dst)

    # —— 质检 ——
    al = out[:, :, 3]
    print('输出尺寸', w, 'x', h)
    print('alpha==0 %.2f%%  alpha>=250 %.2f%%  0<alpha<250 %.3f%%' % (
        100 * (al == 0).mean(), 100 * (al >= 250).mean(),
        100 * ((al > 0) & (al < 250)).mean()))
    l2, n2 = ndimage.label(al > 0)
    sizes = ndimage.sum(np.ones_like(l2), l2, range(1, n2 + 1))
    sizes = sorted([int(s) for s in sizes], reverse=True)
    print('连通块数', n2, '各块像素 top5', sizes[:5])
    print('右下120x120 不透明像素', int((al[h - 120:, w - 120:] > 0).sum()),
          '最大alpha', int(al[h - 120:, w - 120:].max()))
    print('saved', dst)


    # 退出码：0 = 正常；2 = 抠完主体为空（整张图都被当成背景抠掉了），批量脚本可据此判断
    return 0 if int((al > 0).sum()) > 0 else 2


def main():
    ap = argparse.ArgumentParser(description='本地抠图（纯色底 + 完整描边）')
    ap.add_argument('src', help='输入图（带背景）')
    ap.add_argument('dst', help='输出图（透明底 PNG）')
    ap.add_argument('--thr', type=int, default=THR, help='背景判定阈值，默认 48')
    ap.add_argument('--edge-hi', type=int, default=EDGE_HI, help='抗锯齿上界，默认 140')
    ap.add_argument('--clean-min', type=int, default=CLEAN_MIN, help='噪点清除阈值，默认 20')
    a = ap.parse_args()
    sys.exit(matting(a.src, a.dst, a.thr, a.edge_hi, a.clean_min))


if __name__ == '__main__':
    sys.exit(main())
