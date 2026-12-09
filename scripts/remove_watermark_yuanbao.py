# -*- coding: utf-8 -*-
"""去除生成图右下角水印角标 + 可选缩放到目标尺寸。

原理：水印是半透明白字叠加在背景上，会使**蓝色通道**显著抬升（金色/红色背景蓝通道本就低）。
因此用「蓝通道 - 局部中值背景」的超出量在右下角 ROI 内检出半透明水印，再做 TELEA 修补。
金色/红色/云纹背景不会被误判（它们蓝通道低或整体平缓）。

用法：
    python remove_watermark_yuanbao.py 输入图.png [输出图.png] [宽 高]
    例：python remove_watermark_yuanbao.py banner_raw.png out.png 750 400
    水印不在右下角：加 --roi <左边界比例> <上边界比例>，如 --roi 0 0.82 表示左下角

不传输出路径时默认覆盖输入；不传宽高则不缩放。
"""
import os
import sys
import numpy as np
import cv2


def imread_u(path):
    return cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)


def imwrite_u(path, img):
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    ext = os.path.splitext(path)[1] or ".png"
    params = [cv2.IMWRITE_PNG_COMPRESSION, 6] if ext.lower() == ".png" else [cv2.IMWRITE_JPEG_QUALITY, 92]
    ok, buf = cv2.imencode(ext, img, params)
    if ok:
        buf.tofile(path)
    return ok


def remove_corner_watermark(
    im,
    roi_x_ratio=0.86,   # ROI 左边界 = w * 该值
    roi_y_ratio=0.82,   # ROI 上边界 = h * 该值
    thresh=18,          # 蓝通道超出局部背景的阈值
    close_iter=2,
    dilate_iter=2,
    inpaint_radius=8,
):
    """返回 (去水印图, 掩膜)。"""
    h, w = im.shape[:2]
    blue = im[:, :, 0]

    # 局部背景（大核中值），核大小随图尺寸自适应
    ksize = max(31, (min(h, w) // 7))
    if ksize % 2 == 0:
        ksize += 1
    bg = cv2.medianBlur(blue, ksize).astype(np.int16)
    excess = blue.astype(np.int16) - bg

    roi = np.zeros((h, w), np.uint8)
    roi[int(h * roi_y_ratio):h, int(w * roi_x_ratio):w] = 255

    mask = np.zeros((h, w), np.uint8)
    mask[excess > thresh] = 255
    mask = cv2.bitwise_and(mask, roi)

    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, k, iterations=close_iter)
    mask = cv2.dilate(mask, k, iterations=dilate_iter)

    if int((mask > 0).sum()) == 0:
        return im, mask
    return cv2.inpaint(im, mask, inpaint_radius, cv2.INPAINT_TELEA), mask


def main():
    import argparse
    ap = argparse.ArgumentParser(description="去除生成图角标水印 + 可选缩放")
    ap.add_argument("src", help="输入图")
    ap.add_argument("dst", nargs="?", help="输出图，默认覆盖输入")
    ap.add_argument("tw", nargs="?", type=int, help="缩放宽度，不给则不缩放")
    ap.add_argument("th", nargs="?", type=int, help="缩放高度")
    # 水印不在右下角时改这两项；左下角约为 --roi 0 0.82，右上角约为 --roi 0.86 0
    ap.add_argument("--roi", nargs=2, type=float, default=(0.86, 0.82), metavar=("X", "Y"),
                    help="水印区域的左边界和上边界（相对比例，0~1），默认 0.86 0.82（右下角）")
    ap.add_argument("--thresh", type=int, default=18, help="蓝通道超出局部背景的阈值，默认 18")
    a = ap.parse_args()
    src, dst = a.src, (a.dst or a.src)
    tw, th = (a.tw or 0), (a.th or 0)

    im = imread_u(src)
    if im is None:
        print("无法读取:", src)
        sys.exit(2)
    print("输入:", im.shape[1], "x", im.shape[0])

    out, mask = remove_corner_watermark(im, roi_x_ratio=a.roi[0], roi_y_ratio=a.roi[1], thresh=a.thresh)
    print("水印掩膜像素:", int((mask > 0).sum()))

    if tw and th:
        out = cv2.resize(out, (tw, th), interpolation=cv2.INTER_LANCZOS4)
        print("缩放 ->", tw, "x", th)

    imwrite_u(dst, out)
    print("输出:", dst, round(os.path.getsize(dst) / 1024, 1), "KB")


if __name__ == "__main__":
    main()
