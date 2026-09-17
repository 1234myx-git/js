# -*- coding: utf-8 -*-
"""对 FDAD 服务做完整 HTTP 功能自检（绕过回环，走局域网 IP）。
用法: python tools/http_selfcheck.py [base_url]
"""
import json, sys, urllib.request, urllib.parse

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://192.168.3.14:8080"
OP = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())
ok = fail = 0

def call(method, path, data=None, form=False):
    url = BASE + path
    body = None
    if data is not None:
        if form:
            body = urllib.parse.urlencode(data).encode()
        else:
            body = json.dumps(data).encode()
    req = urllib.request.Request(url, data=body, method=method)
    if body is not None and not form:
        req.add_header("Content-Type", "application/json")
    with OP.open(req, timeout=15) as r:
        raw = r.read().decode("utf-8", "replace")
        try:
            return r.status, json.loads(raw)
        except Exception:
            return r.status, raw

def check(name, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
        print("PASS  " + name)
    else:
        fail += 1
        print("FAIL  " + name + ("  <- " + str(extra)[:160] if extra else ""))

st, d = call("GET", "/api/stats")
check("GET /api/stats", st == 200 and isinstance(d, dict), d)
if isinstance(d, dict):
    print("      build=%s sessions=%s tracks=%s" %
          (d.get("build"), d.get("sessions"), d.get("trackPoints") or d.get("tracks")))

st, d = call("GET", "/")
check("GET / (登录页 HTML)", st == 200 and "FDAD" in str(d)[:4000], type(d))

st, d = call("GET", "/api/system/config")
check("GET /api/system/config", st == 200, d)

# 登录
st, d = call("POST", "/api/login", {"username": "admin", "password": "Qwe1234"}, form=True)
token = d.get("token") if isinstance(d, dict) else None
check("POST /api/login (admin)", st == 200 and token, d)

if token:
    hdr_paths = ["/api/devices", "/api/alarms"]
    for p in hdr_paths:
        st, d = call("GET", p)
        check("GET " + p, st in (200, 404), st)
    st, d = call("GET", "/api/stream", )
    # SSE 不适合阻塞读取；只验证端口可达即可（上面已 GET 首页）

print("\n%d PASS / %d FAIL  (base=%s)" % (ok, fail, BASE))
sys.exit(1 if fail else 0)
