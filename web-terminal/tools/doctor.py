# -*- coding: utf-8 -*-
"""环境自检工具（doctor）

用途：在启动服务前，检查本机是否具备运行 FDAD-DCT B/S 终端所需的环境。
本项目后端仅依赖 Python 标准库，无需 pip 安装任何第三方包。

用法：
    python tools/doctor.py            # 自检并输出报告
    python tools/doctor.py --json     # 以 JSON 输出（供程序调用）
"""
import argparse
import json
import os
import socket
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

REQUIRED = [
    ("server.py", "服务主程序"),
    ("datastore.py", "数据层（航迹解析/识别/告警）"),
    ("config/device_config.json", "设备拓扑配置"),
    ("static/index.html", "前端页面"),
    ("static/css/app.css", "前端样式"),
    ("static/js/tactical.js", "态势渲染引擎"),
    ("static/js/offline.js", "离线演示数据源"),
    ("static/js/api.js", "接口通信层"),
    ("static/js/panels.js", "功能面板"),
    ("static/js/app.js", "应用主逻辑"),
]

OPTIONAL = [
    ("config/target_db.json", "目标识别数据库"),
    ("config/license.json", "授权文件（注册后生成）"),
    ("操作说明书.md", "操作说明书"),
]

# 这些是运行时需要的标准库模块（仅用于向用户说明"无需安装"）
STDLIB_USED = ["http.server", "sqlite3", "json", "csv", "threading", "hmac", "hashlib", "urllib.parse"]

MIN_PY = (3, 8)


def check_python():
    v = sys.version_info
    ok = (v.major, v.minor) >= MIN_PY
    return {
        "ok": ok,
        "version": "%d.%d.%d" % (v.major, v.minor, v.micro),
        "executable": sys.executable,
        "bits": 64 if sys.maxsize > 2 ** 32 else 32,
        "required": ">= %d.%d" % MIN_PY,
        "platform": sys.platform,
        "detail": "Python 版本满足要求" if ok else "Python 版本过低，需升级到 %d.%d 及以上" % MIN_PY,
    }


def check_deps():
    """确认导入的模块全部来自标准库（无需 pip 安装）。"""
    missing = []
    for m in STDLIB_USED:
        try:
            __import__(m)
        except Exception as e:  # pragma: no cover
            missing.append("%s (%s)" % (m, e))
    return {
        "ok": not missing,
        "third_party": [],
        "stdlib": STDLIB_USED,
        "missing": missing,
        "detail": "后端仅依赖 Python 标准库，无需安装任何第三方包/插件" if not missing
                  else "缺少标准库模块：" + ", ".join(missing),
    }


def check_files():
    miss_req, miss_opt, found = [], [], []
    for rel, desc in REQUIRED:
        p = os.path.join(ROOT, rel.replace("/", os.sep))
        (found if os.path.isfile(p) else miss_req).append(rel)
    for rel, desc in OPTIONAL:
        p = os.path.join(ROOT, rel.replace("/", os.sep))
        if not os.path.isfile(p):
            miss_opt.append(rel)
    return {
        "ok": not miss_req,
        "missing_required": miss_req,
        "missing_optional": miss_opt,
        "detail": "全部必需文件就位" if not miss_req else "缺少必需文件：" + ", ".join(miss_req),
    }


def check_json():
    """校验关键 JSON 配置可解析。"""
    bad = []
    for rel in ("config/device_config.json", "config/target_db.json"):
        p = os.path.join(ROOT, rel.replace("/", os.sep))
        if not os.path.isfile(p):
            continue
        try:
            with open(p, "r", encoding="utf-8") as fh:
                json.load(fh)
        except Exception as e:
            bad.append("%s: %s" % (rel, e))
    return {"ok": not bad, "bad": bad,
            "detail": "配置文件格式正确" if not bad else "配置解析失败：" + "; ".join(bad)}


