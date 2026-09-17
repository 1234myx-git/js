# -*- coding: utf-8 -*-
"""从已缓存的 Commons 搜索结果里取出 3 张登录页照片的缩略图 URL 清单。"""
import json
import os

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   ".cache", "radar_search.json")
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   ".cache", "photo_urls.txt")

WANT = {
    "File:Antenna of Airport Surveillance Radar.jpg": "login-radar-1.jpg",
    "File:Radar IATA ZAG ICAO LDZA.JPG": "login-radar-2.jpg",
    "File:Mount Parker 2004 Route Surveillance Radar in Hong Kong.jpg": "login-radar-3.jpg",
}

d = json.load(open(SRC, encoding="utf-8"))
pages = (d.get("query") or {}).get("pages") or {}
lines = []
for p in pages.values():
    t = p["title"]
    if t in WANT:
        u = p["imageinfo"][0]["thumburl"].split("?")[0]
        lines.append(WANT[t] + "\t" + u)
with open(OUT, "w", encoding="utf-8") as f:
    f.write("\n".join(lines))
print("wrote", OUT)
print("\n".join(lines))
