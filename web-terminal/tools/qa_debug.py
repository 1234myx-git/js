# -*- coding: utf-8 -*-
"""调试：注入 QA 探针并保存完整 DOM，便于定位为何无 #__diag。"""
import importlib.util
import os
import subprocess
import sys
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHROME = r"C:\Users\lfan0\AppData\Local\Google\Chrome\Application\chrome.exe"

spec = importlib.util.spec_from_file_location("qp", os.path.join(ROOT, "tools", "qa_probe.py"))
qp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(qp)

html = open(os.path.join(ROOT, "static", "index.html"), encoding="utf-8").read()
probe_rel = os.path.join(ROOT, "static", "_qa_dbg2.html")
with open(probe_rel, "w", encoding="utf-8") as f:
    f.write(html.replace("</body>", qp.PROBE + "\n</body>"))

url = "file:///" + urllib.parse.quote(probe_rel.replace("\\", "/")) + "?autologin=1&view=PPI&panel=alarmArea"
prof = os.path.join(ROOT, ".cache", "cp-dbg")
os.makedirs(prof, exist_ok=True)
cmd = [CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
       "--no-default-browser-check", "--disable-extensions", "--allow-file-access-from-files",
       "--force-device-scale-factor=1", "--user-data-dir=" + prof, "--window-size=1600,900",
       "--virtual-time-budget=60000", "--dump-dom", url]
p = subprocess.run(cmd, capture_output=True, timeout=420)
dom = (p.stdout or b"").decode("utf-8", "replace")
with open(os.path.join(ROOT, ".cache", "qa_dom_full.html"), "w", encoding="utf-8") as f:
    f.write(dom)
with open(os.path.join(ROOT, ".cache", "qa_dom_err.txt"), "w", encoding="utf-8") as f:
    f.write("len=%d\n" % len(dom))
    f.write("has_diag=%s\n" % ("__diag" in dom))
    f.write("has_G1=%s\n" % ("G1." in dom))
    f.write((p.stderr or b"").decode("utf-8", "replace")[:1500])
try:
    os.remove(probe_rel)
except OSError:
    pass
print("done len=%d" % len(dom))
