# -*- coding: utf-8 -*-
"""
FDAD-DCT B/S 终端 —— 服务端
============================
零第三方依赖（仅 Python 标准库），提供：
  · 静态资源托管（前端 SPA）
  · REST API（设备拓扑 / 报警查询 / 频谱 / 回放控制 / 系统设置）
  · SSE 实时推流（/api/stream）—— 把真实轨迹日志按雷达帧节奏推给浏览器，
    等价于原 Qt 程序 bwr::net::PrjTcpClient 的 TCP 收包通道。

启动：
    python server.py [--port 8080] [--speed 4] [--tracks "D:\\path\\to\\trackLogT"]

浏览器访问 http://127.0.0.1:8080
默认账号：admin / Qwe1234  （取自原程序 T20_config 快照的 userData）
"""

import os
import io
import re
import sys
import json
import time
import uuid
import queue
import argparse
import threading
import mimetypes
import sqlite3
import webbrowser
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, unquote
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from datastore import (DataStore, ReplayEngine, TARGET_TYPES, THREAT_LEVELS)  # noqa: E402

# 数据/静态资源根目录。
# 打包为 exe 后 __file__ 指向 PyInstaller 的解包目录（只读、且每次启动都变），
# 因此优先使用启动器写入的 FDAD_HOME（= exe 所在目录），保证 config/ 可写、
# device_config.json 与授权文件能持久保存。
BASE_DIR = os.environ.get("FDAD_HOME") or os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
if not os.path.isdir(STATIC_DIR):
    STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
CONFIG_DIR = os.path.join(BASE_DIR, "config")

# 前端构建号：取 static/ 目录最新的修改时间。
# 页面里 meta[name=fdad-build] 与此值不一致 → 前端提示"有新版本，请刷新"，
# 解决"大屏长期开着，改了代码浏览器里还是旧版"的问题。
def _frontend_build() -> str:
    latest = 0.0
    for dp, _dns, fns in os.walk(STATIC_DIR):
        for fn in fns:
            try:
                latest = max(latest, os.path.getmtime(os.path.join(dp, fn)))
            except OSError:
                pass
    return time.strftime("%Y%m%d-%H%M", time.localtime(latest)) if latest else "dev"

FRONTEND_BUILD = _frontend_build()

sys.path.insert(0, BASE_DIR)
from licensing import (machine_code, generate_code, verify_code, parse_code,   # noqa: E402
                       status as license_status, activate as license_activate,
                       deactivate as license_deactivate, TRIAL_DAYS_DEFAULT)
import mapservice                                                              # noqa: E402
import users as usermod                                                        # noqa: E402
import radarlink                                                               # noqa: E402

STORE = None
ENGINE = None
USERS = None           # UserStore（build_app 装配）
RADARLINK = None       # 雷达数据链路（radarlink.RadarLink）
SESSIONS = {}          # token -> user（兼容旧逻辑，新登录统一走 USERS）
LOCK = threading.RLock()
SHUTDOWN_FN = None     # 由启动器注入：用于优雅退出（打包成 exe 后没有控制台可 Ctrl+C）


# ==========================================================================
# 通用工具
# ==========================================================================
def json_default(o):
    if isinstance(o, (datetime,)):
        return o.strftime("%Y-%m-%d %H:%M:%S")
    return str(o)


def fmt_ts(ms):
    if not ms:
        return "-"
    return datetime.fromtimestamp(ms / 1000.0).strftime("%Y-%m-%d %H:%M:%S")


BOUNDARY_HELP = (
    "FDAD-DCT B/S 终端已启动",
    "  · 雷达 / 光电 / 警区 / 频谱 拓扑：config/device_config.json",
    "  · 航迹数据源：扫描 trackLogT 目录下的原始 CSV 录制",
)


# ==========================================================================
# HTTP 处理
# ==========================================================================
# ==========================================================================
# HTTP 服务
# ==========================================================================
class Server(ThreadingHTTPServer):
    """Windows 必须关掉 SO_REUSEADDR。

    否则同一个端口可以被多个进程**同时**绑定：后绑定的那个会把连接"偷走"，
    现象是 netstat 显示 LISTENING、但 connect 一直超时 —— 这正是"服务启动了
    却打不开页面"的隐藏原因之一。关掉后重复启动会直接报端口占用，可被明确捕获。
    """
    daemon_threads = True
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        if os.name == "nt":
            try:
                import socket as _socket
                self.socket.setsockopt(_socket.SOL_SOCKET, _socket.SO_EXCLUSIVEADDRUSE, 1)
            except (OSError, AttributeError):
                pass
        ThreadingHTTPServer.server_bind(self)


