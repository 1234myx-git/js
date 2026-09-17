# -*- coding: utf-8 -*-
"""Pure-stdlib PNG pixel analyzer (no third-party deps).

Why: in this environment the assistant cannot visually read screenshots, so we
inspect rendered pixels numerically to locate layout artifacts such as leftover
background frames / borders and colour banding.

Reports
  1. exact-colour histogram of the region
  2. long horizontal runs (candidate frame top/bottom edges)
  3. long vertical runs   (candidate frame left/right edges)
  4. pixel colours at a few probe points

Usage:
    python tools/imgscan.py <png> <x0> <y0> <x1> <y1> [runfrac]
Example:
    python tools/imgscan.py docs/shots/z1_ppi.png 260 54 1582 776
"""
import os
import struct
import sys
import zlib
from collections import Counter


def read_png(path):
    with open(path, "rb") as f:
        data = f.read()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    pos, idat, plte = 8, [], None
    w = h = bitd = ctype = None
    while pos < len(data):
        ln = struct.unpack(">I", data[pos:pos + 4])[0]
        typ = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + ln]
        pos += 12 + ln
        if typ == b"IHDR":
            w, h, bitd, ctype, _c, _f, inter = struct.unpack(">IIBBBBB", body)
            if inter:
                raise ValueError("interlaced PNG unsupported")
        elif typ == b"PLTE":
            plte = body
        elif typ == b"IDAT":
            idat.append(body)
        elif typ == b"IEND":
            break
    raw = zlib.decompress(b"".join(idat))
    ch = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ctype]
    if bitd not in (8, 16):
        raise ValueError("bit depth %s unsupported" % bitd)
    bpp = ch * (2 if bitd == 16 else 1)
    stride = w * bpp
    out = bytearray(w * h * ch)
    prev = bytearray(stride)
    p = 0
    for y in range(h):
        ft = raw[p]
        p += 1
        line = bytearray(raw[p:p + stride])
        p += stride
        if ft == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 0xFF
        elif ft == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif ft == 3:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((a + prev[i]) >> 1)) & 0xFF
        elif ft == 4:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                line[i] = (line[i] + pr) & 0xFF
        prev = line
        if bitd == 16:
            line = bytearray(line[0::2])
        if ctype == 3:
            rgb = bytearray(w * 3)
            for x in range(w):
                idx = line[x] * 3
                rgb[x * 3:x * 3 + 3] = plte[idx:idx + 3]
            line, ch_, = rgb, 3
        else:
            ch_ = ch
        if ch_ == 1:
            gray = bytearray(w * 3)
            for x in range(w):
                v = line[x]
                gray[x * 3] = gray[x * 3 + 1] = gray[x * 3 + 2] = v
            line, ch_ = gray, 3
        if ch_ == 2:
            ga = bytearray(w * 3)
            for x in range(w):
                v = line[x * 2]
                ga[x * 3] = ga[x * 3 + 1] = ga[x * 3 + 2] = v
            line, ch_ = ga, 3
        out[y * (w * ch_):(y + 1) * (w * ch_)] = line
    return w, h, ch_ if ctype != 3 else 3, bytes(out[:w * h * (3 if ctype in (0, 3, 4) else ch)])


