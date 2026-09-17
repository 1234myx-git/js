# -*- coding: utf-8 -*-
"""Re-download login radar photos from Wikimedia Commons with JPEG validation."""
import json, sys, urllib.request, urllib.parse, pathlib, io

UA = {"User-Agent": "FDAD-DCT-WebTerminal/3.0 (local demo; contact: none)"}
OUT = pathlib.Path(__file__).resolve().parent.parent / "static" / "img"
API = "https://commons.wikimedia.org/w/api.php"

def api(params):
    params = dict(params, format="json")
    url = API + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)

def search_titles(term, limit=20):
    data = api({"action": "query", "list": "search", "srsearch": term,
                "srnamespace": "6", "srlimit": str(limit)})
    return [hit["title"] for hit in data.get("query", {}).get("search", [])]

def imageinfo(titles):
    if not titles:
        return []
    data = api({"action": "query", "titles": "|".join(titles[:10]),
                "prop": "imageinfo", "iiprop": "url|mime|size|extmetadata",
                "iiurlwidth": "1920"})
    pages = data.get("query", {}).get("pages", {})
    out = []
    for p in pages.values():
        for ii in p.get("imageinfo", []):
            md = ii.get("extmetadata", {})
            lic = (md.get("LicenseShortName", {}) or {}).get("value", "")
            artist = (md.get("Artist", {}) or {}).get("value", "")
            if ii.get("mime") == "image/jpeg" and ii.get("width", 0) >= 1200:
                out.append({
                    "title": p.get("title", ""),
                    "thumb": ii.get("thumburl") or ii.get("url"),
                    "url": ii.get("url"),
                    "license": lic,
                    "artist": artist,
                })
    return out

def valid_jpeg(b):
    return len(b) > 40000 and b[:2] == b"\xff\xd8"

def download(cand, dest):
    for url in (cand["thumb"], cand["url"]):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=60) as r:
                b = r.read()
            if valid_jpeg(b):
                dest.write_bytes(b)
                return True, len(b)
        except Exception as e:
            print("  try", url[:80], "->", e)
    return False, 0

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    # slots still broken: 2 and 3
    terms = ["military radar antenna site:commons.wikimedia.org",
             "air surveillance radar",
             "radar station",
             "weather radar antenna",
             "S-band radar"]
    cands = []
    seen = set()
    for t in terms:
        titles = search_titles(t)
        infos = imageinfo(titles)
        for c in infos:
            if c["title"] in seen:
                continue
            seen.add(c["title"])
            # avoid licenses that require complex attribution handling? CC BY/SA fine with attribution
            cands.append(c)
        if len(cands) >= 30:
            break
    print("candidates:", len(cands))
    slot = 2
    for c in cands:
        if slot > 3:
            break
        dest = OUT / ("login-radar-%d.jpg" % slot)
        print("try", c["title"], c["license"])
        ok, n = download(c, dest)
        if ok:
            print("  saved", dest.name, n, "bytes |", c["license"])
            meta = {"title": c["title"], "license": c["license"], "artist": c["artist"]}
            (OUT / ("login-radar-%d.json" % slot)).write_text(
                json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
            slot += 1
        else:
            print("  FAILED (no valid jpeg)")
    print("done, slots filled up to", slot - 1)

if __name__ == "__main__":
    main()
