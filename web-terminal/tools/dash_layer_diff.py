# -*- coding: utf-8 -*-
"""单次运行内的逐层差分成像：加载 → 基准快照 → 隐藏指定层 → 重绘 →
把「差异图」铺满页面 → --screenshot 取回。差分在运行内完成，不受跨运行
随机演示数据污染。白色像素 = 隐藏该层后被移除的内容。

用法：python tools/dash_layer_diff.py <layer> <输出png> [query] [budget]
layer: alarm|rings|azim|sweep|radars|cams|specs|tracks|pins
"""
import os
import subprocess
import sys
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHROME = r"C:\Users\lfan0\AppData\Local\Google\Chrome\Application\chrome.exe"

HIDE = {
    "none": "/* 空对照：校验差分基线应为 0 */",
    "alarm": "T.devices.alarmAreas = [];",
    "rings": "T._drawRings = function(){};",
    "azim": "T._drawAzimuth = function(){};",
    "sweep": "T._drawSweep = function(){};",
    "radars": "T._drawRadars = function(){};",
    "cams": "T._drawCameras = function(){};",
    "specs": "T._drawSpectrums = function(){};",
    "tracks": "T.tracks = new Map();",
    "pins": "T._drawPins = function(){};",
    # 全部图元层一起隐藏：若虚线仍在 → 来自 draw() 本体/底图；若消失 → 二分定位
    "all": ("T._drawRings=T._drawAzimuth=T._drawSweep=T._drawRadars="
            "T._drawCameras=T._drawSpectrums=T._drawPins=function(){};"
            "T.devices.alarmAreas=[];T.tracks=new Map();"),
    # 除 sweep 外全部隐藏
    "all_but_sweep": ("T._drawRings=T._drawAzimuth=T._drawRadars="
                      "T._drawCameras=T._drawSpectrums=T._drawPins=function(){};"
                      "T.devices.alarmAreas=[];T.tracks=new Map();"),
}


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
      var W = cv.width, H = cv.height;
      // 复现用户视角：中心北移 10km、量程 8km（GEO 深度放大视图）
      var rd0 = T.devices.radars.find(function (r) { return r.source === 'config'; }) || T.devices.radars[0];
      var c0 = rd0.coord;
      T.opts.center = { lat: c0.lat + 10 / 111.32, lon: c0.lon };
      T.opts.range = 8000;
      // 冻结动画：停掉扫描相位推进 + 目标演示引擎，保证 A/B 两次绘制除被隐藏层外完全一致
      T._sweepOn = function () { return false; };
      if (window.FDAD.offline && window.FDAD.offline.stop) window.FDAD.offline.stop();
      T.draw();
      var A = ctx.getImageData(0, 0, W, H).data;
      __HIDE__
      T.draw();
      var B = ctx.getImageData(0, 0, W, H).data;
      var out = document.createElement('canvas');
      out.width = W; out.height = H;
      var g = out.getContext('2d');
      var im = g.createImageData(W, H);
      var n = 0, minx = 1e9, miny = 1e9, maxx = -1, maxy = -1;
      var dimb = 0, bminx = 1e9, bminy = 1e9, bmaxx = -1, bmaxy = -1;
      for (var i = 0; i < A.length; i += 4) {
        var d = (Math.abs(A[i]-B[i]) + Math.abs(A[i+1]-B[i+1]) + Math.abs(A[i+2]-B[i+2])) > 5;
        if (d) {
          n++;
          im.data[i] = im.data[i+1] = im.data[i+2] = 255;
          var p = i / 4, x = p %% W, y = (p / W) | 0;
          if (x < minx) minx = x; if (x > maxx) maxx = x;
          if (y < miny) miny = y; if (y > maxy) maxy = y;
          // 暗蓝指纹带（虚线颜色 rgb(22-32,36-64,50-87)，放宽 ±10）
          if (A[i] >= 10 && A[i] <= 50 && A[i+1] >= 25 && A[i+1] <= 80 &&
              A[i+2] >= 40 && A[i+2] <= 105 && A[i+2] > A[i] + 15) {
            dimb++;
            if (x < bminx) bminx = x; if (x > bmaxx) bmaxx = x;
            if (y < bminy) bminy = y; if (y > bmaxy) bmaxy = y;
          }
        }
        im.data[i+3] = 255;
      }
      g.putImageData(im, 0, 0);
      out.style.cssText = 'position:fixed;left:0;top:0;z-index:99999';
      document.body.appendChild(out);
      // 相对雷达中心的方位直方图（12 桶，上=0°顺时针），并记录 diff 质心
      var ctr = T._radarCenter(T._panPx || { x: 0, y: 0 });
      var cx0 = ctr[0], cy0 = ctr[1];
      var bins = new Array(12).fill(0);
      var bbins = new Array(12).fill(0);
      var sx = 0, sy = 0;
      for (var j = 0; j < im.data.length; j += 4) {
        if (im.data[j] === 255) {
          var pj = j / 4, xj = pj %% W, yj = (pj / W) | 0;
          var dx = xj - cx0, dy = yj - cy0;
          if (dx * dx + dy * dy > 100) {
            var ang = (Math.atan2(dx, -dy) * 180 / Math.PI + 360) %% 360;
            bins[(ang / 30) | 0]++;
            sx += xj; sy += yj;
            // 暗蓝子集的方位直方图（以 A 像素原色判定）
            var ai = j;
            if (A[ai] >= 10 && A[ai] <= 50 && A[ai+1] >= 25 && A[ai+1] <= 80 &&
                A[ai+2] >= 40 && A[ai+2] <= 105 && A[ai+2] > A[ai] + 15) {
              bbins[(ang / 30) | 0]++;
            }
          }
        }
      }
      var pre = document.createElement('pre');
      pre.id = '__diag';
      pre.style.cssText = 'position:fixed;left:8px;top:8px;color:#0f0;z-index:100000;margin:0;font-size:20px';
      pre.textContent = 'LAYER=__LAYER__ DIFFN=' + n +
        ' BOX=' + minx + ',' + miny + '~' + maxx + ',' + maxy +
        ' DIMB=' + dimb + ' BBOX=' + (dimb ? bminx + ',' + bminy + '~' + bmaxx + ',' + bmaxy : '-') +
        ' CENT=' + (n ? ((sx / n) | 0) + ',' + ((sy / n) | 0) : '-') +
        ' CTR=' + (cx0 | 0) + ',' + (cy0 | 0) +
        ' AZH=' + bins.join(',') + ' AZHB=' + bbins.join(',');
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
""".replace("__HIDE__", hide).replace("__LAYER__", layer).replace("%%", "%")

    idx_path = os.path.join(ROOT, "static", "index.html")
    with open(idx_path, "r", encoding="utf-8") as f:
        idx = f.read()
    path = os.path.join(ROOT, "static", "_ldiff.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(idx.replace("</body>", inject + "</body>"))
    url = "file:///" + urllib.parse.quote(path.replace("\\", "/")) + query
    out_abs = os.path.join(ROOT, out_rel.replace("/", os.sep))
    os.makedirs(os.path.dirname(out_abs), exist_ok=True)
    text_mode = out_rel.endswith(".txt")
    if text_mode:
        # 文本模式：--dump-dom 取回整页 DOM（含 <pre id="__diag"> 诊断行）
        r = subprocess.run([CHROME, "--headless=new", "--disable-gpu",
                            "--no-first-run", "--no-default-browser-check",
                            "--allow-file-access-from-files",
                            "--force-device-scale-factor=1",
                            "--user-data-dir=" + os.path.join(ROOT, ".cache", "cp-probe"),
                            "--window-size=1600,900",
                            "--virtual-time-budget=%d" % budget,
                            "--dump-dom", url], capture_output=True, timeout=180)
        dom = r.stdout.decode("utf-8", "replace")
        marker = 'id="__diag"'
        i = dom.find(marker)
        line = "(no __diag)"
        if i >= 0:
            j0 = dom.find(">", i) + 1
            j1 = dom.find("</pre>", j0)
            line = dom[j0:j1]
        with open(out_abs, "w", encoding="utf-8") as f:
            f.write(line + "\n")
    else:
        subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars",
                        "--no-first-run", "--no-default-browser-check",
                        "--allow-file-access-from-files", "--force-device-scale-factor=1",
                        "--user-data-dir=" + os.path.join(ROOT, ".cache", "cp-probe"),
                        "--window-size=1600,900",
                        "--virtual-time-budget=%d" % budget,
                        "--screenshot=" + out_abs, url], capture_output=True, timeout=180)
    try:
        os.remove(path)
    except OSError:
        pass
    print(("[OK] " if os.path.exists(out_abs) else "[FAIL] ") + out_rel)


if __name__ == "__main__":
    main()
