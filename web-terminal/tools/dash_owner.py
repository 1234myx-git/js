# -*- coding: utf-8 -*-
"""虚线归属裁决：在冻结动画的 GEO 视图下，
1) 基准绘制 → 沿每个方位角径向行走采样，找「暗蓝指纹 + 交替间隙」的虚线方位；
2) 逐层隐藏并重绘 → 该方位的指纹命中是否消失。
诊断行输出到 <pre id="__diag">，经 --dump-dom 以文本取回。

用法：python tools/dash_owner.py <输出txt> [query] [budget]
"""
import os
import subprocess
import sys
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHROME = r"C:\Users\lfan0\AppData\Local\Google\Chrome\Application\chrome.exe"

INJECT = """
<script>
window.addEventListener('load', function () {
  setTimeout(function () {
    try {
      var T = window.FDAD.tactical;
      var cv = document.getElementById('tactical'), ctx = cv.getContext('2d');
      var W = cv.width, H = cv.height;
      var rd0 = T.devices.radars.find(function (r) { return r.source === 'config'; }) || T.devices.radars[0];
      var c0 = rd0.coord;
      T.opts.center = { lat: c0.lat + 10 / 111.32, lon: c0.lon };
      T.opts.range = 8000;
      T._sweepOn = function () { return false; };   // 冻结扫描相位
      // sweep 保留显示：验证虚线方位是否 = 扫描尾缘（sweepAnim%360 - span*180/π）
      T.draw();
      var MK = document.createElement('pre');
      MK.id = '__diag';
      MK.style.cssText = 'position:fixed;left:8px;top:8px;color:#0f0;z-index:100000;margin:0;font-size:18px;white-space:pre-wrap;width:1200px';
      MK.textContent = 'MARK drawn';
      document.body.appendChild(MK);   // 进度标记：回调已执行到绘制完成
      var ctr = T._radarCenter(T._panPx || { x: 0, y: 0 });
      var sc = cv.width / T.W;                       // 设备像素 / CSS 像素
      var cx = ctr[0] * sc, cy = ctr[1] * sc;
      var pre0 = document.createElement('pre');
      pre0.id = '__diag0';
      pre0.style.cssText = 'position:fixed;left:8px;top:200px;color:#0f0;z-index:100000;margin:0;font-size:18px';
      pre0.textContent = 'GEO cv=' + cv.width + 'x' + cv.height + ' css=' + T.W + 'x' + T.H +
        ' sc=' + sc.toFixed(2) + ' c=' + (cx | 0) + ',' + (cy | 0);
      document.body.appendChild(pre0);

      // 暗蓝指纹（虚线采样 rgb(22-32,36-64,50-87)；排除扫描扇区覆盖背景色 g≈73,b≈90）
      function isDim(d, i) {
        var r = d[i], g = d[i + 1], b = d[i + 2];
        return r >= 12 && r <= 48 && g >= 28 && g <= 66 && b >= 42 && b <= 92 &&
               b > r + 14 && g > r + 6;
      }
      var RMAX = 650;
      // 每方位径向行走（0.5° 步进 → 720 方位）
      var NA = 720;
      var D0 = ctx.getImageData(0, 0, W, H).data;
      // 单方位径向行走
      function radialOne(data, aa) {
        var ang = aa * 0.5 * Math.PI / 180;
        var sa = Math.sin(ang), ca = -Math.cos(ang);   // 上=0° 顺时针
        var arr = [];
        for (var r = 30; r <= RMAX; r++) {
          var x = (cx + sa * r) | 0, y = (cy + ca * r) | 0;
          if (x < 0 || x >= W || y < 0 || y >= H) break;
          if (isDim(data, (y * W + x) * 4)) arr.push(r);
        }
        return arr;
      }
      // 全方位径向行走
      function radialHits(data) {
        var hits = new Array(NA);
        for (var a = 0; a < NA; a++) hits[a] = radialOne(data, a);
        return hits;
      }
      // 虚线判定：命中数 10..300 且（在命中序列里）平均间隙比例 0.2..0.9
      function dashedScore(h) {
        var n = h.length;
        if (n < 10 || n > 300) return 0;
        var span = h[n - 1] - h[0];
        if (span < 60) return 0;
        var gaps = 0;
        for (var i = 1; i < n; i++) { var gp = h[i] - h[i - 1]; if (gp >= 3) gaps += gp; }
        var gr = gaps / span;
        if (gr < 0.2 || gr > 0.9) return 0;
        return n * (1 - Math.abs(gr - 0.5) * 2);
      }
      var H0 = radialHits(D0);
      var cand = [];
      for (var a = 0; a < NA; a++) {
        var s = dashedScore(H0[a]);
        if (s > 0) cand.push([s, a]);
      }
      cand.sort(function (x, y) { return y[0] - x[0]; });
      cand = cand.slice(0, 6);
      // 原始命中 Top 方位（诊断：即便不满足虚线判据也输出）
      var raw = [];
      for (var a2 = 0; a2 < NA; a2++) { if (H0[a2].length >= 6) raw.push([H0[a2].length, a2]); }
      raw.sort(function (x, y) { return y[0] - x[0]; });
      var topStr = raw.slice(0, 8).map(function (p) {
        var h = H0[p[1]];
        return (p[1] * 0.5).toFixed(0) + ':' + p[0] + '@' + h[0] + '-' + h[h.length - 1];
      }).join(' ');
      // 相邻方位合并去重（保留最高分方位）
      var picked = [];
      for (var ci = 0; ci < cand.length; ci++) {
        var aa = cand[ci][1], ok = true;
        for (var pi = 0; pi < picked.length; pi++) {
          var dd = Math.abs(aa - picked[pi]); dd = Math.min(dd, 720 - dd);
          if (dd < 8) { ok = false; break; }
        }
        if (ok) picked.push(aa);
      }

      // 分片异步：每隐藏一层 → 重绘 → 取图 → 候选方位单方位扫描 → 恢复
      var LAYERS = ['alarm', 'rings', 'azim', 'sweep', 'radars', 'cams', 'specs', 'pins', 'tracks'];
      var ORIG = {};
      var results = {};   // layer -> [baseCount, keep1, keep2, ...]
      var mk = document.getElementById('__diag');
      var parts = ['NDC=' + picked.length, 'TOP ' + topStr,
        'PHASE=' + (T.sweepAnim % 360).toFixed(1) +
        ' PRED_TAIL=' + ((T.sweepAnim % 360) - 0.46 * 180 / Math.PI + 360).toFixed(1) +
        ' PRED_HEAD=' + (T.sweepAnim % 360).toFixed(1)];
      // 颜色采样诊断：3 个方位 × 固定半径处的实际 RGB
      [0, 45, 270].forEach(function (deg) {
        var ang = deg * Math.PI / 180;
        var sa = Math.sin(ang), ca = -Math.cos(ang);
        var smp = [];
        for (var r = 60; r <= 560; r += 50) {
          var x = (cx + sa * r) | 0, y = (cy + ca * r) | 0;
          if (x < 0 || x >= W || y < 0 || y >= H) { smp.push('OOB'); continue; }
          var i4 = (y * W + x) * 4;
          smp.push(D0[i4] + ',' + D0[i4 + 1] + ',' + D0[i4 + 2]);
        }
        parts.push('SMP' + deg + ' ' + smp.join(' / '));
      });
      picked.slice(0, 4).forEach(function (aa, k) {
        var h = H0[aa];
        parts.push('C' + k + '@' + (aa * 0.5).toFixed(1) + 'deg#' + h.length +
                   ' r' + h[0] + '-' + h[h.length - 1]);
      });

      var li = 0;
      function stepLayer() {
        if (li >= LAYERS.length) { finish(); return; }
        var name = LAYERS[li];
        try {
          var keep = [];
          var D1 = null;
          if (name === 'alarm') { ORIG.alarmAreas = T.devices.alarmAreas; T.devices.alarmAreas = []; }
          else if (name === 'tracks') { ORIG.tracks = T.tracks; T.tracks = new Map(); }
          else { ORIG[name] = T['_draw' + CAP[name]]; T['_draw' + CAP[name]] = function () {}; }
          T.draw();
          D1 = ctx.getImageData(0, 0, W, H).data;
          picked.forEach(function (aa) {
            keep.push(radialOne(D1, aa).length);
          });
          if (name === 'alarm') { T.devices.alarmAreas = ORIG.alarmAreas; }
          else if (name === 'tracks') { T.tracks = ORIG.tracks; }
          else { T['_draw' + CAP[name]] = ORIG[name]; }
          results[name] = keep;
          li++;
          mk.textContent = 'MARK ' + name;
          setTimeout(stepLayer, 30);
        } catch (e2) {
          parts.push('ERR ' + name + ' ' + e2);
          finish();
        }
      }
      var CAP = { rings: 'Rings', azim: 'Azimuth', sweep: 'Sweep', radars: 'Radars',
                  cams: 'Cameras', specs: 'Spectrums', pins: 'Pins' };
      function finish() {
        picked.forEach(function (aa, k) {
          var base = H0[aa].length;
          LAYERS.forEach(function (name) {
            if (results[name]) {
              parts.push('C' + k + ' ' + name + '=' + ((results[name][k] / base) * 100 | 0) + '%(' + results[name][k] + ')');
            }
          });
        });
        var pre = document.createElement('pre');
        pre.id = '__diag2';
        pre.style.cssText = 'position:fixed;left:8px;top:400px;color:#0f0;z-index:100000;margin:0;font-size:18px;white-space:pre-wrap;width:1200px';
        pre.textContent = parts.join(' | ');
        document.body.appendChild(pre);
      }
      setTimeout(stepLayer, 30);
    } catch (e) {
      var p1 = document.createElement('pre');
      p1.style.cssText = 'position:fixed;left:8px;top:8px;color:#f55;z-index:100000;margin:0;font-size:20px';
      p1.textContent = 'FAIL ' + e;
      document.body.appendChild(p1);
    }
  }, 5000);
});
</script>
"""


