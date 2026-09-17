# -*- coding: utf-8 -*-
"""QA 独立验证探针（严过关）—— 不复用工程师的 probe_*，fresh eyes 证伪/证实。

覆盖：
  G1 警区停用根因：DOM 稳定性（显式泵刷新）+ MutationObserver + 真实指针序列 + 机制对照
  G2 停用/启用 双向切换（连续 3 轮 + 快速连点）
  G3 停用后图形显隐（PPI / GEO，单区隔离差分）
  G4 标牌：内容精简（fillText 捕获差分）/ 无背景框 / 明暗主题可读性
  G5 目标图形与航迹最新点重合 / 速度矢量端点无孤立圆点（长/短矢量）

用法：
    python tools/qa_probe.py [out-txt] [query] [w] [h] [budget]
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
  var OUT = [], PASS = 0, FAIL = 0;
  function log(s) { OUT.push(s); }
  function ck(name, cond, detail) {
    if (cond) { PASS++; log('PASS  ' + name + (detail ? '   [' + detail + ']' : '')); }
    else { FAIL++; log('FAIL  ' + name + (detail ? '   [' + detail + ']' : '')); }
  }
  function note(s) { OUT.push('NOTE  ' + s); }
  function flush() {
    var p = document.getElementById('__diag');
    if (!p) { p = document.createElement('pre'); p.id = '__diag'; document.body.appendChild(p); }
    p.textContent = 'TOTAL PASS=' + PASS + ' FAIL=' + FAIL + '\n' + OUT.join('\n');
  }
  function tick(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }
  function diffCount(a, b) {
    var n = 0, tot = 0;
    for (var i = 0; i < a.length; i += 4) {
      tot++;
      if (Math.abs(a[i] - b[i]) > 3 || Math.abs(a[i + 1] - b[i + 1]) > 3 || Math.abs(a[i + 2] - b[i + 2]) > 3) n++;
    }
    return { n: n, tot: tot, pct: n * 100 / tot };
  }
  window.addEventListener('error', function (ev) {
    OUT.push('WINDOWERR ' + ev.message + ' @' + (ev.lineno || '?') + ':' + (ev.colno || '?'));
    try { flush(); } catch (_) {}
  });
  window.addEventListener('unhandledrejection', function (ev) {
    OUT.push('UNHANDLED ' + (ev.reason && ev.reason.message ? ev.reason.message : ev.reason));
    try { flush(); } catch (_) {}
  });

  async function run() {
    try {
    log('RUN START');
    var T = window.FDAD && FDAD.tactical;
    var cv = document.getElementById('tactical');
    var ctx = cv ? cv.getContext('2d') : null;
    var $ = function (s) { return document.querySelector(s); };
    var $$ = function (s) { return Array.prototype.slice.call(document.querySelectorAll(s)); };
    function snap() { return ctx.getImageData(0, 0, cv.width, cv.height).data; }
    var areaOf = function (id) {
      var out = null;
      (FDAD.devices.regions || []).forEach(function (r) {
        (r.alarmAreas || []).forEach(function (a) { if (a.id === id) out = a; });
      });
      return out;
    };
    // 单区隔离差分：仅保留该警区参与渲染，量"警区图层 开/关"的像素差
    function areaIsolationDiff(id) {
      var saved = T.devices.alarmAreas;
      T.devices.alarmAreas = (saved || []).filter(function (a) { return a.id === id; });
      T.opts.showAlarmArea = false; T.draw(); var A = snap();
      T.opts.showAlarmArea = true; T.draw(); var B = snap();
      T.devices.alarmAreas = saved;
      return diffCount(A, B);
    }

    try {
      log('=== G1. 警区停用根因：DOM 稳定性 + 真实指针序列 ===');
      var nav = document.querySelector('#tbNav .nav-btn[data-panel="alarmArea"]');
      ck('G1.0 警区面板入口存在', !!nav);
      if (nav) nav.click();
      await tick(500);
      var rows = $$('#aaTbody tr[data-aid]');
      ck('G1.0b 警区列表有数据行', rows.length >= 1, 'rows=' + rows.length);
      rows[0].click(); await tick(300);
      var aid = rows[0].dataset.aid;

      // 采样：显式泵 global.Panels.update()（等价线上每 3 帧一次的刷新），观察按钮节点是否被替换
      var changes = 0, samples = 0, disconnected = 0, pumps = 0, cur = $('#aaDetail [data-act=toggle]');
      var f0 = (window.FDAD.frame ? window.FDAD.frame.frameNum : 0);
      var t0 = Date.now();
      while (Date.now() - t0 < 3000) {
        await tick(45); samples++;
        try { window.Panels.update(); pumps++; } catch (e) {}
        var nd = $('#aaDetail [data-act=toggle]');
        if (nd !== cur) { changes++; cur = nd; }
        if (nd && !nd.isConnected) disconnected++;
      }
      var f1 = (window.FDAD.frame ? window.FDAD.frame.frameNum : 0);
      ck('G1a 3s 内 toggle 按钮节点未被重建（显式泵刷新）', changes === 0 && disconnected === 0,
         'samples=' + samples + ' pumps=' + pumps + ' changes=' + changes + ' disconnected=' + disconnected);
      ck('G1a2 刷新路径确已运行（泵>0 且自动循环帧号推进）', pumps > 0 && f1 > f0, 'pumps=' + pumps + ' frame ' + f0 + '->' + f1);

      // MutationObserver 独立观测（不依赖 identity 比较）
      var removed = 0;
      var mo = new MutationObserver(function (ms) {
        for (var i = 0; i < ms.length; i++) {
          var an = ms[i].removedNodes;
          for (var j = 0; j < an.length; j++) {
            var x = an[j];
            if (x && x.nodeType === 1 &&
                ((x.matches && x.matches('[data-act="toggle"]')) ||
                 (x.querySelector && x.querySelector('[data-act="toggle"]')))) removed++;
          }
        }
      });
      mo.observe(document.getElementById('aaDetail'), { childList: true, subtree: true });
      var tk1 = Date.now();
      while (Date.now() - tk1 < 2200) { await tick(45); try { window.Panels.update(); } catch (e) {} }
      mo.disconnect();
      ck('G1b MutationObserver 2.2s 内未移除 toggle 节点', removed === 0, 'removed=' + removed);

      // 真实指针序列：mousedown →（跨越刷新）→ mouseup → click
      var n0 = $('#aaDetail [data-act=toggle]');
      var before = areaOf(aid); var bEn = before ? before.enable !== false : null;
      n0.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true, view: window }));
      await tick(500);
      var n1 = $('#aaDetail [data-act=toggle]');
      var replaced = (n1 !== n0);
      n1.dispatchEvent(new MouseEvent('mouseup', { bubbles: true, cancelable: true, view: window }));
      n1.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, view: window }));
      await tick(900);
      var after = areaOf(aid);
      ck('G1c 真实序列(mousedown→刷新→mouseup→click)后 enable 已翻转',
         !!after && (after.enable !== false) !== bEn, 'before=' + bEn + ' after=' + (after ? after.enable : '?'));
      ck('G1d 按下→抬起期间节点未被替换', replaced === false, 'replaced=' + replaced);

      // 机制对照（阴性）：按压间强制替换节点 → 浏览器把 click 派发到公共祖先 → 按钮 handler 不触发
      var host = document.createElement('div'); document.body.appendChild(host);
      host.innerHTML = '<button id="dm1">a</button>';
      var fired = false; host.querySelector('#dm1').onclick = function () { fired = true; };
      host.querySelector('#dm1').dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true }));
      host.innerHTML = '<button id="dm2">b</button>';
      host.querySelector('#dm2').dispatchEvent(new MouseEvent('mouseup', { bubbles: true, cancelable: true }));
      host.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
      ck('G1e 机制对照：按压间节点被替换→点击落空(handler 不触发)', fired === false, 'fired=' + fired);
      if (host.parentNode) host.parentNode.removeChild(host);
      note('G1 说明：virtual-time 下 rAF 不推进，本测试显式调用 global.Panels.update() 泵刷新路径，'
         + '等价线上每 3 帧一次的刷新；若不泵则可能空测。');

      // 恢复第 0 行状态
      if (areaOf(aid) && (areaOf(aid).enable !== false) !== bEn) {
        var rb = $('#aaDetail [data-act=toggle]'); if (rb) { rb.click(); await tick(900); }
      }
    } catch (e) { ck('G1 段执行', false, 'EXCEPTION ' + e); }

    try {
      log(''); log('=== G2. 停用 / 启用 双向切换 ===');
      var rows2 = $$('#aaTbody tr[data-aid]'); var aid2 = rows2[0].dataset.aid;
      rows2[0].click(); await tick(300);
      var start = areaOf(aid2).enable !== false;
      var ok = true, dt = [];
      for (var r = 1; r <= 3; r++) {
        var pre = areaOf(aid2).enable !== false;
        var btn = $('#aaDetail [data-act=toggle]'); btn.click(); await tick(950);
        var post = areaOf(aid2).enable !== false;
        var txt = $('#aaDetail [data-act=toggle]').textContent;
        var badge = document.querySelector('#aaTbody tr[data-aid="' + aid2 + '"] .pill');
        var wt = pre ? '启用' : '停用', wb = pre ? '停用' : '启用';
        var good = (post !== pre) && txt === wt && !!badge && badge.textContent === wb;
        dt.push('R' + r + (good ? '(ok)' : '(BAD)') + '{en=' + post + ',txt=' + txt + ',bdg=' + (badge ? badge.textContent : '-') + '}');
        if (!good) ok = false;
      }
      ck('G2a 连续3轮启停：状态/按钮文字/徽标始终一致', ok, dt.join(' '));
      if ((areaOf(aid2).enable !== false) !== start) { $('#aaDetail [data-act=toggle]').click(); await tick(950); }
      ck('G2b 3轮后已恢复初始状态', (areaOf(aid2).enable !== false) === start, 'enable=' + (areaOf(aid2).enable !== false));

      // 快速连点（竞态观察，不硬判）
      var s0 = areaOf(aid2).enable !== false;
      for (var q = 0; q < 3; q++) { var bb = $('#aaDetail [data-act=toggle]'); if (bb) bb.click(); await tick(70); }
      await tick(1400);
      var sN = areaOf(aid2).enable !== false;
      note('G2c 快速连点3次(间隔70ms)：理想结果为翻转至 ' + (!s0) + '，实际 ' + sN +
           (sN === !s0 ? '（一致）' : '（不一致，疑似异步竞态，严重度低：用户无法比刷新更快点击）'));
      if (sN !== start) { var rf = $('#aaDetail [data-act=toggle]'); if (rf) { rf.click(); await tick(950); } }
    } catch (e) { ck('G2 段执行', false, 'EXCEPTION ' + e); }

    try {
      log(''); log('=== G3. 停用后图形显隐（PPI / GEO） ===');
      var rows3 = $$('#aaTbody tr[data-aid]'); var aid3 = rows3[0].dataset.aid;
      rows3[0].click(); await tick(300);
      if (areaOf(aid3).enable === false) { $('#aaDetail [data-act=toggle]').click(); await tick(950); }
      T.opts.showAlarmArea = true;
      var dOn = areaIsolationDiff(aid3);
      ck('G3a PPI 启用警区上图（单区隔离差分 > 0）', dOn.n > 0, 'px=' + dOn.n);

      $('#aaDetail [data-act=toggle]').click(); await tick(1000);
      var prop = areaOf(aid3);
      var tdev = (T.devices.alarmAreas || []).filter(function (a) { return a.id === aid3; })[0];
      ck('G3b UI 停用后数据层 enable=false 且已传播到渲染层',
         !!prop && prop.enable === false && !!tdev && tdev.enable === false,
         'app=' + (prop ? prop.enable : '?') + ' tac=' + (tdev ? tdev.enable : '?'));
      var dOff = areaIsolationDiff(aid3);
      ck('G3c PPI 停用警区不上图（隔离差分 == 0）', dOff.n === 0, 'px=' + dOff.n);

      var mb = $$('#segMode button'); if (mb.length > 1) { mb[1].click(); await tick(600); }
      ck('G3d 已切换到 GEO', T.opts.mode === 'GEO', T.opts.mode);
      var dOffG = areaIsolationDiff(aid3);
      ck('G3e GEO 停用警区不上图（隔离差分 == 0）', dOffG.n === 0, 'px=' + dOffG.n);
      // 重新启用
      var rowsG = $$('#aaTbody tr[data-aid]');
      for (var iG = 0; iG < rowsG.length; iG++) { if (rowsG[iG].dataset.aid === aid3) { rowsG[iG].click(); break; } }
      await tick(300);
      if (areaOf(aid3).enable === false) { var tgG = $('#aaDetail [data-act=toggle]'); if (tgG) { tgG.click(); await tick(1000); } }
      var dOnG = areaIsolationDiff(aid3);
      ck('G3f GEO 启用警区上图（单区隔离差分 > 0）', dOnG.n > 0, 'px=' + dOnG.n);
      if (mb.length > 1) { mb[0].click(); await tick(500); }
    } catch (e) { ck('G3 段执行', false, 'EXCEPTION ' + e); }

    try {
      log(''); log('=== G4. 标牌：内容精简 / 无背景框 / 明暗主题可读性 ===');
      var keepOpts = {};
      ['showTiles', 'showRings', 'showGrid', 'showSweep', 'showAlarmArea', 'showCamera',
       'showTail', 'showLabel', 'showUnresolved', 'selected'].forEach(function (k) { keepOpts[k] = T.opts[k]; });
      var keepDev4 = T.devices;
      var AN = T.anim;
      T.devices = { radars: [], cameras: [], alarmAreas: [], spectrums: [] };
      T.opts.showTiles = false; T.opts.showRings = false; T.opts.showGrid = false; T.opts.showSweep = false;
      T.opts.showAlarmArea = false; T.opts.showCamera = false; T.opts.showTail = false;
      T.opts.showUnresolved = true; T.opts.selected = null;

      function capStrings() {
        var c = [];
        var oFT = CanvasRenderingContext2D.prototype.fillText;
        var oST = CanvasRenderingContext2D.prototype.strokeText;
        CanvasRenderingContext2D.prototype.fillText = function (t) { c.push(String(t)); return oFT.apply(this, arguments); };
        CanvasRenderingContext2D.prototype.strokeText = function (t) { c.push(String(t)); return oST.apply(this, arguments); };
        T.anim = AN; T.draw();
        CanvasRenderingContext2D.prototype.fillText = oFT;
        CanvasRenderingContext2D.prototype.strokeText = oST;
        return c;
      }
      T.opts.showLabel = false; var cNo = capStrings();
      T.opts.showLabel = true;  var cYes = capStrings();
      var cnt = {}; cNo.forEach(function (s) { cnt[s] = (cnt[s] || 0) + 1; });
      var diff = []; cYes.forEach(function (s) { if (cnt[s] > 0) cnt[s]--; else diff.push(s); });
      var uniq = []; diff.forEach(function (s) { if (uniq.indexOf(s) < 0) uniq.push(s); });
      var bad = uniq.filter(function (s) { return /km/i.test(s) || /°/.test(s) || /方位/.test(s) || /距离/.test(s); });
      ck('G4a 标牌文本不含 km/角度/方位/距离', bad.length === 0, 'bad=' + JSON.stringify(bad));
      var twoTok = uniq.filter(function (s) { return s.trim().split(/\s+/).length === 2; });
      ck('G4b 标牌为「目标类型 + 批号」两段式', twoTok.length > 0 && twoTok.length === uniq.length,
         'samples=' + JSON.stringify(uniq.slice(0, 8)));
      ck('G4c 存在标牌文本（非空）', uniq.length > 0, 'n=' + uniq.length);

      // 无背景框：标牌开/关差分区域实心占比
      T.opts.showLabel = true; T.anim = AN; T.draw(); var labOn = snap();
      T.opts.showLabel = false; T.anim = AN; T.draw(); var labOff = snap();
      T.opts.showLabel = true;
      var lpx = 0, minx = 1e9, miny = 1e9, maxx = -1, maxy = -1;
      for (var yy = 0; yy < cv.height; yy++) for (var xx = 0; xx < cv.width; xx++) {
        var ii = (yy * cv.width + xx) * 4;
        if (Math.abs(labOn[ii] - labOff[ii]) > 6 || Math.abs(labOn[ii + 1] - labOff[ii + 1]) > 6 ||
            Math.abs(labOn[ii + 2] - labOff[ii + 2]) > 6) {
          lpx++;
          if (xx < minx) minx = xx; if (xx > maxx) maxx = xx;
          if (yy < miny) miny = yy; if (yy > maxy) maxy = yy;
        }
      }
      var bw = maxx - minx + 1, bh = maxy - miny + 1;
      var dens = (bw > 0 && bh > 0) ? lpx / (bw * bh) : 0;
      ck('G4d 标牌无实心背景框（差分区域实心占比 < 0.7）', dens < 0.7,
         'density=' + dens.toFixed(2) + ' bbox=' + bw + 'x' + bh + ' px=' + lpx);

      // 浅色主题可读性
      var prevTheme = T.opts.theme;
      FDAD.setTheme('light'); await tick(100);
      T.opts.showLabel = true; T.anim = AN; T.draw(); var lL = snap();
      T.opts.showLabel = false; T.anim = AN; T.draw(); var lLoff = snap();
      T.opts.showLabel = true;
      var lx0 = 1e9, ly0 = 1e9, lx1 = -1, ly1 = -1, cntp = 0;
      for (var y2 = 0; y2 < cv.height; y2++) for (var x2 = 0; x2 < cv.width; x2++) {
        var j2 = (y2 * cv.width + x2) * 4;
        if (Math.abs(lL[j2] - lLoff[j2]) > 6 || Math.abs(lL[j2 + 1] - lLoff[j2 + 1]) > 6 ||
            Math.abs(lL[j2 + 2] - lLoff[j2 + 2]) > 6) {
          cntp++;
          if (x2 < lx0) lx0 = x2; if (x2 > lx1) lx1 = x2;
          if (y2 < ly0) ly0 = y2; if (y2 > ly1) ly1 = y2;
        }
      }
      var mn = 999, mx = -1, sum = 0, k2 = 0;
      for (var y3 = Math.max(0, ly0); y3 <= Math.min(cv.height - 1, ly1); y3++)
        for (var x3 = Math.max(0, lx0); x3 <= Math.min(cv.width - 1, lx1); x3++) {
          var j3 = (y3 * cv.width + x3) * 4;
          var lum = 0.2126 * lL[j3] + 0.7152 * lL[j3 + 1] + 0.0722 * lL[j3 + 2];
          if (lum < mn) mn = lum; if (lum > mx) mx = lum; sum += lum; k2++;
        }
      var mean = k2 ? sum / k2 : 0;
      ck('G4e 浅色主题：标牌有白色光晕（区域内最大亮度 > 200）', mx > 200,
         'maxLum=' + mx.toFixed(0) + ' minLum=' + mn.toFixed(0) + ' mean=' + mean.toFixed(0) + ' px=' + cntp);
      ck('G4f 浅色主题：文字与光晕对比明显（亮度差 > 100）', (mx - mn) > 100, 'contrast=' + (mx - mn).toFixed(0));
      note('G4e/f 标牌 bbox=' + (lx1 - lx0 + 1) + 'x' + (ly1 - ly0 + 1) + '（浅色主题）');
      FDAD.setTheme(prevTheme || 'dark'); await tick(100);

      T.devices = keepDev4;
      Object.keys(keepOpts).forEach(function (k) { T.opts[k] = keepOpts[k]; });
      T.anim = AN; T.draw();
    } catch (e) { ck('G4 段执行', false, 'EXCEPTION ' + e); }

    try {
      log(''); log('=== G5. 目标图形贴航迹最新点 / 速度矢量端点无孤立圆点 ===');
      var AN2 = T.anim;
      var keepTracks = T.tracks;
      var keepDev5 = T.devices;
      var keepOpts5 = {};
      ['showTiles', 'showRings', 'showGrid', 'showSweep', 'showAlarmArea', 'showCamera',
       'showTail', 'showLabel', 'showUnresolved', 'selected'].forEach(function (k) { keepOpts5[k] = T.opts[k]; });
      function isolate(e) {
        T.devices = { radars: [], cameras: [], alarmAreas: [], spectrums: [] };
        T.opts.showTiles = false; T.opts.showRings = false; T.opts.showGrid = false; T.opts.showSweep = false;
        T.opts.showAlarmArea = false; T.opts.showCamera = false; T.opts.showTail = false;
        T.opts.showLabel = false; T.opts.showUnresolved = true; T.opts.selected = null;
        var m = new Map(); m.set(e.cur.id, e); T.tracks = m;
      }
      var cand = [];
      T.tracks.forEach(function (e) {
        var t = e.cur; if (!t) return;
        var xy = T.opts.mode === 'PPI' ? T.toScreen(0, 0, t.distance, t.azimuth) : T.toScreen(t.lat, t.lon, 0, 0);
        if (xy[0] < 120 || xy[1] < 120 || xy[0] > cv.width - 120 || xy[1] > cv.height - 120) return;
        cand.push(e);
      });
      ck('G5a 画布内存在可测目标', cand.length > 0, 'n=' + cand.length);
      if (cand.length) {
        var e0 = cand[0], t0 = e0.cur, last = e0.points[e0.points.length - 1];
        var gxy = T.opts.mode === 'PPI' ? T.toScreen(0, 0, t0.distance, t0.azimuth) : T.toScreen(t0.lat, t0.lon, 0, 0);
        var lxy = T.opts.mode === 'PPI' ? T.toScreen(0, 0, last.dist, last.azi) : T.toScreen(last.lat, last.lon, 0, 0);
        ck('G5b 图形与航迹最新点重合 dx≈dy≈0',
           Math.abs(gxy[0] - lxy[0]) < 0.5 && Math.abs(gxy[1] - lxy[1]) < 0.5,
           'dx=' + Math.abs(gxy[0] - lxy[0]).toFixed(2) + ' dy=' + Math.abs(gxy[1] - lxy[1]).toFixed(2));

        function vecMeasure(e) {
          var t = e.cur;
          isolate(e);
          var gg = T.opts.mode === 'PPI' ? T.toScreen(0, 0, t.distance, t.azimuth) : T.toScreen(t.lat, t.lon, 0, 0);
          T.anim = AN2; T.draw(); var withV = snap();
          var rs = t.speed; t.speed = 0; T.anim = AN2; T.draw(); var withoutV = snap(); t.speed = rs;
          var vlen = Math.min(30, 3 + t.speed * 0.75);
          var dirx = Math.cos((t.speedDir - 90) * Math.PI / 180), diry = Math.sin((t.speedDir - 90) * Math.PI / 180);
          var maxT = -1e9, dpx = 0;
          for (var y4 = 0; y4 < cv.height; y4++) for (var x4 = 0; x4 < cv.width; x4++) {
            var i4 = (y4 * cv.width + x4) * 4;
            if (Math.abs(withV[i4] - withoutV[i4]) > 6 || Math.abs(withV[i4 + 1] - withoutV[i4 + 1]) > 6 ||
                Math.abs(withV[i4 + 2] - withoutV[i4 + 2]) > 6) {
              dpx++;
              var tp = (x4 - gg[0]) * dirx + (y4 - gg[1]) * diry;
              if (tp > maxT) maxT = tp;
            }
          }
          return { vlen: vlen, maxT: maxT, dpx: dpx, spd: t.speed };
        }
        var sorted = cand.slice().sort(function (a, b) { return (a.cur.speed || 0) - (b.cur.speed || 0); });
        var fast = sorted[sorted.length - 1], slow = null;
        for (var ci = 0; ci < sorted.length; ci++) { if ((sorted[ci].cur.speed || 0) > 0.6) { slow = sorted[ci]; break; } }
        if (slow) {
          var mv = vecMeasure(slow);
          ck('G5c 低速/短矢量：端点无孤立圆点（沿方向超出量 ≤ 1.8px）', (mv.maxT - mv.vlen) <= 1.8,
             'spd=' + mv.spd.toFixed(1) + ' len=' + mv.vlen.toFixed(1) + ' maxT=' + mv.maxT.toFixed(1) + ' diffPx=' + mv.dpx);
        } else { ck('G5c 低速/短矢量：可测', false, 'no slow target speed>0.6'); }
        if (fast && fast !== slow && (fast.cur.speed || 0) > 0.6) {
          var mf = vecMeasure(fast);
          ck('G5d 高速/长矢量：端点无孤立圆点（沿方向超出量 ≤ 1.8px）', (mf.maxT - mf.vlen) <= 1.8,
             'spd=' + mf.spd.toFixed(1) + ' len=' + mf.vlen.toFixed(1) + ' maxT=' + mf.maxT.toFixed(1) + ' diffPx=' + mf.dpx);
        } else { note('G5d 未找到与短矢量不同的高速目标，跳过长矢量用例'); }
      }
      T.tracks = keepTracks; T.devices = keepDev5;
      Object.keys(keepOpts5).forEach(function (k) { T.opts[k] = keepOpts5[k]; });
      T.anim = AN2; T.draw();
    } catch (e) { ck('G5 段执行', false, 'EXCEPTION ' + e); }
    } catch (e) { OUT.push('TOPEXC ' + (e && e.stack || e)); }
    flush();
  }

  window.addEventListener('load', function () { setTimeout(run, 3200); });
  setTimeout(function () { if (!document.getElementById('__diag')) { run(); } }, 30000);
})();
</script>
"""


