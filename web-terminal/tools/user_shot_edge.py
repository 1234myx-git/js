# -*- coding: utf-8 -*-
"""沿扫描前沿逐行跟踪峰值亮度，检测沿线断续（虚线化）。
用法：python tools/user_shot_edge.py <png> <输出txt>
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from imgscan import read_png


def main():
    path, out_rel = sys.argv[1], sys.argv[2]
    w, h, ch, buf = read_png(path)

    def px(x, y):
        o = (y * w + x) * ch
        if o + 2 >= len(buf):
            return (0, 0, 0)
        return buf[o], buf[o + 1], buf[o + 2]

    # 1) 找每行的前沿位置：从右往左找第一个 g>=50 的像素（暗区→亮区边界）
    lines = ["y, edge_x, peak_g, peak_rgb"]
    edge_prev = 678
    for y in range(20, 714, 2):
        lo = max(0, edge_prev - 12)
        hi = min(w - 1, edge_prev + 12)
        best_x, best_g = -1, -1
        for x in range(hi, lo - 1, -1):
            r, g, b = px(x, y)
            if g >= 50 and g > best_g:
                best_g, best_x = g, x
        if best_x >= 0:
            edge_prev = best_x
            r, g, b = px(best_x, y)
            lines.append("%4d,%5d,%4d,(%3d,%3d,%3d)" % (y, best_x, best_g, r, g, b))
        else:
            lines.append("%4d,  GAP,   0,-" % y)

    out_abs = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), out_rel.replace("/", os.sep))
    os.makedirs(os.path.dirname(out_abs), exist_ok=True)
    with open(out_abs, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("[DONE]")


if __name__ == "__main__":
    main()
