# -*- coding: utf-8 -*-
"""导出用户截图局部区域的 ASCII 亮度图，用于直接「读」出虚线形态。
用法：python tools/user_shot_ascii.py <png> <x0> <y0> <x1> <y1> [step] <输出txt>
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from imgscan import read_png


def main():
    path = sys.argv[1]
    x0, y0, x1, y1 = int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5])
    step = int(sys.argv[6]) if len(sys.argv) > 6 else 3
    out_rel = sys.argv[7] if len(sys.argv) > 7 else sys.argv[6]
    w, h, ch, buf = read_png(path)

    def px(x, y):
        o = (y * w + x) * ch
        if o + 2 >= len(buf):
            return (0, 0, 0)
        return buf[o], buf[o + 1], buf[o + 2]

    rows = []
    # 高通模式：每行先求中位数，再输出 (像素-行中位) 的符号化亮度
    hi = len(sys.argv) > 8 and sys.argv[8] == "hp"
    if hi:
        xs_list = list(range(x0, x1, step))
        for y in range(y0, y1, step):
            lums = []
            for x in xs_list:
                r, g, b = px(x, y)
                lums.append((r + g + b) / 3.0)
            srt = sorted(lums)
            md = srt[len(srt) // 2]
            row = []
            for lum in lums:
                d = lum - md
                ch_ = "." if d < -12 else ("-" if d < -5 else (" " if d <= 5 else
                      ("=" if d <= 12 else ("+" if d <= 22 else ("*" if d <= 40 else "#")))))
                row.append(ch_)
            rows.append("%4d %s" % (y, "".join(row)))
    else:
        header = "     " + "".join(str((x // 10) % 10) for x in range(x0, x1, step))
        rows.append(header)
        for y in range(y0, y1, step):
            row = []
            for x in range(x0, x1, step):
                r, g, b = px(x, y)
                lum = (r + g + b) / 3.0
                lv = int(lum / 14)
                row.append("0123456789ABCDEF"[min(lv, 15)])
            rows.append("%4d %s" % (y, "".join(row)))

    out_abs = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), out_rel.replace("/", os.sep))
    os.makedirs(os.path.dirname(out_abs), exist_ok=True)
    with open(out_abs, "w", encoding="utf-8") as f:
        f.write("\n".join(rows) + "\n")
    print("[DONE] " + out_rel)


if __name__ == "__main__":
    main()
