# -*- coding: utf-8 -*-
"""获取本机局域网 IPv4（UDP trick，不真正发包）。"""
import socket
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
try:
    s.connect(("223.5.5.5", 80))
    print("LAN-IP:", s.getsockname()[0])
finally:
    s.close()
