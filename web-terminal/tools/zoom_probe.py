# -*- coding: utf-8 -*-
"""放大镜探针：把目标图形附近区域放大 8 倍渲染成 PNG（base64 写回 DOM）。

用法：
    python tools/zoom_probe.py <输出png> [查询串] [虚拟时间ms] [倍数]
"""
import base64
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
      // 选一个画布内的无人机（typeIdx 3），否则选任意目标
      var pick = null, pxy = null;
      T.tracks.forEach(function (e) {
        var t = e.cur; if (!t) return;
        var xy = T.opts.mode === 'PPI' ? T.toScreen(0, 0, t.distance, t.azimuth)
                                       : T.toScreen(t.lat, t.lon, 0, 0);
        if (xy[0] < 100 || xy[1] < 100 || xy[0] > cv.width - 140 || xy[1] > cv.height - 140) return;
        if (t.typeIdx === 3 && (!pick || t.distance > pick.cur.distance)) { pick = e; pxy = xy; }
      });
      if (!pick) {
        T.tracks.forEach(function (e) {
          if (pick) return;
          var t = e.cur; if (!t) return;
          var xy = T.opts.mode === 'PPI' ? T.toScreen(0, 0, t.distance, t.azimuth)
                                         : T.toScreen(t.lat, t.lon, 0, 0);
          if (xy[0] < 100 || xy[1] < 100 || xy[0] > cv.width - 140 || xy[1] > cv.height - 140) return;
          pick = e; pxy = xy;
        });
      }
      if (!pick) { flush('no target'); return; }
      var K = 8, R = 56;                       // 放大倍数 / 半径(px)
      var out = document.createElement('canvas');
      out.width = R * 2 * K; out.height = R * 2 * K;
      var g = out.getContext('2d');
      g.imageSmoothingEnabled = false;
      g.drawImage(cv, pxy[0] - R, pxy[1] - R, R * 2, R * 2, 0, 0, R * 2 * K, R * 2 * K);
      // 中心十字参考
      g.strokeStyle = 'rgba(255,255,255,.35)'; g.lineWidth = 1;
      g.beginPath(); g.moveTo(out.width / 2, 0); g.lineTo(out.width / 2, out.height);
      g.moveTo(0, out.height / 2); g.lineTo(out.width, out.height / 2); g.stroke();
      flush(out.toDataURL('image/png'));
    } catch (e) { flush('EXCEPTION ' + e); }
  }
  window.addEventListener('load', function () { setTimeout(run, 3600); });
  setTimeout(function () { if (!document.getElementById('__diag')) { run(); } }, 9000);
})();
</script>
"""


def main():
    a = sys.argv[1:]
    out_rel = a[0] if a else ".cache/zoom.png"
    query = a[1] if len(a) > 1 else "?autologin=1&view=GEO"
    budget = int(a[2]) if len(a) > 2 else 9000

    src = os.path.join(ROOT, "static", "index.html")
    with open(src, "r", encoding="utf-8") as f:
        html = f.read()
    probe_abs = os.path.join(ROOT, "static", "_zoom_probe.html")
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
    m = re.search(r'<pre id="__diag">@@DIAG@@\s*(data:image/png;base64,[^<\s]+)', dom, re.S)
    if not m:
        print("[FAIL] no data-url captured; dom=%d" % len(dom))
        out_abs = os.path.join(ROOT, out_rel.replace("/", os.sep))
        with open(out_abs + ".txt", "w", encoding="utf-8") as f:
            f.write(dom[-3000:])
        sys.exit(2)
    b64 = m.group(1).split(",", 1)[1]
    out_abs = os.path.join(ROOT, out_rel.replace("/", os.sep))
    os.makedirs(os.path.dirname(out_abs), exist_ok=True)
    with open(out_abs, "wb") as f:
        f.write(base64.b64decode(b64))
    try:
        os.remove(probe_abs)
    except OSError:
        pass
    print("[OK] " + out_rel)


if __name__ == "__main__":
    main()
