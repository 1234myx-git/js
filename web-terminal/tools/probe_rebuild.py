# -*- coding: utf-8 -*-
"""验证警区详情卡 DOM 是否被高频重建（会导致真实鼠标点击被吞）。

用法：
    python tools/probe_rebuild.py [输出txt] [虚拟时间ms]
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
  function flush() {
    var pre = document.getElementById('__diag');
    if (!pre) { pre = document.createElement('pre'); pre.id = '__diag'; document.body.appendChild(pre); }
    pre.textContent = '@@DIAG@@\n' + OUT.join('\n') + '\n@@END@@';
  }
  function tick(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }
  async function run() {
    try {
      var App = window.FDAD;
      var navBtn = document.querySelector('#tbNav .nav-btn[data-panel="alarmArea"]');
      if (navBtn) navBtn.click();
      await tick(400);
      var rows = document.querySelectorAll('#aaTbody tr[data-aid]');
      if (rows.length) { rows[0].click(); await tick(250); }
      var b0 = document.querySelector('#aaDetail [data-act=toggle]');
      if (!b0) { OUT.push('no toggle button'); flush(); return; }
      var changes = 0, samples = 0, disconnected = 0;
      var cur = b0;
      var t0 = Date.now();
      while (Date.now() - t0 < 2600) {
        await tick(40);
        samples++;
        var b = document.querySelector('#aaDetail [data-act=toggle]');
        if (b !== cur) { changes++; cur = b; }
        if (b && !b.isConnected) disconnected++;
      }
      OUT.push('samples=' + samples + ' buttonIdentityChanges=' + changes +
               ' sawDisconnectedNode=' + (disconnected > 0));
      // 同样观测列表行
      var r0 = document.querySelector('#aaTbody tr[data-aid]');
      cur = r0; var rchanges = 0;
      t0 = Date.now();
      while (Date.now() - t0 < 2600) {
        await tick(40);
        var r = document.querySelector('#aaTbody tr[data-aid]');
        if (r !== cur) { rchanges++; cur = r; }
      }
      OUT.push('listRowIdentityChanges=' + rchanges);
      // 观测 frame 频率
      var f0 = App.frame ? App.frame.frameNum : 0;
      await tick(1500);
      var f1 = App.frame ? App.frame.frameNum : 0;
      OUT.push('frames in 1.5s=' + (f1 - f0));
    } catch (e) { OUT.push('EXCEPTION ' + e); }
    flush();
  }
  window.addEventListener('load', function () { setTimeout(run, 3200); });
  setTimeout(function () { if (!document.getElementById('__diag')) { run(); } }, 11000);
})();
</script>
"""


def main():
    a = sys.argv[1:]
    out_rel = a[0] if a else ".cache/probe_rebuild.txt"
    budget = int(a[1]) if len(a) > 1 else 22000

    src = os.path.join(ROOT, "static", "index.html")
    with open(src, "r", encoding="utf-8") as f:
        html = f.read()
    probe_abs = os.path.join(ROOT, "static", "_probe_rebuild.html")
    with open(probe_abs, "w", encoding="utf-8") as f:
        f.write(html.replace("</body>", PROBE + "\n</body>"))

    url = "file:///" + urllib.parse.quote(probe_abs.replace("\\", "/"))
    url += "?autologin=1&view=PPI&panel=alarmArea"
    profile = os.path.join(ROOT, ".cache", "cp-probe")
    os.makedirs(profile, exist_ok=True)
    cmd = [CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars",
           "--no-first-run", "--no-default-browser-check", "--disable-extensions",
           "--allow-file-access-from-files", "--force-device-scale-factor=1",
           "--user-data-dir=" + profile, "--window-size=1600,900",
           "--virtual-time-budget=%d" % budget, "--dump-dom", url]
    p = subprocess.run(cmd, capture_output=True, timeout=300)
    dom = (p.stdout or b"").decode("utf-8", "replace")
    m = re.search(r'<pre id="__diag">(.*?)</pre>', dom, re.S)
    txt = m.group(1).strip() if m else "[no diag]"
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
