# -*- coding: utf-8 -*-
"""时间差分成像：两次绘制（间隔引擎时间）的差异图直接铺满页面输出截图。
虚线会随引擎时间移动 → 差分图里除了扫描带/目标外，会露出虚线新旧两道位置，
从而拿到虚线的精确画布坐标。

用法：python tools/dash_timelapse.py <输出png> [query] [budget] [间隔ms] [hideJS]
"""
import os
import subprocess
import sys
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHROME = r"C:\Users\lfan0\AppData\Local\Google\Chrome\Application\chrome.exe"


def main():
    out_rel = sys.argv[1] if len(sys.argv) > 1 else ".cache/tl.png"
    query = sys.argv[2] if len(sys.argv) > 2 else "?autologin=1&view=PPI"
    budget = int(sys.argv[3]) if len(sys.argv) > 3 else 12000
    gap = int(sys.argv[4]) if len(sys.argv) > 4 else 400
    hide_js = sys.argv[5] if len(sys.argv) > 5 else ""

    inject = """
<script>
window.addEventListener('load', function () {
  setTimeout(function () {
    try {
      var T = window.FDAD.tactical;
      var cv = document.getElementById('tactical'), ctx = cv.getContext('2d');
      var W = cv.width, H = cv.height;
__HIDE__
      T.draw();
      var A = ctx.getImageData(0, 0, W, H).data;
      setTimeout(function () {
        try {
          T.draw();
          var B = ctx.getImageData(0, 0, W, H).data;
          var out = document.createElement('canvas');
          out.width = W; out.height = H;
          var g = out.getContext('2d');
          var im = g.createImageData(W, H);
          var n = 0;
          for (var i = 0; i < A.length; i += 4) {
            var d = (Math.abs(A[i]-B[i]) + Math.abs(A[i+1]-B[i+1]) + Math.abs(A[i+2]-B[i+2])) > 6;
            if (d) { n++; im.data[i] = im.data[i+1] = im.data[i+2] = 255; }
            im.data[i+3] = 255;
          }
          g.putImageData(im, 0, 0);
          out.style.cssText = 'position:fixed;left:0;top:0;z-index:99999';
          document.body.appendChild(out);
          var pre = document.createElement('pre');
          pre.id = '__diag';
          pre.textContent = 'DIFFN=' + n + ' sweep=' + (((T.sweepAnim % 360) + 360) % 360).toFixed(1);
          pre.style.cssText = 'position:fixed;left:8px;bottom:8px;color:#0f0;z-index:100000;margin:0';
          document.body.appendChild(pre);
        } catch (e) {
          var p2 = document.createElement('pre'); p2.textContent = 'FAIL2 ' + e;
          document.body.appendChild(p2);
        }
      }, __GAP__);
    } catch (e) {
      var p1 = document.createElement('pre'); p1.textContent = 'FAIL1 ' + e;
      document.body.appendChild(p1);
    }
  }, 5000);
});
</script>
""".replace("__GAP__", str(gap)).replace("__HIDE__", hide_js)

    idx = io_open_index()
    path = os.path.join(ROOT, "static", "_tl.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(idx.replace("</body>", inject + "</body>"))
    url = "file:///" + urllib.parse.quote(path.replace("\\", "/")) + query
    out_abs = os.path.join(ROOT, out_rel.replace("/", os.sep))
    os.makedirs(os.path.dirname(out_abs), exist_ok=True)
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars",
                    "--no-first-run", "--no-default-browser-check",
                    "--allow-file-access-from-files", "--force-device-scale-factor=1",
                    "--user-data-dir=" + os.path.join(ROOT, ".cache", "cp-probe"),
                    "--window-size=1600,900",
                    "--virtual-time-budget=%d" % (budget + gap),
                    "--screenshot=" + out_abs, url], capture_output=True, timeout=180)
    try:
        os.remove(path)
    except OSError:
        pass
    print(("[OK] " if os.path.exists(out_abs) else "[FAIL] ") + out_rel)


def io_open_index():
    import io
    with io.open(os.path.join(ROOT, "static", "index.html"), encoding="utf-8") as f:
        return f.read()


if __name__ == "__main__":
    main()
