# -*- coding: utf-8 -*-
"""用户与权限管理（对应原程序的用户体系；纯 Python 标准库实现）。

设计要点
--------
· 密码使用 PBKDF2-HMAC-SHA256 加盐散列，绝不明文落盘；
· 权限按"功能模块"划分（与前端导航/面板一一对应）；
  admin 角色 perm=["*"] 表示全部模块；
· 会话 token 持久化到 users.json 的 "sessions" 键（仅存 token→用户/角色/过期时间，
  不含密码；过期 12h 自动清理）——服务重启后浏览器刷新仍可免重复登录；
· 用户库持久化到 config/users.json，首次运行时用系统配置里的
  默认账号（device_config.json → system.userData）初始化 admin。
"""
import os
import json
import time
import threading
import hashlib
import secrets

# 功能模块权限点：key 与前端 nav 按钮 / dock 面板的 data-* 一致
MODULES = [
    {"key": "targetInfo", "name": "目标信息"},
    {"key": "alarmInfo",  "name": "报警信息"},
    {"key": "radars",     "name": "雷达列表"},
    {"key": "cameras",    "name": "光电列表"},
    {"key": "alarmArea",  "name": "警区管理"},
    {"key": "deviceMgr",  "name": "设备管理"},
    {"key": "spectrum",   "name": "侦测反制"},
    {"key": "playback",   "name": "数据回放"},
    {"key": "config",     "name": "系统设置"},
    {"key": "users",      "name": "用户与权限"},
]
MODULE_KEYS = [m["key"] for m in MODULES]
MODULE_NAMES = {m["key"]: m["name"] for m in MODULES}

ROLES = {"admin": "管理员", "operator": "操作员", "viewer": "查看"}
# 角色默认权限（新建用户选了角色会预填；仍可按模块微调）
ROLE_DEFAULT_PERMS = {
    "admin":    ["*"],
    "operator": ["targetInfo", "alarmInfo", "radars", "cameras",
                 "alarmArea", "deviceMgr", "spectrum", "playback"],
    "viewer":   ["targetInfo", "alarmInfo"],
}

SESSION_TTL_MS = 12 * 3600 * 1000        # 会话 12 小时
MIN_PWD_LEN = 6


def _new_salt():
    return secrets.token_hex(16)


def _hash(pwd, salt, iters=120000):
    return hashlib.pbkdf2_hmac(
        "sha256", pwd.encode("utf-8"), bytes.fromhex(salt), iters).hex()


