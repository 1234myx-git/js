# -*- coding: utf-8 -*-
"""Layer-isolation probe for the tactical canvas.

Problem: in this environment the assistant cannot visually read screenshots.
Approach: drive the real page in headless Chrome, then toggle one render layer
at a time (rings / sweep / azimuth / alarm areas / devices / tracks) and report
how the canvas pixels change. That pinpoints exactly which layer paints a given
artifact (e.g. a background rectangle or an unwanted bright/dark band).

Usage:
    python tools/isolate.py <rel-path> <out-txt> [query] [w] [h] [budget]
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
  function log(s) { OUT.push(s); }
  function flush() {
    var pre = document.getElementById('__diag');
    if (!pre) { pre = document.createElement('pre'); pre.id = '__diag'; document.body.appendChild(pre); }
    pre.textContent = OUT.join('\n');
  }
  function frame() { return new Promise(function (r) { setTimeout(r, 60); }); }

  // sample a horizontal line, report RLE runs >= 20px, plus 4 probe points
  function scan(tag) {
    var cv = document.getElementById('tactical');
    var ctx = cv.getContext('2d');
    var W = cv.width, H = cv.height;
    var d = ctx.getImageData(0, 0, W, H).data;
    var y = H >> 1;
    var res = [], cur = null, n = 0, sx = 0;
    for (var x = 0; x < W; x++) {
      var i = (y * W + x) * 4;
      var c = d[i] + ',' + d[i + 1] + ',' + d[i + 2];
      if (cur === null) { cur = c; n = 1; sx = 0; }
      else if (c === cur) n++;
      else { res.push([sx, x - 1, n, cur]); cur = c; n = 1; sx = x; }
    }
    res.push([sx, W - 1, n, cur]);
    log('### ' + tag);
    var big = res.filter(function (r) { return r[2] >= 25; });
    big.forEach(function (r) { log('   x=' + r[0] + '..' + r[1] + ' len=' + r[2] + ' rgb(' + r[3] + ')'); });
    log('   runs_total=' + res.length + ' runs>=25=' + big.length);
    [[Math.floor(W * 0.05), 'x5%'], [Math.floor(W * 0.3), 'x30%'], [W >> 1, 'x50%'],
     [Math.floor(W * 0.7), 'x70%'], [Math.floor(W * 0.95), 'x95%']].forEach(function (p) {
      var i = (y * W + p[0]) * 4;
      log('   ' + p[1] + '=' + p[0] + ' rgb(' + d[i] + ',' + d[i + 1] + ',' + d[i + 2] + ')');
    });
    // vertical profile down the middle
    var vp = [];
    for (var k = 0; k <= 10; k++) {
      var yy = Math.min(H - 1, Math.floor(H * k / 10));
      var j = (yy * W + (W >> 1)) * 4;
      vp.push(Math.floor(H * k / 10) + ':' + d[j] + ',' + d[j + 1] + ',' + d[j + 2]);
    }
    log('   vprofile ' + vp.join(' | '));
    // frame edges: is there a rect border? compare edge colour vs inner
    log('   edgeL rgb(' + d[(y * W + 1) * 4] + ',' + d[(y * W + 1) * 4 + 1] + ',' + d[(y * W + 1) * 4 + 2] + ')' +
        '  edgeR rgb(' + d[(y * W + W - 2) * 4] + ',' + d[(y * W + W - 2) * 4 + 1] + ',' + d[(y * W + W - 2) * 4 + 2] + ')');
  }

  async function run() {
    try {
      var T = window.FDAD && FDAD.tactical;
      if (!T) { log('no FDAD.tactical'); flush(); return; }
      log('mode=' + T.opts.mode + ' theme=' + T.opts.theme + ' range=' + T.opts.range +
          ' mapSource=' + T.opts.mapSource + ' tileFallback=' + T.tileFallback);
      log('theme.bg=' + window.TACTICAL.THEMES[T.opts.theme].bg +
          ' theme.sweep=' + window.TACTICAL.THEMES[T.opts.theme].sweep +
          ' theme.ring=' + window.TACTICAL.THEMES[T.opts.theme].ring);
      var cv = document.getElementById('tactical');
      log('canvas=' + cv.width + 'x' + cv.height + '  centerPx=' + (cv.width / 2) + ',' + (cv.height / 2));
      log('radarRange=' + T._radarRange() + ' scalePPI=' + T._scalePPI().toFixed(6) +
          ' frameR=' + T._frameR().toFixed(1) + ' sweepR=' + (T._radarRange() * T._scalePPI()).toFixed(1));
      log('');

      var saved = Object.assign({}, T.opts);
      // ---- 先量一下"警区"投影到画布上的包围盒：这是可疑的大色块来源 ----
      log('### ALARM AREAS bounding box (canvas px)');
      log('  deviceFilter=' + T.opts.deviceFilter + ' showAlarmArea=' + T.opts.showAlarmArea);
      (T.devices.alarmAreas || []).forEach(function (aa, i) {
        if (!aa.points || aa.points.length < 3) { log('  [' + i + '] ' + aa.name + ' -> <3 pts'); return; }
        var xs = [], ys = [];
        aa.points.forEach(function (p) {
          var xy = T._areaPoint(p.lat, p.lon);
          xs.push(xy[0]); ys.push(xy[1]);
        });
        var x0 = Math.min.apply(null, xs), x1 = Math.max.apply(null, xs);
        var y0 = Math.min.apply(null, ys), y1 = Math.max.apply(null, ys);
        log('  [' + i + '] ' + aa.name + ' enable=' + aa.enable + ' color=' + aa.color +
            ' pts=' + aa.points.length +
            ' bbox=(' + x0.toFixed(0) + ',' + y0.toFixed(0) + ')-(' + x1.toFixed(0) + ',' + y1.toFixed(0) + ')' +
            ' size=' + (x1 - x0).toFixed(0) + 'x' + (y1 - y0).toFixed(0));
      });
      log('');
      var cases = [
        ['ALL ON (baseline)', {}],
        ['rings OFF', { showRings: false }],
        ['sweep OFF', { showSweep: false }],
        ['azimuth OFF', { showGrid: false }],
        ['alarmArea OFF', { showAlarmArea: false }],
        ['camera OFF', { showCamera: false }],
        ['rings+azimuth OFF', { showRings: false, showGrid: false }],
        ['rings+azimuth+sweep OFF', { showRings: false, showGrid: false, showSweep: false }],
        ['rings+azimuth+sweep+alarm OFF', { showRings: false, showGrid: false, showSweep: false, showAlarmArea: false }],
        ['showTiles OFF', { showTiles: false }],
      ];
      for (var ci = 0; ci < cases.length; ci++) {
        Object.assign(T.opts, saved);
        Object.assign(T.opts, cases[ci][1]);
        T.clearTracks();
        await frame(); await frame();
        scan(cases[ci][0]);
        log('');
      }
      Object.assign(T.opts, saved);
      // Also: draw one frame onto a scratch canvas with ONLY the bg fill
      var sc = document.createElement('canvas');
      sc.width = 40; sc.height = 40;
      var sctx = sc.getContext('2d');
      sctx.fillStyle = window.TACTICAL.THEMES[T.opts.theme].bg;
      sctx.fillRect(0, 0, 40, 40);
      var sd = sctx.getImageData(0, 0, 1, 1).data;
      log('scratch fill(bg) -> rgb(' + sd[0] + ',' + sd[1] + ',' + sd[2] + ')');
      log('canvas element style: background=' + getComputedStyle(cv).backgroundColor +
          ' opacity=' + getComputedStyle(cv).opacity + ' filter=' + getComputedStyle(cv).filter +
          ' mixBlend=' + getComputedStyle(cv).mixBlendMode);
      dumpOverlays();
    } catch (e) {
      log('EXCEPTION ' + e + '\n' + (e.stack || ''));
    }
    flush();
  }

  /** 列出所有压在态势图上的可见盒子：找出"背景方框"到底是谁画的 */
  function dumpOverlays() {
    try {
      var vp = document.getElementById('viewport');
      var vr = vp.getBoundingClientRect();
      log('');
      log('### 置于态势图之上的可见元素（面积>6000px²，按面积降序）');
      var all = document.querySelectorAll('#app *');
      var rows = [];
      for (var i = 0; i < all.length; i++) {
        var el = all[i];
        if (!el.getClientRects().length) continue;
        var r = el.getBoundingClientRect();
        if (r.width < 8 || r.height < 8) continue;
        if (r.right < vr.left || r.left > vr.right || r.bottom < vr.top || r.top > vr.bottom) continue;
        var cs = getComputedStyle(el);
        var bg = cs.backgroundColor, bd = cs.borderTopWidth + '/' + cs.borderTopColor;
        var hasBg = bg && bg !== 'rgba(0, 0, 0, 0)' && bg !== 'transparent';
        var hasBorder = parseFloat(cs.borderTopWidth) > 0;
        if (!hasBg && !hasBorder) continue;
        var area = r.width * r.height;
        if (area < 6000) continue;
        rows.push({ el: el, r: r, area: area, bg: bg, bd: bd, hasBg: hasBg,
                    br: cs.backgroundImage !== 'none' ? 'grad:' + cs.backgroundImage.slice(0, 42) : '',
                    z: cs.zIndex, pos: cs.position,
                    op: cs.backdropFilter || cs.webkitBackdropFilter || 'none' });
      }
      rows.sort(function (a, b) { return b.area - a.area; });
      rows.slice(0, 30).forEach(function (o) {
        log('  ' + o.el.tagName + (o.el.id ? '#' + o.el.id : '') +
            (o.el.className && typeof o.el.className === 'string' ? '.' + o.el.className.trim().split(/\s+/).join('.') : '') +
            '  rect=' + [o.r.left, o.r.top, o.r.width, o.r.height].map(function (v) { return Math.round(v); }).join(',') +
            '  area=' + Math.round(o.area) +
            '  z=' + o.z + ' pos=' + o.pos +
            '  bg=' + o.bg + (o.br ? ' ' + o.br : '') +
            '  border=' + o.bd + '  backdropFilter=' + o.op);
      });
      log('  (视口 rect=' + [vr.left, vr.top, vr.width, vr.height].map(function (v) { return Math.round(v); }).join(',') + ')');
    } catch (e) { log('dumpOverlays EXCEPTION ' + e); }
  }
  window.addEventListener('load', function () { setTimeout(run, 3000); });
})();
</script>
"""


