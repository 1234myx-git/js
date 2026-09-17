# -*- coding: utf-8 -*-
"""航迹/目标图形位置探针：验证目标图形是否与最新航迹点重合、
   以及目标前方是否存在"孤立轨迹圆点"（速度矢量端点）。

用法：
    python tools/probe_track.py [输出txt] [宽] [高] [查询串] [虚拟时间ms]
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
  var OUT = [];
  function log(s) { OUT.push(String(s)); }
  function flush() {
    var pre = document.getElementById('__diag');
    if (!pre) { pre = document.createElement('pre'); pre.id = '__diag'; document.body.appendChild(pre); }
    pre.textContent = '@@DIAG@@\n' + OUT.join('\n') + '\n@@END@@';
  }
  function px(ctx, x, y) { var d = ctx.getImageData(Math.round(x), Math.round(y), 1, 1).data; return [d[0], d[1], d[2]]; }
  function run() {
    try {
      var App = window.FDAD, T = App.tactical;
      var cv = document.getElementById('tactical'), ctx = cv.getContext('2d');
      log('mode=' + T.opts.mode + ' tracks=' + T.tracks.size);
      // 选一个"无人机"且速度 > 0.5、且图形落在画布内（避开边缘 60px）的目标
      var pick = null, pickXY = null;
      T.tracks.forEach(function (e, id) {
        var t = e.cur; if (!t) return;
        if (!(t.speed > 0.5)) return;
        var xy = T.opts.mode === 'PPI' ? T.toScreen(0, 0, t.distance, t.azimuth)
                                       : T.toScreen(t.lat, t.lon, 0, 0);
        if (xy[0] < 80 || xy[1] < 80 || xy[0] > cv.width - 80 || xy[1] > cv.height - 80) return;
        if (T.opts.mode === 'PPI') return;         // PPI 下优先看 GEO（便于同时验证尾迹经纬度）
        if (!pick || t.distance > pick.cur.distance) { pick = e; pickXY = xy; }
      });
      if (!pick) {
        T.tracks.forEach(function (e) {
          if (pick) return;
          var t = e.cur; if (!t || !(t.speed > 0.5)) return;
          var xy = T.opts.mode === 'PPI' ? T.toScreen(0, 0, t.distance, t.azimuth)
                                         : T.toScreen(t.lat, t.lon, 0, 0);
          if (xy[0] < 80 || xy[1] < 80 || xy[0] > cv.width - 80 || xy[1] > cv.height - 80) return;
          pick = e; pickXY = xy;
        });
      }
      if (!pick) { log('no on-screen track with speed>0.5'); flush(); return; }
      var t = pick.cur;
      log('track id=' + t.id + ' speed=' + t.speed.toFixed(2) + ' speedDir=' + t.speedDir.toFixed(1) +
          ' dist=' + t.distance.toFixed(0) + ' azi=' + t.azimuth.toFixed(1) +
          ' lat=' + t.lat.toFixed(6) + ' lon=' + t.lon.toFixed(6));
      var pts = pick.points;
      log('tail n=' + pts.length +
          ' last={' + pts[pts.length - 1].dist.toFixed(1) + ',' + pts[pts.length - 1].azi.toFixed(3) + ',' +
          pts[pts.length - 1].lat.toFixed(6) + ',' + pts[pts.length - 1].lon.toFixed(6) + '}');
      // 图形位置（与 _drawTracks 相同的算法）
      var gxy = T.opts.mode === 'PPI' ? T.toScreen(0, 0, t.distance, t.azimuth)
                                      : T.toScreen(t.lat, t.lon, 0, 0);
      var last = pts[pts.length - 1];
      var lxy = T.opts.mode === 'PPI' ? T.toScreen(0, 0, last.dist, last.azi)
                                      : T.toScreen(last.lat, last.lon, 0, 0);
      log('glyph xy=' + gxy[0].toFixed(2) + ',' + gxy[1].toFixed(2));
      log('newest-tail-point xy=' + lxy[0].toFixed(2) + ',' + lxy[1].toFixed(2));
      log('coincide=' + (Math.abs(gxy[0] - lxy[0]) < 0.5 && Math.abs(gxy[1] - lxy[1]) < 0.5));

      // ---- 静默画布：只画该航迹，用"有/无速度矢量"两帧差分定位孤立点 ----
      var keep = JSON.parse(JSON.stringify(T.opts));
      T.opts.showRings = false; T.opts.showGrid = false; T.opts.showAlarmArea = false;
      T.opts.showCamera = false; T.opts.showSweep = false; T.opts.showTiles = false;
      T.devices = { radars: [], cameras: [], alarmAreas: [], spectrums: [] };
      var only = new Map(); only.set(t.id, pick); T.tracks = only;
      T.draw();
      var W = cv.width, H = cv.height;
      var snapA = ctx.getImageData(0, 0, W, H).data;
      var realSpeed = t.speed;
      t.speed = 0;                       // 关掉速度矢量（线 + 端点圆点）
      T.draw();
      var snapB = ctx.getImageData(0, 0, W, H).data;
      var diff = 0, minx = 1e9, miny = 1e9, maxx = -1, maxy = -1;
      for (var yy = 0; yy < H; yy++) {
        for (var xx = 0; xx < W; xx++) {
          var i = (yy * W + xx) * 4;
          if (Math.abs(snapA[i] - snapB[i]) > 6 || Math.abs(snapA[i + 1] - snapB[i + 1]) > 6 ||
              Math.abs(snapA[i + 2] - snapB[i + 2]) > 6) {
            diff++;
            if (xx < minx) minx = xx; if (xx > maxx) maxx = xx;
            if (yy < miny) miny = yy; if (yy > maxy) maxy = yy;
          }
        }
      }
      log('speed-vector diff px=' + diff +
          ' bbox=[' + minx + ',' + miny + ']..[' + maxx + ',' + maxy + ']');
      if (diff) {
        // 矢量端点（孤立圆点）应位于差分bbox的远端
        var a2 = (t.speedDir - 90) * Math.PI / 180;
        var len2 = Math.min(30, 3 + realSpeed * 0.75);
        var tipx = gxy[0] + len2 * Math.cos(a2), tipy = gxy[1] + len2 * Math.sin(a2);
        log('  glyph=' + gxy[0].toFixed(1) + ',' + gxy[1].toFixed(1) +
            '  tip theoretical=' + tipx.toFixed(1) + ',' + tipy.toFixed(1));
        log('  glyph->bboxNear dx=' + (minx - gxy[0]).toFixed(1) + ' dy=' + (miny - gxy[1]).toFixed(1) +
            ' ; bboxFar dx=' + (maxx - gxy[0]).toFixed(1) + ' dy=' + (maxy - gxy[1]).toFixed(1));
      }
      t.speed = realSpeed;
      T.opts = keep; T.draw();
    } catch (e) {
      log('EXCEPTION ' + e + '\n' + (e && e.stack ? e.stack : ''));
    }
    flush();
  }
  window.addEventListener('load', function () { setTimeout(run, 3200); });
  setTimeout(function () { if (!document.getElementById('__diag')) { run(); } }, 10000);
})();
</script>
"""


