# -*- coding: utf-8 -*-
"""登录页背景图下载：从 Wikimedia Commons 取 CC 授权的实物雷达照片。

选图原则：免费授权（Public domain / CC0 / CC BY / CC BY-SA）、
横构图、高分辨率、主题为对空监视雷达天线/阵地。
下载 1920px 缩略图，保存到 static/img/login-radar-*.jpg。
"""
import json
import os
import time
import urllib.parse
import urllib.request

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "static", "img")
UA = {"User-Agent": "FDAD-DCT-WebTerminal/1.0 (local; contact: none)"}

# (Commons 文件名, 保存名)
PICKS = [
    ("File:Antenna of Airport Surveillance Radar.jpg", "login-radar-1.jpg"),
    ("File:Radar IATA ZAG ICAO LDZA.JPG", "login-radar-2.jpg"),
    ("File:Mount Parker 2004 Route Surveillance Radar in Hong Kong.jpg", "login-radar-3.jpg"),
]


def api_thumburl(title, width=1920):
    q = urllib.parse.urlencode({
        "action": "query", "titles": title, "prop": "imageinfo",
        "iiprop": "url|size|extmetadata", "iiurlwidth": str(width), "format": "json",
    })
    url = "https://commons.wikimedia.org/w/api.php?" + q
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=40) as r:
                d = json.load(r)
            pages = d["query"]["pages"]
            for p in pages.values():
                ii = p["imageinfo"][0]
                lic = (ii.get("extmetadata") or {}).get("LicenseShortName", {}).get("value", "?")
                return ii["thumburl"], lic
        except Exception as e:
            print("  api retry", attempt, e)
            time.sleep(2)
    return None, None


def fetch(url, dst):
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=90) as r:
                data = r.read()
            if len(data) > 30000 and data[:2] == b"\xff\xd8":
                with open(dst, "wb") as f:
                    f.write(data)
                return len(data)
            print("  bad payload", len(data), data[:60])
        except Exception as e:
            print("  dl retry", attempt, e)
        time.sleep(2)
    return 0


def main():
    os.makedirs(OUT, exist_ok=True)
    ok = []
    for title, name in PICKS:
        print(title)
        tu, lic = api_thumburl(title)
        if not tu:
            print("  no url"); continue
        dst = os.path.join(OUT, name)
        n = fetch(tu, dst)
        print("  ->", name, n, "bytes", "|", lic)
        if n:
            ok.append((name, lic))
    print("done:", ok)


if __name__ == "__main__":
    main()
