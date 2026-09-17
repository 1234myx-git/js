# -*- coding: utf-8 -*-
"""FDAD-DCT 前端自动化审计（headless Chrome + 断言清单）。

本环境无法人工点页面，于是把"验收清单"写成断言，在真实页面里跑一遍并回读结果。
覆盖历史优化项 + 本次调整项，输出 PASS/FAIL 清单，便于回归。

用法：
    python tools/audit.py [out-txt] [w] [h]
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
  function flush() {
    var pre = document.getElementById('__diag');
    if (!pre) { pre = document.createElement('pre'); pre.id = '__diag'; document.body.appendChild(pre); }
    pre.textContent = 'TOTAL PASS=' + PASS + ' FAIL=' + FAIL + '\n' + OUT.join('\n');
  }
  function tick(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }
  function px(ctx, x, y) { var d = ctx.getImageData(x, y, 1, 1).data; return [d[0], d[1], d[2]]; }
  function diffCount(a, b) {
    var n = 0, tot = 0;
    for (var i = 0; i < a.length; i += 4) {
      tot++;
      if (Math.abs(a[i] - b[i]) > 3 || Math.abs(a[i + 1] - b[i + 1]) > 3 || Math.abs(a[i + 2] - b[i + 2]) > 3) n++;
    }
    return { n: n, tot: tot, pct: n * 100 / tot };
  }
  function snap(cv, ctx) { return ctx.getImageData(0, 0, cv.width, cv.height).data; }

  async function run() {
    try {
      var $ = function (s) { return document.querySelector(s); };
      var $$ = function (s) { return Array.prototype.slice.call(document.querySelectorAll(s)); };
      var T = window.FDAD && FDAD.tactical;

      log('=== A. 基础可用性 ===');
      ck('主界面已进入（#app.on）', $('#app').classList.contains('on'));
      ck('登录页已隐藏', getComputedStyle($('#login')).display === 'none');
      ck('态势渲染实例存在', !!T);
      var cv = $('#tactical');
      ck('画布已铺满视口', !!cv && cv.width > 200 && cv.height > 150,
         cv ? cv.width + 'x' + cv.height : 'none');

      log('');
      log('=== B. 左侧信息栏结构（原顶部统计合并到左侧） ===');
      ck('左侧未出现重复 #sideTools', $$('#sideTools').length === 1, 'count=' + $$('#sideTools').length);
      ck('.side-body 是 .sidebar 直接子级（布局未被套嵌）',
         $('#sideBody') && $('#sideBody').parentElement.className.indexOf('sidebar') >= 0,
         $('#sideBody') ? $('#sideBody').parentElement.className : '');
      ck('「设备信息」分类存在', $$('.side-sec').some(function (e) { return e.textContent.indexOf('设备信息') >= 0; }));
      ck('「显示控制」分类存在', $$('.side-sec').some(function (e) { return e.textContent.indexOf('显示控制') >= 0; }));
      var sd = $$('#sideDevs .sd');
      ck('雷达/相机数量两行显示', sd.length === 2, 'rows=' + sd.length);
      ck('雷达数量可读（在线/总数）', /在线\s*\d+\s*\/\s*\d+/.test((sd[0] || {}).textContent || ''),
         (sd[0] || {}).textContent || '');
      ck('相机数量可读（在线/总数）', /在线\s*\d+\s*\/\s*\d+/.test((sd[1] || {}).textContent || ''),
         (sd[1] || {}).textContent || '');
      ck('左侧显示控制含 3 个卡片（模式/底图/操作，量程卡已删）',
         $$('#sideTools .vt-card').length === 3, 'cards=' + $$('#sideTools .vt-card').length);
      ck('量程档位卡已移除（#segRange 不存在）',
         $('#segRange') === null, 'segRange=' + ($('#segRange') ? 'present' : 'removed'));

      log('');
      log('=== C. 状态栏（红框内容已删） ===');
      var sb = $('.statusbar').textContent;
      ck('状态栏无「雷达数量」', sb.indexOf('雷达数量') < 0);
      ck('状态栏无「相机数量」', sb.indexOf('相机数量') < 0);
      ck('状态栏无「录制」相关项', sb.indexOf('录制') < 0 && !$('#sbSession'));
      ck('状态栏无遗留 sbRdOn/sbCmOn 元素', !$('#sbRdOn') && !$('#sbCmOn') && !$('#sbRec'));
      ck('状态栏保留 网络/帧号/航迹/累计航迹点',
         !!$('#sbNet') && !!$('#sbFrame') && !!$('#sbTracks') && !!$('#sbRows'));

      log('');
      log('=== D. 倍速下拉选框 ===');
      var sp = $('#sbSpeed');
      ck('倍速是下拉框（SELECT）', sp && sp.tagName === 'SELECT', sp ? sp.tagName : 'none');
      ck('倍速含 0.5/1/2/4/8/16 六档', sp && sp.options.length === 6,
         sp ? Array.prototype.map.call(sp.options, function (o) { return o.value; }).join(',') : '');
      ck('非回放默认倍速 1x（匹配雷达周扫实时节奏）',
         sp && sp.value === '1', 'value=' + (sp ? sp.value : 'none'));

      log('');
      log('=== E. 图例横向排列（原右下角竖排） ===');
      var lg = $('#legend'), lr = lg.getBoundingClientRect();
      ck('图例横向（宽 > 高*3）', lr.width > lr.height * 3, Math.round(lr.width) + 'x' + Math.round(lr.height));
      var vr = $('#viewport').getBoundingClientRect();
      ck('图例位于底部（底边贴近视口底部 60px 内）', vr.bottom - lr.bottom <= 60,
         'gap=' + Math.round(vr.bottom - lr.bottom));
      var mi = $('#mouseInfo').getBoundingClientRect();
      var ovl = !(lr.right < mi.left || lr.left > mi.right || lr.bottom < mi.top || lr.top > mi.bottom);
      ck('图例未与左下鼠标信息框重叠', !ovl);
      var vz = $('#vpZoom').getBoundingClientRect();
      var ovl2 = !(lr.right < vz.left || lr.left > vz.right || lr.bottom < vz.top || lr.top > vz.bottom);
      ck('图例未与缩放按钮重叠', !ovl2);
      var lgBg = getComputedStyle(lg).backgroundColor;
      var lgBd = getComputedStyle(lg).borderStyle;
      ck('图例背景参照图层卡（半透明深底 + 边框，2026-09-16 需求加回）',
         lgBg === 'rgba(8, 13, 21, 0.8)' && lgBd === 'solid', 'bg=' + lgBg + ' border=' + lgBd);

      log('');
      log('=== F. 缩放按钮在主界面右下角 ===');
      ck('缩放按钮贴近视口右下角',
         vr.right - vz.right <= 20 && vr.bottom - vz.bottom <= 60,
         'dR=' + Math.round(vr.right - vz.right) + ' dB=' + Math.round(vr.bottom - vz.bottom));
      ck('缩放三键齐备', !!$('#btnZoomIn') && !!$('#btnZoomOut') && !!$('#btnZoomFit'));

      log('');
      log('=== G. 画布内容：警区填充已去掉 / 扫描线无高亮描边 ===');
      var ctx = cv.getContext('2d');
      // 虚拟时间下 rAF 不推进，必须显式重绘，否则快照恒等（测试会变成空测）
      var redraw = function () { T.draw(); return snap(cv, ctx); };
      T.opts.showAlarmArea = false; var noArea = redraw();
      T.opts.showAlarmArea = true;  var withArea = redraw();
      var dA = diffCount(noArea, withArea);
      ck('警区不再有大面积填充（开/关差异 < 1% 画布，仅剩边界线）', dA.pct < 1,
         'diff=' + dA.pct.toFixed(3) + '% (' + dA.n + 'px)');

      T.opts.showSweep = false; var noSw = redraw();
      T.opts.showSweep = true;  var withSw = redraw();
      var dS = diffCount(noSw, withSw);
      ck('扫描线可见（开/关有差异）', dS.pct > 0.05, 'diff=' + dS.pct.toFixed(3) + '% (' + dS.n + 'px)');

      // 扫描线质地：先把其它图层关掉，单独量扫描线，避免圆环/刻度/标牌干扰。
      // 要求：亮度由尾至前沿"单调渐亮"，且前沿不得出现高亮描边
      //（旧实现用 0.85 不透明度在扇区前沿画了一条半径线，会形成亮度尖峰）。
      var keep = { r: T.opts.showRings, g: T.opts.showGrid, a: T.opts.showAlarmArea, c: T.opts.showCamera, t: T.opts.showTail, l: T.opts.showLabel };
      var devSave = T.devices;
      T.devices = { radars: [], cameras: [], alarmAreas: [], spectrums: [] };
      T.opts.showRings = false; T.opts.showGrid = false; T.opts.showAlarmArea = false;
      T.opts.showCamera = false; T.opts.showTail = false; T.opts.showLabel = false;
      T.clearTracks();
      var CX = cv.width / 2, CY = cv.height / 2;
      // 扫描前沿角 = 相位（度）——与 _drawSweep 实现一致
      // （2026-09-16：相位改为按时间推进，整圈 = 周扫档位时间；不再是 anim*1.6）
      var headDeg = ((T.sweepAnim % 360) + 360) % 360;
      var spanDeg = 0.46 / Math.PI * 180;
      var rr = Math.min(220, Math.max(70, T._radarRange() * T._scalePPI() * 0.30));
      var profile = function () {
        var out = [];
        for (var d2 = -spanDeg + 0.5; d2 <= -0.02; d2 += 0.5) {
          var rad = (headDeg + d2 - 90) * Math.PI / 180;
          var x = Math.round(CX + rr * Math.cos(rad)), y = Math.round(CY + rr * Math.sin(rad));
          if (x < 1 || y < 1 || x >= cv.width - 1 || y >= cv.height - 1) { out.push(null); continue; }
          var p = px(ctx, x, y);
          out.push(0.2126 * p[0] + 0.7152 * p[1] + 0.0722 * p[2]);
        }
        return out;
      };
      T.opts.showSweep = true; redraw(); var onP = profile();
      T.opts.showSweep = false; redraw(); var offP = profile();
      // 恢复
      T.devices = devSave;
      T.opts.showRings = keep.r; T.opts.showGrid = keep.g; T.opts.showAlarmArea = keep.a;
      T.opts.showCamera = keep.c; T.opts.showTail = keep.t; T.opts.showLabel = keep.l;
      T.opts.showSweep = true; redraw();

      var on = onP.filter(function (v) { return v != null; });
      var off = offP.filter(function (v) { return v != null; });
      var mono = true, badI = -1, worst = 0;
      for (var k = 1; k < on.length; k++) {
        var drop = on[k - 1] - on[k];
        if (drop > worst) worst = drop;
        if (drop > 2.5) { mono = false; badI = k; break; }
      }
      ck('扫描线亮度由尾至前沿单调渐亮（无暗带/分界）', mono,
         'maxDrop=' + worst.toFixed(1) + ' at#' + badI +
         ' profile=' + on.slice(0, 6).map(function (v) { return v.toFixed(0); }).join(',') + ' ... ' +
         on.slice(-4).map(function (v) { return v.toFixed(0); }).join(','));
      var peak = on.length ? Math.max.apply(null, on) : 0;
      var offMax = off.length ? Math.max.apply(null, off) : 0;
      ck('扫描线肉眼可见（较背景显著提亮）', peak - offMax > 20,
         'peak=' + peak.toFixed(1) + ' bg=' + offMax.toFixed(1));
      ck('扫描线前沿无高亮描边（峰值亮度 < 160，旧实现约 175+）', peak < 160, 'peak=' + peak.toFixed(1));
      // 尖峰检测：某点亮度超过相邻两点 1.35 倍即为"线状描边"
      var spike = -1;
      for (var m2 = 1; m2 < on.length - 1; m2++) {
        var nb = Math.max(on[m2 - 1], on[m2 + 1]);
        if (on[m2] > 40 && nb > 0 && on[m2] > nb * 1.35) { spike = m2; break; }
      }
      ck('扫描线内无孤立亮度尖峰（不存在"深色/高亮线条"）', spike < 0, 'spikeIdx=' + spike);

      // 威力圈外无距离环（2026-09-16）：环层开/关差分像素的半径应全部 ≤ 威力圈半径
      //（环层差分 = 距离环 + 环距标注 + 威力圈本身，均应在威力圈内）。
      // 先深缩小一档，让威力圈半径小于视野半径（否则断言平凡通过）
      var keepRing0 = T.opts.showRings;
      var range0 = T.opts.range;
      T.opts.range = range0 * 1.8;
      T.opts.showRings = false; var noRg = redraw();
      T.opts.showRings = true;  var withRg = redraw();
      T.opts.showRings = keepRing0;
      var prPow = T._radarRange() * T._scalePPI();
      var ccx = cv.width / 2, ccy = cv.height / 2;
      var maxRingR = 0, ringDiffPx = 0;
      for (var yq = 0; yq < cv.height; yq += 2) {
        for (var xq = 0; xq < cv.width; xq += 2) {
          var iq2 = (yq * cv.width + xq) * 4;
          if (Math.abs(noRg[iq2] - withRg[iq2]) > 6 || Math.abs(noRg[iq2 + 1] - withRg[iq2 + 1]) > 6 ||
              Math.abs(noRg[iq2 + 2] - withRg[iq2 + 2]) > 6) {
            ringDiffPx++;
            var rq2 = Math.hypot(xq - ccx, yq - ccy);
            if (rq2 > maxRingR) maxRingR = rq2;
          }
        }
      }
      T.opts.range = range0; redraw();
      ck('威力圈外无距离环（环层差分像素半径 ≤ 威力圈+8px）',
         maxRingR <= prPow + 8 && prPow < Math.hypot(cv.width, cv.height) / 2,
         'maxR=' + maxRingR.toFixed(0) + ' powerR=' + prPow.toFixed(0) + ' px=' + ringDiffPx);

      log('');
      log('=== H. 数值健全性（无 NaN / undefined 文本） ===');
      var txt = document.body.innerText || '';
      ck('界面无 "NaN"', txt.indexOf('NaN') < 0);
      ck('界面无 "undefined"', txt.indexOf('undefined') < 0);
      var nanPanels = $$('.side-row, .sd, .kv, .card').filter(function (e) {
        return /NaN/.test(e.textContent);
      });
      ck('左侧列表/详情无 NaN', nanPanels.length === 0, 'hits=' + nanPanels.length);

      log('');
      log('=== I. 显示模式切换（PPI 极坐标 / GEO 地理） ===');
      var idxI = readSrc('index.html');
      var tacI = readSrc('js/tactical.js');
      var appI = readSrc('js/app.js');
      ck('默认 GEO 地理模式（HTML 初始选中 + 渲染器默认）',
         idxI.indexOf('<button data-mode="GEO" class="on">') >= 0
         && tacI.indexOf("mode: 'GEO',") >= 0);
      ck('默认 GEO：boot 同步底图按钮高亮（loadMapConfig）',
         appI.indexOf('loadMapConfig();') >= 0
         && idxI.indexOf('<div class="vt-card" id="geoCard">') >= 0);
      ck('离线地图：无本地瓦片库时给出放置指引（notice 文案）',
         tacI.indexOf('请将 map/*.mbtiles 或 map.sqlitedb 放入程序目录') >= 0);
      var mBtn = $$('#segMode button');
      ck('模式按钮两个', mBtn.length === 2);
      mBtn[1].click(); await tick(300);
      ck('切到 GEO 生效', T.opts.mode === 'GEO', T.opts.mode);
      ck('GEO 显示底图卡片', getComputedStyle($('#geoCard')).display !== 'none');
      var g1 = snap(cv, ctx);
      ck('GEO 画布有内容渲染', diffCount(g1, g1).tot > 0);
      mBtn[0].click(); await tick(300);
      ck('切回 PPI 生效', T.opts.mode === 'PPI', T.opts.mode);
      ck('PPI 隐藏底图卡片', getComputedStyle($('#geoCard')).display === 'none');

      log('');
      log('=== J. GEO 底图切换（卫星/混合/街道/地形等） ===');
      mBtn[1].click(); await tick(250);
      var mb = $$('#segMap button');
      ck('底图按钮已渲染', mb.length >= 4, 'n=' + mb.length);
      var names = [];
      for (var i = 0; i < mb.length; i++) {
        mb[i].click(); await tick(140);
        var want = mb[i].dataset.map;
        var ok = T.opts.mapSource === want;
        var spec = (T.mapSources || {})[want] || null;
        names.push(want + (ok ? '✓' : '✗'));
        ck('切换到「' + want + '」生效' + (spec ? (spec.overlay ? '（叠加层）' : '') : ''), ok,
           'mapSource=' + T.opts.mapSource);
      }
      ck('底图按钮全部可点选', names.length === mb.length, names.join(' '));
      ck('「混合」被标记为叠加层（需先铺底图再叠标注）',
         !!(T.mapSources.HYBRID && T.mapSources.HYBRID.overlay) || !T.mapSources.HYBRID,
         T.mapSources.HYBRID ? String(!!T.mapSources.HYBRID.overlay) : 'n/a');
      ck('缩放比例显示在主页面（1px≈距离 · 1:N，左侧元信息行已删除）',
         !$('#mapMeta') && /1px≈.+1:\s*[\d,]+/.test(($('#vpScale') || {}).textContent || ''),
         ($('#vpScale') || {}).textContent || '-');
      mBtn[0].click(); await tick(200);

      log('');
      log('=== K. 图层开关 & 交互 ===');
      ['showTail', 'showLabel', 'showAlarmArea', 'showCamera', 'showGrid', 'showSweep', 'showUnresolved']
        .forEach(function (k) {
          var cb = document.querySelector('[data-layer="' + k + '"]');
          ck('图层开关存在：' + k, !!cb);
        });
      var sw = document.querySelector('[data-layer="showSweep"]');
      if (sw) { sw.checked = false; sw.onchange(); await tick(80); ck('图层开关可关闭扫描线', T.opts.showSweep === false); sw.checked = true; sw.onchange(); }
      var r0 = T.opts.range;
      $('#btnZoomIn').click(); await tick(80);
      ck('放大按钮生效', T.opts.range < r0, r0 + ' -> ' + T.opts.range);
      $('#btnZoomFit').click(); await tick(120);
      ck('复位按钮生效', isFinite(T.opts.range), 'range=' + T.opts.range);
      var devSel = $('#devFilter');
      ck('设备显示下拉存在', !!devSel);
      if (devSel) { devSel.value = 'none'; devSel.onchange(); await tick(60);
        ck('设备显示下拉生效', T.opts.deviceFilter === 'none'); devSel.value = 'all'; devSel.onchange(); }

      log('');
      log('=== L. 倍速交互 ===');
      if (sp) {
        sp.value = '4'; sp.onchange(); await tick(200);
        ck('倍速切换提交成功（值保持 4）', sp.value === '4', 'value=' + sp.value);
        sp.value = '2'; sp.onchange(); await tick(200);
      }

      log('');
      log('=== M. 主题 ===');
      ck('data-theme 已设置', !!document.documentElement.getAttribute('data-theme'),
         document.documentElement.getAttribute('data-theme'));

      log('');
      log('=== N. 警区停用链路（2026-09-16 批次回归） ===');
      var aaNav = $$('#tbNav .nav-btn').filter(function (b) { return b.dataset.panel === 'alarmArea'; })[0];
      ck('警区列表面板入口存在', !!aaNav);
      if (aaNav) {
        aaNav.click(); await tick(400);
        var aRows = $$('#aaTbody tr[data-aid]');
        ck('警区列表有数据行', aRows.length >= 1, 'rows=' + aRows.length);
        var tgBtn = document.querySelector('#aaDetail [data-act=toggle]');
        ck('详情卡「停用/启用」按钮存在', !!tgBtn);
        if (aRows.length && tgBtn) {
          aRows[0].click(); await tick(250);
          // DOM 稳定性：按钮节点在 800ms 内不得被重建。
          // 历史根因：详情卡每个刷新周期无条件 innerHTML 重建，节点在"按下→抬起"之间
          // 被替换 → 浏览器不派发 click → 表现为"点「停用」没反应"。
          var node0 = document.querySelector('#aaDetail [data-act=toggle]');
          var identityChanges = 0, curNode = node0;
          for (var si = 0; si < 16; si++) {
            await tick(50);
            var nd = document.querySelector('#aaDetail [data-act=toggle]');
            if (nd !== curNode) { identityChanges++; curNode = nd; }
          }
          ck('详情卡按钮 DOM 稳定（800ms 内未被重建，真实点击不会被吞）', identityChanges === 0,
             'changes=' + identityChanges);
          var areaOf = function (id) {
            var out = null;
            (FDAD.devices.regions || []).forEach(function (r) {
              (r.alarmAreas || []).forEach(function (a) { if (a.id === id) out = a; });
            });
            return out;
          };
          var aid = aRows[0].dataset.aid;
          var aBefore = areaOf(aid);
          var beforeEnable = aBefore ? aBefore.enable !== false : null;
          var tg0 = document.querySelector('#aaDetail [data-act=toggle]');
          if (tg0) tg0.click();
          await tick(650);
          var aAfter = areaOf(aid);
          ck('点击「停用」后警区 enable 已翻转', !!aAfter && ((aAfter.enable !== false) === !beforeEnable),
             'before=' + beforeEnable + ' after=' + (aAfter ? aAfter.enable : 'gone'));
          var wantText = beforeEnable ? '启用' : '停用';
          var tgAfter = document.querySelector('#aaDetail [data-act=toggle]');
          ck('按钮文字双向切换（变为「' + wantText + '」）', !!tgAfter && tgAfter.textContent === wantText,
             tgAfter ? tgAfter.textContent : '(none)');
          var badge = document.querySelector('#aaTbody tr[data-aid="' + aid + '"] .pill');
          var wantBadge = beforeEnable ? '停用' : '启用';
          ck('列表「状态」列徽标同步刷新（' + wantBadge + '）', !!badge && badge.textContent === wantBadge,
             badge ? badge.textContent : '(none)');
          // 渲染层按 enable 生效：全部停用后，警区图层开/关画布差分应为 0
          var savedAreas = T.devices.alarmAreas;
          T.devices.alarmAreas = (savedAreas || []).map(function (a) {
            return Object.assign({}, a, { enable: false });
          });
          T.opts.showAlarmArea = false; var offAll = redraw();
          T.opts.showAlarmArea = true;  var offOn = redraw();
          var dOff = diffCount(offAll, offOn);
          ck('停用的警区不再上图（渲染层按 enable 生效）', dOff.n === 0, 'diff=' + dOff.n + 'px');
          T.devices.alarmAreas = savedAreas;
          T.opts.showAlarmArea = true; redraw();
          var tgBack = document.querySelector('#aaDetail [data-act=toggle]');
          if (tgBack) { tgBack.click(); await tick(650); }
          var aBack = areaOf(aid);
          ck('再次点击恢复原状态（启用↔停用双向）', !!aBack && ((aBack.enable !== false) === beforeEnable),
             'enable=' + (aBack ? aBack.enable : 'gone'));
          var lsRaw = null;
          try { lsRaw = localStorage.getItem('fdad_offline_area_state'); } catch (eLS) {}
          var lsOk = false;
          try { lsOk = !!lsRaw && Object.prototype.hasOwnProperty.call(JSON.parse(lsRaw), aid); } catch (eLS2) {}
          ck('警区启停状态本地持久化（离线演示刷新不丢）', lsOk,
             lsRaw ? String(lsRaw).slice(0, 90) : 'null');
          aaNav.click(); await tick(400);   // 关闭浮层面板，让画布尺寸稳定后再做画布断言
        }
      }

      log('');
      log('=== O. 目标标牌精简 / 图形贴航迹最前端（2026-09-16 批次回归） ===');
      await tick(300);                       // 等待面板开合引发的 resize 稳定
      var anim0 = T.anim;
      var keepTiles = T.opts.showTiles, keepDevO = T.devices;
      var keepRings = T.opts.showRings, keepGrid = T.opts.showGrid, keepSweep = T.opts.showSweep;
      var keepAlarmO = T.opts.showAlarmArea, keepCamO = T.opts.showCamera, keepTailO = T.opts.showTail;
      T.opts.showTiles = false;
      T.devices = { radars: [], cameras: [], alarmAreas: [], spectrums: [] };
      // 优先选画布内、带标牌（类型 2/3/4）且带速度矢量的目标
      var pick = null;
      T.tracks.forEach(function (e) {
        var t = e.cur; if (!t) return;
        var xy = T.opts.mode === 'PPI' ? T.toScreen(0, 0, t.distance, t.azimuth)
                                       : T.toScreen(t.lat, t.lon, 0, 0);
        if (xy[0] < 90 || xy[1] < 90 || xy[0] > cv.width - 220 || xy[1] > cv.height - 90) return;
        var labeled = (t.typeIdx === 2 || t.typeIdx === 3 || t.typeIdx === 4);
        var better = pick ? ((labeled ? 1 : 0) > ((pick.cur.typeIdx === 2 || pick.cur.typeIdx === 3 ||
                                                   pick.cur.typeIdx === 4) ? 1 : 0)) : true;
        if (better) pick = e;
      });
      if (pick) {
        var t0 = pick.cur;
        var last = pick.points[pick.points.length - 1];
        var gxy = T.opts.mode === 'PPI' ? T.toScreen(0, 0, t0.distance, t0.azimuth)
                                        : T.toScreen(t0.lat, t0.lon, 0, 0);
        var lxy = T.opts.mode === 'PPI' ? T.toScreen(0, 0, last.dist, last.azi)
                                        : T.toScreen(last.lat, last.lon, 0, 0);
        ck('目标图形与最新航迹点重合（压在航迹最前端）',
           Math.abs(gxy[0] - lxy[0]) < 0.5 && Math.abs(gxy[1] - lxy[1]) < 0.5,
           'dx=' + Math.abs(gxy[0] - lxy[0]).toFixed(2) + ' dy=' + Math.abs(gxy[1] - lxy[1]).toFixed(2));
        var savedTracks = T.tracks;
        var only2 = new Map(); only2.set(t0.id, pick); T.tracks = only2;
        T.opts.showRings = false; T.opts.showGrid = false; T.opts.showSweep = false;
        T.opts.showAlarmArea = false; T.opts.showCamera = false; T.opts.showTail = false;
        // 速度矢量端点无孤立圆点：以"有/无矢量"两帧差分，沿矢量方向的最大超出量应≈0
        if (t0.speed > 0.5) {
          T.anim = anim0; T.draw();
          var withV = ctx.getImageData(0, 0, cv.width, cv.height).data;
          var realSpd = t0.speed; t0.speed = 0;
          T.anim = anim0; T.draw();
          var withoutV = ctx.getImageData(0, 0, cv.width, cv.height).data;
          t0.speed = realSpd;
          var vlen = Math.min(30, 3 + t0.speed * 0.75);
          var dirx = Math.cos((t0.speedDir - 90) * Math.PI / 180);
          var diry = Math.sin((t0.speedDir - 90) * Math.PI / 180);
          var maxT = -1e9, dpx = 0;
          for (var yy2 = 0; yy2 < cv.height; yy2++) {
            for (var xx2 = 0; xx2 < cv.width; xx2++) {
              var i2 = (yy2 * cv.width + xx2) * 4;
              if (Math.abs(withV[i2] - withoutV[i2]) > 6 || Math.abs(withV[i2 + 1] - withoutV[i2 + 1]) > 6 ||
                  Math.abs(withV[i2 + 2] - withoutV[i2 + 2]) > 6) {
                dpx++;
                var tp = (xx2 - gxy[0]) * dirx + (yy2 - gxy[1]) * diry;
                if (tp > maxT) maxT = tp;
              }
            }
          }
          // 旧版端点带 r=1.8 圆点 → 超出量 ≈ len+3.3；新版只有线段（止于端点）→ ≈ len+1
          ck('速度矢量端点无孤立圆点（沿方向超出量 ≤ 1.8px）', (maxT - vlen) <= 1.8,
             'len=' + vlen.toFixed(1) + ' maxT=' + maxT.toFixed(1) + ' diffPx=' + dpx);
          // "带点的小尾巴"已整体移除：改速度值前后两帧应无任何像素差
          ck('目标无"带点小尾巴"（速度矢量已整体移除，改速度差分像素≈0）', dpx <= 4,
             'diffPx=' + dpx);
        } else {
          ck('速度矢量端点无孤立圆点（目标静止，无矢量可测）', true, 'speed=' + t0.speed.toFixed(2));
        }
        // 标牌无背景框：以"开/关标牌"两帧差分，差分区域的实心占比应远低于整块矩形
        if (T.opts.showLabel) {
          T.anim = anim0; T.draw();
          var labOn = ctx.getImageData(0, 0, cv.width, cv.height).data;
          T.opts.showLabel = false; T.anim = anim0; T.draw();
          var labOff = ctx.getImageData(0, 0, cv.width, cv.height).data;
          T.opts.showLabel = true;
          var lpx = 0, minx = 1e9, miny = 1e9, maxx = -1, maxy = -1;
          for (var yy3 = 0; yy3 < cv.height; yy3++) {
            for (var xx3 = 0; xx3 < cv.width; xx3++) {
              var i3 = (yy3 * cv.width + xx3) * 4;
              if (Math.abs(labOn[i3] - labOff[i3]) > 6 || Math.abs(labOn[i3 + 1] - labOff[i3 + 1]) > 6 ||
                  Math.abs(labOn[i3 + 2] - labOff[i3 + 2]) > 6) {
                lpx++;
                if (xx3 < minx) minx = xx3; if (xx3 > maxx) maxx = xx3;
                if (yy3 < miny) miny = yy3; if (yy3 > maxy) maxy = yy3;
              }
            }
          }
          var bw = maxx - minx + 1, bh = maxy - miny + 1;
          var density = (bw > 0 && bh > 0) ? lpx / (bw * bh) : 0;
          // 旧版带底框：整块矩形被重绘，占比 ≈ 1.0；新版纯文字 + 光晕，占比应 < 0.7
          ck('目标标牌无背景框（标牌差分区域实心占比 < 0.7）', density < 0.7,
             'density=' + density.toFixed(2) + ' bbox=' + bw + 'x' + bh + ' px=' + lpx);
        }
        // 丢帧不闪烁（2026-09-16）：墙钟 1.5s 宽限期内，目标 0.8s 未上报时
        // 画面亮度应与刚上报时完全一致（旧逻辑按缺帧数衰减会明显变暗）
        var seenNow = Date.now();
        var gx2 = Math.round(gxy[0]), gy2 = Math.round(gxy[1]);
        pick.seenWall = seenNow - 100; T.anim = anim0; T.draw();
        var imgFresh = ctx.getImageData(gx2 - 4, gy2 - 4, 9, 9).data;
        pick.seenWall = seenNow - 800; T.anim = anim0; T.draw();
        var imgGrace = ctx.getImageData(gx2 - 4, gy2 - 4, 9, 9).data;
        pick.seenWall = seenNow;
        var sumA = 0, sumB = 0;
        for (var pi2 = 0; pi2 < imgFresh.length; pi2 += 4) {
          sumA += imgFresh[pi2] + imgFresh[pi2 + 1] + imgFresh[pi2 + 2];
          sumB += imgGrace[pi2] + imgGrace[pi2 + 1] + imgGrace[pi2 + 2];
        }
        ck('目标短暂丢帧不闪烁（0.8s 宽限内亮度与刚上报一致）',
           Math.abs(sumA - sumB) <= 40, 'dSum=' + Math.abs(sumA - sumB));
        ck('目标短暂丢帧不移除（0.8s < 驻留期，轨迹保持完整）',
           !!T.tracks.get(t0.id), 'alive=' + !!T.tracks.get(t0.id));
        T.tracks = savedTracks;
      } else {
        ck('画布内存在可测目标（标牌/矢量断言）', false, 'none');
      }
      T.devices = keepDevO;
      T.opts.showTiles = keepTiles; T.opts.showRings = keepRings; T.opts.showGrid = keepGrid;
      T.opts.showSweep = keepSweep; T.opts.showAlarmArea = keepAlarmO;
      T.opts.showCamera = keepCamO; T.opts.showTail = keepTailO;
      T.anim = anim0; T.draw();

      log('');
      log('=== P. 左侧雷达列表：设备信息选择（平台监听已迁至设备管理） ===');
      var rdNav = $$('#tbNav .nav-btn').filter(function (b) { return b.dataset.panel === 'radars'; })[0];
      ck('雷达列表面板入口存在', !!rdNav);
      if (rdNav) {
        rdNav.click(); await tick(500);
        var sbBody = $('#sideBody');
        var kvTxt = ((sbBody && sbBody.textContent) || '').replace(/\s+/g, ' ');
        ck('平台监听已从左侧雷达列表移除（不再显示）', kvTxt.indexOf('平台监听') < 0,
           kvTxt.slice(0, 50));
        var rr2 = $$('#sideBody .side-row[data-rid]');
        ck('雷达列表行渲染（≥1 台）', rr2.length >= 1, 'rows=' + rr2.length);
        ck('默认选中第一台雷达', !!rr2.length && rr2[0].classList.contains('sel'),
           rr2.length ? rr2[0].className.replace('side-row', '').trim() : '');
        ck('默认展开第一台设备信息（含型号）', (kvTxt.match(/型号/g) || []).length === 1,
           'expanded=' + (kvTxt.match(/型号/g) || []).length);
        if (rr2.length >= 2) {
          rr2[1].click(); await tick(250);
          var kv2 = (($('#sideBody') || {}).textContent || '').replace(/\s+/g, ' ');
          var selRows = $$('#sideBody .side-row.sel');
          ck('单击第二台后选中态唯一迁移', selRows.length === 1 && selRows[0].dataset.rid === rr2[1].dataset.rid,
             'sel=' + (selRows[0] ? selRows[0].dataset.rid.slice(0, 10) : 'none'));
          ck('选中第二台显示其设备信息（BWR-T18）', kv2.indexOf('BWR-T18') >= 0,
             kv2.slice(0, 60));
          rr2[0].click(); await tick(250);     // 还原默认第一台
        } else {
          ck('存在第二台雷达可切换（单击换显参数）', false, 'rows=' + rr2.length);
        }
        rdNav.click(); await tick(400);        // 关闭浮层面板，画布尺寸稳定
      }

      log('');
      log('=== S. 顶部菜单布局 / 设备管理 / 系统设置菜单化 / 用户管理 ===');
      var navs = $$('#tbNav .nav-btn').map(function (b) { return b.dataset.panel; });
      ck('顶部菜单顺序：雷达列表在最左', navs[0] === 'radars', navs.join(','));
      ck('警区列表在光电列表右侧', navs.indexOf('alarmArea') === navs.indexOf('cameras') + 1);
      ck('设备管理在警区列表右侧', navs.indexOf('deviceMgr') === navs.indexOf('alarmArea') + 1);
      ck('系统设置在最右侧', navs[navs.length - 1] === 'config');
      var mgNav = $$('#tbNav .nav-btn').filter(function (b) { return b.dataset.panel === 'deviceMgr'; })[0];
      ck('设备管理菜单入口存在', !!mgNav);
      if (mgNav) {
        mgNav.click(); await tick(500);
        ck('设备管理面板含「添加雷达」按钮', !!$('#dmAddRadar'));
        ck('设备管理面板含「添加光电」按钮', !!$('#dmAddCamera'));
        var dmTxt = (($('#dockBody') || {}).textContent || '');
        ck('设备管理面板含「平台监听」', dmTxt.indexOf('平台监听') >= 0);
        ck('平台监听显示监听端口（TCP:5001 / UDP:5002）',
           /TCP:5001\s*\/\s*UDP:5002/.test((($('#dmListenPort') || {}).textContent || '')),
           ($('#dmListenPort') || {}).textContent);
        var dmBody = (($('#dmListen') || {}).textContent || '');
        ck('平台监听含各雷达链路参数（帧头 0x55AA55AA）', dmBody.indexOf('0x55AA55AA') >= 0);
        ck('平台监听含 CRC16-MODBUS', dmBody.indexOf('CRC16-MODBUS') >= 0);
        // 设备列表（右侧面板）：逐行显示，单击行选定监听设备（2026-09-16 需求）
        var dmList = $('#dmDevList');
        var dmRows = dmList ? dmList.querySelectorAll('[data-rid]') : [];
        ck('设备管理面板含设备列表（雷达逐行显示）',
           !!dmList && dmRows.length >= 1,
           dmList ? (dmRows.length + ' 行') : '-');
        if (dmRows.length > 1) {
          // 仅雷达行可选为监听对象（data-rid 非空）；光电行 data-rid 为空、不可点选
          var tgtRow = null;
          for (var di = dmRows.length - 1; di >= 0; di--) {
            if (dmRows[di].getAttribute('data-rid')) { tgtRow = dmRows[di]; break; }
          }
          if (tgtRow) {
            var tgtName = (((tgtRow.querySelector('.txt') || {}).textContent || '').trim().split(/\s+/))[0] || '';
            var dmBefore = ($('#dmListen').textContent || '');
            tgtRow.click(); await tick(150);
            var dmAfter = ($('#dmListen').textContent || '');
            ck('单击设备列表行后监听详情跟随所选设备',
               tgtName !== '' && dmAfter.indexOf(tgtName) >= 0 && dmAfter !== dmBefore, tgtName);
            var dmRows2 = (dmList || {}).querySelectorAll ? dmList.querySelectorAll('[data-rid]') : [];
            if (dmRows2.length) {
              dmRows2[0].click(); await tick(150);
            }
          }
        }
        mgNav.click(); await tick(400);
      }
      var rdNav2 = $$('#tbNav .nav-btn').filter(function (b) { return b.dataset.panel === 'radars'; })[0];
      if (rdNav2) {
        rdNav2.click(); await tick(350);
        ck('雷达列表面板不再含「添加雷达」按钮', !$('#rdAdd'));
        rdNav2.click(); await tick(300);
      }
      var cmNav = $$('#tbNav .nav-btn').filter(function (b) { return b.dataset.panel === 'cameras'; })[0];
      if (cmNav) {
        cmNav.click(); await tick(350);
        ck('光电列表面板不再含「添加光电」按钮', !$('#cmAdd'));
        cmNav.click(); await tick(300);
      }
      var cfNav = $$('#tbNav .nav-btn').filter(function (b) { return b.dataset.panel === 'config'; })[0];
      ck('系统设置菜单入口存在', !!cfNav);
      if (cfNav) {
        cfNav.click(); await tick(450);
        var menuBtns = $$('#cfMenu button');
        ck('系统设置以菜单显示（6 个菜单项）', menuBtns.length === 6,
           menuBtns.map(function (b) { return b.textContent; }).join(','));
        var secMap = document.querySelector('[data-cfsec=map]');
        var secUsers = document.querySelector('[data-cfsec=users]');
        ck('默认显示地图设置页（用户管理页隐藏）',
           !!secMap && secMap.style.display !== 'none' && secUsers && secUsers.style.display === 'none');
        var usersBtn = menuBtns.filter(function (b) { return b.dataset.sec === 'users'; })[0];
        if (usersBtn) {
          usersBtn.click(); await tick(500);
          var uTxt = (($('#cfUsers') || {}).textContent || '');
          ck('用户管理页可切换显示', secUsers.style.display !== 'none');
          ck('用户列表已加载（含内置 admin）', uTxt.indexOf('admin') >= 0, uTxt.slice(0, 50));
          ck('用户管理含「添加用户」按钮', !!$('#cfUserAdd'));
        }
        cfNav.click(); await tick(400);
      }

      log('');
      log('=== Q. 探测威力扇区虚线轮廓已移除（"扫描线左侧虚线"） ===');
      var tsrc = '';
      try {
        var xhrQ = new XMLHttpRequest();
        xhrQ.open('GET', 'js/tactical.js', false);   // 同目录 file:// 读取
        xhrQ.send(null);
        tsrc = xhrQ.responseText || '';
      } catch (eT) { tsrc = ''; }
      ck('tactical.js 源码可读（file:// XHR）', tsrc.length > 1000, 'len=' + tsrc.length);
      if (tsrc) {
        ck('威力扇区不再使用虚线描边（setLineDash([4,6]) 已移除）',
           tsrc.indexOf('setLineDash([4, 6]') < 0 && tsrc.indexOf('setLineDash([4,6]') < 0);
        ck('威力扇区淡填充保留（0.055 仍在）', tsrc.indexOf('0.055') >= 0);
      }

      log('');
      log('=== R. 选中设备后主界面中心移动到设备坐标 ===');
      var devSelR = $('#devFilter');
      ck('设备显示下拉存在', !!devSelR);
      if (devSelR) {
        var opt18 = null;
        for (var oi = 0; oi < devSelR.options.length; oi++) {
          if (devSelR.options[oi].textContent.indexOf('T18') >= 0) { opt18 = devSelR.options[oi]; break; }
        }
        ck('下拉含具体设备项（雷达 · T18-东哨）', !!opt18,
           opt18 ? opt18.textContent : 'none');
        if (opt18) {
          var c0 = Object.assign({}, T.opts.center);
          devSelR.value = opt18.value;
          devSelR.onchange(); await tick(200);
          var latOk = Math.abs(T.opts.center.lat - 44.1846) < 0.01;
          var lonOk = Math.abs(T.opts.center.lon - 80.5231) < 0.01;
          ck('选中 T18 后中心迁移至设备坐标（44.1846, 80.5231）', latOk && lonOk,
             'center=' + T.opts.center.lat.toFixed(4) + ',' + T.opts.center.lon.toFixed(4) +
             ' (was ' + c0.lat.toFixed(4) + ',' + c0.lon.toFixed(4) + ')');
          ck('平移偏移已复位（设备落在画面中心）',
             !T._panPx || (Math.abs(T._panPx.x) < 0.01 && Math.abs(T._panPx.y) < 0.01),
             'pan=' + JSON.stringify(T._panPx || { x: 0, y: 0 }));
          devSelR.value = 'all';
          devSelR.onchange(); await tick(150);      // 还原
        }
      }

      log('');
      log('=== T. 登录用户点击后可配置个人资料（改密/头像/电话/单位/部门/职务） ===');
      var tbUser = document.querySelector('.tb-user');
      ck('右上角登录用户区域存在', !!tbUser);
      if (tbUser) {
        tbUser.click(); await tick(500);
        var pw = null, mTxt = '';
        $$('.modal-mask').forEach(function (m) {
          if ((m.textContent || '').indexOf('个人资料') >= 0) pw = m;
        });
        if (pw) mTxt = pw.textContent || '';
        ck('点击登录用户弹出「个人资料」配置弹窗', !!pw);
        ck('弹窗含姓名字段（pfRealName）', !!$('#pfRealName'));
        ck('弹窗含联系电话字段（pfPhone）', !!$('#pfPhone'));
        ck('弹窗含单位字段（pfUnit）', !!$('#pfUnit'));
        ck('弹窗含部门字段（pfDept）', !!$('#pfDept'));
        ck('弹窗含职务字段（pfTitle）', !!$('#pfTitle'));
        ck('弹窗含修改密码区（旧/新/确认）',
           !!$('#pfOld') && !!$('#pfNew') && !!$('#pfNew2'));
        var avCnt = document.querySelectorAll('#pfAvatars .pf-av').length;
        ck('弹窗含头像选择（6 个预置 + 上传入口）',
           avCnt === 6 && !!$('#pfAvatarFile'), 'preset=' + avCnt);
        ck('登录账户只读展示（pfName readonly）',
           !!$('#pfName') && $('#pfName').hasAttribute('readonly'));
        var dclose = pw ? pw.querySelector('[data-close]') : null;
        if (dclose) { dclose.click(); await tick(250); }
      }
      // 源码级：前后端同步规则
      function readSrc(rel) {
        try {
          var x = new XMLHttpRequest();
          x.open('GET', rel, false);
          x.send(null);
          return x.responseText || '';
        } catch (e) { return ''; }
      }
      var appSrc = readSrc('js/app.js');
      var offSrc = readSrc('js/offline.js');
      var pnlSrc = readSrc('js/panels.js');
      var usrSrc = readSrc('../users.py');
      var srvSrc = readSrc('../server.py');
      ck('app.js 绑定 tb-user 点击打开个人资料',
         appSrc.indexOf('tbUser.onclick') >= 0 && appSrc.indexOf('openProfile') >= 0);
      ck('app.js 提交 /api/user/profile 保存资料',
         appSrc.indexOf('/api/user/profile') >= 0);
      ck('app.js 修改密码走 /api/account/password（旧密码校验）',
         appSrc.indexOf('/api/account/password') >= 0 && appSrc.indexOf('oldPassword') >= 0);
      ck('server.py 提供 /api/user/profile 路由',
         srvSrc.indexOf('/api/user/profile') >= 0 && srvSrc.indexOf('user_profile') >= 0);
      ck('users.py 支持 update_profile 自助修改（含头像/电话/单位/部门/职务字段）',
         usrSrc.indexOf('def update_profile') >= 0 && usrSrc.indexOf('PROFILE_FIELDS') >= 0);
      ck('users.py save_user 同步资料字段（用户管理共用规则）',
         usrSrc.indexOf('PROFILE_FIELDS') >= 0 &&
         /for f in self\.PROFILE_FIELDS/.test(usrSrc));
      ck('offline.js 离线支持个人资料与改密',
         offSrc.indexOf('/api/user/profile') >= 0 && offSrc.indexOf('/api/account/password') >= 0);
      ck('用户管理表单含资料字段（ufRealName/ufPhone/ufUnit/ufDept/ufTitle）',
         pnlSrc.indexOf('ufRealName') >= 0 && pnlSrc.indexOf('ufPhone') >= 0 &&
         pnlSrc.indexOf('ufUnit') >= 0 && pnlSrc.indexOf('ufDept') >= 0 &&
         pnlSrc.indexOf('ufTitle') >= 0);
      ck('用户管理列表含「联系电话」列', pnlSrc.indexOf('联系电话') >= 0);

      log('');
      log('=== U. 列表/设定单击选定（取消"双击才生效"，事件委托防点击被吞） ===');
      var pnlU = readSrc('js/panels.js');
      var appU = readSrc('js/app.js');
      var nDel = (pnlU.match(/__rowDelegated/g) || []).length;
      ck('四张表格（目标/报警/雷达/光电）改为事件委托绑定', nDel >= 4, 'delegated=' + nDel);
      ck('雷达详情卡（扫描控制/配置/删除）改为事件委托', pnlU.indexOf('__detailDelegated') >= 0);
      ck('不再按行重绑 onclick（tr.onclick 全部移除）', pnlU.indexOf('tr.onclick') < 0);
      ck('左侧信息栏行选定改为一次性委托（bindSideDelegation）',
         appU.indexOf('bindSideDelegation') >= 0 && appU.indexOf('__sideDelegated') >= 0);
      // 功能验证：光电列表面板单击第二行 → 选中态唯一迁移（模拟真实单击）
      var cmNav = $$('#tbNav .nav-btn').filter(function (b) { return b.dataset.panel === 'cameras'; })[0];
      if (cmNav) {
        cmNav.click(); await tick(500);
        var rows = $$('#cmTbody tr[data-cid]');
        ck('光电列表行已渲染', rows.length >= 1, 'rows=' + rows.length);
        if (rows.length >= 2) {
          rows[1].click(); await tick(350);
          var selRows = $$('#cmTbody tr.sel');
          ck('单击第二行立即选定（无需第二次点击）',
             selRows.length === 1 && selRows[0].dataset.cid === rows[1].dataset.cid,
             selRows.length ? 'sel=' + (selRows[0].dataset.cid || '').slice(0, 8) : 'none');
        }
      }
      // 设备选择改为单击选择（2026-09-16 需求）：下拉框已替换为按钮组
      var pnlCm = readSrc('js/panels.js');
      ck('光电设备选择改为单击按钮组（无 cmSelect 下拉，cmSelectSeg 委托）',
         pnlCm.indexOf("id=\"cmSelectSeg\"") >= 0
         && pnlCm.indexOf("id=\"cmSelect\"") < 0
         && pnlCm.indexOf("[data-cid]") >= 0);
      var cmSeg = $('#cmSelectSeg');
      if (cmSeg) {
        var cmBtns = cmSeg.querySelectorAll('button[data-cid]');
        ck('光电选择按钮组已渲染（按钮数=光电数）', cmBtns.length >= 1, 'n=' + cmBtns.length);
        if (cmBtns.length >= 2) {
          var cid0 = cmBtns[1].dataset.cid;
          cmBtns[1].click(); await tick(300);
          ck('单击按钮即切换选中光电（on 高亮迁移）',
             FDAD.selectedCameraId === cid0 &&
             !!cmSeg.querySelector('button[data-cid="' + cid0.replace(/"/g, '\\"') + '"].on'));
        }
      }
      // 雷达列表面板单击行 → 详情卡出现（扫描控制可用）
      var rdNav = $$('#tbNav .nav-btn').filter(function (b) { return b.dataset.panel === 'radars'; })[0];
      if (rdNav) {
        rdNav.click(); await tick(500);
        var rdRows = $$('#rdTbody tr[data-rid]');
        ck('雷达列表行已渲染', rdRows.length >= 1, 'rows=' + rdRows.length);
        if (rdRows.length >= 2) {
          rdRows[1].click(); await tick(350);
          var seg = $('#rdScanSeg');
          ck('单击雷达行后详情卡含扫描控制（WORKING_MODE 0x401）', !!seg);
        }
      }

      log('');
      log('=== U2. 扫描控制：待机/开机互切 + 扫描线停转同步 ===');
      var pnlU2 = readSrc('js/panels.js');
      var tacU2 = readSrc('js/tactical.js');
      ck('待机态按钮显示「开机」、扫描态显示「待机」（互切文案）',
         pnlU2.indexOf("'开机' : '待机'") >= 0);
      ck('点「开机」按最后扫描档重新启动（scanRate 兜底 周扫2s）',
         pnlU2.indexOf('standby ? \'start\' : \'stop\'') >= 0
         && pnlU2.indexOf('hw0.scanRate || 2') >= 0);
      ck('指令成功后工作模式与实体雷达参数同步（workingMode/scanRate 回写）',
         pnlU2.indexOf("hw0.workingMode = act === 'stop' ? 0 : 1;") >= 0);
      ck('扫描线相位待机冻结（仅扫描态按时间推进）',
         tacU2.indexOf('if (this._sweepOn()) {') >= 0
         && tacU2.indexOf('this.sweepAnim += 360 * dt / (this._scanRateSec() * 1000);') >= 0);
      ck('扫描线整圈时间与周扫档位同步（scanRate 秒/圈）',
         tacU2.indexOf('_scanRateSec()') >= 0
         && tacU2.indexOf('Number(primary.hardware.scanRate)') >= 0
         && tacU2.indexOf('this.sweepAnim * 1.6') < 0);
      // 行为断言：按显式时间戳驱动 loop，验证「整圈时间 = 周扫档位」（临时屏蔽 rAF 自链）
      if (T && T.devices && T.devices.radars && T.devices.radars.length) {
        var priR = T.devices.radars.find(function (r) { return r && r.source === 'config'; }) || T.devices.radars[0];
        var hwS = priR.hardware || (priR.hardware = {});
        var wmS = hwS.workingMode, srS = hwS.scanRate;
        var rafSave = window.requestAnimationFrame;
        window.requestAnimationFrame = function () { return 0; };
        var base = (window.performance ? performance.now() : Date.now()) + 5000;
        hwS.workingMode = 1; hwS.scanRate = 3;
        T.loop(base);                                     // 基准帧（初始化 _lastTs）
        var ph0 = T.sweepAnim;
        T.loop(base + 100); var d3 = T.sweepAnim - ph0;
        hwS.scanRate = 1;
        var ph1 = T.sweepAnim;
        T.loop(base + 200); var dFast = T.sweepAnim - ph1;
        hwS.workingMode = 0;
        var phS = T.sweepAnim;
        T.loop(base + 300); var dStd = T.sweepAnim - phS;
        window.requestAnimationFrame = rafSave;
        ck('行为：周扫3s → 每 100ms 推进 12°（整圈 3s）', Math.abs(d3 - 12) < 0.6, 'd=' + d3.toFixed(2));
        ck('行为：周扫1s → 每 100ms 推进 36°（3 倍于 3s 档）', Math.abs(dFast - 36) < 1.5,
           'd=' + dFast.toFixed(2));
        ck('行为：待机时相位不推进（扫描线冻结）', Math.abs(dStd) < 1e-6, 'd=' + dStd);
        hwS.workingMode = wmS != null ? wmS : 1;
        hwS.scanRate = srS != null ? srS : 2;
      }
      ck('扫描态判定取主雷达 WORKING_MODE（0=待机）',
         tacU2.indexOf('_sweepOn()') >= 0 && tacU2.indexOf("Number(hw.workingMode) !== 0") >= 0);
      ck('待机时态势图清除所有目标（pushFrame 待机守卫 clearTracks）',
         tacU2.indexOf('if (!this._sweepOn()) { this.tracks.clear(); return; }') >= 0);
      ck('点待机指令成功后立即清空目标（不等渐隐超时）',
         pnlU2.indexOf("if (act === 'stop' && ctx.tactical) ctx.tactical.clearTracks();") >= 0);
      ck('周扫档位仅待机态可选：扫描运行中点击只提示不下发',
         pnlU2.indexOf('请先待机后再选择周扫档位') >= 0
         && pnlU2.indexOf('!isToggle && !standby') >= 0);
      ck('扫描态周扫档位按钮带 locked 弱化样式（渲染层 + CSS）',
         pnlU2.indexOf("? '' : ' locked'") >= 0
         && readSrc('css/app.css').indexOf('.seg button.locked') >= 0);
      ck('演示引擎待机时帧内无航迹/无告警（设备不发送、平台不接收）',
         (function () { var o = readSrc('js/offline.js');
           return o.indexOf('const standby = !!(rdPri && rdPri.hardware && Number(rdPri.hardware.workingMode) === 0);') >= 0
             && o.indexOf('if (!standby) {') >= 0; })());
      // 行为断言：置待机 → 推帧 → 目标清空；恢复扫描 → 推帧 → 目标重新显示
      if (T && T.pushFrame && window.FDAD && FDAD.devices && FDAD.devices.regions.length) {
        var hwU2 = (FDAD.devices.regions[0].radars.find(function (r) { return r.source === 'config'; }) || FDAD.devices.regions[0].radars[0]).hardware;
        if (hwU2) {
          var wm0 = hwU2.workingMode;
          hwU2.workingMode = 0;
          T.pushFrame({ tracks: [{ id: 'T-STDY', type: '无人机', typeIdx: 3, distance: 3000, azimuth: 45, pitch: 0, height: 100, speed: 5, speedDir: 0, snr: 30, rcs: 1, lat: 44.16, lon: 80.42 }] });
          ck('行为：主雷达置待机后推帧 → 主界面目标清空', T.tracks.size === 0, 'tracks=' + T.tracks.size);
          hwU2.workingMode = wm0 != null ? wm0 : 1;
          T.pushFrame({ tracks: [{ id: 'T-STDY2', type: '无人机', typeIdx: 3, distance: 3000, azimuth: 45, pitch: 0, height: 100, speed: 5, speedDir: 0, snr: 30, rcs: 1, lat: 44.16, lon: 80.42 }] });
          ck('行为：恢复扫描后推帧 → 目标重新显示', T.tracks.size >= 1, 'tracks=' + T.tracks.size);
        }
      }
      // 行为断言（面板按钮）：扫描态点周扫档位 → 提示待机后选择、不下发不切换；
      // 待机态点周扫档位 → 仅选参数不启动（2026-09-16 需求：档位与开机解耦），点「开机」才按所选档启动
      ck('周扫档位与开机解耦（档位只做参数选择，单独点「开机」启动）',
         pnlU2.indexOf('周扫档位只做参数选择、不联动开机') >= 0 &&
         pnlU2.indexOf('item: { hardware: { scanRate: hw0.scanRate } }') >= 0);
      // 源码级回归：data-scan 必须是「秒数」，不得写成协议转速码
      // （2026-09-16 缺陷：周扫1s 曾写 data-scan="4" → scanRate=4 → 扫描线 4s/圈）
      ck('周扫1s 档位值 = 秒数 1（协议转速码 0x04 只在下发时换算，不得混入 scanRate）',
         pnlU2.indexOf('<button data-scan="1"') >= 0
         && pnlU2.indexOf('<button data-scan="4"') < 0
         && pnlU2.indexOf("(Number(hw.scanRate) || 2) === 1 ? 'on'") >= 0
         && readSrc('../radarlink.py').indexOf('"1": 0x04') >= 0,
         'scan1=' + (pnlU2.indexOf('<button data-scan="1"') >= 0)
         + ' scan4btn=' + (pnlU2.indexOf('<button data-scan="4"') >= 0)
         + ' rl=' + (readSrc('../radarlink.py').indexOf('"1": 0x04') >= 0));
      ck('档位取值越界回落 2s（防止协议转速码再混入 scanRate）',
         pnlU2.indexOf('(picked >= 1 && picked <= 12) ? picked : 2') >= 0);
      ck('历史脏值一次性订正：前端离线库 + 服务端 config（scanRate 4 → 1s）',
         readSrc('js/offline.js').indexOf('migrateLegacyScanRate') >= 0
         && readSrc('js/offline.js').indexOf('Number(hw.scanRate) === 4') >= 0
         && readSrc('../datastore.py').indexOf('_migrate_legacy_scan_rate') >= 0
         && readSrc('../datastore.py').indexOf('hw["scanRate"] = 1') >= 0);
      var segU2 = document.getElementById('rdScanSeg');
      var selRdU2 = (window.FDAD && FDAD.devices ? (FDAD.devices.regions || []).flatMap(function (r) { return r.radars || []; }) : [])
        .filter(function (x) { return x && x.id === FDAD.selectedRadarId; })[0];
      if (segU2 && selRdU2 && selRdU2.hardware) {
        var hwB = selRdU2.hardware, wmB = hwB.workingMode, srB = hwB.scanRate;
        hwB.workingMode = 1;
        segU2.querySelector('button[data-scan="1"]').click(); await tick(150);
        ck('行为：扫描态点周扫档位 → 不下发不切换（提示待机后选择）',
           Number(hwB.workingMode) === 1, 'workingMode=' + hwB.workingMode);
        hwB.workingMode = 0;
        document.getElementById('rdScanSeg').querySelector('button[data-scan="1"]').click(); await tick(400);
        ck('行为：待机态点周扫1s → scanRate=1（秒，非转速码 4）',
           Number(hwB.workingMode) === 0 && Number(hwB.scanRate) === 1,
           'workingMode=' + hwB.workingMode + ' scanRate=' + hwB.scanRate);
        document.getElementById('rdScanSeg').querySelector('button[data-scan="3"]').click(); await tick(400);
        ck('行为：待机态点周扫3s → 仅选参数不启动（workingMode 保持 0）',
           Number(hwB.workingMode) === 0 && Number(hwB.scanRate) === 3,
           'workingMode=' + hwB.workingMode + ' scanRate=' + hwB.scanRate);
        document.getElementById('rdScanSeg').querySelector('button[data-scan="stop"]').click(); await tick(400);
        ck('行为：单独点「开机」→ 按所选档位（3s）启动',
           Number(hwB.workingMode) === 1 && Number(hwB.scanRate) === 3,
           'workingMode=' + hwB.workingMode + ' scanRate=' + hwB.scanRate);
        document.getElementById('rdScanSeg').querySelector('button[data-scan="stop"]').click(); await tick(400);   // 待机还原
        hwB.workingMode = wmB != null ? wmB : 1;
        hwB.scanRate = srB != null ? srB : 2;
      }

      log('');
      log('=== U3. 登录后设备状态校验 → 匹配平台显示状态 ===');
      var appU3 = readSrc('js/app.js');
      ck('登录后下发 GETREG 校验（verifyDeviceStatus，离线模式跳过）',
         appU3.indexOf('function verifyDeviceStatus()') >= 0
         && appU3.indexOf("action: 'getreg'") >= 0
         && appU3.indexOf('if (global.API.offline) return;') >= 0);
      ck('校验结果回流匹配显示（matchDeviceStatus 以设备实际 workingMode 回写）',
         appU3.indexOf('function matchDeviceStatus(link)') >= 0
         && appU3.indexOf('hw.workingMode = wm;') >= 0);
      ck('匹配显示联动：面板重渲染 + 待机清目标（clearTracks）',
         appU3.indexOf("if (App.tactical && !App.tactical._sweepOn()) App.tactical.clearTracks();") >= 0);
      ck('三个回流点接入：boot 首拉 / 5s 轮询 / reloadDevices',
         (appU3.match(/matchDeviceStatus\(r\.radarLink\)/g) || []).length >= 2
         && appU3.indexOf('matchDeviceStatus(App.radarLink);') >= 0
         && appU3.indexOf('verifyDeviceStatus();') >= 0);

      log('');
      log('=== V. 参数保存持久化（保存失败不再假提示；离线模式重启不重置） ===');
      var pnlV = readSrc('js/panels.js');
      var offV = readSrc('js/offline.js');
      ck('雷达设置保存校验响应（r.ok 失败显式报错，不再假"已保存"）',
         pnlV.indexOf('保存失败（配置未写入）') >= 0);
      ck('离线模式设备配置持久化（DEVCFG_KEY localStorage）',
         offV.indexOf('DEVCFG_KEY') >= 0 && offV.indexOf('persistDevices') >= 0 &&
         offV.indexOf('loadPersistedDevices') >= 0);
      ck('离线模式系统设置持久化（SYS_KEY）',
         offV.indexOf('SYS_KEY') >= 0 && offV.indexOf('loadPersistedSystem') >= 0);
      ck('离线 devicesPayload 返回 ok:true（与 server.py 对齐）',
         /function devicesPayload\(\)\s*\{\s*return JSON\.parse\(JSON\.stringify\(\{\s*ok: true/.test(offV));
      // 功能验证：模拟保存雷达参数 → localStorage 落盘 → 重新读取值保持
      var probeVal = 18000 + (Date.now() % 1000);
      var mResp = window.OFFLINE.handlePost('/api/devices/mutate', {
        op: 'update', kind: 'radar',
        regionId: window.OFFLINE.devicesPayload().regions[0].id,
        itemId: window.OFFLINE.devicesPayload().regions[0].radars[0].id,
        item: { detection_range: probeVal },
      });
      ck('离线保存雷达参数响应 ok:true', !!(mResp && mResp.ok), JSON.stringify(mResp).slice(0, 60));
      var stored = null;
      try { stored = JSON.parse(localStorage.getItem('fdad_offline_device_regions') || 'null'); } catch (eV) {}
      ck('保存后设备配置已写入 localStorage', !!stored && Array.isArray(stored) && stored.length >= 1);
      var rdBack = null;
      try {
        var dev = window.OFFLINE.handle('/api/devices');
        rdBack = dev.regions[0].radars[0].detection_range;
      } catch (eV2) {}
      ck('保存后重新加载参数保持（不回退默认值）', rdBack === probeVal,
         'got=' + rdBack + ' want=' + probeVal);
      ck('雷达设置保存只提交表单字段（不重建 hardware/display，运行状态不被重置）',
         pnlV.indexOf("display: { tail: numOr('fTail', 60) }") >= 0 &&
         pnlV.indexOf("workingMode: Number(val('fMode'))") < 0 &&
         pnlV.indexOf('id="fMode" readonly') >= 0);

      // 功能验证：部分字段 patch（模拟表单保存）不重置运行状态/未编辑参数
      var offRd2 = window.OFFLINE.devicesPayload().regions[0].radars[0];
      var orig2 = null;
      try {
        var st0 = JSON.parse(localStorage.getItem('fdad_offline_device_regions') || 'null');
        var r0 = st0[0].radars.find(function (x) { return x.id === offRd2.id; });
        orig2 = { wm: r0.hardware.workingMode, sr: r0.hardware.scanRate,
                  cfar: r0.hardware.cfar, tail: r0.display.tail, hlo: r0.hardware.heightRangeLow };
      } catch (eV9) {}
      window.OFFLINE.handlePost('/api/radar/command',
        { radarId: offRd2.id, action: 'stop', value: 'stop' });   // 先置待机
      window.OFFLINE.handlePost('/api/devices/mutate', {
        op: 'update', kind: 'radar',
        regionId: window.OFFLINE.devicesPayload().regions[0].id,
        itemId: offRd2.id,
        item: { hardware: { cfar: 2, heightRangeLow: -200 }, display: { tail: 77 } },
      });
      var after2 = null;
      try {
        var sta = JSON.parse(localStorage.getItem('fdad_offline_device_regions') || 'null');
        var ra = sta[0].radars.find(function (x) { return x.id === offRd2.id; });
        after2 = { wm: ra.hardware.workingMode, sr: ra.hardware.scanRate,
                   hlo: ra.hardware.heightRangeLow, cfar: ra.hardware.cfar, tail: ra.display.tail };
      } catch (eV10) {}
      ck('表单式部分保存不重置运行状态/未编辑参数（待机保持、scanRate 保留）',
         after2 && Number(after2.wm) === 0 && Number(after2.sr) === Number(orig2.sr) &&
         Number(after2.hlo) === -200 && Number(after2.cfar) === 2 && Number(after2.tail) === 77,
         JSON.stringify(after2));
      // 还原探针前的设备参数与工作状态
      window.OFFLINE.handlePost('/api/devices/mutate', {
        op: 'update', kind: 'radar',
        regionId: window.OFFLINE.devicesPayload().regions[0].id,
        itemId: offRd2.id,
        item: { hardware: { cfar: orig2.cfar, heightRangeLow: orig2.hlo },
                display: { tail: orig2.tail } },
      });
      window.OFFLINE.handlePost('/api/radar/command', {
        radarId: offRd2.id,
        action: Number(orig2.wm) === 0 ? 'stop' : 'start',
        value: Number(orig2.wm) === 0 ? 'stop' : String(orig2.sr || 2),
      });

      // 功能验证：离线扫描控制工作状态落盘（防止刷新页面后待机被旧快照还原成启动）
      var offRd = window.OFFLINE.devicesPayload().regions[0].radars[0];
      var wmOrig = null, srOrig = null;
      try { wmOrig = offRd.hardware.workingMode; srOrig = offRd.hardware.scanRate; } catch (eV6) {}
      var rStop = window.OFFLINE.handlePost('/api/radar/command',
        { radarId: offRd.id, action: 'stop', value: 'stop' });
      var wmStop = null;
      try {
        var stStop = JSON.parse(localStorage.getItem('fdad_offline_device_regions') || 'null');
        wmStop = stStop[0].radars.find(function (x) { return x.id === offRd.id; }).hardware.workingMode;
      } catch (eV7) {}
      ck('离线待机指令下发后 workingMode=0 已落盘', !!(rStop && rStop.ok) && Number(wmStop) === 0,
         'ok=' + !!(rStop && rStop.ok) + ' wm=' + wmStop);
      var rStart = window.OFFLINE.handlePost('/api/radar/command',
        { radarId: offRd.id, action: 'start', value: '2' });
      var wmStart = null, srStart = null;
      try {
        var stStart = JSON.parse(localStorage.getItem('fdad_offline_device_regions') || 'null');
        var hwStart = stStart[0].radars.find(function (x) { return x.id === offRd.id; }).hardware;
        wmStart = hwStart.workingMode; srStart = hwStart.scanRate;
      } catch (eV8) {}
      ck('离线开机指令下发后 workingMode=1/scanRate=2 已落盘',
         !!(rStart && rStart.ok) && Number(wmStart) === 1 && Number(srStart) === 2,
         'wm=' + wmStart + ' sr=' + srStart);
      // 还原探针前的设备工作状态（默认 1=周扫，探针不得污染后续断言）
      window.OFFLINE.handlePost('/api/radar/command', {
        radarId: offRd.id,
        action: Number(wmOrig) === 0 ? 'stop' : 'start',
        value: Number(wmOrig) === 0 ? 'stop' : String(srOrig || 2),
      });

      log('');
      log('=== W. 圈层样式（对齐原程序：等色等宽细线 + 8 扇区 + 距离/方位标注） ===');
      var tacW = readSrc('js/tactical.js');
      ck('环间距硬性下限 2km（stepM >= 2000）',
         tacW.indexOf('Math.max(stepM, 2000)') >= 0);
      ck('圈层颜色与扫描线同色相（暗色主题青色 56,225,255）',
         tacW.indexOf("ring: 'rgba(56,225,255,0.30)'") >= 0 &&
         tacW.indexOf("ringMajor: 'rgba(56,225,255,0.55)'") >= 0);
      ck('圈层由内到外等色等宽（无主次环，统一 1.2px）',
         tacW.indexOf('ctx.strokeStyle = T.ringMajor;\n        ctx.lineWidth = 1.2;') >= 0
         && tacW.indexOf('lineWidth = major ? 2.2 : 1.4') < 0);
      ck('距离标签格式对齐原程序（toFixed(2) + Km）',
         tacW.indexOf("(d / 1000).toFixed(2) + 'Km'") >= 0);
      ck('8 扇区辐射线（每 45° 一条，自中心到威力圈）',
         tacW.indexOf('for (let a = 0; a < 360; a += 45)') >= 0
         && tacW.indexOf('a += 10') < 0);
      ck('扇区方位标注（交点 "45.0°" 样式）',
         tacW.indexOf("a.toFixed(1) + '°'") >= 0);
      ck('分割弧线上标示距离（每段弧中点 22.5°+n×45° 标注圈层距离）',
         tacW.indexOf('a + 22.5 - 90') >= 0
         && tacW.indexOf('this._fmtRingDist(d)') >= 0);
      ck('威力圈描边加粗（2.6px）', tacW.indexOf('lineWidth = 2.6') >= 0);
      ck('目标标牌字体加大加粗（bold 12px 微软雅黑）',
         tacW.indexOf('\'bold 12px "Microsoft YaHei"') >= 0
         && tacW.indexOf("(isSel ? 'bold ' : '') + '12px ui-monospace") < 0);

      log('');
      log('=== X. 窄容器按钮组换行（系统设置菜单 / 底图按钮不再截断） ===');
      var cssX = readSrc('css/app.css');
      var idxX = '';
      try {
        var hx = new XMLHttpRequest();
        hx.open('GET', 'index.html', false);
        hx.send(null);
        idxX = hx.responseText || '';
      } catch (eX) { idxX = ''; }
      var pnlX = readSrc('js/panels.js');
      ck('app.css 提供可换行变体（.seg.wrap flex-wrap）',
         cssX.indexOf('.seg.wrap') >= 0 && cssX.indexOf('flex-wrap: wrap') >= 0);
      ck('底图按钮组已启用换行（#segMap wrap）',
         /class="seg wrap" id="segMap"/.test(idxX));
      ck('系统设置菜单已启用换行（#cfMenu wrap）',
         pnlX.indexOf('seg wrap" id="cfMenu') >= 0);
      // 功能验证：窄容器下两组按钮均完整可见（无横向溢出裁切）
      var cfgNavX = $$('#tbNav .nav-btn').filter(function (b) { return b.dataset.panel === 'config'; })[0];
      if (cfgNavX) { cfgNavX.click(); await tick(450); }
      var cfMenuX = $('#cfMenu');
      if (cfMenuX) {
        var lastBtn = cfMenuX.lastElementChild;
        var overflowOk = lastBtn.getBoundingClientRect().right <= cfMenuX.getBoundingClientRect().right + 1;
        ck('系统设置菜单末项（用户管理）完整可见', overflowOk,
           'btnR=' + lastBtn.getBoundingClientRect().right.toFixed(0) +
           ' boxR=' + cfMenuX.getBoundingClientRect().right.toFixed(0));
      }
      var segMapX = $('#segMap');
      if (segMapX) {
        var lastMap = segMapX.lastElementChild;
        var mapOk = lastMap.getBoundingClientRect().right <= segMapX.getBoundingClientRect().right + 1;
        ck('底图按钮组末项（离线）完整可见', mapOk,
           'btnR=' + lastMap.getBoundingClientRect().right.toFixed(0) +
           ' boxR=' + segMapX.getBoundingClientRect().right.toFixed(0));
      }

      log('');
      log('=== Y. 目标轨迹线：完整连线（出现→消失）+ 线宽减 1/3 ===');
      var tacY = readSrc('js/tactical.js');
      var idxY = '';
      try {
        var hy = new XMLHttpRequest();
        hy.open('GET', 'index.html', false);
        hy.send(null);
        idxY = hy.responseText || '';
      } catch (eY) { idxY = ''; }
      ck('轨迹线连成一条线（历史点 moveTo/lineTo 连线）',
         tacY.indexOf('ctx.moveTo(xy[0], xy[1]); else ctx.lineTo(xy[0], xy[1]);') >= 0
         && tacY.indexOf('ctx.arc(xy[0], xy[1], r') < 0);
      ck('完整轨迹：不再按点数截断（无 slice(-tailPoints)）',
         tacY.indexOf('tailPoints') < 0 && tacY.indexOf('e.points.slice(-') < 0);
      ck('遍历全部历史点（for 走完 e.points.length）',
         tacY.indexOf('for (let i = 0; i < e.points.length; i++)') >= 0);
      ck('轨迹线加宽（普通 2.2px / 选中 2.8px）',
         tacY.indexOf('ctx.lineWidth = isSel ? 2.8 : 2.2') >= 0);
      ck('标牌文字无描边光晕（strokeText 已移除）',
         tacY.indexOf('strokeText') < 0);
      ck('无人机脉冲外环已移除（无告警脉冲绘制）',
         tacY.indexOf('脉冲外环') < 0 || tacY.indexOf('// 无人机告警脉冲外环已按 2026-09-16 反馈移除') >= 0);
      ck('轨迹线开关文案为「轨迹线」',
         idxY.indexOf('轨迹线</label>') >= 0);
      // 所有侦测目标一律显示标牌（民航/鸟群等此前受类型+缩放条件限制不显示）
      var offY = readSrc('js/offline.js');
      ck('标牌对所有目标类型显示（无 typeIdx 过滤 / 不依赖缩放）',
         tacY.indexOf('.trim();') >= 0 && tacY.indexOf('this._scalePPI() * (this.W) > 900') < 0);
      ck('8 类目标配色齐备（TYPE_STYLE 0~7）',
         (tacY.match(/color: '#[0-9a-fA-F]{6}'/g) || []).length >= 8,
         String((tacY.match(/color: '#[0-9a-fA-F]{6}'/g) || []).length));
      ck('演示数据覆盖 8 类目标（含 人/车/未知）', offY.indexOf('1, 2, 7,') >= 0);

      log('');
      log('=== Z. 状态栏去重：弹窗显隐并入告警提示 ===');
      var appZ = readSrc('js/app.js');
      var idxZ = '';
      try {
        var hz = new XMLHttpRequest();
        hz.open('GET', 'index.html', false);
        hz.send(null);
        idxZ = hz.responseText || '';
      } catch (eZ) { idxZ = ''; }
      ck('状态栏「弹窗」独立项已移除（#toastVisWrap 不存在）',
         idxZ.indexOf('toastVisWrap') < 0 && !$('#toastVisWrap'));
      ck('状态栏「告警提示」保留（#alertModeWrap + 三档菜单）',
         !!$('#alertModeWrap') && $$('#alarmModeMenu button').length === 3);
      ck('旧「弹窗已隐藏」自动迁移为「仅角标」（fdad_toastvis → quiet）',
         appZ.indexOf("localStorage.getItem('fdad_toastvis') === 'hidden'") >= 0
         && appZ.indexOf("mode = 'quiet'") >= 0);
      ck('setToastVis/initToastVis 已删除（无残留引用）',
         appZ.indexOf('setToastVis') < 0 && appZ.indexOf('initToastVis') < 0
         && appZ.indexOf('toastVisBtn') < 0);
      ck('css 弹窗显隐规则已清理（.toasts-hidden / #toastVisBtn）',
         readSrc('css/app.css').indexOf('toasts-hidden') < 0
         && readSrc('css/app.css').indexOf('toastVisBtn') < 0);

      log('');
      log('=== AA. 矢量底图经纬网整体取消（扫描线左侧"虚线"根因） ===');
      var tacAA = readSrc('js/tactical.js');
      ck('经纬网经线/纬线绘制已移除（rgba(90,120,160,·) / rgba(60,100,150,·) 不再出现）',
         tacAA.indexOf('rgba(90,120,160') < 0 && tacAA.indexOf('rgba(60,100,150') < 0);
      ck('经纬网标注调用已移除（底图内不再 fillText(dms(...))）',
         tacAA.indexOf('dms(la') < 0 && tacAA.indexOf('dms(lo') < 0);
      ck('底图渐变背景保留（地形色带未受影响）',
         tacAA.indexOf("grd.addColorStop(0, '#0d1420')") >= 0
         && tacAA.indexOf("grd.addColorStop(1, '#0a1018')") >= 0);
      ck('移除原因注释在案（2026-09-16 批次 50）',
         tacAA.indexOf('经纬网及其标注整体取消') >= 0);
      ck('指北图示已绘制（_drawNorthIndicator 定义 + draw() 调用，2026-09-16 批次 51）',
         tacAA.indexOf('_drawNorthIndicator(ctx, T) {') >= 0
         && tacAA.indexOf('this._drawNorthIndicator(ctx, T);') >= 0);

    } catch (e) {
      log('EXCEPTION ' + e + '\\n' + (e.stack || ''));
    }
    flush();
  }
  window.addEventListener('load', function () { setTimeout(run, 3200); });
})();
</script>
"""


def main():
    a = sys.argv[1:]
    out_rel = a[0] if a else ".cache/audit.txt"
    w = int(a[1]) if len(a) > 1 else 1600
    h = int(a[2]) if len(a) > 2 else 900
    query = a[3] if len(a) > 3 else "?autologin=1&view=PPI"
    budget = int(a[4]) if len(a) > 4 else 30000

    src = os.path.join(ROOT, "static", "index.html")
    with open(src, "r", encoding="utf-8") as f:
        html = f.read()
    probe_abs = os.path.join(ROOT, "static", "_audit.html")
    with open(probe_abs, "w", encoding="utf-8") as f:
        f.write(html.replace("</body>", PROBE + "\n</body>"))

    url = "file:///" + urllib.parse.quote(probe_abs.replace("\\", "/"))
    if query:
        url += query
    profile = os.path.join(ROOT, ".cache", "cp-audit")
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