def main():
    a = sys.argv[1:]
    if len(a) < 2:
        print(__doc__)
        return
    src_rel, out_rel = a[0], a[1]
    query = a[2] if len(a) > 2 else ""
    w = int(a[3]) if len(a) > 3 else 1600
    h = int(a[4]) if len(a) > 4 else 900
    budget = int(a[5]) if len(a) > 5 else 14000

    src = os.path.join(ROOT, src_rel.replace("/", os.sep))
    with open(src, "r", encoding="utf-8") as f:
        html = f.read()
    probe_abs = os.path.join(os.path.dirname(src), "_isoprobe.html")
    with open(probe_abs, "w", encoding="utf-8") as f:
        f.write(html.replace("</body>", PROBE + "\n</body>"))

    url = "file:///" + urllib.parse.quote(probe_abs.replace("\\", "/"))
    if query:
        url += query
    profile = os.path.join(ROOT, ".cache", "cp-iso")
    os.makedirs(profile, exist_ok=True)
    cmd = [CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars",
           "--no-first-run", "--no-default-browser-check", "--disable-extensions",
           "--allow-file-access-from-files", "--force-device-scale-factor=1",
           "--user-data-dir=" + profile, "--window-size=%d,%d" % (w, h),
           "--virtual-time-budget=%d" % budget, "--dump-dom", url]
    p = subprocess.run(cmd, capture_output=True, timeout=300)
    dom = (p.stdout or b"").decode("utf-8", "replace")
    m = re.search(r'<pre id="__diag">(.*?)</pre>', dom, re.S)
    txt = m.group(1).strip() if m else "[no diag; dom=%d]\n%s" % (len(dom), dom[:1200])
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
