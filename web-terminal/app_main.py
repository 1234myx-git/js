# -*- coding: utf-8 -*-
"""
FDAD-DCT B/S 终端 —— 图形界面启动器（打包为 exe 用）
====================================================
设计目标：**双击即用，不弹黑色控制台窗口**。

工作方式：
  1. 以 exe 所在目录为数据根目录（FDAD_HOME），首次运行时把内置的
     static/（前端页面）与 config/（设备拓扑）释放到该目录，便于用户修改；
  2. 自动选择空闲端口（默认 8080，被占用则顺延）；
  3. 启动 HTTP/SSE 服务并自动打开默认浏览器；
  4. 写入 server.pid / server.url，供「停止服务.bat」优雅结束进程；
  5. 通过 /api/system/shutdown 可优雅停止（页面上也有入口）。

雷达轨迹数据不打包进 exe（98MB，且需可更新）：
  启动器会依次在  exe目录/FDAD-DCTv3.0.11/trackLogT、exe目录/trackLogT、
  环境变量 FDAD_TRACKS 指定目录 中查找。
"""

import os
import sys
import socket
import threading
import webbrowser


def _app_dir():
    """exe 所在目录；脚本方式运行时为源码目录。"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def _res_dir():
    """PyInstaller 解包出来的只读资源目录。"""
    return getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))


def setup_stdio(home):
    """--noconsole 模式下 sys.stdout/stderr 为 None，print 会崩，重定向到日志。"""
    log_path = os.path.join(home, "service.log")
    try:
        fh = open(log_path, "a", encoding="utf-8", buffering=1)
        sys.stdout = fh
        sys.stderr = fh
    except OSError:
        class _Null:
            def write(self, *_a): return None
            def flush(self): return None
        sys.stdout = sys.stderr = _Null()
    return log_path


def seed_resources(home):
    """首次运行：把只读资源释放到数据目录（不覆盖已有配置，保住用户改动）。"""
    res = _res_dir()
    for name in ("static", "config"):
        src = os.path.join(res, name)
        dst = os.path.join(home, name)
        if not os.path.isdir(src):
            continue
        if not os.path.isdir(dst):
            import shutil
            shutil.copytree(src, dst)
            print("[init] 释放 %s -> %s" % (name, dst))
        elif name == "static":
            # 前端页面每次随程序更新（不含用户数据），覆盖以保持版本一致
            import shutil
            try:
                shutil.rmtree(dst)
                shutil.copytree(src, dst)
                print("[init] 更新 static -> %s" % dst)
            except OSError as e:
                print("[warn] 更新 static 失败: %s" % e)


def pick_port(host, start=8080, tries=50):
    for p in range(start, start + tries):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.bind((host, p))          # 不设 SO_REUSEADDR，占用即失败 → 顺延
            return p
        except OSError:
            continue
        finally:
            s.close()
    return start


def main():
    home = _app_dir()
    os.environ["FDAD_HOME"] = home                 # server.py / datastore.py 读取
    log_path = setup_stdio(home)

    print("=" * 64)
    print("FDAD-DCT B/S 终端启动  %s" % __import__("datetime").datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    print("数据目录: %s" % home)

    seed_resources(home)
    sys.path.insert(0, _res_dir())
    if _res_dir() not in sys.path:
        sys.path.insert(0, _res_dir())

    import server as srv

    host = "127.0.0.1"
    port = pick_port(host, 8080)
    if port != 8080:
        print("[info] 8080 被占用，改用端口 %d" % port)

    httpd, url = srv.build_app(host, port, speed=1.0, tracks=None,
                               autoplay=True, log=lambda *a: print("  ", *a))

    # 记录 pid / url，供停止脚本与用户查看
    try:
        with open(os.path.join(home, "server.pid"), "w", encoding="utf-8") as fh:
            fh.write(str(os.getpid()))
        with open(os.path.join(home, "server.url"), "w", encoding="utf-8") as fh:
            fh.write(url)
    except OSError as e:
        print("[warn] 无法写入 pid 文件: %s" % e)

    print("  访问地址: %s" % url)
    print("  登录账号: admin / Qwe1234")
    print("  停止方式: 关闭本程序进程，或调用 %s/api/system/shutdown" % url)
    print("=" * 64)

    threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        try:
            httpd.server_close()
        except Exception:
            pass
        print("服务已停止。")


if __name__ == "__main__":
    main()
