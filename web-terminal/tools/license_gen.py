# -*- coding: utf-8 -*-
"""注册码生成器（厂商/管理员使用）

生成注册码需要与客户端相同的内置密钥，因此本工具随产品一并交付给管理员使用。

常用方式
--------
1) 交互模式（推荐，双击运行亦可）：
       python tools/license_gen.py

2) 为指定机器码生成 1 年专业版注册码：
       python tools/license_gen.py --machine PKXN-7CPC-MYZM-LVHT-KE2A --days 365 --edition 1

3) 为本机生成注册码：
       python tools/license_gen.py --self --days 0 --edition 1

4) 校验一个注册码：
       python tools/license_gen.py --verify 2V46T-2ICNY-AVLME-FQJB4-W --machine PKXN-...

参数
----
--days    有效期天数，0 = 永久
--edition 版本：0 标准版 / 1 专业版 / 2 演示版
--unbound 生成不绑定机器的通用注册码（谨慎使用）
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import licensing as L  # noqa: E402


def banner():
    print("=" * 68)
    print("  FDAD-DCT B/S 终端 · 注册码生成器")
    print("  用途：为指定机器码签发注册码（离线，无需联网）")
    print("=" * 68)


def show_self():
    fp = L.machine_fingerprint()
    print("  本机机器码 : %s" % L.machine_code())
    print("  主机名     : %s" % fp["hostname"])
    print("  MAC 地址   : %s" % (", ".join(fp["macs"]) or "-"))
    print("  系统盘序列 : %s" % (fp["volume"] or "-"))
    print("  平台       : %s" % fp["platform"])
    print("-" * 68)


def issue(machine, days, edition, bind=True, quiet=False):
    code = L.generate_code(machine, days=days, edition=edition, bind=bind)
    info = L.parse_code(code)
    if not quiet:
        print("  目标机器码 : %s" % (machine if bind else "（通用码，不绑机器）"))
        print("  版本       : %s" % info["editionName"])
        print("  有效期     : %s" % (info["expire"] or "永久"))
        print("  注册码     :")
        print()
        print("      %s" % code)
        print()
    else:
        print(code)
    return code


def interactive():
    banner()
    show_self()
    print("  提示：机器码可在客户端「登录页 → 注册」或「系统设置 → 授权信息」中查看。")
    print()
    mc = input("  请输入目标机器码（直接回车 = 本机）: ").strip()
    if not mc:
        mc = L.machine_code()
        print("  → 使用本机机器码: %s" % mc)
    days_s = input("  有效期天数（0 = 永久，回车默认 365）: ").strip()
    days = 365 if days_s == "" else int(days_s)
    print("  版本：0 标准版 / 1 专业版 / 2 演示版")
    ed_s = input("  选择版本（回车默认 1 专业版）: ").strip()
    edition = 1 if ed_s == "" else int(ed_s)
    print("-" * 68)
    code = issue(mc, days, edition)
    print("-" * 68)
    print("  操作步骤：")
    print("    1) 复制上面的注册码")
    print("    2) 在客户端登录页点击「注册」，粘贴注册码并提交")
    print("    3) 或登录后进入「系统设置 → 授权信息」完成激活")
    return code


def main():
    ap = argparse.ArgumentParser(
        description="FDAD-DCT 注册码生成/校验工具",
        formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ap.add_argument("--machine", help="目标机器码")
    ap.add_argument("--self", action="store_true", help="为本机生成")
    ap.add_argument("--days", type=int, default=365, help="有效期天数，0=永久")
    ap.add_argument("--edition", type=int, default=1, choices=[0, 1, 2], help="版本")
    ap.add_argument("--unbound", action="store_true", help="生成不绑机器的通用码")
    ap.add_argument("--verify", help="校验注册码")
    ap.add_argument("--quiet", action="store_true", help="仅输出注册码本身")
    a = ap.parse_args()

    if a.verify:
        mc = a.machine or L.machine_code()
        ok, info = L.verify_code(a.verify, mc)
        print(("校验通过 ✓" if ok else "校验失败 ✗") + "  " + info.get("reason", ""))
        if ok:
            print("  版本   : %s" % info["editionName"])
            print("  到期   : %s" % (info["expire"] or "永久"))
            if info.get("remainDays") is not None:
                print("  剩余   : %d 天" % info["remainDays"])
        sys.exit(0 if ok else 1)

    if a.machine or a.self or a.unbound or a.quiet:
        machine = a.machine or L.machine_code()
        issue(machine, a.days, a.edition, bind=not a.unbound, quiet=a.quiet)
        return

    try:
        interactive()
    except (KeyboardInterrupt, EOFError):
        print("\n已取消。")
    except ValueError as e:
        print("\n输入有误：%s" % e)


if __name__ == "__main__":
    main()
