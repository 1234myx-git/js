# -*- coding: utf-8 -*-
"""径向行走采样：从雷达中心沿每个方位角向外逐像素走，统计沿途"暗淡亮点"数量。
径向虚线（沿线上有周期性点）会在某个非 45° 方位角上产生高命中数，
并输出该方位角沿途的像素颜色序列，直接锁定虚线的颜色与几何。

用法：python tools/dash_radial.py [query] [budget]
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
      var W = cv.width;
      var cxy = T._radarCenter(T._panPx || { x: 0, y: 0 });
      var cx = Math.round(cxy[0]), cy = Math.round(cxy[1]);
      var out = ['center=' + cx + ',' + cy,
                 'sweepDeg=' + (((T.sweepAnim % 360) + 360) % 360).toFixed(1)];
      var hits = [];
      for (var a2 = 0; a2 < 1800; a2++) {            // 0.2° 步进
        var a = a2 / 2;
        var rad = (a - 90) * Math.PI / 180;
        var ca = Math.cos(rad), sa = Math.sin(rad);
        var cnt = 0;
        for (var r = 40; r <= 560; r++) {
          var x = Math.round(cx + r * ca), y = Math.round(cy + r * sa);
          if (x < 0 || y < 0 || x >= W || y >= img.length / W / 4) continue;
          var i = (y * W + x) * 4;
          var sum = img[i] + img[i+1] + img[i+2];
          if (sum > 76 && sum < 560) cnt++;          // 暗淡亮点（排除纯背景与高亮标牌）
        }
        if (cnt > 30) hits.push([a, cnt]);
      }
      // 合并连续角度段
      var segs = [];
      for (var k = 0; k < hits.length; k++) {
        if (segs.length && hits[k][0] - segs[segs.length-1].end < 0.6) {
          segs[segs.length-1].end = hits[k][0];
          segs[segs.length-1].max = Math.max(segs[segs.length-1].max, hits[k][1]);
        } else segs.push({ start: hits[k][0], end: hits[k][0], max: hits[k][1] });
      }
      for (var s = 0; s < segs.length; s++) {
        out.push('SEG ' + segs[s].start.toFixed(1) + '~' + segs[s].end.toFixed(1)
                 + '°  maxHits=' + segs[s].max);
      }
      // 对命中数最高的非 45° 段，输出沿线颜色样本
      var best = null;
      for (var s2 = 0; s2 < segs.length; s2++) {
        var mid = (segs[s2].start + segs[s2].end) / 2;
        var off45 = Math.abs((mid % 45) - 0);
        off45 = Math.min(off45, 45 - off45);
        if (off45 > 3 && (!best || segs[s2].max > best.max)) best = segs[s2];
      }
      if (best) {
        var mid2 = (best.start + best.end) / 2;
        var rad2 = (mid2 - 90) * Math.PI / 180;
        var samples = ['ALONG ' + mid2.toFixed(1) + '°:'];
        for (var r2 = 60; r2 <= 560; r2 += 4) {
          var x2 = Math.round(cx + r2 * Math.cos(rad2)), y2 = Math.round(cy + r2 * Math.sin(rad2));
          if (x2 < 0 || y2 < 0 || x2 >= W || y2 >= img.length / W / 4) continue;
          var i2 = (y2 * W + x2) * 4;
          if (img[i2] + img[i2+1] + img[i2+2] > 76)
            samples.push(r2 + 'px(' + img[i2] + ',' + img[i2+1] + ',' + img[i2+2] + ')');
        }
        out.push(samples.join(' '));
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
    src = os.path.join(ROOT, "static", "index.html")
    with open(src, "r", encoding="utf-8") as f:
        html = f.read()
    probe_abs = os.path.join(ROOT, "static", "_dash_radial.html")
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
