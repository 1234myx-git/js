# -*- coding: utf-8 -*-
"""截图：警区面板「停用」状态（点击停用按钮后整页截图）。

用法：
    python tools/shot_toggle.py <输出png> [虚拟时间ms]
"""
import os
import subprocess
import sys
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHROME = r"C:\Users\lfan0\AppData\Local\Google\Chrome\Application\chrome.exe"
PROFILE = os.path.join(ROOT, ".cache", "chrome-profile")

PROBE = r"""
<script>
(function () {
  function tick(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }
  async function run() {
    try {
      var nav = document.querySelector('#tbNav .nav-btn[data-panel="alarmArea"]');
      if (nav) nav.click();
      await tick(400);
      var row = document.querySelector('#aaTbody tr[data-aid]');
      if (row) row.click();
      await tick(250);
      var btn = document.querySelector('#aaDetail [data-act=toggle]');
      if (btn) btn.click();
      await tick(1200);
    } catch (e) { /* ignore */ }
  }
  window.addEventListener('load', function () { setTimeout(run, 3200); });
})();
</script>
"""


def main():
    out_rel = sys.argv[1] if len(sys.argv) > 1 else "docs/shots/_area_disabled.png"
    budget = int(sys.argv[2]) if len(sys.argv) > 2 else 12000
    src = os.path.join(ROOT, "static", "index.html")
    with open(src, "r", encoding="utf-8") as f:
        html = f.read()
    probe_abs = os.path.join(ROOT, "static", "_shot_toggle.html")
    with open(probe_abs, "w", encoding="utf-8") as f:
        f.write(html.replace("</body>", PROBE + "\n</body>"))
    url = "file:///" + urllib.parse.quote(probe_abs.replace("\\", "/")) + "?autologin=1&view=PPI"
    out_abs = os.path.join(ROOT, out_rel.replace("/", os.sep))
    os.makedirs(os.path.dirname(out_abs), exist_ok=True)
    os.makedirs(PROFILE, exist_ok=True)
    cmd = [CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars",
           "--no-first-run", "--no-default-browser-check", "--disable-extensions",
           "--allow-file-access-from-files", "--force-device-scale-factor=1",
           "--user-data-dir=" + PROFILE, "--window-size=1600,900",
           "--virtual-time-budget=%d" % budget, "--screenshot=" + out_abs, url]
    subprocess.run(cmd, capture_output=True, timeout=240)
    try:
        os.remove(probe_abs)
    except OSError:
        pass
    print(("[OK] " if os.path.exists(out_abs) else "[FAIL] ") + out_rel)


if __name__ == "__main__":
    main()
