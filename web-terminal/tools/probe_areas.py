# -*- coding: utf-8 -*-
"""警区停用链路探针：在真实页面内模拟"停用/启用"点击并回读状态。

用法：
    python tools/probe_areas.py [输出txt] [宽] [高] [查询串] [虚拟时间ms]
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
  function tick(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }
  function allAreas() {
    var o = [];
    (window.FDAD.devices.regions || []).forEach(function (r) { (r.alarmAreas || []).forEach(function (a) { o.push(a); }); });
    return o;
  }
  function find(id) { return allAreas().filter(function (a) { return a.id === id; })[0]; }
  async function run() {
    try {
      var App = window.FDAD;
      log('loggedIn=' + App.loggedIn + ' offline=' + (window.API && API.offline));
      var navBtn = document.querySelector('#tbNav .nav-btn[data-panel="alarmArea"]');
      if (navBtn) navBtn.click();
      await tick(400);
      var rows = document.querySelectorAll('#aaTbody tr[data-aid]');
      log('area rows=' + rows.length);
      if (!rows.length) { flush(); return; }
      var aid = rows[0].dataset.aid;
      log('first area id=' + aid);
      rows[0].click();
      await tick(250);
      var a0 = find(aid);
      var badge0 = document.querySelector('#aaTbody tr[data-aid="' + aid + '"] .pill');
      log('BEFORE enable=' + (a0 ? a0.enable : '(gone)'));
      log('BEFORE badge=' + (badge0 ? badge0.textContent : '(none)'));
      var btn = document.querySelector('#aaDetail [data-act=toggle]');
      log('BEFORE toggle text=' + (btn ? btn.textContent : '(none)'));
      var T = App.tactical;
      log('BEFORE tactical areas=' + JSON.stringify((T.devices.alarmAreas || []).map(function (x) { return [x.name, x.enable]; })));
      if (!btn) { log('!! toggle button not found in #aaDetail'); flush(); return; }
      // 记录点击后的 API/控制台
      btn.click();
      await tick(700);
      var a1 = find(aid);
      var badge1 = document.querySelector('#aaTbody tr[data-aid="' + aid + '"] .pill');
      log('AFTER-1 enable=' + (a1 ? a1.enable : '(gone)'));
      log('AFTER-1 badge=' + (badge1 ? badge1.textContent : '(none)'));
      var btn1 = document.querySelector('#aaDetail [data-act=toggle]');
      log('AFTER-1 toggle text=' + (btn1 ? btn1.textContent : '(none)'));
      log('AFTER-1 tactical areas=' + JSON.stringify((T.devices.alarmAreas || []).map(function (x) { return [x.name, x.enable]; })));
      log('AFTER-1 detail 状态=' + (function () {
        var dd = document.querySelectorAll('#aaDetail .kv dd'); return dd.length ? dd[dd.length - 3].textContent : '?';
      })());
      if (btn1) {
        btn1.click();
        await tick(700);
        var a2 = find(aid);
        var btn2 = document.querySelector('#aaDetail [data-act=toggle]');
        log('AFTER-2 enable=' + (a2 ? a2.enable : '(gone)'));
        log('AFTER-2 toggle text=' + (btn2 ? btn2.textContent : '(none)'));
        log('AFTER-2 tactical areas=' + JSON.stringify((T.devices.alarmAreas || []).map(function (x) { return [x.name, x.enable]; })));
      }
      // 直接验证 API 通道
      try {
        var r = await window.API.mutate({ op: 'update', kind: 'alarmArea', regionId: (App.devices.regions[0] || {}).id, itemId: aid, item: { enable: false } });
        log('API.mutate ok=' + (r && r.ok) + ' regions=' + ((r && r.regions) ? r.regions.length : 'n/a'));
        var cur = (r && r.regions) ? r.regions[0].alarmAreas.filter(function (a) { return a.id === aid; })[0] : null;
        log('API.mutate returned enable=' + (cur ? cur.enable : '?'));
      } catch (e) { log('API.mutate EXCEPTION ' + e); }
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
    out_rel = a[0] if a else ".cache/probe_areas.txt"
    w = int(a[1]) if len(a) > 1 else 1600
    h = int(a[2]) if len(a) > 2 else 900
    query = a[3] if len(a) > 3 else "?autologin=1&view=PPI&panel=alarmArea"
    budget = int(a[4]) if len(a) > 4 else 20000

    src = os.path.join(ROOT, "static", "index.html")
    with open(src, "r", encoding="utf-8") as f:
        html = f.read()
    probe_abs = os.path.join(ROOT, "static", "_probe_areas.html")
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
