# -*- coding: utf-8 -*-
"""检查扫描尾缘（seam 候选）附近是否有比局部背景亮的点状/短线结构。
用法：python tools/user_shot_tail.py <png> <输出txt>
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

    # 中心与尾缘几何（由前沿推算）：center≈(650,880)，前沿 bearing≈2.8°，尾缘 = 前沿-26.4°
    CX, CY = 650.0, 880.0
    import math
    tail_b = math.radians(-23.6)
    lines = ["y tailx  bg_lum  tail zone bright points (x:rgb)"]
    for y in range(40, 714, 4):
        # 该行尾缘 x：从中心沿 tail 方向的射线与该行交点
        # 射线参数化：x = CX + r*sin(b), y = CY - r*cos(b) → r = (CY-y)/cos(b)
        dy_up = CY - y
        if dy_up <= 0:
            continue
        x_t = CX + dy_up * math.tan(tail_b)
        if x_t < 10 or x_t > w - 10:
            continue
        # 局部背景：尾缘左侧 20-80px 的中位亮度
        xs = list(range(max(0, int(x_t) - 90), max(0, int(x_t) - 20)))
        if not xs:
            continue
        lums = sorted(sum(px(x, y)[:3]) / 3.0 for x in xs)
        bg = lums[len(lums) // 2]
        # 尾缘 ±14px 范围内找比 bg 亮 18+ 的点
        pts = []
        for x in range(max(0, int(x_t) - 14), min(w - 1, int(x_t) + 14)):
            r, g, b = px(x, y)
            lum = (r + g + b) / 3.0
            if lum > bg + 18:
                pts.append("%d:(%d,%d,%d)" % (x, r, g, b))
        lines.append("%4d %6.0f  %5.1f  %s" % (y, x_t, bg, " ".join(pts) if pts else "-"))

    out_abs = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), out_rel.replace("/", os.sep))
    os.makedirs(os.path.dirname(out_abs), exist_ok=True)
    with open(out_abs, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("[DONE]")


if __name__ == "__main__":
    main()
