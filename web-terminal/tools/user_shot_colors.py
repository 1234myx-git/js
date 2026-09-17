# -*- coding: utf-8 -*-
"""采样用户截图中关键结构的实际 RGB，与各图元已知混色对照。
用法：python tools/user_shot_colors.py <png> <输出txt>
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

    def avg(x0, x1, y0, y1):
        n = rs = gs = bs = 0
        for y in range(y0, y1):
            for x in range(x0, x1):
                r, g, b = px(x, y)
                rs += r; gs += g; bs += b; n += 1
        return rs / n, gs / n, bs / n

    lines = []

    def probe(name, x0, x1, y0, y1):
        r, g, b = avg(x0, x1, y0, y1)
        lines.append("%-22s rgb=(%.0f,%.0f,%.0f) lum=%.0f" % (name, r, g, b, (r + g + b) / 3))

    # 竖直亮条 x 608-624（不同高度）
    for yy in (100, 200, 300, 450, 550, 650, 700):
        probe("brightstrip y=%d" % yy, 606, 628, yy, yy + 6)
    # 淡竖线 x 648-658
    for yy in (100, 300, 500, 650):
        probe("faintline y=%d" % yy, 646, 660, yy, yy + 6)
    # 未扫描暗区（东侧）
    probe("dark_east", 700, 740, 200, 240)
    probe("dark_east2", 740, 800, 300, 340)
    # 尾迹渐变区（西侧）
    probe("tail_mid", 380, 420, 300, 340)
    probe("tail_far", 120, 160, 300, 340)
    # 环层对照色（理论上 ring 0.30 = (26,82,95) / ringMajor 0.55 = (33,130,151)）
    # 找环：从 (620,900) 假想中心沿北向上采样
    for r in (250, 300, 350, 400, 450, 500):
        y = 900 - r
        if 0 <= y < h:
            probe("north_r=%d" % r, 614, 630, y, y + 4)

    out_abs = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), out_rel.replace("/", os.sep))
    os.makedirs(os.path.dirname(out_abs), exist_ok=True)
    with open(out_abs, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("[DONE]")


if __name__ == "__main__":
    main()
