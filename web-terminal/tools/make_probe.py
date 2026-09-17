# -*- coding: utf-8 -*-
"""生成静态回归探针页：把 static/index.html 复制一份并注入探针脚本。

用途：在沙箱里无法访问 127.0.0.1 的情况下，用 headless Chrome + file://
跑真实的 app.js / tactical.js，检查"退出登录后告警提示是否残留"。

用法：
    python tools/make_probe.py            # 生成 static/_probe_logout.html
    python tools/make_probe.py --clean    # 删除探针页
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "static", "index.html")
OUT = os.path.join(ROOT, "static", "_probe_logout.html")

PROBE = r"""
<script>
/* ---- 回归探针（自动生成，勿手工编辑）----
   1) 伪造一批告警数据并弹出 3 条告警提示，模拟真实告警界面
   2) 调用 FDAD.logout() 退出登录
   3) 把结果写入 #probeResult，供 headless 截图判读            */
setTimeout(function () {
  var log = [];
  function chk(name, got, want) {
    log.push((String(got) === String(want) ? 'PASS ' : 'FAIL ') + name + '=' + got);
  }
  try {
    var A = window.FDAD;
    for (var i = 0; i < 30; i++) {
      A.alarms.push({
        alarmId: 'A' + i, trackId: 900 + i, type: '无人机', typeIdx: 3,
        level: 4, levelName: '紧急', startTs: Date.now() - i * 1000,
        radarName: 'T20', areaName: '警戒区', distance: 3000 + i * 50
      });
    }
    A.toast('紧急告警', '批号 9001 · 无人机 · 警戒区 · 距离 3.05km', 'error');
    A.toast('告警', '批号 9002 · 无人机 · 警戒区 · 距离 3.10km', 'warn');
    A.toast('告警汇总', '另有 12 条目标准报警已抑制提示（可在告警面板查看）', 'warn');
    chk('前置-告警提示已出现', document.querySelectorAll('#toasts .toast').length, 3);
    chk('前置-已登录', A.loggedIn, true);

    A.logout();

    chk('退出后-告警提示清空', document.querySelectorAll('#toasts .alarm').length, 0);
    chk('退出后-仅剩1条普通提示', document.querySelectorAll('#toasts .toast').length, 1);
    chk('退出后-主界面已隐藏', document.getElementById('app').classList.contains('on'), false);
    chk('退出后-登录页可见', getComputedStyle(document.getElementById('login')).display !== 'none', true);
    chk('退出后-告警数据清空', A.alarms.length, 0);
    chk('退出后-未读角标隐藏', document.getElementById('alarmBadge').classList.contains('hidden'), true);
    chk('退出后-面板已卸载', document.getElementById('dockBody').children.length, 0);
    chk('退出后-态势航迹清空', A.tactical ? A.tactical.tracks.size : 'n/a', 0);
    chk('退出后-实时流已断开', A.es === null, true);
    chk('退出后-定时器已清理', A.esTimer === null && A.pollTimer === null, true);

    /* 已退出状态下再触发一次告警，验证被拦截 */
    A.toast('紧急告警', '这条不应出现', 'error');
    chk('退出后-新告警被拦截', document.querySelectorAll('#toasts .alarm').length, 0);
  } catch (e) {
    log.push('ERROR ' + (e && e.message));
  }
  var fail = log.filter(function (l) { return l.indexOf('FAIL') === 0 || l.indexOf('ERROR') === 0; }).length;
  document.title = (fail ? 'FAILED:' + fail : 'ALLPASS') + ' | ' + log.length + ' checks';
  var d = document.createElement('pre');
  d.id = 'probeResult';
  d.style.cssText = 'position:fixed;left:0;bottom:0;right:0;z-index:99999;background:#000;' +
    'color:#0f0;font:13px/1.5 monospace;padding:8px;margin:0;max-height:70vh;overflow:auto';
  d.textContent = '== probe ' + (fail ? 'FAILED ' + fail : 'ALL PASS') + ' ==\n' + log.join('\n');
  document.body.appendChild(d);
}, 3000);
</script>
"""


def main():
    if "--clean" in sys.argv:
        if os.path.exists(OUT):
            os.remove(OUT)
            print("removed", OUT)
        return
    with open(SRC, "r", encoding="utf-8") as f:
        html = f.read()
    if "</body>" in html:
        html = html.replace("</body>", PROBE + "\n</body>")
    else:
        html += PROBE
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(html)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