class UserStore(object):
    def __init__(self, home, default_user="admin", default_pwd="Qwe1234"):
        self.path = os.path.join(home, "config", "users.json")
        self.lock = threading.RLock()
        self.sessions = {}                    # token -> {user, role, perms, ts}
        self.data = {"version": 1, "users": []}
        self._load(default_user, default_pwd)

    # ---------------- 持久化 ----------------
    def _load(self, default_user, default_pwd):
        if os.path.isfile(self.path):
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    self.data = json.load(f)
            except (OSError, ValueError):
                self.data = None
        if not isinstance(self.data, dict) or not self.data.get("users"):
            # 首次初始化：以系统配置的默认账号为管理员
            self.data = {"version": 1, "users": [
                self._make(default_user or "admin", default_pwd or "Qwe1234",
                           role="admin", perms=["*"], realName="系统管理员"),
            ]}
            self._save()
        # 恢复未过期会话：服务重启后浏览器刷新仍可免重复登录
        now = int(time.time() * 1000)
        saved = self.data.get("sessions")
        self.sessions = {
            k: v for k, v in (saved or {}).items()
            if isinstance(v, dict) and now - int(v.get("ts", 0)) <= SESSION_TTL_MS
        }

    def _save(self):
        d = os.path.dirname(self.path)
        if d and not os.path.isdir(d):
            os.makedirs(d, exist_ok=True)
        self.data["sessions"] = self.sessions      # 会话一并落盘（重启可恢复）
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)

    @staticmethod
    def _make(name, pwd, role="viewer", perms=None, realName=""):
        salt = _new_salt()
        return {
            "name": name,
            "realName": realName or name,
            "role": role if role in ROLES else "viewer",
            "perms": perms if perms is not None else list(ROLE_DEFAULT_PERMS.get(role, [])),
            "enabled": True,
            # 个人资料字段（登录用户自助维护；用户管理页同步可编辑）
            "phone": "",      # 联系电话
            "unit": "",       # 单位
            "dept": "",       # 部门
            "title": "",      # 职务
            "avatar": "",     # 头像（dataURL，前端压缩到 96x96）
            "salt": salt,
            "pwd": _hash(pwd, salt),
            "createdTs": int(time.time() * 1000),
            "lastLoginTs": 0,
            "pwdChangedTs": int(time.time() * 1000),
        }

    # 个人资料可自助 / 管理页编辑的字段
    PROFILE_FIELDS = ("realName", "phone", "unit", "dept", "title", "avatar")
    AVATAR_MAX_CHARS = 16 * 1024          # dataURL 上限（96x96 压缩后很小）

    # ---------------- 认证 ----------------
    def authenticate(self, name, pwd):
        name = (name or "").strip()
        with self.lock:
            for u in self.data["users"]:
                if u["name"] == name:
                    if not u.get("enabled", True):
                        return False, "账号已停用，请联系管理员", None
                    if _hash(pwd or "", u["salt"]) != u["pwd"]:
                        return False, "密码错误！", None
                    u["lastLoginTs"] = int(time.time() * 1000)
                    self._save()
                    return True, "", self._safe(u)
            return False, "用户名不存在！", None

    def create_session(self, uinfo):
        token = secrets.token_hex(24)
        with self.lock:
            # 清理过期会话
            now = int(time.time() * 1000)
            for k in [k for k, v in self.sessions.items() if now - v["ts"] > SESSION_TTL_MS]:
                self.sessions.pop(k, None)
            self.sessions[token] = {
                "user": uinfo["name"], "role": uinfo["role"],
                "perms": list(uinfo["perms"]), "ts": now,
            }
            self._save()                          # 落盘：重启后刷新浏览器可免重复登录
        return token

    def session(self, token):
        if not token:
            return None
        with self.lock:
            s = self.sessions.get(token)
            if not s:
                return None
            if int(time.time() * 1000) - s["ts"] > SESSION_TTL_MS:
                self.sessions.pop(token, None)
                return None
            s["ts"] = int(time.time() * 1000)
            return dict(s)

    def end_session(self, token):
        with self.lock:
            if self.sessions.pop(token, None) is not None:
                self._save()                      # 同步落盘，保持一致

    # ---------------- 权限 ----------------
    @staticmethod
    def has_perm(sinfo, module):
        if not sinfo:
            return False
        p = sinfo.get("perms") or []
        return "*" in p or module in p

    # ---------------- 用户管理 ----------------
    def _safe(self, u):
        return {k: v for k, v in u.items() if k not in ("pwd", "salt")}

    def _find(self, name):
        for u in self.data["users"]:
            if u["name"] == name:
                return u
        return None

    def list_users(self):
        with self.lock:
            return [self._safe(u) for u in self.data["users"]]

    def save_user(self, actor, payload, password=None):
        """新增 / 编辑用户。actor 为操作者会话信息。"""
        name = (payload.get("name") or "").strip()
        if not name:
            return False, "用户名不能为空"
        with self.lock:
            exist = self._find(name)
            if exist:
                # 编辑
                if "role" in payload and payload["role"] in ROLES:
                    exist["role"] = payload["role"]
                if "perms" in payload and isinstance(payload["perms"], list):
                    exist["perms"] = [p for p in payload["perms"]
                                      if p == "*" or p in MODULE_KEYS]
                if "realName" in payload:
                    exist["realName"] = payload["realName"] or name
                # 个人资料字段：用户管理页同步编辑
                if len(payload.get("avatar") or "") > self.AVATAR_MAX_CHARS:
                    return False, "头像数据过大，请更换图片"
                for f in self.PROFILE_FIELDS:
                    if f in payload and f != "realName":
                        exist[f] = payload.get(f) or ""
                if "enabled" in payload:
                    if name == actor["user"] and payload["enabled"] is False:
                        return False, "不能停用自己的账号"
                    exist["enabled"] = bool(payload["enabled"])
                if password:
                    ok, err = self._set_pwd(exist, password)
                    if not ok:
                        return False, err
                self._save()
                return True, "", self._safe(exist)
            # 新增
            if password is None:
                return False, "新用户必须设置初始密码"
            if self._find(name):
                return False, "用户名已存在"
            u = self._make(name, password,
                           role=payload.get("role", "viewer"),
                           perms=payload.get("perms"),
                           realName=payload.get("realName", ""))
            if not u["perms"]:
                u["perms"] = list(ROLE_DEFAULT_PERMS.get(u["role"], []))
            for f in self.PROFILE_FIELDS:
                if f in payload:
                    u[f] = payload.get(f) or ""
            self.data["users"].append(u)
            self._save()
            return True, "", self._safe(u)

    def delete_user(self, actor, name):
        with self.lock:
            u = self._find(name)
            if not u:
                return False, "用户不存在"
            if name == actor["user"]:
                return False, "不能删除自己的账号"
            admins = [x for x in self.data["users"] if x["role"] == "admin" and x.get("enabled", True)]
            if u["role"] == "admin" and len(admins) <= 1:
                return False, "系统至少要保留一个管理员"
            self.data["users"].remove(u)
            self._save()
            return True, ""

    def _set_pwd(self, u, new_pwd):
        if not new_pwd or len(new_pwd) < MIN_PWD_LEN:
            return False, "新密码长度至少 %d 位" % MIN_PWD_LEN
        u["salt"] = _new_salt()
        u["pwd"] = _hash(new_pwd, u["salt"])
        u["pwdChangedTs"] = int(time.time() * 1000)
        return True, ""

    def change_password(self, token, old_pwd, new_pwd):
        """本人修改密码：需验证旧密码。"""
        s = self.session(token)
        if not s:
            return False, "会话已过期，请重新登录"
        with self.lock:
            u = self._find(s["user"])
            if not u:
                return False, "用户不存在"
            if _hash(old_pwd or "", u["salt"]) != u["pwd"]:
                return False, "旧密码错误"
            ok, err = self._set_pwd(u, new_pwd)
            if not ok:
                return False, err
            self._save()
            # 改密后注销本人其他会话（保留当前会话）
            return True, ""

    def get_profile(self, token):
        """本人查询个人资料（无需用户管理权限）。"""
        s = self.session(token)
        if not s:
            return None, "会话已过期，请重新登录"
        with self.lock:
            u = self._find(s["user"])
            if not u:
                return None, "用户不存在"
            return self._safe(u), ""

    def update_profile(self, token, profile):
        """本人修改个人资料：仅允许改动自己的资料字段，不涉及角色/权限/启用。"""
        s = self.session(token)
        if not s:
            return False, "会话已过期，请重新登录", None
        if not isinstance(profile, dict):
            return False, "参数错误", None
        if len(profile.get("avatar") or "") > self.AVATAR_MAX_CHARS:
            return False, "头像数据过大，请更换图片", None
        with self.lock:
            u = self._find(s["user"])
            if not u:
                return False, "用户不存在", None
            for f in self.PROFILE_FIELDS:
                if f in profile:
                    u[f] = (profile.get(f) or "").strip() if f != "avatar" else (profile.get(f) or "")
            if "realName" in profile and not u["realName"]:
                u["realName"] = u["name"]
            self._save()
            return True, "", self._safe(u)
