# -*- coding: utf-8 -*-
"""周扫1s 档位修复回归：真实的「种入脏值 → 重新加载 → 校验修正」两阶段验证。

背景（2026-09-16 用户反馈："周扫为1s时，扫描线旋转一周时间不对"）：
旧版扫描控制里「周扫1s」按钮写成 data-scan="4"，而 data-scan 的语义是**秒数**
（点击后直接赋给 hardware.scanRate，全局按 秒/圈 消费）。4 实为协议
WORKING_MODE 0x401 高 8 位的转速码 0x04(=360°/s=周扫1s)，于是选「周扫1s」实际得到
scanRate=4 → 扫描线 4 秒才转一圈。2s/3s 档因秒数与码值巧合一致而未暴露。

本脚本验证三件事：
  P1  种入 scanRate=4 脏值并清掉一次性修正标记
  P2  重新加载后：落盘值被订正为 1、界面高亮「周扫1s」、扫描线整圈 = 1s
用法：python tools/scanrate_fix_test.py
"""
import io
import os
import re
import shutil
import subprocess
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHROME = r"C:\Users\lfan0\AppData\Local\Google\Chrome\Application\chrome.exe"
PROFILE = os.path.join(ROOT, ".cache", "cp-scanrate")
BS = chr(92)

CHK = ("window.__CHK__ = function(o){ var p=document.createElement('pre'); p.id='__ph';"
       " p.textContent = 'R' + 'ESULT=' + JSON.stringify(o) + '=TND';"
       " document.body.appendChild(p); };")

# 第一阶段：把「旧版误写」的历史脏值种进 localStorage，并清掉修正标记，模拟老用户现场
P1 = ("<script>" + CHK + """
setTimeout(function(){
  try{
    var regions = window.OFFLINE.devicesPayload().regions;
    var rd = regions[0].radars[0];
    rd.hardware.scanRate = 4;                       // 旧版缺陷写下的值（实为转速码 0x04）
    rd.hardware.workingMode = 1;
    localStorage.setItem('fdad_offline_device_regions', JSON.stringify(regions));
    localStorage.removeItem('fdad_offline_devcfg_fix');
    window.__CHK__({ phase:1, seeded: rd.hardware.scanRate,
                     marker: localStorage.getItem('fdad_offline_devcfg_fix') });
  }catch(e){ window.__CHK__({ phase:1, error:String(e) }); }
}, 6000);
</script>""")

# 第二阶段：重新加载 → 修正生效 + 界面高亮 1s + 实测整圈时间
P2 = ("<script>" + CHK + """
setTimeout(function(){
  try{
    var k = JSON.parse(localStorage.getItem('fdad_offline_device_regions') || 'null');
    var persisted = k && k[0] && k[0].radars[0] && k[0].radars[0].hardware.scanRate;
    var marker = localStorage.getItem('fdad_offline_devcfg_fix');
    var T = window.FDAD && FDAD.tactical;
    var hw = FDAD.devices.regions[0].radars[0].hardware;
    // 实测整圈时间：屏蔽 rAF 自链，按显式时间戳驱动 loop
    // 注意：loop 内对单帧 dt 有 250ms 上限（防切标签页回来相位跳变），
    // 因此必须按真实帧节奏步进（~16.7ms/帧）累计，不能一次跨 1s。
    var rafSave = window.requestAnimationFrame;
    window.requestAnimationFrame = function(){ return 0; };
    var base = performance.now() + 5000;
    hw.workingMode = 1;
    T.loop(base);
    var ph = T.sweepAnim;
    T.loop(base + 100);                             // 1000ms/圈 → 100ms 应推进 36°
    var d100 = T.sweepAnim - ph;
    var t = base + 100;
    for (var i = 0; i < 54; i++) { t += 1000 / 60; T.loop(t); }   // 再补 900ms 帧步进
    var dFull = T.sweepAnim - ph;
    window.requestAnimationFrame = rafSave;
    // 界面档位高亮（进雷达详情页读按钮）
    var nav = document.querySelector('#tbNav .nav-btn[data-panel="radars"]');
    if (nav) nav.click();
    setTimeout(function(){
      var row = document.querySelector('#rdTbody tr[data-rid]');
      if (row) row.click();
      setTimeout(function(){
        var seg = document.getElementById('rdScanSeg');
        var b1 = seg && seg.querySelector('button[data-scan="1"]');
        var b2 = seg && seg.querySelector('button[data-scan="2"]');
        window.__CHK__({ phase:2, persisted:persisted, marker:marker,
                         moduleScanRate: hw.scanRate,
                         degPer100ms: Math.round(d100 * 100) / 100,
                         degPerRev: Math.round(dFull * 100) / 100,
                         on1s: b1 ? b1.classList.contains('on') : null,
                         on2s: b2 ? b2.classList.contains('on') : null });
      }, 700);
    }, 700);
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
    p1 = run('_sr_p1.html', idx + P1, '?autologin=1&view=PPI')
    p2 = run('_sr_p2.html', idx + P2, '?autologin=1&view=PPI')
    print('P1:', p1)
    print('P2:', p2)
    ok = ('"seeded":4' in p1
          and '"persisted":1' in p2
          and '"moduleScanRate":1' in p2
          and '"degPer100ms":36' in p2
          and '"degPerRev":360' in p2
          and '"on1s":true' in p2 and '"on2s":false' in p2)
    print('RESULT:', 'PASS 周扫1s 修正生效（落盘=1s / 高亮1s / 整圈360°）' if ok
          else 'CHECK 需人工核对')


if __name__ == '__main__':
    main()
