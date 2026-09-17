# -*- coding: utf-8 -*-
"""回环连通性矩阵探针：
1) 连 WorkBuddy 自身端口 22406（对照组）
2) 自建端口 18099 并回连（任意端口测试）
"""
import socket, threading, time

def try_connect(host, port, label):
    s = socket.socket()
    s.settimeout(5)
    t0 = time.time()
    try:
        s.connect((host, port))
        print("%-22s CONNECT-OK (%.2fs)" % (label, time.time() - t0))
    except Exception as e:
        print("%-22s FAIL: %s (%.2fs)" % (label, type(e).__name__, time.time() - t0))
    finally:
        s.close()

# 1) WorkBuddy 本地服务端口
try_connect("127.0.0.1", 22406, "wb-mcp:22406")

# 2) 自建临时端口回连
srv = socket.socket()
srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
try:
    srv.bind(("127.0.0.1", 18099))
    srv.listen(1)
    th = threading.Thread(target=try_connect, args=("127.0.0.1", 18099, "self-test:18099"))
    th.start()
    time.sleep(0.3)
    srv.settimeout(8)
    try:
        conn, _ = srv.accept()
        print("%-22s ACCEPT-OK (有客户端真正连进来)" % "self-test:18099")
        conn.close()
    except Exception as e:
        print("%-22s ACCEPT-FAIL: %s" % ("self-test:18099", type(e).__name__))
    th.join()
finally:
    srv.close()
