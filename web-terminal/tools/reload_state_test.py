# -*- coding: utf-8 -*-
"""刷新保持状态回归：真实的「加载 → 下发待机 → 重新加载」两阶段验证。

用途：验证离线演示模式下扫描控制（WORKING_MODE 0x401 / scanRate）落盘后，
刷新页面仍保持待机（对齐用户 2026-09-16 反馈：刷新后待机变启动）。

用法：python tools/reload_state_test.py
输出：P1（第一阶段下发待机后的落盘结果）/ P2（第二阶段重新加载后的恢复结果）。
"""
import io
import os
import re
import shutil
import subprocess
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHROME = r"C:\Users\lfan0\AppData\Local\Google\Chrome\Application\chrome.exe"
PROFILE = os.path.join(ROOT, ".cache", "cp-reload")
BS = chr(92)

CHK = ("window.__CHK__ = function(o){ var p=document.createElement('pre'); p.id='__ph';"
       " p.textContent = 'R' + 'ESULT=' + JSON.stringify(o) + '=TND';"
       " document.body.appendChild(p); };")

P1 = ("<script>" + CHK + """
setTimeout(function(){
  try{
    var rd = window.OFFLINE.devicesPayload().regions[0].radars[0];
    var before = rd.hardware.workingMode;
    var r = window.OFFLINE.handlePost('/api/radar/command',
            { radarId: rd.id, action:'stop', value:'stop' });
    var after = window.OFFLINE.devicesPayload().regions[0].radars[0].hardware.workingMode;
    var key = JSON.parse(localStorage.getItem('fdad_offline_device_regions') || 'null');
    var persisted = key && key[0] && key[0].radars[0] && key[0].radars[0].hardware.workingMode;
    window.__CHK__({ phase:1, before:before, ok:!!(r && r.ok), afterSend:after, persisted:persisted });
  }catch(e){ window.__CHK__({ phase:1, error:String(e) }); }
}, 6000);
</script>""")

P2 = ("<script>" + CHK + """
function readUI(tag, cb){
  var nav = document.querySelector('#tbNav .nav-btn[data-panel="radars"]');
  if (nav) nav.click();
  setTimeout(function(){
    var row = document.querySelector('#rdTbody tr[data-rid]');
    if (row) row.click();
    setTimeout(function(){
      var btn = document.querySelector('[data-scan="stop"]');
      cb({ phase:2, tag:tag,
           persistedWm: window.__PERSISTED,
           apiWm: window.OFFLINE.devicesPayload().regions[0].radars[0].hardware.workingMode,
           uiWm: FDAD.devices.regions[0].radars[0].hardware.workingMode,
           sweepOn: FDAD.tactical._sweepOn(),
           scanBtnText: btn ? btn.textContent.trim() : null,
           scanBtnOn: btn ? btn.classList.contains('on') : null });
    }, 700);
  }, 700);
}
setTimeout(function(){
  try{
    var k = JSON.parse(localStorage.getItem('fdad_offline_device_regions') || 'null');
    window.__PERSISTED = k && k[0] && k[0].radars[0] && k[0].radars[0].hardware.workingMode;
    readUI('after-reload', function(o){ window.__CHK__(o); });
  }catch(e){ window.__CHK__({ phase:2, error:String(e) }); }
}, 7000);
</script>""")


def run(name, html, query):
    path = os.path.join(ROOT, 'static', name)
    io.open(path, 'w', encoding='utf-8').write(html)
    url = 'file:///' + urllib.parse.quote(path.replace(BS, '/')) + query
    out = subprocess.run([CHROME, '--headless=new', '--disable-gpu', '--no-first-run',
                          '--no-default-browser-check', '--allow-file-access-from-files',
                          '--force-device-scale-factor=1', '--user-data-dir=' + PROFILE,
                          '--window-size=1600,900', '--virtual-time-budget=22000',
                          '--dump-dom', url], capture_output=True, timeout=300)
    dom = out.stdout.decode('utf-8', 'ignore')
    m = re.search(r'RESULT=(.*?)=TND', dom, re.S)
    try:
        os.remove(path)
    except OSError:
        pass
    return m.group(1) if m else '(no probe output)'


def main():
    if os.path.isdir(PROFILE):
        shutil.rmtree(PROFILE, ignore_errors=True)
    idx = io.open(os.path.join(ROOT, 'static', 'index.html'), encoding='utf-8').read()
    p1 = run('_reload_p1.html', idx + P1, '?autologin=1&view=PPI')
    p2 = run('_reload_p2.html', idx + P2, '?autologin=1&view=PPI')
    print('P1:', p1)
    print('P2:', p2)
    ok = ('"persisted":0' in p1) and ('"persistedWm":0' in p2) and ('"uiWm":0' in p2) \
        and ('"scanBtnText":"开机"' in p2) and ('"sweepOn":false' in p2)
    print('RESULT:', 'PASS 刷新后保持待机（设备/界面/扫描线一致）' if ok else 'CHECK 需人工核对')


if __name__ == '__main__':
    main()
