# -*- coding: utf-8 -*-
"""输出一行/一列的逐像素 RGB 剖面。
用法：python tools/user_shot_profile.py <png> h <y> <x0> <x1> [step] <输出txt>
      python tools/user_shot_profile.py <png> v <x> <y0> <y1> [step] <输出txt>
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from imgscan import read_png


def main():
    path, orient = sys.argv[1], sys.argv[2]
    a, b0, b1 = int(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5])
    rest = sys.argv[6:]
    step = 1
    if len(rest) > 1 and not rest[0].endswith(".txt"):
        step = int(rest[0]); rest = rest[1:]
    out_rel = rest[-1]
    w, h, ch, buf = read_png(path)

    def px(x, y):
        o = (y * w + x) * ch
        if o + 2 >= len(buf):
            return (0, 0, 0)
        return buf[o], buf[o + 1], buf[o + 2]

    lines = []
    if orient == "h":
        for x in range(b0, b1, step):
            r, g, bl = px(x, a)
            lines.append("x=%4d rgb=(%3d,%3d,%3d)" % (x, r, g, bl))
    else:
        for y in range(b0, b1, step):
            r, g, bl = px(a, y)
            lines.append("y=%4d rgb=(%3d,%3d,%3d)" % (y, r, g, bl))

    out_abs = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), out_rel.replace("/", os.sep))
    os.makedirs(os.path.dirname(out_abs), exist_ok=True)
    with open(out_abs, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("[DONE]")


if __name__ == "__main__":
    main()
