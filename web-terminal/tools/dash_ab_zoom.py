# -*- coding: utf-8 -*-
"""同运行 A/B 并排对照：左半 = 原始裁剪，右半 = 隐藏指定层后的同一裁剪。
彻底排除跨运行随机数据干扰，直视某层是否就是虚线的归属。

用法：python tools/dash_ab_zoom.py <layer> <输出png> [query] [budget]
layer: alarm|rings|azim|sweep|radars|cams|specs|tracks|pins
"""
import os
import subprocess
import sys
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHROME = r"C:\Users\lfan0\AppData\Local\Google\Chrome\Application\chrome.exe"

HIDE = {
    "alarm": "T.devices.alarmAreas = [];",
    "rings": "T._drawRings = function(){};",
    "azim": "T._drawAzimuth = function(){};",
    "sweep": "T._drawSweep = function(){};",
    "radars": "T._drawRadars = function(){};",
    "cams": "T._drawCameras = function(){};",
    "specs": "T._drawSpectrums = function(){};",
    "tracks": "T.tracks = new Map();",
    "pins": "T._drawPins = function(){};",
}

# 裁剪区域（画布坐标）：虚线出没的北部区域
CX, CY, CW, CH, K = 500, 40, 480, 300, 2


def main():
    layer = sys.argv[1]
    out_rel = sys.argv[2]
    query = sys.argv[3] if len(sys.argv) > 3 else "?autologin=1&view=GEO"
    budget = int(sys.argv[4]) if len(sys.argv) > 4 else 9000
    hide = HIDE[layer]

    inject = """
<script>
window.addEventListener('load', function () {
  setTimeout(function () {
    try {
      var T = window.FDAD.tactical;
      var cv = document.getElementById('tactical'), ctx = cv.getContext('2d');
      var rd0 = T.devices.radars.find(function (r) { return r.source === 'config'; }) || T.devices.radars[0];
      var c0 = rd0.coord;
      T.opts.center = { lat: c0.lat + 10 / 111.32, lon: c0.lon };
      T.opts.range = 8000;
      var CX = __CX__, CY = __CY__, CW = __CW__, CH = __CH__, K = __K__;
      // 左：原始
      T.draw();
      var left = document.createElement('canvas');
      left.width = CW * K; left.height = CH * K;
      var lg = left.getContext('2d');
      lg.imageSmoothingEnabled = false;
      lg.drawImage(cv, CX, CY, CW, CH, 0, 0, CW * K, CH * K);
      // 右：隐藏层后重绘再裁剪
__HIDE__
      T.draw();
      var right = document.createElement('canvas');
      right.width = CW * K; right.height = CH * K;
      var rg = right.getContext('2d');
      rg.imageSmoothingEnabled = false;
      rg.drawImage(cv, CX, CY, CW, CH, 0, 0, CW * K, CH * K);
      // 并排铺满页面 + 顶部标签
      var wrap = document.createElement('div');
      wrap.style.cssText = 'position:fixed;left:0;top:0;z-index:99999;display:flex';
      wrap.appendChild(left); wrap.appendChild(right);
      document.body.appendChild(wrap);
      var pre = document.createElement('pre');
      pre.style.cssText = 'position:fixed;left:8px;top:8px;color:#0f0;z-index:100000;margin:0;font-size:22px';
      pre.textContent = 'LEFT=base  RIGHT=no-__LAYER__';
      document.body.appendChild(pre);
    } catch (e) {
      var p1 = document.createElement('pre');
      p1.style.cssText = 'position:fixed;left:8px;top:8px;color:#f55;z-index:100000;margin:0;font-size:20px';
      p1.textContent = 'FAIL ' + e;
      document.body.appendChild(p1);
    }
  }, 5000);
});
</script>
""".replace("__HIDE__", hide).replace("__LAYER__", layer) \
       .replace("__CX__", str(CX)).replace("__CY__", str(CY)) \
       .replace("__CW__", str(CW)).replace("__CH__", str(CH)).replace("__K__", str(K))

    idx_path = os.path.join(ROOT, "static", "index.html")
    with open(idx_path, "r", encoding="utf-8") as f:
        idx = f.read()
    path = os.path.join(ROOT, "static", "_ab.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(idx.replace("</body>", inject + "</body>"))
    url = "file:///" + urllib.parse.quote(path.replace("\\", "/")) + query
    out_abs = os.path.join(ROOT, out_rel.replace("/", os.sep))
    os.makedirs(os.path.dirname(out_abs), exist_ok=True)
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars",
                    "--no-first-run", "--no-default-browser-check",
                    "--allow-file-access-from-files", "--force-device-scale-factor=1",
                    "--user-data-dir=" + os.path.join(ROOT, ".cache", "cp-probe"),
                    "--window-size=%d,%d" % (CW * K * 2, CH * K),
                    "--virtual-time-budget=%d" % budget,
                    "--screenshot=" + out_abs, url], capture_output=True, timeout=180)
    try:
        os.remove(path)
    except OSError:
        pass
    print(("[OK] " if os.path.exists(out_abs) else "[FAIL] ") + out_rel)


if __name__ == "__main__":
    main()
