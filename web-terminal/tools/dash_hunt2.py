# -*- coding: utf-8 -*-
"""差分成像探针：隐藏某一图元层后重绘，把画布差异输出成 PNG（白=被移除的像素）。
哪一层的差分图里出现那条虚线，虚线就画在哪一层。

用法：python tools/dash_hunt2.py <输出png> [query] [budget]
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
      var W = cv.width, H = cv.height;
      function snap() { return ctx.getImageData(0, 0, W, H).data; }
      function drawDiff(a, b) {           // 白 = 两帧不同的像素
        var out = ctx.createImageData(W, H);
        for (var i = 0; i < a.length; i += 4) {
          var d = (Math.abs(a[i]-b[i]) + Math.abs(a[i+1]-b[i+1]) + Math.abs(a[i+2]-b[i+2])) > 6 ? 255 : 0;
          out.data[i] = out.data[i+1] = out.data[i+2] = d;
          out.data[i+3] = 255;
        }
        return out;
      }
      var img0 = ctx.createImageData(W, H);   // 汇总图：黑色画布，白=差异
      var g0 = img0.data;
      function accDiff(a, b, tag, report) {
        var n = 0;
        for (var i = 0; i < a.length; i += 4) {
          var d = (Math.abs(a[i]-b[i]) + Math.abs(a[i+1]-b[i+1]) + Math.abs(a[i+2]-b[i+2])) > 6;
          if (d) { n++; g0[i] = g0[i+1] = g0[i+2] = 255; }
          g0[i+3] = 255;
        }
        report.push(tag + ': n=' + n);
      }
      var rep = [];
      var save = {};
      var layers = {
        alarm: function () { T.devices.alarmAreas = []; },
        rings: function () { save.rings = T._drawRings; T._drawRings = function(){}; },
        azim:  function () { save.azim = T._drawAzimuth; T._drawAzimuth = function(){}; },
        sweep: function () { save.sweep = T._drawSweep; T._drawSweep = function(){}; },
        radars:function () { save.radars = T._drawRadars; T._drawRadars = function(){}; },
        cams:  function () { save.cams = T._drawCameras; T._drawCameras = function(){}; },
        specs: function () { save.specs = T._drawSpectrums; T._drawSpectrums = function(){}; },
        tracks:function () { var b = T.tracks; T.tracks = new Map(); save.tracks = function(){ T.tracks = b; }; },
        pins:  function () { save.pins = T._drawPins; T._drawPins = function(){}; }
      };
      var restoreDefs = {
        alarm: function () { T.devices.alarmAreas = App.devices.regions[0].alarmAreas || []; },
        rings: function () { T._drawRings = save.rings; },
        azim:  function () { T._drawAzimuth = save.azim; },
        sweep: function () { T._drawSweep = save.sweep; },
        radars:function () { T._drawRadars = save.radars; },
        cams:  function () { T._drawCameras = save.cams; },
        specs: function () { T._drawSpectrums = save.specs; },
        tracks:function () { save.tracks(); },
        pins:  function () { T._drawPins = save.pins; }
      };
      T.draw();
      var base = snap();
      for (var k in layers) {
        layers[k]();
        T.draw();
        accDiff(base, snap(), k, rep);
        restoreDefs[k]();
        T.draw();
      }
      // 把汇总差异图放大 2 倍输出（便于看清细虚线）
      var out = document.createElement('canvas');
      out.width = W; out.height = H;
      out.getContext('2d').putImageData(img0, 0, 0);
      // 缩到 1/1.6 以控制 base64 大小
      var small = document.createElement('canvas');
      small.width = Math.round(W / 1.6); small.height = Math.round(H / 1.6);
      var sg = small.getContext('2d');
      sg.drawImage(out, 0, 0, small.width, small.height);
      rep.push('IMG:' + small.toDataURL('image/png'));
      flush(rep.join('\n'));
    } catch (e) { flush('EXCEPTION ' + e + '\n' + (e.stack || '')); }
  }
  window.addEventListener('load', function () { setTimeout(run, 3600); });
  setTimeout(function () { if (!document.getElementById('__diag')) run(); }, 9000);
})();
</script>
"""


def main():
    out_rel = sys.argv[1] if len(sys.argv) > 1 else ".cache/dash_diff.png"
    query = sys.argv[2] if len(sys.argv) > 2 else "?autologin=1&view=PPI"
    budget = int(sys.argv[3]) if len(sys.argv) > 3 else 9000
    src = os.path.join(ROOT, "static", "index.html")
    with open(src, "r", encoding="utf-8") as f:
        html = f.read()
    probe_abs = os.path.join(ROOT, "static", "_dash_hunt2.html")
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
    if not m:
        print("[FAIL] no diag; dom=%d" % len(dom))
        sys.exit(2)
    txt = m.group(1).strip()
    txt = (txt.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")
              .replace("&quot;", '"').replace("&#39;", "'"))
    lines = txt.split("\n")
    b64 = None
    report = []
    for ln in lines:
        if ln.startswith("IMG:"):
            b64 = ln[4:]
        else:
            report.append(ln)
    print("\n".join(report))
    if b64:
        out_abs = os.path.join(ROOT, out_rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(out_abs), exist_ok=True)
        with open(out_abs, "wb") as f:
            f.write(base64.b64decode(b64))
        print("[OK] " + out_rel)
    try:
        os.remove(probe_abs)
    except OSError:
        pass


if __name__ == "__main__":
    main()
