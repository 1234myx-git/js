# -*- coding: utf-8 -*-
"""虚线数值判定：从 A/B 并排截图里提取「孤立暗淡亮点」（虚线的点），
按角度做霍夫累加，找出主导直线；左(原样)/右(隐藏层后)分别判定，
若同一条虚线在两侧都存在 → 该层不是虚线归属。也可用于任意截图找虚线。

用法：python tools/dash_fit.py <png> [x0 y0 x1 y1]
"""
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from imgscan import read_png


def main():
    path = sys.argv[1]
    x0 = y0 = 0
    w, h, ch, buf = read_png(path)
    x1, y1 = w - 1, h - 1
    if len(sys.argv) > 5:
        x0, y0, x1, y1 = (int(v) for v in sys.argv[2:6])

    def px(x, y):
        o = (y * w + x) * ch
        if o + 2 >= len(buf):
            return 0, 0, 0
        return buf[o], buf[o + 1], buf[o + 2]

    def bright(x, y):
        r, g, b = px(x, y)
        return r + g + b

    # 1) 提取细线亮点：局部对比度（与 12x12 环形邻域中位数相比显著更亮）
    import statistics
    pts = []
    for y in range(max(7, y0), min(h - 7, y1), 1):
        for x in range(max(7, x0), min(w - 7, x1), 1):
            s = bright(x, y)
            if s > 520 or s < 70:
                continue
            ring = []
            for dy in range(-6, 7, 2):
                for dx in range(-6, 7, 2):
                    if abs(dx) <= 2 and abs(dy) <= 2:
                        continue
                    ring.append(bright(x + dx, y + dy))
            med = statistics.median(ring)
            if s - med > 24:
                pts.append((x, y, px(x, y)))
    print("isolated dim points: %d" % len(pts))

    # 2) 霍夫：仅对角角度（15~75 与 105~165），截距以 8px 桶
    best = []
    for a10 in range(0, 360, 5):
        ang = a10 / 10.0
        diag = (15 <= ang <= 75) or (105 <= ang <= 165)
        if not diag:
            continue
        import math
        ca, sa = math.cos(math.radians(ang)), math.sin(math.radians(ang))
        acc = Counter()
        for (x, y, _c) in pts:
            rho = x * ca + y * sa
            acc[int(rho // 8)] += 1
        if acc:
            rho_bin, n = acc.most_common(1)[0]
            best.append((n, ang, rho_bin * 8))
    best.sort(reverse=True)
    print("top Hough diagonal lines (n, angle_deg, rho):")
    for n, ang, rho in best[:8]:
        print("  n=%-5d ang=%6.1f  rho=%8.1f" % (n, ang, rho))

    # 3) 输出主导线上的样本点颜色（前 3 条线）
    import math
    for (n, ang, rho) in best[:3]:
        ca, sa = math.cos(math.radians(ang)), math.sin(math.radians(ang))
        on = [(x, y, c) for (x, y, c) in pts
              if abs(x * ca + y * sa - rho) < 6]
        on.sort()
        step = max(1, len(on) // 14)
        samp = on[::step][:14]
        print("line ang=%.1f rho=%.0f n=%d samples:" % (ang, rho, len(on)))
        for (x, y, c) in samp:
            print("   (%4d,%4d) rgb(%3d,%3d,%3d)" % (x, y, c[0], c[1], c[2]))


if __name__ == "__main__":
    main()
