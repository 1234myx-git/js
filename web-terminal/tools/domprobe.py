# -*- coding: utf-8 -*-
"""在沙箱内用本机 Chrome 以 headless 模式 "跑起来并读回" 页面诊断信息。

本环境无法直接查看截图，于是把需要的信息在页面内算好后写进 DOM，
再用 --dump-dom 把整个 DOM 导成文本读回。可同时得到：
  · 布局状态（#login / #app 是否可见、canvas 实际尺寸）
  · canvas 像素直方图 —— 用来客观判断"背景方框""色差"等问题
  · canvas 内的长直线检测（横向/纵向贯穿线 = 方框/边框残留）

用法：
    python tools/domprobe.py <相对路径> <输出txt> [附加查询串] [宽] [高] [虚拟时间ms]
例：
    python tools/domprobe.py static/index.html .cache/probe_ppi.txt "?autologin=1&view=PPI"
"""
import os
import re
import subprocess
import sys
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHROME = r"C:\Users\lfan0\AppData\Local\Google\Chrome\Application\chrome.exe"
PROFILE = os.path.join(ROOT, ".cache", "chrome-profile")

PROBE = r"""
<script>
(function () {
  var OUT = [];
  function log(s) { OUT.push(s); }
  function flush() {
    var pre = document.getElementById('__diag');
    if (!pre) { pre = document.createElement('pre'); pre.id = '__diag'; document.body.appendChild(pre); }
    pre.textContent = '\n@@DIAG@@\n' + OUT.join('\n') + '\n@@END@@\n';
  }
  function hex(c) { return '#' + [c[0], c[1], c[2]].map(function (v) {
      var s = v.toString(16); return s.length < 2 ? '0' + s : s; }).join(''); }

  function run() {
    try {
      var app = document.getElementById('app');
      var lg = document.getElementById('login');
      log('app.class = ' + (app ? app.className : '(none)'));
      log('login.display = ' + (lg ? getComputedStyle(lg).display : '(none)'));
      var cv = document.getElementById('tactical');
      log('canvas.css = ' + (cv ? cv.getBoundingClientRect().width.toFixed(0) + 'x' +
          cv.getBoundingClientRect().height.toFixed(0) : '(none)'));
      log('canvas.buf = ' + (cv ? cv.width + 'x' + cv.height : '(none)'));
      var vp = document.getElementById('viewport');
      if (vp) { var r = vp.getBoundingClientRect();
        log('viewport.rect = ' + [r.left, r.top, r.width, r.height].map(function (v) { return Math.round(v); }).join(',')); }
      log('sideTools.count = ' + document.querySelectorAll('#sideTools').length);
      log('sideBody.parent = ' + (document.getElementById('sideBody') ?
          document.getElementById('sideBody').parentElement.className : '?'));
      log('legend.rect = ' + (function () { var e = document.getElementById('legend');
          if (!e) return '(none)'; var r = e.getBoundingClientRect();
          return [r.left, r.top, r.width, r.height].map(function (v) { return Math.round(v); }).join(','); })());
      log('vpSpeed.tag = ' + (function () { var e = document.getElementById('sbSpeed');
          return e ? e.tagName + ' value=' + e.value : '(none)'; })());
      log('mode = ' + (window.FDAD && FDAD.tactical ? FDAD.tactical.opts.mode : '?') +
          ' range=' + (window.FDAD && FDAD.tactical ? FDAD.tactical.opts.range : '?') +
          ' mapSource=' + (window.FDAD && FDAD.tactical ? FDAD.tactical.opts.mapSource : '?'));

      if (!cv || !cv.width) { flush(); return; }
      var ctx = cv.getContext('2d');
      var W = cv.width, H = cv.height;
      var d;
      try { d = ctx.getImageData(0, 0, W, H).data; } catch (e) { log('getImageData FAILED: ' + e); flush(); return; }

      // ---- 直方图（8 阶量化） ----
      var hist = {}, i, n = 0;
      var step = Math.max(1, Math.floor(Math.min(W, H) / 260));
      for (var y = 0; y < H; y += step) {
        for (var x = 0; x < W; x += step) {
          i = (y * W + x) * 4;
          var k = (d[i] >> 5) + ',' + (d[i + 1] >> 5) + ',' + (d[i + 2] >> 5);
          hist[k] = (hist[k] || 0) + 1; n++;
        }
      }
      var arr = Object.keys(hist).map(function (k) { return [k, hist[k]]; });
      arr.sort(function (a, b) { return b[1] - a[1]; });
      log('--- canvas histogram TOP10 (quant 32) ---');
      for (var q = 0; q < Math.min(10, arr.length); q++) {
        var p = arr[q][0].split(',');
        log('  rgb(' + (p[0] * 32) + ',' + (p[1] * 32) + ',' + (p[2] * 32) + ')  ' +
            (arr[q][1] * 100 / n).toFixed(2) + '%');
      }

      // ---- RLE scanlines: authoritative canvas content ----
      function rleRow(y) {
        var out = [], cur = null, n = 0, sx = 0;
        for (var x = 0; x < W; x++) {
          i = (y * W + x) * 4;
          var c = d[i] + ',' + d[i + 1] + ',' + d[i + 2];
          if (cur === null) { cur = c; n = 1; sx = 0; }
          else if (c === cur) n++;
          else { out.push([sx, x - 1, n, cur]); cur = c; n = 1; sx = x; }
        }
        out.push([sx, W - 1, n, cur]);
        return out;
      }
      log('--- RLE row y=' + Math.floor(H / 2) + ' (runs >=8px) ---');
      rleRow(Math.floor(H / 2)).forEach(function (r) {
        if (r[2] >= 8) log('  x=' + r[0] + '..' + r[1] + ' len=' + r[2] + ' rgb(' + r[3] + ')');
      });
      var rrow = rleRow(Math.floor(H / 2));
      log('  total runs = ' + rrow.length);
      log('--- PROBE canvas px ---');
      var pxs = [['TLc', 3, 3], ['Tc', W >> 1, 3], ['TRc', W - 4, 3],
                 ['Lc', 3, H >> 1], ['Cc', W >> 1, H >> 1], ['Rc', W - 4, H >> 1],
                 ['BLc', 3, H - 4], ['Bc', W >> 1, H - 4], ['BRc', W - 4, H - 4],
                 ['x1', Math.floor(W * 0.10), H >> 1], ['x2', Math.floor(W * 0.25), H >> 1],
                 ['x3', Math.floor(W * 0.40), H >> 1], ['x4', Math.floor(W * 0.60), H >> 1],
                 ['x5', Math.floor(W * 0.75), H >> 1], ['x6', Math.floor(W * 0.90), H >> 1]];
      pxs.forEach(function (p) {
        var k = (p[2] * W + p[1]) * 4;
        log('  ' + p[0] + ' (' + p[1] + ',' + p[2] + ') rgb(' + d[k] + ',' + d[k + 1] + ',' + d[k + 2] + ')');
      });
      log('--- geometry ---');
      log('  W/2=' + (W / 2) + ' H/2=' + (H / 2));
      if (window.FDAD && FDAD.tactical) {
        log('  frameR=' + (FDAD.tactical._frameR ? FDAD.tactical._frameR().toFixed(1) : '?') +
            ' scalePPI=' + (FDAD.tactical._scalePPI ? FDAD.tactical._scalePPI().toFixed(6) : '?') +
            ' radarRange=' + (FDAD.tactical._radarRange ? FDAD.tactical._radarRange() : '?'));
        log('  showRings=' + FDAD.tactical.opts.showRings + ' showGrid=' + FDAD.tactical.opts.showGrid +
            ' showSweep=' + FDAD.tactical.opts.showSweep + ' showTiles=' + FDAD.tactical.opts.showTiles +
            ' showAlarmArea=' + FDAD.tactical.opts.showAlarmArea);
        log('  devices: radars=' + ((FDAD.tactical.devices.radars || []).length) +
            ' cams=' + ((FDAD.tactical.devices.cameras || []).length) +
            ' areas=' + ((FDAD.tactical.devices.alarmAreas || []).length));
      }
      log('  document.hidden=' + document.hidden + ' visibility=' + document.visibilityState);
      log('  theme=' + document.documentElement.getAttribute('data-theme'));
    } catch (e) {
      log('EXCEPTION: ' + e + '\n' + (e && e.stack ? e.stack : ''));
    }
    flush();
  }
  window.addEventListener('load', function () { setTimeout(run, 3200); });
  setTimeout(function () { if (!document.getElementById('__diag')) { run(); } }, 9000);
})();
</script>
"""