class Handler(BaseHTTPRequestHandler):
    server_version = "FDAD-DCT-BS/3.0.11"
    protocol_version = "HTTP/1.1"

    # ---------------- 基础响应 ----------------
    def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False, default=json_default))

    def _err(self, code, msg):
        self._json({"ok": False, "error": msg}, code)

    def _body(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0:
                return {}
            raw = self.rfile.read(n)
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    def log_message(self, fmt, *args):
        if os.environ.get("FDAD_VERBOSE"):
            sys.stderr.write("[http] " + fmt % args + "\n")

    # ---------------- 路由 ----------------
    def do_OPTIONS(self):
        self._send(204, b"")

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        u = urlparse(self.path)
        path = unquote(u.path)
        q = parse_qs(u.query)
        try:
            if path.startswith("/api/"):
                return self.api_get(path, q)
            return self.static(path)
        except BrokenPipeError:
            pass
        except Exception as e:
            try:
                self._err(500, "%s: %s" % (type(e).__name__, e))
            except Exception:
                pass

    def do_POST(self):
        u = urlparse(self.path)
        path = unquote(u.path)
        try:
            return self.api_post(path, self._body())
        except BrokenPipeError:
            pass
        except Exception as e:
            try:
                self._err(500, "%s: %s" % (type(e).__name__, e))
            except Exception:
                pass

    # ---------------- 静态资源 ----------------
    def static(self, path):
        if path in ("/", ""):
            path = "/index.html"
        rel = path.lstrip("/").replace("\\", "/")
        full = os.path.normpath(os.path.join(STATIC_DIR, rel))
        if not full.startswith(os.path.normpath(STATIC_DIR)):
            return self._err(403, "forbidden")
        if not os.path.isfile(full):
            return self._err(404, "not found: " + rel)
        ctype, _ = mimetypes.guess_type(full)
        if ctype is None:
            ctype = "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        with open(full, "rb") as fh:
            data = fh.read()
        self._send(200, data, ctype)

    # ======================================================================
    # GET API
    # ======================================================================
    def api_get(self, path, q):
        if path == "/api/stream":
            return self.sse()

        if path == "/api/system/config":
            return self._json({"ok": True, "system": STORE.config["system"],
                               "build": FRONTEND_BUILD,
                               "targetTypes": TARGET_TYPES,
                               "threatLevels": THREAT_LEVELS})

        if path == "/api/devices":
            return self._json({"ok": True, **STORE.devices_payload()})

        if path == "/api/stats":
            return self._json({"ok": True, "stats": STORE.stats(),
                               "engine": engine_status(),
                               "radarLink": RADARLINK.status() if RADARLINK else None,
                               "build": FRONTEND_BUILD})

        if path == "/api/radarlink":
            return self._json({"ok": True,
                               "link": RADARLINK.status() if RADARLINK else None})

        if path == "/api/tracks/latest":
            return self._json({"ok": True, "frame": ENGINE.last_frame})

        if path == "/api/alarms":
            return self._json({"ok": True, "alarms": query_alarms(q),
                               "total": len(STORE.alarms)})

        if path == "/api/spectrum":
            return self._json({"ok": True, "targets": STORE.spectrum_targets[:300],
                               "total": len(STORE.spectrum_targets)})

        if path == "/api/events":
            return self._json({"ok": True, "events": STORE.events[:400]})

        if path == "/api/playback/sessions":
            return self._json({"ok": True, "sessions": [s.to_dict() for s in STORE.sessions],
                               "engine": engine_status()})

        if path == "/api/playback/data":
            return self._json({"ok": True, **playback_slice(q)})

        if path == "/api/logs":
            return self._json({"ok": True, "logs": list_logs()})

        if path == "/api/logs/content":
            return self.log_content(q)

        if path == "/api/health":
            return self._json({"ok": True, "ts": int(time.time() * 1000),
                               "version": STORE.config["system"].get("version", "v3.0.11"),
                               "service": "FDAD-DCT-BS",
                               "sessions": len(STORE.sessions),
                               "trackRows": sum(s.rows for s in STORE.sessions),
                               "license": license_status(CONFIG_DIR).get("state")})

        # ---- 授权 / 注册码 ----
        if path == "/api/license/status":
            st = license_status(CONFIG_DIR)
            st["machineCode"] = machine_code()
            return self._json({"ok": True, "license": st})

        if path == "/api/license/machine":
            import licensing as _L
            return self._json({"ok": True, "machineCode": machine_code(),
                               "fingerprint": _L.machine_fingerprint()})

        # ---- 目标识别数据库 ----
        if path == "/api/recognition/db":
            return self._json({"ok": True, "db": STORE.recognition_db()})

        if path == "/api/recognition/stats":
            return self._json({"ok": True, "stats": STORE.recognition_stats()})

        # ---- 地图底图 ----
        if path == "/api/map/config":
            cur = (STORE.config["system"].get("map") or {}).get("source")
            return self._json({"ok": True, "map": mapservice.config_payload(BASE_DIR, cur)})

        if path == "/api/map/tile":
            return self.map_tile(q)

        return self._err(404, "unknown api: " + path)

    # ======================================================================
    # POST API
    # ======================================================================
    def api_post(self, path, body):
        # ---- 登录 ----
        if path == "/api/login":
            return self.login(body)

        # ---- 会话恢复（浏览器刷新后凭 token 免重复登录） ----
        if path == "/api/session/check":
            s = self._sess_of(body)
            if not s:
                return self._json({"ok": False, "error": "会话已失效，请重新登录"})
            return self._json({"ok": True, "user": s.get("user", ""),
                               "role": s.get("role", "admin"),
                               "realName": s.get("realName", s.get("user", "")),
                               "perms": s.get("perms", []),
                               "version": STORE.config["system"].get("version", "v3.0.11"),
                               "system": STORE.config["system"]})

        # ---- 用户与权限 ----
        if path == "/api/account/password":
            return self.account_password(body)
        if path == "/api/user/profile":
            return self.user_profile(body)
        if path == "/api/users/list":
            return self.users_list(body)
        if path == "/api/users/save":
            return self.users_save(body)
        if path == "/api/users/delete":
            return self.users_delete(body)
        if path == "/api/users/modules":
            return self.users_modules(body)

        # ---- 设备增删改 ----
        if path == "/api/devices/mutate":
            return self.devices_mutate(body)

        # ---- 回放控制 ----
        if path == "/api/playback/control":
            action = body.get("action")
            if action == "play":
                ENGINE.playing = True
            elif action == "pause":
                ENGINE.playing = False
            elif action == "reset":
                ENGINE.reset()
            elif action == "select":
                if not ENGINE.select(body.get("name", "")):
                    return self._err(404, "会话不存在")
                ENGINE.reset()
            if "speed" in body:
                ENGINE.speed = max(0.1, min(64.0, float(body["speed"])))
            if "loop" in body:
                ENGINE.loop = bool(body["loop"])
            STORE.log_event("INFO", "回放", "回放控制: %s (倍速 %.1fx)" % (action, ENGINE.speed))
            return self._json({"ok": True, "engine": engine_status()})

        # ---- 光电云台控制 ----
        if path == "/api/camera/ptz":
            cid = body.get("cameraId")
            cm = find_camera(cid)
            if not cm:
                return self._err(404, "光电不存在")
            ptz = cm.setdefault("ptz", {})
            for k in ("pan", "tilt", "zoom", "focus", "iris"):
                if k in body:
                    try:
                        ptz[k] = float(body[k])
                    except (TypeError, ValueError):
                        pass
            STORE.log_event("INFO", "光电", "%s 云台指令 方位%.1f° 俯仰%.1f°" %
                            (cm["name"], ptz.get("pan", 0), ptz.get("tilt", 0)))
            return self._json({"ok": True, "ptz": ptz})

        if path == "/api/camera/track":
            cid = body.get("cameraId")
            cm = find_camera(cid)
            if not cm:
                return self._err(404, "光电不存在")
            st = STORE.camera_state[cid]
            st["tracking"] = body.get("trackId")
            msg = "摄像机进入%s模式。" % ("自动跟踪" if body.get("trackId") else "手动控制")
            if body.get("trackId"):
                msg = "相机跟踪[Track:%s]" % body["trackId"]
            STORE.log_event("INFO", "光电", "%s %s" % (cm["name"], msg))
            return self._json({"ok": True, "tracking": st["tracking"]})

        if path == "/api/camera/calibrate":
            cm = find_camera(body.get("cameraId"))
            if not cm:
                return self._err(404, "光电不存在")
            cm["calibrated"] = bool(body.get("value", True))
            STORE.save_config()
            STORE.log_event("INFO", "光电", "%s 标校%s" % (
                cm["name"], "完成" if cm["calibrated"] else "已清除"))
            return self._json({"ok": True, "calibrated": cm["calibrated"]})

        if path == "/api/camera/record":
            cid = body.get("cameraId")
            if cid not in STORE.camera_state:
                return self._err(404, "光电不存在")
            st = STORE.camera_state[cid]
            st["recording"] = bool(body.get("value", True))
            STORE.log_event("INFO", "光电", "%s %s" % (
                find_camera(cid)["name"], "开始录制" if st["recording"] else "停止录制"))
            return self._json({"ok": True, "recording": st["recording"]})

        # ---- 雷达控制指令（T 系列协议：SETREG 启停 / GETREG 读寄存器） ----
        if path == "/api/radar/command":
            if RADARLINK is None:
                return self._err(503, "雷达链路未启用")
            ok, msg = RADARLINK.send_command(body.get("radarId"),
                                             body.get("action"), body.get("value"))
            if not ok:
                return self._err(400, msg)
            STORE.log_event("INFO", "雷达", "控制指令已下发：%s" % msg)
            return self._json({"ok": True, "message": msg})

        # ---- 频谱干扰开关 ----
        if path == "/api/spectrum/jam":
            sid = body.get("spectrumId")
            if sid not in STORE.spectrum_state:
                return self._err(404, "侦测设备不存在")
            st = STORE.spectrum_state[sid]
            st["jamming"] = bool(body.get("value", True))
            sp = find_spectrum(sid)
            STORE.log_event("WARN" if st["jamming"] else "INFO", "侦测",
                            "%s %s" % (sp["name"], "开启干扰" if st["jamming"] else "关闭干扰"))
            return self._json({"ok": True, "jamming": st["jamming"]})

        # ---- 系统设置 ----
        if path == "/api/system/config":
            sysc = STORE.config["system"]
            for sec in ("map", "nwk", "functionSwitch", "cameraOptions", "radarOption"):
                if sec in body and isinstance(body[sec], dict):
                    sysc.setdefault(sec, {}).update(body[sec])
            STORE.save_config()
            STORE.log_event("INFO", "系统设置", "系统参数已更新")
            return self._json({"ok": True, "system": sysc})

        # ---- 报警确认/清除 ----
        if path == "/api/alarms/clear":
            n = len(STORE.alarms)
            STORE.alarms.clear()
            STORE.log_event("INFO", "报警", "清空报警记录 %d 条" % n)
            return self._json({"ok": True, "cleared": n})

        # ---- 授权 / 注册码 ----
        if path == "/api/license/activate":
            code = (body.get("code") or "").strip()
            if not code:
                return self._json({"ok": False, "error": "请输入注册码！"})
            r = license_activate(CONFIG_DIR, code)
            if r.get("ok"):
                STORE.log_event("INFO", "授权", "注册成功：%s（%s）" % (
                    r.get("editionName", "-"), r.get("expireText", "永久")))
            else:
                STORE.log_event("WARN", "授权", "注册失败：%s" % r.get("error", "未知错误"))
            return self._json(r)

        if path == "/api/license/deactivate":
            r = license_deactivate(CONFIG_DIR)
            STORE.log_event("WARN", "授权", "已取消授权，回到试用模式")
            return self._json(r)

        # ---- 目标识别数据库重载 ----
        if path == "/api/recognition/reload":
            db = STORE.reload_recognition_db()
            STORE.log_event("INFO", "识别库", "识别数据库已重载，版本 %s" % db.get("version", "-"))
            return self._json({"ok": True, "db": db})

        # ---- 安全退出（打包为 exe 后无控制台，靠此接口优雅停止） ----
        if path == "/api/system/shutdown":
            STORE.log_event("WARN", "系统", "收到退出指令，服务即将停止")
            tok = uuid.uuid4().hex
            SESSIONS["__shutdown__" + tok] = {"user": "__shutdown__"}

            def _bye():
                time.sleep(0.4)
                if SHUTDOWN_FN:
                    SHUTDOWN_FN()
            threading.Thread(target=_bye, daemon=True).start()
            return self._json({"ok": True, "message": "服务正在停止…"})

        # ---- 会话心跳 ----
        if path == "/api/ping":
            return self._json({"ok": True, "ts": int(time.time() * 1000)})

        return self._err(404, "unknown api: " + path)

    # ======================================================================
    # 登录
    # ======================================================================
    def login(self, body):
        name = (body.get("username") or "").strip()
        pwd = body.get("password") or ""
        if not name:
            return self._json({"ok": False, "error": "用户名为空！"})
        if not pwd:
            return self._json({"ok": False, "error": "密码为空！"})
        if USERS is None:
            return self._json({"ok": False, "error": "服务尚未就绪，请稍后重试"})
        ok, err, uinfo = USERS.authenticate(name, pwd)
        if not ok:
            STORE.log_event("WARN", "认证", "用户 %s 登录失败：%s" % (name, err))
            return self._json({"ok": False, "error": err})
        token = USERS.create_session(uinfo)
        with LOCK:
            SESSIONS[token] = {"user": name, "loginAt": int(time.time() * 1000)}
        STORE.log_event("INFO", "认证", "用户 %s 登录成功（%s）" %
                        (name, usermod.ROLES.get(uinfo["role"], uinfo["role"])))
        return self._json({"ok": True, "token": token, "user": name,
                           "role": uinfo["role"], "realName": uinfo.get("realName", name),
                           "perms": uinfo.get("perms", []),
                           "version": STORE.config["system"].get("version", "v3.0.11"),
                           "system": STORE.config["system"]})

    # ======================================================================
    # 用户与权限（本人改密 + 管理员管理用户）
    # ======================================================================
    def _sess_of(self, body):
        return USERS.session((body or {}).get("token")) if USERS else None

    def account_password(self, body):
        ok, err = USERS.change_password(body.get("token"),
                                        body.get("oldPassword") or "",
                                        body.get("newPassword") or "")
        if not ok:
            return self._json({"ok": False, "error": err})
        STORE.log_event("INFO", "认证", "用户 %s 修改了登录密码" % USERS.session(body.get("token"))["user"])
        return self._json({"ok": True})

    def user_profile(self, body):
        """登录用户自助：查询 / 修改个人资料（头像、电话、单位、部门、职务等）。"""
        if body.get("profile") is not None:
            ok, err, u = USERS.update_profile(body.get("token"), body.get("profile") or {})
            if not ok:
                return self._json({"ok": False, "error": err})
            STORE.log_event("INFO", "用户管理",
                            "用户 %s 更新了个人资料" % u.get("name", ""))
            return self._json({"ok": True, "user": u})
        u, err = USERS.get_profile(body.get("token"))
        if not u:
            return self._json({"ok": False, "error": err})
        return self._json({"ok": True, "user": u})

    def users_payload(self, extra=None):
        return {"ok": True,
                "users": USERS.list_users(),
                "modules": usermod.MODULES,
                "roles": usermod.ROLES,
                "roleDefaultPerms": usermod.ROLE_DEFAULT_PERMS}

    def users_list(self, body):
        s = self._sess_of(body)
        if not s:
            return self._err(401, "会话已过期，请重新登录")
        if not USERS.has_perm(s, "users"):
            return self._json({"ok": False, "error": "没有用户管理权限"})
        return self._json(self.users_payload())

    def users_save(self, body):
        s = self._sess_of(body)
        if not s:
            return self._err(401, "会话已过期，请重新登录")
        if not USERS.has_perm(s, "users"):
            return self._json({"ok": False, "error": "没有用户管理权限"})
        payload = body.get("user") or {}
        ok, err, u = USERS.save_user(s, payload, password=body.get("password"))
        if not ok:
            return self._json({"ok": False, "error": err})
        STORE.log_event("INFO", "用户管理", "%s %s了用户 %s" %
                        (s["user"], "编辑" if body.get("password") is None and payload.get("name") else "新增/编辑", payload.get("name")))
        return self._json({"ok": True, "user": u, **self.users_payload()})

    def users_delete(self, body):
        s = self._sess_of(body)
        if not s:
            return self._err(401, "会话已过期，请重新登录")
        if not USERS.has_perm(s, "users"):
            return self._json({"ok": False, "error": "没有用户管理权限"})
        ok, err = USERS.delete_user(s, (body.get("name") or "").strip())
        if not ok:
            return self._json({"ok": False, "error": err})
        STORE.log_event("INFO", "用户管理", "%s 删除了用户 %s" % (s["user"], body.get("name")))
        return self._json({"ok": True, **self.users_payload()})

    def users_modules(self, body):
        s = self._sess_of(body)
        if not s:
            return self._err(401, "会话已过期，请重新登录")
        return self._json({"ok": True, "modules": usermod.MODULES,
                           "roles": usermod.ROLES,
                           "roleDefaultPerms": usermod.ROLE_DEFAULT_PERMS})

    # ======================================================================
    # 设备增删改
    # ======================================================================
    def devices_mutate(self, body):
        op = body.get("op")
        kind = body.get("kind")
        rid = body.get("regionId")
        reg = next((r for r in STORE.config["regions"] if r["id"] == rid), None)

        if kind == "region":
            if op == "add":
                name = (body.get("name") or "").strip()
                if not name:
                    return self._json({"ok": False, "error": "区域未设置，请选择区域后重试！"})
                if any(r["name"] == name for r in STORE.config["regions"]):
                    return self._json({"ok": False, "error": "名称重复，请修改名称后重试！"})
                reg = {"name": name, "id": "{%s}" % uuid.uuid4(),
                       "createTime": int(time.time() * 1000),
                       "radars": [], "alarmAreas": [], "cameras": [], "spectrums": []}
                STORE.config["regions"].append(reg)
            elif op == "delete" and reg:
                STORE.config["regions"].remove(reg)
            elif op == "update" and reg:
                nm = (body.get("name") or "").strip()
                if nm and any(r["name"] == nm and r is not reg for r in STORE.config["regions"]):
                    return self._json({"ok": False, "error": "名称重复，请修改名称后重试！"})
                if nm:
                    reg["name"] = nm
            STORE.save_config()
            STORE._init_states()
            return self._json({"ok": True, "devices": STORE.devices_payload()})

        if not reg:
            return self._json({"ok": False, "error": "区域未设置，请选择区域后重试！"})

        KEYMAP = {"radar": "radars", "camera": "cameras",
                  "alarmArea": "alarmAreas", "spectrum": "spectrums"}
        coll_key = KEYMAP.get(kind)
        if not coll_key:
            return self._err(400, "未知设备类型: %s" % kind)
        coll = reg.setdefault(coll_key, [])

        if op == "add":
            item = body.get("item") or {}
            name = (item.get("name") or "").strip()
            labels = {"radar": "雷达名称", "camera": "光电名称",
                      "alarmArea": "警区名称", "spectrum": "侦测名称"}
            if not name:
                return self._json({"ok": False, "error": "%s未设置！" % labels.get(kind, "名称")})
            if any(x.get("name") == name for x in coll):
                return self._json({"ok": False, "error": "%s重复，请修改名称后重试！" % labels.get(kind, "名称")})
            item["id"] = "{%s}" % uuid.uuid4()
            item["regionId"] = reg["id"]
            item["source"] = "user"
            item.setdefault("enable", True)
            coll.append(item)
        elif op == "delete":
            item = next((x for x in coll if x["id"] == body.get("itemId")), None)
            if not item:
                return self._err(404, "设备不存在")
            coll.remove(item)
        elif op == "update":
            item = next((x for x in coll if x["id"] == body.get("itemId")), None)
            if not item:
                return self._err(404, "设备不存在")
            patch = body.get("item") or {}
            nm = (patch.get("name") or "").strip()
            if nm and any(x.get("name") == nm and x is not item for x in coll):
                return self._json({"ok": False, "error": "名称重复，请修改名称后重试！"})
            deep_update(item, patch)
        else:
            return self._err(400, "未知操作: %s" % op)

        STORE.save_config()
        STORE._init_states()
        STORE.log_event("INFO", "设备管理", "%s %s" % (
            {"radar": "雷达", "camera": "光电", "alarmArea": "警区",
             "spectrum": "侦测"}.get(kind, kind), op))
        return self._json({"ok": True, "devices": STORE.devices_payload()})

    # ======================================================================
    # 地图瓦片
    # ======================================================================
    def map_tile(self, q):
        """返回一张底图瓦片（PNG/JPEG）。取不到时返回 204，
        前端据此自动降级为内置矢量底图，不会出现"地图空白"。"""
        def g(k, d=None):
            v = q.get(k)
            return v[0] if v else d

        src = (g("src") or mapservice.DEFAULT_SOURCE).upper()
        try:
            z = int(g("z", "0"))
            x = int(g("x", "0"))
            y = int(g("y", "0"))
        except ValueError:
            return self._err(400, "瓦片坐标非法")
        if z < 0 or z > 22 or x < 0 or y < 0:
            return self._err(400, "瓦片坐标越界")
        allow_net = g("net", "1") != "0"
        data, ctype, from_where = mapservice.get_tile(BASE_DIR, src, z, x, y, allow_net)
        if not data:
            # 204：无内容但不报错，前端据此回退
            return self._send(204, b"", "image/png",
                              extra={"X-Tile-Source": src, "X-Tile-Miss": str(ctype)[:120]})
        self._send(200, data, ctype, extra={
            "X-Tile-Source": str(from_where),
            "Cache-Control": "public, max-age=86400",
        })

    # ======================================================================
    # SSE 实时推流
    # ======================================================================
    def sse(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-transform")
        self.send_header("Connection", "keep-alive")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()

        q = queue.Queue(maxsize=200)
        ENGINE.add_listener(q.put)

        def writer():
            try:
                # 首帧：立即给一帧，避免客户端等待
                hello = {
                    "type": "hello",
                    "engine": engine_status(),
                    "stats": STORE.stats(),
                    "frame": ENGINE.last_frame,
                }
                self.wfile.write(("data: " + json.dumps(hello, ensure_ascii=False,
                                                       default=json_default) + "\n\n").encode("utf-8"))
                self.wfile.flush()
                last_beat = time.time()
                while True:
                    try:
                        frame = q.get(timeout=1.0)
                        payload = json.dumps(frame, ensure_ascii=False, default=json_default)
                        self.wfile.write(("data: " + payload + "\n\n").encode("utf-8"))
                        self.wfile.flush()
                        last_beat = time.time()
                    except queue.Empty:
                        now = time.time()
                        if now - last_beat >= 5.0:
                            self.wfile.write(b": keep-alive\n\n")
                            self.wfile.flush()
                            last_beat = now
            except Exception:
                pass
            finally:
                ENGINE.remove_listener(q.put)

        try:
            writer()
        except Exception:
            pass

    # ======================================================================
    # 日志文件内容
    # ======================================================================
    def log_content(self, q):
        name = (q.get("name") or [""])[0]
        if not name or "/" in name or "\\" in name or ".." in name:
            return self._err(400, "非法文件名")
        for d in LOG_DIRS:
            p = os.path.join(d, name)
            if os.path.isfile(p):
                limit = int((q.get("limit") or ["600"])[0])
                with open(p, "r", encoding="utf-8", errors="replace") as fh:
                    lines = fh.readlines()[-limit:]
                return self._json({"ok": True, "name": name, "lines": lines,
                                   "source": p})
        return self._err(404, "日志不存在")


# ==========================================================================
# 辅助函数
# ==========================================================================
def deep_update(dst, src):
    for k, v in src.items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            deep_update(dst[k], v)
        else:
            dst[k] = v


def find_camera(cid):
    for reg in STORE.config["regions"]:
        for c in reg["cameras"]:
            if c["id"] == cid:
                return c
    return None


def find_spectrum(sid):
    for reg in STORE.config["regions"]:
        for s in reg["spectrums"]:
            if s["id"] == sid:
                return s
    return None


def engine_status():
    return {
        "playing": ENGINE.playing,
        "speed": ENGINE.speed,
        "loop": ENGINE.loop,
        "session": ENGINE.session.name if ENGINE.session else None,
        "cursor": ENGINE.cursor,
        "frameNum": ENGINE.frame_num,
        "total": ENGINE.session.rows if ENGINE.session else 0,
        "progress": round((ENGINE.cursor / ENGINE.session.rows * 100.0)
                          if ENGINE.session and ENGINE.session.rows else 0.0, 2),
    }


def query_alarms(q):
    def g(k, d=None):
        v = q.get(k)
        return v[0] if v else d

    out = STORE.alarms
    tid = g("trackId")
    if tid:
        out = [a for a in out if str(a["trackId"]) == str(tid)]
    t = g("type")
    if t:
        out = [a for a in out if str(a["type"]) == t]
    lv = g("level")
    if lv:
        out = [a for a in out if a["level"] >= int(lv)]
    rid = g("radarId")
    if rid:
        out = [a for a in out if a["radarId"] == rid]
    aid = g("areaId")
    if aid:
        out = [a for a in out if a["areaId"] == aid]
    s = g("startTs")
    if s:
        out = [a for a in out if a["startTs"] >= int(s)]
    e = g("endTs")
    if e:
        out = [a for a in out if a["endTs"] <= int(e)]
    try:
        limit = int(g("limit", "200"))
    except ValueError:
        limit = 200
    return out[:max(1, min(limit, 2000))]


def playback_slice(q):
    """按时间范围从轨迹日志中抽取数据（历史轨迹查询 / 历史Cfar点查询）"""
    def g(k, d=None):
        v = q.get(k)
        return v[0] if v else d

    name = g("session")
    s = STORE.sessions_by_name.get(name) if name else None
    if not s:
        s = ENGINE.session or (STORE.sessions[0] if STORE.sessions else None)
    if not s:
        return {"points": [], "session": None}
    start = g("startTs")
    end = g("endTs")
    start = int(start) if start else None
    end = int(end) if end else None
    try:
        limit = int(g("limit", "4000"))
    except ValueError:
        limit = 4000
    limit = max(1, min(limit, 20000))

    pts = []
    n = 0
    for r in s.iter_rows():
        n += 1
        if start and r[0] < start:
            continue
        if end and r[0] > end:
            break
        pts.append({
            "ts": r[0], "trackId": r[1], "azimuth": round(r[2], 3),
            "pitch": round(r[3], 4), "distance": round(r[4], 2),
            "height": round(r[5], 2), "speed": round(r[6], 3),
            "speedDir": round(r[7], 2), "snr": round(r[8], 2),
            "rcs": round(r[9], 3), "type": TARGET_TYPES.get(r[10], "未识别"),
            "ri": None if r[11] >= 65535 else r[11],
            "di": None if r[12] >= 65535 else r[12],
            "beam": None if r[13] < 0 else r[13],
            "lon": round(r[15], 6), "lat": round(r[16], 6),
        })
        if len(pts) >= limit:
            break
    return {"points": pts, "session": s.to_dict(), "scanned": n}


LOG_DIRS = []


def list_logs():
    out = []
    for d in LOG_DIRS:
        for f in sorted(os.listdir(d), reverse=True):
            p = os.path.join(d, f)
            if os.path.isfile(p) and f.lower().endswith(".txt"):
                out.append({
                    "name": f, "sizeKB": round(os.path.getsize(p) / 1024.0, 1),
                    "mtime": datetime.fromtimestamp(os.path.getmtime(p)).strftime("%Y-%m-%d %H:%M"),
                    "dir": os.path.basename(d),
                })
    return out


# ==========================================================================
# 主入口
# ==========================================================================
def pick_free_port(host, start=8080, tries=20):
    """从 start 起找一个空闲端口（原实现端口被占用会直接崩，体验很差）。

    注意：探测套接字绝对不能设置 SO_REUSEADDR —— Windows 上该选项允许
    同端口重复绑定，会让"端口已占用"的探测永远成功，失去意义。
    """
    import socket
    for p in range(start, start + tries):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.bind((host, p))
            return p
        except OSError:
            continue
        finally:
            s.close()
    return None


def _make_ssl_context(log=print):
    """构建 HTTPS 上下文。证书放在 config/ssl/server.crt + server.key。

    生成命令（OpenSSL）：
      openssl req -x509 -newkey rsa:2048 -sha256 -days 3650 -nodes \
        -keyout config/ssl/server.key -out config/ssl/server.crt \
        -subj "/CN=FDAD-DCT-WebTerminal" \
        -addext "subjectAltName=DNS:localhost,IP:127.0.0.1"
    """
    import ssl
    crt = os.path.join(CONFIG_DIR, "ssl", "server.crt")
    key = os.path.join(CONFIG_DIR, "ssl", "server.key")
    if not (os.path.isfile(crt) and os.path.isfile(key)):
        return None
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(crt, key)
    log("  安全模式: HTTPS (自签名证书 config/ssl/server.crt)")
    return ctx


def build_app(host="127.0.0.1", port=8080, speed=2.0, tracks=None,
              autoplay=True, log=print, ssl_mode="auto"):
    """创建并装配服务（供 CLI 与 exe 启动器共用）。

    返回 (httpd, url)。装配完成后仅差 serve_forever()。
    ssl_mode: "auto"=证书存在则 HTTPS / "off"=强制 HTTP / "on"=必须 HTTPS。
    """
    global STORE, ENGINE, LOG_DIRS, SHUTDOWN_FN, USERS, RADARLINK
    parent = os.path.dirname(BASE_DIR)
    track_dirs = [tracks] if tracks else None
    STORE = DataStore(BASE_DIR, track_dirs)
    ud = STORE.config["system"].get("userData") or {}
    USERS = usermod.UserStore(BASE_DIR,
                              default_user=ud.get("username", "admin"),
                              default_pwd=ud.get("password", "Qwe1234"))

    LOG_DIRS = []
    for d in (os.path.join(parent, "FDAD-DCTv3.0.11", "logs"),
              os.path.join(parent, "logs"),
              os.path.join(BASE_DIR, "logs")):
        if os.path.isdir(d) and d not in LOG_DIRS:
            LOG_DIRS.append(d)

    ENGINE = ReplayEngine(STORE)
    ENGINE.speed = speed
    ENGINE.use_default_session()
    ENGINE.playing = autoplay

    STORE.log_event("INFO", "系统", "服务启动，加载 %d 个录制会话 / %d 条航迹点" %
                    (len(STORE.sessions), sum(s.rows for s in STORE.sessions)))

    threading.Thread(target=ENGINE.run_forever, name="replay", daemon=True).start()

    # 雷达数据链路（参照原始程序网络配置：主动连接 + 5001/5002 监听）
    RADARLINK = radarlink.RadarLink(BASE_DIR, STORE, log=log)
    RADARLINK.start()

    done = threading.Event()

    httpd = Server((host, port), Handler)
    httpd.daemon_threads = True

    scheme = "http"
    if ssl_mode != "off":
        ctx = _make_ssl_context(log=log)
        if ctx is not None:
            httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
            scheme = "https"
        elif ssl_mode == "on":
            raise RuntimeError("HTTPS 模式要求证书文件存在：config/ssl/server.crt + server.key")

    def _shutdown():
        if done.is_set():
            return
        done.set()
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    SHUTDOWN_FN = _shutdown
    httpd.fdad_shutdown = _shutdown          # 启动器可直接调用

    url = "%s://%s:%d" % (scheme, "127.0.0.1" if host in ("0.0.0.0", "::") else host, port)
    log("  会话数 : %d" % len(STORE.sessions))
    log("  航迹点 : %d" % sum(s.rows for s in STORE.sessions))
    log("  当前录制: %s (%d 行)" % (ENGINE.session.name if ENGINE.session else "-",
                                    ENGINE.session.rows if ENGINE.session else 0))
    log("  访问地址: %s" % url)
    return httpd, url


def main():
    ap = argparse.ArgumentParser(description="FDAD-DCT B/S 终端服务")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--speed", type=float, default=1.0, help="回放倍速（默认 1x）")
    ap.add_argument("--tracks", default=None, help="轨迹日志目录（trackLogT）")
    ap.add_argument("--no-autoplay", action="store_true", help="启动后不自动推流")
    ap.add_argument("--open", action="store_true", help="启动后自动打开浏览器")
    ap.add_argument("--no-port-scan", action="store_true", help="端口占用时直接报错，不顺延")
    ap.add_argument("--ssl", choices=["auto", "on", "off"], default="auto",
                    help="HTTPS 模式：auto=证书存在则启用（默认）/ on=强制 / off=关闭")
    args = ap.parse_args()

    port = args.port
    if not args.no_port_scan:
        port = pick_free_port(args.host, args.port)
        if port is None:
            print("  [错误] 端口 %d ~ %d 全部被占用，请先停止旧实例或用 --port 指定空闲端口。"
                  % (args.port, args.port + 19))
            sys.exit(2)
        if port != args.port:
            print("  [提示] 端口 %d 被占用，已自动顺延到 %d" % (args.port, port))

    print("=" * 68)
    for line in BOUNDARY_HELP:
        print("  " + line)
    httpd, url = build_app(args.host, port, args.speed, args.tracks,
                           not args.no_autoplay, log=print, ssl_mode=args.ssl)
    print("  登录账号: admin / Qwe1234")
    print("=" * 68)
    if args.open:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
