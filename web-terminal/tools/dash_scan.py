# -*- coding: utf-8 -*-
"""圆周采样探针：沿以雷达中心为圆心的圆周逐角度采样像素，找出非背景亮点，
输出方位角/距离/RGB，用于识别"扫描线左侧虚线"的颜色与角度（定位所属图层）。

用法：python tools/dash_scan.py [query] [budget] [半径px列表]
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
  function run() {
    try {
      var App = window.FDAD, T = App.tactical;
      var cv = document.getElementById('tactical'), ctx = cv.getContext('2d');
      T.draw();
      var img = ctx.getImageData(0, 0, cv.width, cv.height).data;
      // 主雷达中心（PPI 画布中心 = _radarCenter）
      var cxy = T._radarCenter(T._panPx || { x: 0, y: 0 });
      var cx = Math.round(cxy[0]), cy = Math.round(cxy[1]);
      var out = ['center=' + cx + ',' + cy, 'sweepDeg=' + (((T.sweepAnim % 360) + 360) % 360).toFixed(1)];
      var RADII = __RADII__;
      for (var ri = 0; ri < RADII.length; ri++) {
        var R = RADII[ri], hits = [];
        for (var a10 = 0; a10 < 3600; a10++) {
          var a = a10 / 10;                            // 方位角（0=正北，顺时针）
          var rad = (a - 90) * Math.PI / 180;
          var x = Math.round(cx + R * Math.cos(rad));
          var y = Math.round(cy + R * Math.sin(rad));
          if (x < 0 || y < 0 || x >= cv.width || y >= cv.height) continue;
          var i = (y * cv.width + x) * 4, r0 = img[i], g0 = img[i+1], b0 = img[i+2];
          // 背景约为深色（<40）；只记录明显亮点
          if (r0 + g0 + b0 > 120) hits.push(a.toFixed(1) + '(' + r0 + ',' + g0 + ',' + b0 + ')');
        }
        // 压缩连续段，便于阅读
        var segs = [];
        for (var k = 0; k < hits.length; k++) {
          var ang = parseFloat(hits[k]);
          if (segs.length && ang - segs[segs.length-1].end < 0.35) { segs[segs.length-1].end = ang; segs[segs.length-1].last = hits[k]; }
          else segs.push({ start: ang, end: ang, last: hits[k] });
        }
        var lines = ['R=' + R + 'px'];
        for (var s2 = 0; s2 < segs.length; s2++) {
          var sg = segs[s2];
          lines.push('  ' + sg.start.toFixed(1) + '~' + sg.end.toFixed(1) + ' ' + sg.last.split('(')[1]);
        }
        out.push(lines.join('\n'));
      }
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
    radii = sys.argv[3] if len(sys.argv) > 3 else "[200,350,500]"
    probe = PROBE.replace("__RADII__", radii)
    src = os.path.join(ROOT, "static", "index.html")
    with open(src, "r", encoding="utf-8") as f:
        html = f.read()
    probe_abs = os.path.join(ROOT, "static", "_dash_scan.html")
    with open(probe_abs, "w", encoding="utf-8") as f:
        f.write(html.replace("</body>", probe + "\n</body>"))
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
    txt = m.group(1).strip() if m else "[no diag; dom=%d]" % len(dom)
    txt = (txt.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")
              .replace("&quot;", '"').replace("&#39;", "'"))
    print(txt)
    try:
        os.remove(probe_abs)
    except OSError:
        pass


if __name__ == "__main__":
    main()
