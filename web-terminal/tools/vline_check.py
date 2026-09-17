# -*- coding: utf-8 -*-
"""竖直线残留检测：GEO 渲染截图上逐列求「像素 - 左右邻域中位」的中位分，
输出得分最高的列。修复后应无稳定竖直亮线（阈值 |score| < 3）。
用法：python tools/vline_check.py <png> <输出txt>
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from imgscan import read_png


def main():
    path, out_rel = sys.argv[1], sys.argv[2]
    x_lo = int(sys.argv[3]) if len(sys.argv) > 3 else 8
    x_hi = int(sys.argv[4]) if len(sys.argv) > 4 else 10 ** 9
    w, h, ch, buf = read_png(path)

    def lum(x, y):
        o = (y * w + x) * ch
        if o + 2 >= len(buf):
            return 0.0
        return (buf[o] + buf[o + 1] + buf[o + 2]) / 3.0

    ys = list(range(30, h - 10, 3))
    scores = []
    for x in range(max(8, x_lo), min(w - 8, x_hi)):
        diffs = []
        for y in ys:
            l = lum(x, y)
            nb = sorted(lum(x + d, y) for d in (-8, -7, -6, 6, 7, 8))
            med = nb[2] + (nb[3] - nb[2]) / 2.0
            diffs.append(l - med)
        diffs.sort()
        scores.append((diffs[len(diffs) // 2], x))
    scores.sort(reverse=True)
    top = scores[:8]
    lines = ["IMG %dx%d" % (w, h)]
    lines.append("TOPCOL " + "  ".join("x=%d:%+.1f" % (s[1], s[0]) for s in top))
    lines.append("VERDICT " + ("CLEAN" if top[0][0] < 3.0 else "VLINES"))

    out_abs = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), out_rel.replace("/", os.sep))
    os.makedirs(os.path.dirname(out_abs), exist_ok=True)
    with open(out_abs, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("[DONE]")


if __name__ == "__main__":
    main()