def main():
    a = sys.argv[1:]
    if len(a) < 5:
        print(__doc__)
        return
    path = a[0]
    x0, y0, x1, y1 = (int(v) for v in a[1:5])
    runfrac = float(a[5]) if len(a) > 5 else 0.40

    w, h, ch, buf = read_png(path)
    x1 = min(x1, w - 1)
    y1 = min(y1, h - 1)
    RW = x1 - x0 + 1
    RH = y1 - y0 + 1

    def px(x, y):
        o = (y * w + x) * ch
        return (buf[o], buf[o + 1], buf[o + 2])

    L = []
    L.append("file=%s  img=%dx%d  region=(%d,%d)-(%d,%d)  %dx%d" % (
        os.path.basename(path), w, h, x0, y0, x1, y1, RW, RH))

    # ---- exact histogram ----
    cnt = Counter()
    step = max(1, int((RW * RH / 90000.0) ** 0.5))
    for y in range(y0, y1 + 1, step):
        for x in range(x0, x1 + 1, step):
            cnt[px(x, y)] += 1
    tot = sum(cnt.values()) or 1
    L.append("\n== EXACT COLOUR TOP 14 ==")
    for c, n in cnt.most_common(14):
        L.append("  #%02x%02x%02x = rgb(%3d,%3d,%3d)  %6.2f%%" % (c[0], c[1], c[2], c[0], c[1], c[2], n * 100.0 / tot))

    def runs_h(y, minlen):
        res, cur, n, sx = [], None, 0, x0
        for x in range(x0, x1 + 1):
            c = px(x, y)
            if cur is not None and c == cur:
                n += 1
            else:
                if cur is not None and n >= minlen:
                    res.append((sx, x - 1, n, cur))
                cur, n, sx = c, 1, x
        if cur is not None and n >= minlen:
            res.append((sx, x1, n, cur))
        return res

    def runs_v(x, minlen):
        res, cur, n, sy = [], None, 0, y0
        for y in range(y0, y1 + 1):
            c = px(x, y)
            if cur is not None and c == cur:
                n += 1
            else:
                if cur is not None and n >= minlen:
                    res.append((sy, y - 1, n, cur))
                cur, n, sy = c, 1, y
        if cur is not None and n >= minlen:
            res.append((sy, y1, n, cur))
        return res

    # ---- long horizontal runs ----
    minl = int(RW * runfrac)
    L.append("\n== HORIZONTAL RUNS >= %d px (%.0f%% width) ==" % (minl, runfrac * 100))
    got = 0
    for y in range(y0, y1 + 1):
        for (sx, ex, n, c) in runs_h(y, minl):
            got += 1
            if got <= 40:
                L.append("  y=%-4d x=%d..%d len=%d  #%02x%02x%02x" % (y, sx, ex, n, c[0], c[1], c[2]))
    L.append("  total = %d" % got)

    # ---- long vertical runs ----
    minv = int(RH * runfrac)
    L.append("\n== VERTICAL RUNS >= %d px (%.0f%% height) ==" % (minv, runfrac * 100))
    got = 0
    for x in range(x0, x1 + 1):
        for (sy, ey, n, c) in runs_v(x, minv):
            got += 1
            if got <= 40:
                L.append("  x=%-4d y=%d..%d len=%d  #%02x%02x%02x" % (x, sy, ey, n, c[0], c[1], c[2]))
    L.append("  total = %d" % got)

    # ---- probe points ----
    L.append("\n== PROBE POINTS ==")
    pts = [("TL", x0 + 3, y0 + 3), ("T", (x0 + x1) // 2, y0 + 3), ("TR", x1 - 3, y0 + 3),
           ("L", x0 + 3, (y0 + y1) // 2), ("C", (x0 + x1) // 2, (y0 + y1) // 2),
           ("R", x1 - 3, (y0 + y1) // 2),
           ("BL", x0 + 3, y1 - 3), ("B", (x0 + x1) // 2, y1 - 3), ("BR", x1 - 3, y1 - 3)]
    for nm, x, y in pts:
        c = px(x, y)
        L.append("  %-3s (%4d,%4d) #%02x%02x%02x" % (nm, x, y, c[0], c[1], c[2]))

    txt = "\n".join(L)
    outp = os.path.splitext(path)[0] + ".scan.txt"
    with open(outp, "w", encoding="utf-8") as f:
        f.write(txt)
    print(txt)


LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"


def gridmap(path, cols=64, rows=36):
    """Render the whole PNG as a text letter-map (coarse 'view' of the page)."""
    w, h, ch, buf = read_png(path)

    def px(x, y):
        o = (y * w + x) * ch
        return (buf[o], buf[o + 1], buf[o + 2])

    cnt = Counter()
    for ry in range(rows):
        for rx in range(cols):
            cnt[px(min(w - 1, int((rx + .5) * w / cols)), min(h - 1, int((ry + .5) * h / rows)))] += 1
    pal = [c for c, _ in cnt.most_common(len(LETTERS))]

    def near_idx(c):
        bi, bd = 0, 1 << 30
        for i, p in enumerate(pal):
            d = (c[0] - p[0]) ** 2 + (c[1] - p[1]) ** 2 + (c[2] - p[2]) ** 2
            if d < bd:
                bd, bi = d, i
        return bi

    out = []
    out.append("\n== LETTER MAP %dx%d (whole image) ==  columns are 1/%d width" % (cols, rows, cols))
    for ry in range(rows):
        line = []
        for rx in range(cols):
            x = min(w - 1, int((rx + .5) * w / cols))
            y = min(h - 1, int((ry + .5) * h / rows))
            line.append(LETTERS[near_idx(px(x, y))])
        out.append("  y%4d %s" % (int(h * (ry + .5) / rows), "".join(line)))
    out.append("  legend:")
    for i, p in enumerate(pal[:24]):
        out.append("    %s = #%02x%02x%02x rgb(%d,%d,%d)" % (LETTERS[i], p[0], p[1], p[2], p[0], p[1], p[2]))
    txt = "\n".join(out)
    with open(os.path.splitext(path)[0] + ".grid.txt", "w", encoding="utf-8") as f:
        f.write(txt)
    print(txt)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--grid":
        gridmap(sys.argv[2])
    else:
        main()
