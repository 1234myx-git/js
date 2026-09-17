# -*- coding: utf-8 -*-
"""回环连通性探针：向本机 8080 发起一次真实 HTTP GET。"""
import socket

s = socket.socket()
s.settimeout(8)
try:
    s.connect(("127.0.0.1", 8080))
    s.sendall(b"GET /api/stats HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
    d = s.recv(400)
    print("PY-SOCK-OK:", d[:200])
except Exception as e:
    print("PY-SOCK-FAIL:", type(e).__name__, e)
finally:
    s.close()
