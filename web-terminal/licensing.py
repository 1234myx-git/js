# -*- coding: utf-8 -*-
"""授权 / 注册码模块

设计目标
--------
1. 机器码：由主机唯一信息（MAC + 系统盘卷序列号 + 主机名）派生，形如 XXXX-XXXX-XXXX-XXXX-XXXX。
2. 注册码：由厂商侧用内置密钥对「机器码摘要 + 到期日 + 版本」做 HMAC 签名后 Base32 编码，
   用户只需把注册码粘贴到客户端即可完成激活（离线可用，无需联网）。
3. 校验：客户端用同一密钥验签，并校验机器绑定与到期时间。

注册码结构（Base32，忽略大小写与连字符）
----------------------------------------
    [机器码摘要 4B][到期日 uint16 2B][版本 1B][签名 6B]  = 13 字节
    到期日 = 距 BASE_DATE(2026-01-01) 的天数；0 表示永久授权。
    机器码摘要全 0 表示「不绑机器」（适用于批量/演示授权）。

注意：本项目为离线单机授权方案，密钥内置于客户端与注册机中，
      属于「防误用」级别；如用于商业发布请替换为服务端在线授权。
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import os
import platform
import re
import subprocess
import time
import uuid
from datetime import date, datetime, timedelta

# 内置密钥（客户端与 tools/license_gen.py 共用；发布前请替换）
SECRET = b"FDAD-DCT-BWR-T20-LICENSE-2026"

BASE_DATE = date(2026, 1, 1)
MACHINE_DIGEST_LEN = 4
SIG_LEN = 6
TRIAL_DAYS_DEFAULT = 30
EDITIONS = {0: "标准版", 1: "专业版", 2: "演示版"}


# --------------------------------------------------------------------------
# 机器码
# --------------------------------------------------------------------------
def _mac_addresses():
    macs = set()
    try:
        m = uuid.getnode()
        if (m >> 40) % 2 == 0:          # 第 41 位为 0 表示合法单播 MAC
            macs.add("%012X" % m)
    except Exception:
        pass
    try:
        out = subprocess.run(["getmac", "/fo", "csv", "/nh"],
                             capture_output=True, timeout=5)
        for line in out.stdout.decode("gbk", "ignore").splitlines():
            for tok in re.findall(r"([0-9A-Fa-f]{2}(?:-[0-9A-Fa-f]{2}){5})", line):
                macs.add(tok.replace("-", "").upper())
    except Exception:
        pass
    return sorted(macs)


def _volume_serial():
    """Windows 系统盘卷序列号；非 Windows 返回空。"""
    if platform.system() != "Windows":
        return ""
    try:
        out = subprocess.run(["cmd", "/c", "vol", "C:"],
                             capture_output=True, timeout=5)
        txt = out.stdout.decode("gbk", "ignore")
        m = re.search(r"([0-9A-Fa-f]{4})-([0-9A-Fa-f]{4})", txt)
        if m:
            return (m.group(1) + m.group(2)).upper()
    except Exception:
        pass
    return ""


def machine_fingerprint():
    """原始指纹串（用于调试/排查）"""
    return {
        "hostname": platform.node() or "",
        "macs": _mac_addresses(),
        "volume": _volume_serial(),
        "platform": platform.system() + platform.machine(),
    }


def machine_code():
    """返回形如 A1B2-C3D4-E5F6-0718-2930 的机器码（20 个 Base32 字符）。"""
    fp = machine_fingerprint()
    raw = "|".join([
        fp["hostname"], ",".join(fp["macs"]), fp["volume"], fp["platform"],
    ])
    h = hashlib.sha256(raw.encode("utf-8")).digest()
    return _group(base64.b32encode(h[:12]).decode("ascii").rstrip("="), 4)


def machine_digest(code=None):
    """机器码 → 4 字节摘要"""
    mc = (code or machine_code()).upper().replace("-", "")
    return hashlib.sha256(mc.encode("ascii")).digest()[:MACHINE_DIGEST_LEN]


# --------------------------------------------------------------------------
# 编解码工具
# --------------------------------------------------------------------------
def _group(s, n):
    return "-".join(s[i:i + n] for i in range(0, len(s), n))


def _b32_encode(b):
    return base64.b32encode(b).decode("ascii").rstrip("=")


def _b32_decode(s):
    s = re.sub(r"[^A-Za-z2-7]", "", (s or "").upper())
    if not s:
        raise ValueError("注册码为空")
    pad = "=" * ((8 - len(s) % 8) % 8)
    return base64.b32decode(s + pad)


def _days(expire: date | None) -> int:
    if expire is None:
        return 0
    return max(0, (expire - BASE_DATE).days)


def _date_from_days(d: int):
    if d == 0:
        return None
    return BASE_DATE + timedelta(days=d)


# --------------------------------------------------------------------------
# 生成 / 校验
# --------------------------------------------------------------------------
def generate_code(machine=None, days=365, edition=0, bind=True, secret=SECRET):
    """生成注册码。

    machine : 目标机器码；bind=False 时生成不绑机器的通用码。
    days    : 有效期天数；0 表示永久。
    """
    if bind:
        md = machine_digest(machine)
    else:
        md = b"\x00" * MACHINE_DIGEST_LEN
    exp = 0 if not days else (date.today() + timedelta(days=days) - BASE_DATE).days
    if exp < 0 or exp > 0xFFFF:
        raise ValueError("有效期超出可编码范围")
    body = md + exp.to_bytes(2, "big") + bytes([edition & 0xFF])
    sig = hmac.new(secret, body, hashlib.sha256).digest()[:SIG_LEN]
    return _group(_b32_encode(body + sig), 5)


def parse_code(code, secret=SECRET):
    """解析注册码（不校验机器绑定）。返回 dict 或抛异常。"""
    blob = _b32_decode(code)
    need = MACHINE_DIGEST_LEN + 2 + 1 + SIG_LEN
    if len(blob) < need:
        raise ValueError("注册码长度不正确")
    body, sig = blob[:need - SIG_LEN], blob[need - SIG_LEN:need]
    want = hmac.new(secret, body, hashlib.sha256).digest()[:SIG_LEN]
    if not hmac.compare_digest(sig, want):
        raise ValueError("注册码校验失败（可能输入有误或非本产品注册码）")
    md = body[:MACHINE_DIGEST_LEN]
    exp_days = int.from_bytes(body[MACHINE_DIGEST_LEN:MACHINE_DIGEST_LEN + 2], "big")
    edition = body[-1]
    exp = _date_from_days(exp_days)
    return {
        "machineDigest": md.hex().upper(),
        "unbound": md == b"\x00" * MACHINE_DIGEST_LEN,
        "expire": exp.strftime("%Y-%m-%d") if exp else None,
        "perpetual": exp is None,
        "edition": edition,
        "editionName": EDITIONS.get(edition, "未知版本"),
    }


def verify_code(code, machine=None, secret=SECRET):
    """完整校验：签名 + 机器绑定 + 到期。返回 (ok, info)"""
    try:
        info = parse_code(code, secret)
    except Exception as e:
        return False, {"ok": False, "reason": str(e)}
    if not info["unbound"]:
        if machine_digest(machine) != binascii.unhexlify(info["machineDigest"]):
            return False, dict(info, ok=False, reason="注册码与本机机器码不匹配")
    if not info["perpetual"]:
        exp = datetime.strptime(info["expire"], "%Y-%m-%d").date()
        if exp < date.today():
            return False, dict(info, ok=False, reason="注册码已过期（到期日 %s）" % info["expire"])
        info["remainDays"] = (exp - date.today()).days
    else:
        info["remainDays"] = None
    return True, dict(info, ok=True, reason="校验通过")


# --------------------------------------------------------------------------
# 授权文件（持久化于 config/license.json）
# --------------------------------------------------------------------------
def license_path(config_dir):
    return os.path.join(config_dir, "license.json")


def default_state(config_dir):
    return {
        "code": "",
        "activatedAt": None,
        "firstRun": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "trialDays": TRIAL_DAYS_DEFAULT,
        "machineCode": machine_code(),
    }


def load_state(config_dir):
    p = license_path(config_dir)
    if not os.path.isfile(p):
        st = default_state(config_dir)
        save_state(config_dir, st)
        return st
    try:
        with open(p, "r", encoding="utf-8") as fh:
            st = json.load(fh)
    except Exception:
        st = default_state(config_dir)
        save_state(config_dir, st)
        return st
    base = default_state(config_dir)
    base.update(st)
    base["machineCode"] = machine_code()      # 始终以当前机器为准
    return base


def save_state(config_dir, st):
    os.makedirs(config_dir, exist_ok=True)
    tmp = license_path(config_dir) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(st, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, license_path(config_dir))


def status(config_dir):
    """授权状态：licensed / trial / trial_expired / invalid"""
    st = load_state(config_dir)
    mc = st["machineCode"]
    out = {
        "machineCode": mc,
        "licensed": False,
        "status": "trial",
        "statusName": "试用中",
        "edition": None,
        "editionName": None,
        "expire": None,
        "perpetual": False,
        "remainDays": None,
        "trialDays": st.get("trialDays", TRIAL_DAYS_DEFAULT),
        "trialRemainDays": 0,
        "activatedAt": st.get("activatedAt"),
        "firstRun": st.get("firstRun"),
    }
    # 试用期剩余
    try:
        first = datetime.strptime(st.get("firstRun"), "%Y-%m-%d %H:%M:%S")
    except Exception:
        first = datetime.now()
        st["firstRun"] = first.strftime("%Y-%m-%d %H:%M:%S")
        save_state(config_dir, st)
    used = (datetime.now() - first).days
    out["trialRemainDays"] = max(0, out["trialDays"] - used)

    code = (st.get("code") or "").strip()
    if code:
        ok, info = verify_code(code, mc)
        if ok:
            out.update({
                "licensed": True, "status": "licensed", "statusName": "已授权",
                "edition": info["edition"], "editionName": info["editionName"],
                "expire": info["expire"], "perpetual": info["perpetual"],
                "remainDays": info.get("remainDays"),
            })
            return out
        out["status"] = "invalid"
        out["statusName"] = "注册码无效"
        out["invalidReason"] = info.get("reason")
        return out

    if out["trialRemainDays"] <= 0:
        out["status"] = "trial_expired"
        out["statusName"] = "试用已到期"
    return out


def activate(config_dir, code):
    """激活：校验并写入授权文件"""
    st = load_state(config_dir)
    mc = st["machineCode"]
    ok, info = verify_code(code, mc)
    if not ok:
        return False, info.get("reason", "注册码无效")
    st["code"] = re.sub(r"\s+", "", code).upper()
    st["activatedAt"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    save_state(config_dir, st)
    return True, status(config_dir)


def deactivate(config_dir):
    st = load_state(config_dir)
    st["code"] = ""
    st["activatedAt"] = None
    save_state(config_dir, st)
    return status(config_dir)