def build_probe(src_rel, probe_rel):
    src = os.path.join(ROOT, src_rel.replace("/", os.sep))
    with open(src, "r", encoding="utf-8") as f:
        html = f.read()
    html = html.replace("</body>", PROBE + "\n</body>")
    dst = os.path.join(ROOT, probe_rel.replace("/", os.sep))
    with open(dst, "w", encoding="utf-8") as f:
        f.write(html)
    return dst


def main():
    a = sys.argv[1:]
    if len(a) < 2:
        print(__doc__)
        return
    src_rel, out_rel = a[0], a[1]
    query = a[2] if len(a) > 2 else ""
    w = int(a[3]) if len(a) > 3 else 1600
    h = int(a[4]) if len(a) > 4 else 900
    budget = int(a[5]) if len(a) > 5 else 11000

    probe_rel = os.path.join(os.path.dirname(src_rel), "_domprobe.html")
    probe_abs = build_probe(src_rel, probe_rel)
    url = "file:///" + urllib.parse.quote(probe_abs.replace("\\", "/"))
    if query:
        url += query
    os.makedirs(PROFILE, exist_ok=True)
    cmd = [
        CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars",
        "--no-first-run", "--no-default-browser-check", "--disable-extensions",
        "--allow-file-access-from-files", "--force-device-scale-factor=1",
        "--user-data-dir=" + PROFILE,
        "--window-size=%d,%d" % (w, h),
        "--virtual-time-budget=%d" % budget,
        "--dump-dom", url,
    ]
    p = subprocess.run(cmd, capture_output=True, timeout=240)
    dom = (p.stdout or b"").decode("utf-8", "replace")
    m = re.search(r'<pre id="__diag">(.*?)</pre>', dom, re.S)
    if m:
        txt = m.group(1).strip()
    else:
        txt = "[no diag captured; dom chars=%d]\n%s" % (len(dom), dom[:1500])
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
