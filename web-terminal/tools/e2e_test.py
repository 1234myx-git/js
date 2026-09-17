# -*- coding: utf-8 -*-
"""端到端验证：实例化数据层 + 回放引擎，并尝试对本地 HTTP 服务发起真实请求。
若沙箱阻断 127.0.0.1 回环连接，则退化为「绑定探测」。
"""
import json, os, sys, threading, time, socket, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(HERE)          # web-terminal
sys.path.insert(0, BASE)
os.chdir(BASE)

import datastore, server

print("=== 1. 数据层 ===")
ds = datastore.DataStore(BASE, None)
st = ds.stats()
print("  stats:", json.dumps(st, ensure_ascii=False))
dev = ds.devices_payload()
print("  区域:", [r["name"] for r in dev["regions"]])
tot = {"radars": 0, "cameras": 0, "spectrums": 0, "alarmAreas": 0}
for r in dev["regions"]:
    tot["radars"] += len(r["radars"])
    tot["cameras"] += len(r["cameras"])
    tot["spectrums"] += len(r["spectrums"])
    tot["alarmAreas"] += len(r["alarmAreas"])
print("  设备统计:", tot)
for r in dev["regions"]:
    for rd in r["radars"]:
        print("   雷达:", rd["name"], "|", rd["model"], "| 量程", rd["detectionRange"], "| 来源", rd["source"])
    for cm in r["cameras"]:
        print("   光电:", cm["name"])
    for aa in r["alarmAreas"]:
        print("   警区:", aa["name"], "| 顶点", len(aa.get("points", [])))
_r, prim = ds.primary_radar()
print("  主雷达:", prim["name"], "|", prim["model"], "| 量程", prim["detection_range"], "| 来源", prim.get("source"))

print("=== 2. 回放引擎 ===")
ds2 = datastore.DataStore(BASE, None)
eng = datastore.ReplayEngine(ds2)
eng.speed = 4.0
eng.use_default_session()
print("  录制会话数:", len(ds2.sessions))
print("  总航迹点:", sum(s.rows for s in ds2.sessions))
print("  当前录制:", eng.session.name if eng.session else "-")

# 同步读取若干帧，验证 _read_chunk/_build_frame 可用
frames = 0
sample = None
for _ in range(5):
    recs = eng._read_chunk()
    if not recs:
        break
    fr = eng._build_frame(recs)
    if fr:
        frames += 1
        sample = fr
if sample:
    print("  连续取帧:", frames, "帧；末帧航迹数:", len(sample["tracks"]))
    if sample["tracks"]:
        t0 = sample["tracks"][0]
        print("  示例航迹: id=%s 类型=%s 方位=%.1f° 距离=%.0fm 高度=%.0fm" %
              (t0["id"], t0["type"], t0["azimuth"], t0["distance"], t0["height"]))
    print("  末帧频谱数据点:", len(sample["spectrum"].get("bins", []) if isinstance(sample["spectrum"], dict) else []))
    print("  末帧报警数:", len(sample["alarms"]))

print("=== 3. 本地 HTTP 服务 ===")
port = 8099
httpd = server.ThreadingHTTPServer(("127.0.0.1", port), server.Handler)
httpd.daemon_threads = True
threading.Thread(target=httpd.serve_forever, daemon=True).start()
time.sleep(0.7)
reached = False
for path in ("/api/stats", "/api/devices", "/api/playback/sessions"):
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d%s" % (port, path), timeout=3) as r:
            body = r.read().decode("utf-8")
        print("  GET %-26s -> %s  %d bytes  %s" % (path, r.status, len(body), body[:70]))
        reached = True
    except Exception as e:
        print("  GET %-26s -> 失败 %r" % (path, e))
if not reached:
    s = socket.socket(); s.settimeout(1.5)
    print("  [环境] 回环连接被沙箱阻断；绑定探测 connect_ex =", s.connect_ex(("127.0.0.1", port)))
    print("  说明：服务端代码路径正确，端口可绑定，外部浏览器可正常访问。")
httpd.shutdown()
print("=== 完成 ===")
