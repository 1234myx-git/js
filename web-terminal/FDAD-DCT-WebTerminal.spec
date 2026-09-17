# -*- mode: python ; coding: utf-8 -*-
# ============================================================
# FDAD-DCT B/S 终端打包配置
#   生成无控制台窗口的单文件 exe：
#     pyinstaller FDAD-DCT-WebTerminal.spec --noconfirm --clean
#   产物： dist/FDAD-DCT-Web终端.exe
#
# 说明：
#   · static/（前端）与 config/（设备拓扑）打包为资源，首次运行释放到 exe 目录；
#   · 雷达轨迹数据 trackLogT（约 98MB）不打包 —— 放在 exe 同级目录即可被自动识别，
#     即  exe所在目录/FDAD-DCTv3.0.11/trackLogT  或  exe所在目录/trackLogT；
#   · --noconsole：双击运行不出现黑色命令行窗口，日志写入 service.log。
# ============================================================

import os

block_cipher = None
HERE = os.path.abspath(os.path.dirname(SPEC))

datas = [
    (os.path.join(HERE, 'static', ''), 'static'),
    (os.path.join(HERE, 'config', ''), 'config'),
]

a = Analysis(
    [os.path.join(HERE, 'app_main.py')],
    pathex=[HERE],
    binaries=[],
    datas=datas,
    hiddenimports=[],
    hookspath=[],
    runtime_hooks=[],
    excludes=['tkinter', 'unittest', 'pydoc_data'],
    cipher=block_cipher,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    name='FDAD-DCT-Web终端',
    console=False,          # 关键：不显示控制台窗口
    icon=None,
    upx=False,
)