def check_port(prefer=8080, span=20):
    """探测可用端口：返回第一个可绑定的端口。"""
    for port in range(prefer, prefer + span):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.bind(("127.0.0.1", port))
            s.close()
            return {"ok": True, "free": port, "preferred": prefer,
                    "busy": port != prefer,
                    "detail": "端口 %d 可用" % port if port == prefer
                    else "端口 %d 被占用，建议改用 %d" % (prefer, port)}
        except OSError:
            s.close()
    return {"ok": False, "free": None, "preferred": prefer,
            "detail": "端口 %d~%d 均被占用，请先关闭占用程序" % (prefer, prefer + span - 1)}


def check_data():
    """检查航迹数据源是否存在（缺失时功能自动降级，不算致命）。"""
    parent = os.path.dirname(ROOT)
    cands = [
        os.path.join(parent, "FDAD-DCTv3.0.11", "trackLogT"),
        os.path.join(ROOT, "trackLogT"),
    ]
    for d in cands:
        if os.path.isdir(d):
            n = len([f for f in os.listdir(d) if f.lower().endswith(".csv")])
            return {"ok": n > 0, "dir": d, "files": n,
                    "detail": "发现 %d 个航迹录制文件" % n}
    return {"ok": False, "dir": None, "files": 0,
            "detail": "未找到 trackLogT 航迹目录（将使用离线演示/合成数据）"}


def browser_hint():
    return {
        "detail": "启动后请使用 Chrome / Edge / Firefox 打开访问地址",
        "note": "IE 浏览器不支持（需支持 SSE 与 Canvas 2D）",
    }


def run_all(prefer_port=8080):
    return {
        "python": check_python(),
        "dependencies": check_deps(),
        "files": check_files(),
        "config": check_json(),
        "port": check_port(prefer_port),
        "data": check_data(),
        "browser": browser_hint(),
    }


def render(rep):
    L = []
    def line(ok, title, detail, extra=""):
        L.append("  %s %-14s %s%s" % ("[通过]" if ok else "[注意]", title, detail,
                                      ("  " + extra) if extra else ""))
    L.append("=" * 68)
    L.append("  FDAD-DCT B/S 终端 · 环境自检报告")
    L.append("=" * 68)
    p = rep["python"]
    line(p["ok"], "Python", p["detail"],
         "(%s, %d 位, %s)" % (p["version"], p["bits"], p["executable"]))
    d = rep["dependencies"]
    line(d["ok"], "依赖包", d["detail"])
    f = rep["files"]
    line(f["ok"], "程序文件", f["detail"])
    if f["missing_optional"]:
        L.append("            可选文件缺失（不影响运行）：" + ", ".join(f["missing_optional"]))
    c = rep["config"]
    line(c["ok"], "配置文件", c["detail"])
    pt = rep["port"]
    line(pt["ok"], "服务端口", pt["detail"])
    da = rep["data"]
    line(da["ok"], "航迹数据", da["detail"])
    L.append("        浏览器要求：" + rep["browser"]["detail"] + "；" + rep["browser"]["note"])
    L.append("=" * 68)
    fatal = (not p["ok"]) or (not d["ok"]) or (not f["ok"])
    L.append("  结论：" + ("环境正常，可直接启动服务。" if not fatal
                          else "存在阻断项，请先按上方提示处理。"))
    if not p["ok"]:
        L.append("")
        L.append("  【需要手工安装】Python 3.8 及以上（勾选 Add Python to PATH）")
        L.append("     下载地址：https://www.python.org/downloads/windows/")
    if pt["busy"]:
        L.append("")
        L.append("  【建议】改用空闲端口启动：")
        L.append("     python server.py --port %s" % pt["free"])
    L.append("=" * 68)
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser(description="FDAD-DCT B/S 终端环境自检")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出")
    ap.add_argument("--port", type=int, default=8080, help="期望端口")
    a = ap.parse_args()
    rep = run_all(a.port)
    if a.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        print(render(rep))
    fatal = (not rep["python"]["ok"]) or (not rep["dependencies"]["ok"]) or (not rep["files"]["ok"])
    sys.exit(1 if fatal else 0)


if __name__ == "__main__":
    main()
