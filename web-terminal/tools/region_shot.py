# -*- coding: utf-8 -*-
"""区域放大截图：加载原页后把 #tactical 画布的指定区域 drawImage 放大铺满窗口，
再 --screenshot。用于目检细微图元（虚线/描边/渐变尾），复用批次 47 的定位方法。

用法：python tools/region_shot.py <x> <y> <w> <h> <scale> <输出png> [query] [budget]
例：  python tools/region_shot.py 450 100 400 300 3 docs/shots/_z.png "?autologin=1&view=PPI" 6000
"""
import io
import os
import subprocess
import sys
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHROME = r"C:\Users\lfan0\AppData\Local\Google\Chrome\Application\chrome.exe"


def main():
    a = sys.argv[1:]
    x, y, w, h, s = int(a[0]), int(a[1]), int(a[2]), int(a[3]), int(a[4])
    out = a[5]
    query = a[6] if len(a) > 6 else "?autologin=1&view=PPI"
    budget = int(a[7]) if len(a) > 7 else 6000
    # 可选第 9 参：截图前执行的 JS（如隐藏某层再 T.draw()），用于 A/B 对比
    hide_js = a[8] if len(a) > 8 else ""

    idx = io.open(os.path.join(ROOT, "static", "index.html"), encoding="utf-8").read()
    inject = (
        "<script>window.addEventListener('load',function(){setTimeout(function(){"
        "try{var T=window.FDAD.tactical;"
        + hide_js +
        ";T.draw();"
        "var src=document.getElementById('tactical');"
        "var cv=document.createElement('canvas');"
        "cv.width=%d;cv.height=%d;"
        "cv.style.cssText='position:fixed;left:0;top:0;z-index:9999';"
        "var g=cv.getContext('2d');g.imageSmoothingEnabled=false;"
        "g.drawImage(src,%d,%d,%d,%d,0,0,%d,%d);"
        "document.body.appendChild(cv);document.title='ZOOM-OK';}catch(e){"
        "var p=document.createElement('pre');p.textContent='ZOOM-FAIL '+e;"
        "document.body.appendChild(p);}"
        "},%d);});</script>" % (w * s, h * s, x, y, w, h, w * s, h * s, budget))
    path = os.path.join(ROOT, "static", "_region.html")
    io.open(path, "w", encoding="utf-8").write(idx.replace("</body>", inject + "</body>"))
    url = "file:///" + urllib.parse.quote(path.replace("\\", "/")) + query
    out_abs = os.path.join(ROOT, out.replace("/", os.sep))
    os.makedirs(os.path.dirname(out_abs), exist_ok=True)
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars",
                    "--no-first-run", "--no-default-browser-check",
                    "--allow-file-access-from-files", "--force-device-scale-factor=1",
                    "--user-data-dir=" + os.path.join(ROOT, ".cache", "cp-probe"),
                    "--window-size=%d,%d" % (min(w * s, 2000), min(h * s, 1400)),
                    "--virtual-time-budget=%d" % (budget + 2500),
                    "--screenshot=" + out_abs, url], capture_output=True, timeout=180)
    try:
        os.remove(path)
    except OSError:
        pass
    print(("[OK] " if os.path.exists(out_abs) else "[FAIL] ") + out)


if __name__ == "__main__":
    main()