def main():
    a = sys.argv[1:]
    out_rel = a[0] if a else ".cache/probe_track.txt"
    w = int(a[1]) if len(a) > 1 else 1600
    h = int(a[2]) if len(a) > 2 else 900
    query = a[3] if len(a) > 3 else "?autologin=1&view=PPI"
    budget = int(a[4]) if len(a) > 4 else 15000

    src = os.path.join(ROOT, "static", "index.html")
    with open(src, "r", encoding="utf-8") as f:
        html = f.read()
    probe_abs = os.path.join(ROOT, "static", "_probe_track.html")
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
           "--user-data-dir=" + profile, "--window-size=%d,%d" % (w, h),
           "--virtual-time-budget=%d" % budget, "--dump-dom", url]
    p = subprocess.run(cmd, capture_output=True, timeout=300)
    dom = (p.stdout or b"").decode("utf-8", "replace")
    m = re.search(r'<pre id="__diag">(.*?)</pre>', dom, re.S)
    txt = m.group(1).strip() if m else "[no diag; dom=%d]" % len(dom)
    txt = (txt.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")
              .replace("&quot;", '"').replace("&#39;", "'"))
    out_abs = os.path.join(ROOT, out_rel.replace("/", os.sep))
    os.makedirs(os.path.dirname(out_abs), exist_ok=True)
    with open(out_abs, "w", encoding="utf-8") as f:
        f.write(txt)
    try:
        os.remove(probe_abs)
    except OSError:
        pass
    print(txt)


if __name__ == "__main__":
    main()
