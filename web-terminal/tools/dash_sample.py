# -*- coding: utf-8 -*-
"""沿指定线段逐点取样 PNG 像素，输出亮于周边的点及其颜色（虚线颜色指纹）。
用法：python tools/dash_sample.py <png> <x0> <y0> <x1> <y1> [步长]
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from imgscan import read_png


def main():
    path = sys.argv[1]
    x0, y0, x1, y1 = (float(v) for v in sys.argv[2:6])
    step = float(sys.argv[6]) if len(sys.argv) > 6 else 2.0
    w, h, ch, buf = read_png(path)

    def px(x, y):
        xi, yi = int(round(x)), int(round(y))
        if xi < 0 or yi < 0 or xi >= w or yi >= h:
            return None
        o = (yi * w + xi) * ch
        if o + 2 >= len(buf):
            return None
        return buf[o], buf[o + 1], buf[o + 2]

    import math
    L = math.hypot(x1 - x0, y1 - y0)
    n = int(L / step)
    dx, dy = (x1 - x0) / n, (y1 - y0) / n
    print("line (%.0f,%.0f)->(%.0f,%.0f) len=%.0f samples=%d" % (x0, y0, x1, y1, L, n))
    for i in range(n + 1):
        x, y = x0 + dx * i, y0 + dy * i
        c = px(x, y)
        if c is None:
            continue
        s = sum(c)
        # 环形邻域中位数对比
        ring = []
        for ddy in (-4, -2, 0, 2, 4):
            for ddx in (-4, -2, 0, 2, 4):
                if ddx == 0 and ddy == 0:
                    continue
                cc = px(x + ddx, y + ddy)
                if cc:
                    ring.append(sum(cc))
        med = sorted(ring)[len(ring) // 2] if ring else 0
        mark = " *" if s - med > 20 else ""
        if mark or i % 20 == 0:
            print("  t=%3d (%4d,%4d) rgb(%3d,%3d,%3d) sum=%3d med=%3d%s"
                  % (i, round(x), round(y), c[0], c[1], c[2], s, med, mark))


if __name__ == "__main__":
    main()
