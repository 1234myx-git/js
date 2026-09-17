# -*- coding: utf-8 -*-
"""拖动同步测试：PPI/GEO 两种模式各平移 (120,70)px，把平移后的画面
按位移回移与平移前逐像素比对。任一图层未同步移动都会产生残影差分。
固定角落件（左下比例尺、左上指北针、右下缩放比例）不随拖动移动，排除其区域。
结果以文本取回（本环境无法目视读图）。

用法：python tools/pan_sync_test.py <输出txt> [budget]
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
    function report(s) {
      var pre = document.createElement('pre');
      pre.id = '__diag';
      pre.style.cssText = 'position:fixed;left:8px;top:8px;color:#0f0;z-index:100000;margin:0;font-size:20px;white-space:pre-wrap;width:1400px';
      pre.textContent = s;
      document.body.appendChild(pre);
    }
    try {
      var T = window.FDAD.tactical;
      var cv = document.getElementById('tactical'), ctx = cv.getContext('2d');
      var W = cv.width, H = cv.height;
      // 冻结：扫描相位停推进 + 拒收新帧（A/B 之间内容恒定，只有拖动位移一个变量）
      T._sweepOn = function () { return false; };
      T.pushFrame = function () {};
      var DX = 120, DY = 70;

      function capture() { return ctx.getImageData(0, 0, W, H).data; }
      // 比较：A(x,y) 应等于 B(x+DX, y+DY)。排除四边 6px 与固定角落件区域。
      function cmp(A, B) {
        var sum = 0, n = 0, bad = 0, mx = 0, mxd = null;
        for (var y = 6; y + DY < H - 6; y += 2) {
          for (var x = 6; x + DX < W - 6; x += 2) {
            // 排除固定件：左下比例尺+坐标模式文字、左上指北针、右下缩放比例
            var fixed = (x < 300 && y > H - 90) || (x < 90 && y < 100) || (x > W - 260 && y > H - 90);
            if (fixed) continue;
            var ia = (y * W + x) * 4;
            var ib = ((y + DY) * W + (x + DX)) * 4;
            var d = Math.abs(A[ia] - B[ib]) + Math.abs(A[ia+1] - B[ib+1]) + Math.abs(A[ia+2] - B[ib+2]);
            if (d > mx) { mx = d; mxd = x + ',' + y; }
            if (d > 30) bad++;
            sum += d; n++;
          }
        }
        return { mean: sum / (n * 3), badPct: bad * 100 / n, mx: mx, mxd: mxd, n: n };
      }

      var out = [];
      // ---- PPI：像素平移 ----
      T.opts.mode = 'PPI';
      T._panPx = { x: 0, y: 0 };
      T.draw();
      var A = capture();
      T._panPx = { x: DX, y: DY };
      T.draw();
      var B = capture();
      var r1 = cmp(A, B);
      out.push('PPI mean=' + r1.mean.toFixed(3) + ' bad%=' + r1.badPct.toFixed(3) +
               ' max=' + r1.mx + '@' + r1.mxd + ' n=' + r1.n);

      // ---- GEO：地理中心平移（内容右移120px/下移70px 等价的 center 变化）----
      T.opts.mode = 'GEO';
      T._panPx = { x: 0, y: 0 };
      var rd0 = T.devices.radars.find(function (r) { return r.source === 'config'; }) || T.devices.radars[0];
      var c1 = rd0.coord;
      T.opts.center = { lat: c1.lat, lon: c1.lon };
      T.draw();
      A = capture();
      var scale = T._scalePPI();
      var mPerLat = 111320;
      var mPerLon = 111320 * Math.cos(T.opts.center.lat * Math.PI / 180);
      T.opts.center = {
        lat: c1.lat + DY / scale / mPerLat,
        lon: c1.lon - DX / scale / mPerLon
      };
      T.draw();
      B = capture();
      var r2 = cmp(A, B);
      out.push('GEO mean=' + r2.mean.toFixed(3) + ' bad%=' + r2.badPct.toFixed(3) +
               ' max=' + r2.mx + '@' + r2.mxd + ' n=' + r2.n);

      var ok = r1.mean < 1.0 && r1.badPct < 1 && r2.mean < 1.0 && r2.badPct < 1;
      out.push('VERDICT ' + (ok ? 'SYNC_OK' : 'DRIFT'));
      report(out.join(' | '));
    } catch (e) {
      report('FAIL ' + e);
    }
  }, 5000);
});
</script>
"""


def main():
    out_rel = sys.argv[1]
    budget = int(sys.argv[2]) if len(sys.argv) > 2 else 12000
    idx_path = os.path.join(ROOT, "static", "index.html")
    with open(idx_path, "r", encoding="utf-8") as f:
        idx = f.read()
    path = os.path.join(ROOT, "static", "_pansync.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(idx.replace("</body>", INJECT + "</body>"))
    url = "file:///" + urllib.parse.quote(path.replace("\\", "/")) + "?autologin=1&view=PPI"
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
    i = dom.find('id="__diag"')
    line = "(no diag)"
    if i >= 0:
        j0 = dom.find(">", i) + 1
        j1 = dom.find("</pre>", j0)
        line = dom[j0:j1]
    with open(out_abs, "w", encoding="utf-8") as f:
        f.write(line.replace(" | ", "\n") + "\n")
    if "(no diag)" in line or "FAIL" in line:
        with open(os.path.join(ROOT, ".cache", "pansync_dom.html"), "w", encoding="utf-8") as f:
            f.write(dom[-20000:])
    try:
        os.remove(path)
    except OSError:
        pass
    print("[DONE]")


if __name__ == "__main__":
    main()
