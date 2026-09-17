# -*- coding: utf-8 -*-
"""指北图示渲染验证：采样态势画布左上角（x 36~56, y 16~66），
统计箭头青色像素与 N 文字亮像素，判定指北针已绘制。
用法：python tools/north_check.py <png> <输出txt>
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

    cyan = bright = 0
    minx = miny = 10 ** 9
    maxx = maxy = -1
    for y in range(10, 80):
        for x in range(28, 66):
            r, g, b = px(x, y)
            # 箭头青色（dark 主题 #38e1ff / light #0aa2c0）：g 高、b 高、r 低
            if g >= 110 and b >= 120 and g > r + 40:
                cyan += 1
                minx = min(minx, x); maxx = max(maxx, x)
                miny = min(miny, y); maxy = max(maxy, y)
            # N 文字亮像素（主题前景色，暗主题亮 / 亮主题暗）
            lum = (r + g + b) / 3.0
            if lum > 90 or (lum < 60 and r > 20 and g > 30):
                bright += 1
    ok = cyan >= 30
    lines = ["IMG %dx%d" % (w, h),
             "CYAN=%d bbox=%s,%s~%s,%s BRIGHT=%d" % (cyan, minx, miny, maxx, maxy, bright),
             "VERDICT " + ("NORTH_OK" if ok else "NORTH_MISSING")]

    out_abs = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), out_rel.replace("/", os.sep))
    os.makedirs(os.path.dirname(out_abs), exist_ok=True)
    with open(out_abs, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("[DONE]")


if __name__ == "__main__":
    main()