def main():
    a = sys.argv[1:]
    out_rel = a[0] if a else ".cache/qa_probe.txt"
    query = a[1] if len(a) > 1 else "?autologin=1&view=PPI&panel=alarmArea"
    w = int(a[2]) if len(a) > 2 else 1600
    h = int(a[3]) if len(a) > 3 else 900
    budget = int(a[4]) if len(a) > 4 else 60000

    src = os.path.join(ROOT, "static", "index.html")
    with open(src, "r", encoding="utf-8") as f:
        html = f.read()
    probe_abs = os.path.join(ROOT, "static", "_qa.html")
    with open(probe_abs, "w", encoding="utf-8") as f:
        f.write(html.replace("</body>", PROBE + "\n</body>"))

    url = "file:///" + urllib.parse.quote(probe_abs.replace("\\", "/"))
    if query:
        url += query
    profile = os.path.join(ROOT, ".cache", "cp-qa")
    os.makedirs(profile, exist_ok=True)
    cmd = [CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars",
           "--no-first-run", "--no-default-browser-check", "--disable-extensions",
           "--allow-file-access-from-files", "--force-device-scale-factor=1",
           "--user-data-dir=" + profile, "--window-size=%d,%d" % (w, h),
           "--virtual-time-budget=%d" % budget, "--dump-dom", url]
    p = subprocess.run(cmd, capture_output=True, timeout=420)
    dom = (p.stdout or b"").decode("utf-8", "replace")
    m = re.search(r'<pre id="__diag">(.*?)</pre>', dom, re.S)
    txt = m.group(1).strip() if m else "[no diag; dom=%d]\n%s" % (len(dom), dom[:1500])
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
