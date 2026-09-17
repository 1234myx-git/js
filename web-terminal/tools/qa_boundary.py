# -*- coding: utf-8 -*-
"""QA 边界/回归探针（严过关）—— 攻击"签名渲染"最可能的回归点。

覆盖：
  B1 选中项高亮随点击切换
  B2 警区数量变化（添加/删除）后列表仍正确刷新
  B3 3+ 警区混合启停状态一致（数据层 / 列表徽标 / 渲染层三方对齐）
  B4 停用→删除 / 快速停用+删除
  B5 绘制按钮（添加/开始/撤销/完成/重置）仍可点且不抛异常
  B6 刷新持久化（offline 内存态，说明型）

用法：
    python tools/qa_boundary.py [out-txt] [query] [w] [h] [budget]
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
    var $ = function (s) { return document.querySelector(s); };
    var $$ = function (s) { return Array.prototype.slice.call(document.querySelectorAll(s)); };
    var areaOf = function (id) {
      var out = null;
      (FDAD.devices.regions || []).forEach(function (r) {
        (r.alarmAreas || []).forEach(function (a) { if (a.id === id) out = a; });
      });
      return out;
    };
    var rowsN = function () { return $$('#aaTbody tr[data-aid]').length; };
    var regId = function () { return (FDAD.devices.regions[0] || {}).id; };
    async function addArea(name) {
      await window.API.mutate({ op: 'add', kind: 'alarmArea', regionId: regId(),
        item: { name: name, type: 'SHIELD', color: '#00aaff', enable: true,
                points: [{ lat: 44.1500, lon: 80.4000 }, { lat: 44.1620, lon: 80.4230 }, { lat: 44.1410, lon: 80.4310 }] } });
      await FDAD.reloadDevices(); await tick(300); try { window.Panels.update(); } catch (e) {}
      await tick(150);
    }
    async function delAreaById(id) {
      await window.API.mutate({ op: 'delete', kind: 'alarmArea', regionId: regId(), itemId: id });
      await FDAD.reloadDevices(); await tick(300); try { window.Panels.update(); } catch (e) {}
      await tick(150);
    }
    function idByName(nm) {
      var out = null;
      (FDAD.devices.regions || []).forEach(function (r) {
        (r.alarmAreas || []).forEach(function (a) { if (a.name === nm) out = a.id; });
      });
      return out;
    }

    try {
      log('=== B1. 选中项高亮随点击切换 ===');
      var nav = document.querySelector('#tbNav .nav-btn[data-panel="alarmArea"]');
      if (nav) nav.click();
      await tick(500);
      var rows = $$('#aaTbody tr[data-aid]');
      ck('B1.0 列表有 >= 2 行（可测高亮切换）', rows.length >= 2, 'rows=' + rows.length);
      if (rows.length >= 2) {
        rows[0].click(); await tick(300);
        var selA = $$('#aaTbody tr.sel').map(function (t) { return t.dataset.aid; });
        rows = $$('#aaTbody tr[data-aid]');
        rows[1].click(); await tick(300);
        var selB = $$('#aaTbody tr.sel').map(function (t) { return t.dataset.aid; });
        var id1 = $$('#aaTbody tr[data-aid]')[1].dataset.aid;
        ck('B1a 点击后仅一行高亮且为被点行',
           selB.length === 1 && selB[0] === id1, 'selBefore=' + JSON.stringify(selA) + ' selAfter=' + JSON.stringify(selB));
        // 强制刷新一次，高亮应保持
        try { window.Panels.update(); } catch (e) {}
        await tick(120);
        var selC = $$('#aaTbody tr.sel').map(function (t) { return t.dataset.aid; });
        ck('B1b 刷新后高亮保持（签名含 selectedAreaId）', selC.length === 1 && selC[0] === id1, JSON.stringify(selC));
      }
    } catch (e) { ck('B1 段执行', false, 'EXCEPTION ' + e); }

    try {
      log(''); log('=== B2. 数量变化后列表刷新（添加 / 删除） ===');
      var n0 = rowsN();
      var nm = 'QA临时_' + Date.now();
      await addArea(nm);
      var n1 = rowsN();
      var newId = idByName(nm);
      ck('B2a 添加警区后列表行数 +1', n1 === n0 + 1, n0 + ' -> ' + n1);
      ck('B2b 新行可见且名称正确', newId && $$('#aaTbody tr[data-aid="' + newId + '"]').length === 1,
         'id=' + newId);
      ck('B2c 新行名称列文本正确',
         newId && ($$('#aaTbody tr[data-aid="' + newId + '"] td')[0] || {}).textContent === nm,
         newId ? ($$('#aaTbody tr[data-aid="' + newId + '"] td')[0] || {}).textContent : 'n/a');
      await delAreaById(newId);
      var n2 = rowsN();
      ck('B2d 删除警区后列表行数 -1', n2 === n0, n1 + ' -> ' + n2);
      ck('B2e 删除后残留 DOM 行为 0', $$('#aaTbody tr[data-aid="' + newId + '"]').length === 0);
    } catch (e) { ck('B2 段执行', false, 'EXCEPTION ' + e); }

    try {
      log(''); log('=== B3. 3+ 警区混合启停状态一致（数据/徽标/渲染层三方） ===');
      var a1 = 'QA混合A_' + Date.now();
      var a2 = 'QA混合B_' + Date.now();
      await addArea(a1); await addArea(a2);
      var idA = idByName(a1), idB = idByName(a2);
      // 目标混态：A 停用、B 启用
      async function setEnable(id, want) {
        var cur = areaOf(id) && areaOf(id).enable !== false;
        if (cur === want) return;
        var rs = $$('#aaTbody tr[data-aid]');
        for (var i = 0; i < rs.length; i++) if (rs[i].dataset.aid === id) { rs[i].click(); break; }
        await tick(250);
        var b = $('#aaDetail [data-act=toggle]'); if (b) { b.click(); }
        await tick(1000);
      }
      await setEnable(idA, false);
      await setEnable(idB, true);
      var okMix = true, det = [];
      [['A', idA, false], ['B', idB, true]].forEach(function (p) {
        var data = areaOf(p[1]);
        var badge = document.querySelector('#aaTbody tr[data-aid="' + p[1] + '"] .pill');
        var wantB = p[2] ? '启用' : '停用';
        var good = data && (data.enable !== false) === p[2] && badge && badge.textContent === wantB;
        det.push(p[0] + '(en=' + (data ? data.enable !== false : '?') + ',bdg=' + (badge ? badge.textContent : '-') + ')');
        if (!good) okMix = false;
      });
      ck('B3a 混合启停：数据层与列表徽标一致', okMix, det.join(' '));
      // 渲染层：停用区隔离差分 0，启用区 > 0
      function iso(id) {
        var saved = T.devices.alarmAreas;
        T.devices.alarmAreas = (saved || []).filter(function (a) { return a.id === id; });
        T.opts.showAlarmArea = false; T.draw();
        var A = T.ctx.getImageData(0, 0, T.W, T.H).data;
        T.opts.showAlarmArea = true; T.draw();
        var B = T.ctx.getImageData(0, 0, T.W, T.H).data;
        T.devices.alarmAreas = saved;
        var n = 0; for (var i = 0; i < A.length; i += 4) {
          if (Math.abs(A[i] - B[i]) > 3 || Math.abs(A[i + 1] - B[i + 1]) > 3 || Math.abs(A[i + 2] - B[i + 2]) > 3) n++;
        }
        return n;
      }
      var nA = iso(idA), nB = iso(idB);
      ck('B3b 渲染层对齐 enable：停用区不上图(px=0)，启用区上图(px>0)', nA === 0 && nB > 0,
         'A(disabled)px=' + nA + ' B(enabled)px=' + nB);
      // 任一启停变化后，其它行不受影响且仍可点
      var rowsT = $$('#aaTbody tr[data-aid]');
      ck('B3c 混态下列表其余行仍存在且可点', rowsT.length >= 3);
      // 清理
      await delAreaById(idA); await delAreaById(idB);
    } catch (e) { ck('B3 段执行', false, 'EXCEPTION ' + e); }

    try {
      log(''); log('=== B4. 停用→删除 / 快速停用+删除 ===');
      window.confirm = function () { return true; };   // 无头环境 confirm 默认返回 false，覆盖以便删除
      var b1 = 'QA删除_' + Date.now();
      await addArea(b1);
      var idB1 = idByName(b1);
      // 先停用
      var rsB = $$('#aaTbody tr[data-aid]');
      for (var iB = 0; iB < rsB.length; iB++) if (rsB[iB].dataset.aid === idB1) { rsB[iB].click(); break; }
      await tick(250);
      $('#aaDetail [data-act=toggle]').click(); await tick(1000);
      ck('B4a 停用成功（enable=false）', areaOf(idB1) && areaOf(idB1).enable === false);
      // 删除
      var delBtn = $('#aaDetail [data-act=del]');
      ck('B4b 删除按钮存在', !!delBtn);
      if (delBtn) delBtn.click();
      await FDAD.reloadDevices(); await tick(300); try { window.Panels.update(); } catch (e) {}
      await tick(150);
      ck('B4c 停用状态下删除：数据层已移除', areaOf(idB1) === null);
      ck('B4d 停用状态下删除：列表 DOM 已移除', $$('#aaTbody tr[data-aid="' + idB1 + '"]').length === 0);

      // 快速：创建后立即 停用+删除
      var b2 = 'QA快速_' + Date.now();
      await addArea(b2);
      var idB2 = idByName(b2);
      var rsC = $$('#aaTbody tr[data-aid]');
      for (var iC = 0; iC < rsC.length; iC++) if (rsC[iC].dataset.aid === idB2) { rsC[iC].click(); break; }
      await tick(120);
      var t1 = $('#aaDetail [data-act=toggle]'); if (t1) t1.click();
      await tick(60);
      var d1 = $('#aaDetail [data-act=del]'); if (d1) d1.click();
      await tick(1500);
      await FDAD.reloadDevices(); await tick(300); try { window.Panels.update(); } catch (e) {}
      await tick(150);
      ck('B4e 快速停用+删除：数据层无残留、无异常', areaOf(idB2) === null,
         'exists=' + !!areaOf(idB2));
    } catch (e) { ck('B4 段执行', false, 'EXCEPTION ' + e); }

    try {
      log(''); log('=== B5. 绘制按钮仍可点且不抛异常 ===');
      var ids = ['aaAdd', 'aaStart', 'aaUndo', 'aaFinish', 'aaReset', 'aaName', 'aaType', 'aaColor'];
      var missing = ids.filter(function (x) { return !document.getElementById(x); });
      ck('B5a 绘制相关控件齐备', missing.length === 0, 'missing=' + JSON.stringify(missing));
      var threw = [];
      function safeClick(id) { try { var e2 = document.getElementById(id); if (e2) e2.click(); } catch (er) { threw.push(id + ':' + er); } }
      safeClick('aaAdd'); await tick(80);
      safeClick('aaStart'); await tick(120);
      var ds = document.getElementById('aaDrawState');
      ck('B5b 开始绘制：状态徽标反映绘制态（绘制中 / N 点）',
         ds && (ds.textContent.indexOf('绘制') >= 0 || /\d+\s*点/.test(ds.textContent)), ds ? ds.textContent : 'none');
      safeClick('aaUndo'); await tick(80);      // 无顶点 → no-op，不得抛
      safeClick('aaFinish'); await tick(80);    // 无顶点 → 应 warn 提示而非抛
      safeClick('aaReset'); await tick(80);
      safeClick('aaUndo'); await tick(60);
      ck('B5c 连续点击绘制按钮无异常抛出', threw.length === 0, 'threw=' + JSON.stringify(threw));
      note('B5 说明：aaFinish 无顶点时按设计走 toast warn 分支（返回），不算失败。');
    } catch (e) { ck('B5 段执行', false, 'EXCEPTION ' + e); }

    try {
      log(''); log('=== B6. 刷新持久化（offline 内存态） ===');
      var base = rowsN();
      var nm6 = 'QA持久_' + Date.now();
      await addArea(nm6);
      ck('B6a 本会话内新增生效', !!idByName(nm6), 'rows=' + rowsN());
      note('B6 说明：offline.js 的设备数据（DEVICES）为页面级内存变量，'
         + 'file:// 离线演示模式下刷新页面会回到内置演示数据 → 警区改动不跨刷新保留（预期降级，'
         + '非本轮引入；后端在线模式由 server.py/datastore 持久化）。');
      var id6 = idByName(nm6); if (id6) await delAreaById(id6);
      ck('B6b 清理临时警区完成', idByName(nm6) === null);
    } catch (e) { ck('B6 段执行', false, 'EXCEPTION ' + e); }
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
    out_rel = a[0] if a else ".cache/qa_boundary.txt"
    query = a[1] if len(a) > 1 else "?autologin=1&view=PPI&panel=alarmArea"
    w = int(a[2]) if len(a) > 2 else 1600
    h = int(a[3]) if len(a) > 3 else 900
    budget = int(a[4]) if len(a) > 4 else 60000

    src = os.path.join(ROOT, "static", "index.html")
    with open(src, "r", encoding="utf-8") as f:
        html = f.read()
    probe_abs = os.path.join(ROOT, "static", "_qa_boundary.html")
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
