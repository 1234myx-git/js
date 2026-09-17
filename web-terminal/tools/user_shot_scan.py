# -*- coding: utf-8 -*-
"""用户截图数值分析：定位「扫描线左侧虚线」并验证其与扫描楔形的几何关系。
输出纯文本诊断（环境无法可视化读图，一切以数值为准）。

用法：python tools/user_shot_scan.py <png> <输出txt>
"""
import math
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

    lines = ["IMG %dx%d ch=%d" % (w, h, ch)]

    # 0) 局部背景中位数（32×32 块），用于相对检测
    BL = 32
    gw, gh = (w + BL - 1) // BL, (h + BL - 1) // BL
    med = [[None] * gw for _ in range(gh)]
    for gy in range(gh):
        for gx in range(gw):
            rs, gs, bs = [], [], []
            for y in range(gy * BL, min(h, (gy + 1) * BL), 2):
                for x in range(gx * BL, min(w, (gx + 1) * BL), 2):
                    r, g, b = px(x, y)
                    rs.append(r); gs.append(g); bs.append(b)
            rs.sort(); gs.sort(); bs.sort()
            med[gy][gx] = (rs[len(rs) // 2], gs[len(gs) // 2], bs[len(bs) // 2])

    # 1) 相对增量指纹像素（虚线候选）：比局部背景亮一档、冷色调
    dash = set()
    for y in range(h):
        for x in range(w):
            r, g, b = px(x, y)
            mr, mg, mb = med[y // BL][x // BL]
            dr, dg, db = r - mr, g - mg, b - mb
            if 6 <= dr <= 45 and 8 <= dg <= 50 and 6 <= db <= 55 and dg >= dr + 2 and db >= dr + 2:
                dash.add((x, y))
    lines.append("DASHN=%d" % len(dash))

    # 连通分量（8 邻域，BFS）
    comps = []
    seen = set()
    for p in dash:
        if p in seen:
            continue
        stack, comp = [p], []
        seen.add(p)
        while stack:
            cx, cy = stack.pop()
            comp.append((cx, cy))
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    q = (cx + dx, cy + dy)
                    if q in dash and q not in seen:
                        seen.add(q)
                        stack.append(q)
        comps.append(comp)
    comps.sort(key=len, reverse=True)

    def pca(pts):
        n = len(pts)
        mx = sum(p[0] for p in pts) / n
        my = sum(p[1] for p in pts) / n
        sxx = syy = sxy = 0.0
        for x0, y0 in pts:
            sxx += (x0 - mx) ** 2
            syy += (y0 - my) ** 2
            sxy += (x0 - mx) * (y0 - my)
        ang = 0.5 * math.atan2(2 * sxy, sxx - syy) * 180 / math.pi
        return mx, my, ang

    for ci, comp in enumerate(comps[:6]):
        if len(comp) < 20:
            break
        xs = [p[0] for p in comp]
        ys = [p[1] for p in comp]
        mx, my, ang = pca(comp)
        # 主轴方向单位向量（ang 为与 +x 轴夹角，屏幕 y 向下）
        ux, uy = math.cos(ang * math.pi / 180), math.sin(ang * math.pi / 180)
        proj = sorted((p[0] - mx) * ux + (p[1] - my) * uy for p in comp)
        length = proj[-1] - proj[0]
        # 主轴上的占空比：把投影分成 40 桶，非空桶比例 ≈ 实线占空
        buckets = set(int((pr - proj[0]) / (length + 1e-9) * 39) for pr in proj)
        duty = len(buckets) / 40.0
        # 分量平均颜色
        mr = sum(px(p[0], p[1])[0] for p in comp) / len(comp)
        mg = sum(px(p[0], p[1])[1] for p in comp) / len(comp)
        mb = sum(px(p[0], p[1])[2] for p in comp) / len(comp)
        lines.append(
            "DASHC%d size=%d bbox=%d,%d~%d,%d ang=%.1f len=%.0f duty=%.2f rgb=(%.0f,%.0f,%.0f)"
            % (ci, len(comp), min(xs), min(ys), max(xs), max(ys),
               (ang + 90) % 180, length, duty, mr, mg, mb))

    # 2) 扫描楔形：亮青像素
    wedge = []
    for y in range(0, h, 2):
        for x in range(0, w, 2):
            r, g, b = px(x, y)
            if g >= 140 and b >= 165 and r <= 135 and g > r + 60:
                wedge.append((x, y))
    lines.append("WEDGEN=%d" % len(wedge))
    if len(wedge) >= 50:
        mx, my, ang = pca(wedge)
        lines.append("WEDGE centroid=(%.0f,%.0f) axis_ang_screen=%.1f" % (mx, my, ang % 180))
        # 顶点估计：主轴两端外侧 5% 的像素数较少的一端
        ux, uy = math.cos(ang * math.pi / 180), math.sin(ang * math.pi / 180)
        proj = [(p[0] - mx) * ux + (p[1] - my) * uy for p in wedge]
        lo, hi = min(proj), max(proj)
        nlo = sum(1 for pr in proj if pr < lo + 0.05 * (hi - lo))
        nhi = sum(1 for pr in proj if pr > hi - 0.05 * (hi - lo))
        tip_end = "lo" if nlo < nhi else "hi"
        tval = lo if tip_end == "lo" else hi
        tip = min(wedge, key=lambda p: abs((p[0] - mx) * ux + (p[1] - my) * uy - tval))
        lines.append("WEDGE tip~(%d,%d) end=%s nlo=%d nhi=%d" % (tip[0], tip[1], tip_end, nlo, nhi))
        # 相对顶点的角度直方图（屏幕方位：0=右，逆时针为负；改用罗盘 0=上顺时针）
        tcx, tcy = tip
        hist = {}
        for p in wedge:
            ddx, ddy = p[0] - tcx, p[1] - tcy
            if ddx * ddx + ddy * ddy < 400:
                continue
            a = (math.atan2(ddx, -ddy) * 180 / math.pi + 360) % 360
            hist[int(a / 3) * 3] = hist.get(int(a / 3) * 3, 0) + 1
        top = sorted(hist.items(), key=lambda kv: -kv[1])[:12]
        lines.append("WEDGE azhist(top) " + " ".join("%d:%d" % kv for kv in sorted(top)))

    out_abs = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), out_rel.replace("/", os.sep))
    os.makedirs(os.path.dirname(out_abs), exist_ok=True)
    with open(out_abs, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("[DONE] " + out_rel)


if __name__ == "__main__":
    main()
