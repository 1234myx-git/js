# -*- coding: utf-8 -*-
"""虚线猎手：逐层隐藏态势图图元并差分画布，定位"扫描线左侧虚线"属于哪一层。

方法：file:// 加载离线演示页 → 显式 T.draw()（virtual-time 下 rAF 冻结）→
快照全画布 → 依次隐藏候选层后重绘再快照 → 统计差异像素数与外接框。
哪一层的差分区域覆盖虚线位置，虚线就画在哪一层里。

用法：python tools/dash_hunt.py [query] [budget]
"""
import os
import re
import subprocess
import sys
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHROME = r"C:\Users\lfan0\AppData\Local\Google\Chrome\Application\chrome.exe"

PROBE = r"""
<script>
(function () {
  function flush(txt) {
    var pre = document.getElementById('__diag');
    if (!pre) { pre = document.createElement('pre'); pre.id = '__diag'; document.body.appendChild(pre); }
    pre.textContent = '@@DIAG@@\n' + txt + '\n@@END@@';
  }
  function snap(ctx, w, h) { return ctx.getImageData(0, 0, w, h).data; }
  function diff(a, b) {
    var n = 0, minx = 1e9, miny = 1e9, maxx = -1, maxy = -1;
    for (var y = 0; y < H; y += 1) {
      for (var x = 0; x < W; x += 1) {
        var i = (y * W + x) * 4;
        if (Math.abs(a[i] - b[i]) > 3 || Math.abs(a[i+1] - b[i+1]) > 3 || Math.abs(a[i+2] - b[i+2]) > 3) {
          n++;
          if (x < minx) minx = x; if (x > maxx) maxx = x;
          if (y < miny) miny = y; if (y > maxy) maxy = y;
        }
      }
    }
    return { n: n, box: (maxx < 0 ? '-' : (minx + ',' + miny + ' ~ ' + maxx + ',' + maxy)) };
  }
  var W, H, T, cv, ctx, base;
  function probeLayer(name, hide, restore) {
    hide();
    T.draw();
    var d = diff(base, snap(ctx, W, H));
    restore();
    T.draw();
    return name + ': n=' + d.n + ' box=' + d.box;
  }
  function run() {
    try {
      var App = window.FDAD; T = App.tactical;
      cv = document.getElementById('tactical'); ctx = cv.getContext('2d');
      W = cv.width; H = cv.height;
      T.draw();
      base = snap(ctx, W, H);
      var out = [];
      out.push(probeLayer('alarmAreas(警区)',
        function () { T.devices.alarmAreas = []; },
        function () { T.devices.alarmAreas = App.devices.regions[0].alarmAreas || []; }));
      out.push(probeLayer('tracks(航迹)',
        function () { var b = T.tracks; T.tracks = new Map(); T.draw(); T.tracks = b; },
        function () {}));
      out.push(probeLayer('sweep(扫描扇区)',
        function () { T._drawSweepBak = T._drawSweep; T._drawSweep = function(){}; },
        function () { T._drawSweep = T._drawSweepBak; }));
      out.push(probeLayer('rings(圈层)',
        function () { T._drawRingsBak = T._drawRings; T._drawRings = function(){}; },
        function () { T._drawRings = T._drawRingsBak; }));
      out.push(probeLayer('radars(雷达扇区)',
        function () { T._drawRadarsBak = T._drawRadars; T._drawRadars = function(){}; },
        function () { T._drawRadars = T._drawRadarsBak; }));
      out.push(probeLayer('spectrums(频谱)',
        function () { T._drawSpectrumsBak = T._drawSpectrums; T._drawSpectrums = function(){}; },
        function () { T._drawSpectrums = T._drawSpectrumsBak; }));
      out.push(probeLayer('azimuth(方位辐射线)',
        function () { T._drawAzimuthBak = T._drawAzimuth; T._drawAzimuth = function(){}; },
        function () { T._drawAzimuth = T._drawAzimuthBak; }));
      flush(out.join('\n'));
    } catch (e) { flush('EXCEPTION ' + e + '\n' + (e.stack || '')); }
  }
  window.addEventListener('load', function () { setTimeout(run, 3600); });
  setTimeout(function () { if (!document.getElementById('__diag')) run(); }, 9000);
})();
</script>
"""


def main():
    query = sys.argv[1] if len(sys.argv) > 1 else "?autologin=1&view=PPI"
    budget = int(sys.argv[2]) if len(sys.argv) > 2 else 9000
    src = os.path.join(ROOT, "static", "index.html")
    with open(src, "r", encoding="utf-8") as f:
        html = f.read()
    probe_abs = os.path.join(ROOT, "static", "_dash_hunt.html")
    with open(probe_abs, "w", encoding="utf-8") as f:
        f.write(html.replace("</body>", PROBE + "\n</body>"))
    url = "file:///" + urllib.parse.quote(probe_abs.replace("\\", "/"))
    if query:
        url += query
    profile = os.path.join(ROOT, ".cache", "cp-probe")
    os.makedirs(profile, exist_ok=True)
    cmd = [CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars",
           "--no-first-run", "--no-default-browser-check", "--disable-extensions",
           "--allow-file-access-from-files", "--force-device-scale-factor=1",
           "--user-data-dir=" + profile, "--window-size=1600,900",
           "--virtual-time-budget=%d" % budget, "--dump-dom", url]
    p = subprocess.run(cmd, capture_output=True, timeout=300)
    dom = (p.stdout or b"").decode("utf-8", "replace")
    m = re.search(r'<pre id="__diag">@@DIAG@@\s*(.*?)</pre>', dom, re.S)
    txt = m.group(1).strip() if m else "[no diag; dom=%d]\n%s" % (len(dom), dom[:800])
    txt = (txt.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")
              .replace("&quot;", '"').replace("&#39;", "'"))
    print(txt)
    try:
        os.remove(probe_abs)
    except OSError:
        pass


if __name__ == "__main__":
    main()
