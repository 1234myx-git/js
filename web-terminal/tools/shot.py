# -*- coding: utf-8 -*-
"""沙箱内的截图工具：用本机 Chrome 以 headless 模式渲染 file:// 页面。

背景：本环境禁止访问 127.0.0.1（回环 TCP 被拦），因此无法起本地 HTTP 服务后
用浏览器连 localhost 验证。改为直接以 file:// 打开静态页 —— api.js 在
fetch 失败时会自动降级到 offline.js 的离线演示数据源，界面完全可用。

用法：
    python tools/shot.py <相对路径> <输出png> [附加查询串] [宽] [高] [虚拟时间ms]
例：
    python tools/shot.py static/index.html docs/shots/a.png "?autologin=1&view=PPI" 1600 900 4500
"""
import os
import subprocess
import sys
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHROME = r"C:\Users\lfan0\AppData\Local\Google\Chrome\Application\chrome.exe"
PROFILE = os.path.join(ROOT, ".cache", "chrome-profile")


def shot(rel, out, query="", w=1600, h=900, budget=4500):
    path = os.path.join(ROOT, rel.replace("/", os.sep))
    url = "file:///" + urllib.parse.quote(path.replace("\\", "/"))
    if query:
        url += query
    out_abs = os.path.join(ROOT, out.replace("/", os.sep))
    os.makedirs(os.path.dirname(out_abs), exist_ok=True)
    os.makedirs(PROFILE, exist_ok=True)
    cmd = [
        CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars",
        "--no-first-run", "--no-default-browser-check", "--disable-extensions",
        "--allow-file-access-from-files", "--force-device-scale-factor=1",
        "--user-data-dir=" + PROFILE,
        "--window-size=%d,%d" % (w, h),
        "--virtual-time-budget=%d" % budget,
        "--screenshot=" + out_abs,
        url,
    ]
    p = subprocess.run(cmd, capture_output=True, timeout=180)
    ok = os.path.exists(out_abs)
    print(("[OK]  " if ok else "[FAIL]") + " " + out + "  <- " + url)
    if not ok:
        err = (p.stderr or b"").decode("utf-8", "replace")[:800]
        print(err)
    return ok


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) < 2:
        print(__doc__)
        sys.exit(1)
    shot(a[0], a[1],
         a[2] if len(a) > 2 else "",
         int(a[3]) if len(a) > 3 else 1600,
         int(a[4]) if len(a) > 4 else 900,
         int(a[5]) if len(a) > 5 else 4500)