def main():
    out_rel = sys.argv[1]
    query = sys.argv[2] if len(sys.argv) > 2 else "?autologin=1&view=GEO"
    budget = int(sys.argv[3]) if len(sys.argv) > 3 else 12000

    idx_path = os.path.join(ROOT, "static", "index.html")
    with open(idx_path, "r", encoding="utf-8") as f:
        idx = f.read()
    path = os.path.join(ROOT, "static", "_downer.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(idx.replace("</body>", INJECT + "</body>"))
    url = "file:///" + urllib.parse.quote(path.replace("\\", "/")) + query
    out_abs = os.path.join(ROOT, out_rel.replace("/", os.sep))
    os.makedirs(os.path.dirname(out_abs), exist_ok=True)
    r = subprocess.run([CHROME, "--headless=new", "--disable-gpu",
                        "--no-first-run", "--no-default-browser-check",
                        "--allow-file-access-from-files",
                        "--force-device-scale-factor=1",
                        "--user-data-dir=" + os.path.join(ROOT, ".cache", "cp-probe"),
                        "--window-size=1600,900",
                        "--virtual-time-budget=%d" % budget,
                        "--dump-dom", url], capture_output=True, timeout=300)
    dom = r.stdout.decode("utf-8", "replace")
    lines = []
    for mark in ('id="__diag0"', 'id="__diag2"', 'id="__diag"'):
        i = dom.find(mark)
        if i >= 0:
            j0 = dom.find(">", i) + 1
            j1 = dom.find("</pre>", j0)
            lines.append(dom[j0:j1])
    line = "\n".join(lines) if lines else "(no diag)"
    if "(no __diag)" in line or "FAIL" in line:
        dbg = os.path.join(ROOT, ".cache", "dash_owner_dom.html")
        with open(dbg, "w", encoding="utf-8") as f:
            f.write(dom[-20000:])
    with open(out_abs, "w", encoding="utf-8") as f:
        f.write(line.replace(" | ", "\n") + "\n")
    try:
        os.remove(path)
    except OSError:
        pass
    print("[DONE] " + out_rel)


if __name__ == "__main__":
    main()
