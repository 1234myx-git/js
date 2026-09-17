# -*- coding: utf-8 -*-
"""
地图服务（底图瓦片）
====================
原程序 GUI/GeoMap 依赖 **Bing 卫星在线瓦片 + 本地 map.sqlitedb**；
`config/device_config.json` 里 system.map 仍是 `SATELLITE_BING / ./map.sqlitedb`，
但该数据库文件在发布包里并不存在 —— 这正是"地图加载不出来"的根因。

本模块把底图改造成「多源 + 离线兜底」：

  1. 底图源注册表 SOURCES —— 在线卫星 / 在线街道 / 纯离线矢量 / 本地 MBTiles；
  2. 瓦片统一走 `/api/map/tile`，服务端做 **磁盘缓存**（断网后仍可复用已看过的区域）；
  3. 在线源不可达时逐级降级：在线瓦片 → 本地 MBTiles → 前端内置矢量底图；
  4. 视口范围默认取原程序 `record.json` 的 GUI/GeoMap（lat1/lat2/lon1/lon2）。

零第三方依赖：仅用标准库（urllib / sqlite3）。
"""

import os
import gzip
import time
import json
import sqlite3
import threading

# --------------------------------------------------------------------------
# 底图源注册表
# --------------------------------------------------------------------------
# axis:  URL 模板里的占位顺序。Esri 用的是 {z}/{y}/{x}（TMS 行序），
#        OSM 用的是 {z}/{x}/{y}。写错会让整幅图错位，必须显式声明。
SOURCES = {
    "SATELLITE": {
        "name": "卫星影像（Esri）",
        "short": "卫星",
        "kind": "raster",
        "online": True,
        "url": "https://server.arcgisonline.com/ArcGIS/rest/services/"
               "World_Imagery/MapServer/tile/{z}/{y}/{x}",
        "axis": "zyx",
        "minZoom": 3, "maxZoom": 19,
        "attribution": "Esri · Maxar · Earthstar Geographics",
        "note": "全球卫星影像，无需 Key；断网自动降级为离线底图。",
    },
    "HYBRID": {
        "name": "卫星 + 地名标注",
        "short": "混合",
        "kind": "raster",
        "online": True,
        "url": "https://server.arcgisonline.com/ArcGIS/rest/services/"
               "Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}",
        "axis": "zyx",
        "minZoom": 3, "maxZoom": 19,
        "attribution": "Esri · Garmin · OpenStreetMap",
        "layer": "overlay",
        "note": "透明标注层，叠加在卫星影像之上显示地名与边界。",
    },
    "STREET": {
        "name": "街道图（OSM）",
        "short": "街道",
        "kind": "raster",
        "online": True,
        "url": "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
        "axis": "zxy",
        "minZoom": 3, "maxZoom": 19,
        "attribution": "© OpenStreetMap contributors",
        "note": "矢量街道风格，非卫星影像；适合内网低速链路。",
    },
    "TOPO": {
        "name": "地形图（Esri World Topo）",
        "short": "地形",
        "kind": "raster",
        "online": True,
        "url": "https://server.arcgisonline.com/ArcGIS/rest/services/"
               "World_Topo_Map/MapServer/tile/{z}/{y}/{x}",
        "axis": "zyx",
        "minZoom": 3, "maxZoom": 19,
        "attribution": "Esri · OpenStreetMap contributors",
        "note": "免费无 Key 的世界地形图：等高线、水系、道路，适合低空航线研判。",
    },
    "DARK": {
        "name": "深色底图（Carto Dark Matter）",
        "short": "深色",
        "kind": "raster",
        "online": True,
        "url": "https://a.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}.png",
        "axis": "zxy",
        "minZoom": 2, "maxZoom": 19,
        "attribution": "© OpenStreetMap contributors © CARTO",
        "note": "深色街道底图，与指挥中心界面风格一致，夜间值守更护眼。",
    },
    "SCHEMA": {
        "name": "矢量示意底图（内置离线）",
        "short": "示意",
        "kind": "vector",
        "online": False,
        "minZoom": 1, "maxZoom": 19,
        "attribution": "内置离线矢量底图",
        "note": "完全离线：经纬网 + 量程环 + 边界示意，任何环境都能渲染。",
    },
    "OFFLINE": {
        "name": "本地离线瓦片（MBTiles）",
        "short": "离线",
        "kind": "raster",
        "online": False,
        "mbtiles": True,
        "minZoom": 1, "maxZoom": 19,
        "attribution": "本地瓦片库",
        "note": "从 map/*.mbtiles 或 map.sqlitedb 读取，适合无外网部署。",
    },
}

DEFAULT_SOURCE = os.environ.get("FDAD_MAP_SOURCE", "SATELLITE")

# 原程序 record.json 的默认地理范围（塔城地区）
DEFAULT_EXTENT = {
    "lat1": 44.230173892894435, "lat2": 44.116782527823266,
    "lon1": 80.17007905809479, "lon2": 80.52430402451235,
    "_src": "record.json GUI/GeoMap",
}

# 瓦片磁盘缓存目录（位于项目内，随程序走）
_CACHE_DIRNAME = os.path.join(".cache", "tiles")
_LOCK = threading.RLock()
_MEM = {}                      # (src,z,x,y) -> (bytes, ctype)
_MEM_MAX = 400
_MEM_ORDER = []
_NET_STATE = {"fail": 0, "lastFail": 0.0, "lastOk": 0.0}


def cache_dir(home):
    d = os.path.join(home, _CACHE_DIRNAME)
    os.makedirs(d, exist_ok=True)
    return d


# --------------------------------------------------------------------------
# 本地 MBTiles / SQLite 瓦片库
# --------------------------------------------------------------------------
def find_local_tile_dbs(home):
    """搜索本地瓦片库：优先 map/ 目录，其次项目根与原程序目录。"""
    cands = []
    for base in (os.path.join(home, "map"), home,
                 os.path.join(os.path.dirname(home), "FDAD-DCTv3.0.11"),
                 os.path.join(os.path.dirname(home), "FDAD-DCTv3.0.11", "map")):
        if not os.path.isdir(base):
            continue
        try:
            for f in sorted(os.listdir(base)):
                if f.lower().endswith((".mbtiles", ".sqlitedb", ".db")):
                    cands.append(os.path.join(base, f))
        except OSError:
            continue
    return cands


def _mbtiles_schema(con):
    try:
        # con.text_factory 可能为 bytes（blob 读取需要）→ 表名统一解码为 str，
        # 否则 "tiles" in names 恒为 False，标准 MBTiles 一张瓦片都读不到（离线地图加载 bug）
        names = {(r[0].decode() if isinstance(r[0], bytes) else str(r[0]))
                 for r in con.execute(
            "select name from sqlite_master where type in ('table','view')")}
    except sqlite3.Error:
        return None
    return names


def _mbtiles_format(con):
    """读 metadata 表的 format 字段（png/jpg/webp/pbf…）；读不到返回 None。"""
    try:
        if "metadata" not in (_mbtiles_schema(con) or set()):
            return None
        for r in con.execute("select value from metadata where key='format'"):
            return (r[0] or "").decode() if isinstance(r[0], bytes) else str(r[0] or "")
    except sqlite3.Error:
        pass
    return None


def _generic_tile_scan(con, names, z, x, y):
    """兜底：扫描非常规结构的瓦片库（原程序自定义库等）。
    找含 zoom/x/y 三类列名的表，按列名别名（zoom_level/zoom/z、tile_column/x/col、
    tile_row/y/row）逐表尝试读取，TMS 与 XYZ 行序都试。"""
    tms_y = (1 << z) - 1 - y
    col_alias = ("zoom_level", "zoom", "z", "level")
    x_alias = ("tile_column", "x", "col", "column")
    y_alias = ("tile_row", "y", "row")
    data_alias = ("tile_data", "data", "blob", "image", "png", "tile")
    for tname in sorted(names, key=lambda v: v.decode() if isinstance(v, bytes) else str(v)):
        try:
            tname_s = tname.decode() if isinstance(tname, bytes) else str(tname)
            cols_raw = [r[1] for r in con.execute("pragma table_info('%s')" % tname_s.replace("'", ""))]
            # text_factory=bytes → 列名可能是 bytes，统一解码
            cols = [(c.decode() if isinstance(c, bytes) else str(c)) for c in cols_raw]
        except sqlite3.Error:
            continue
        cols_l = [c.lower() for c in cols]
        zc = next((c for a in col_alias for c in cols_l if c == a), None)
        xc = next((c for a in x_alias for c in cols_l if c == a), None)
        yc = next((c for a in y_alias for c in cols_l if c == a), None)
        dc = next((c for c in cols_l if c in data_alias
                   or any(a in c for a in ("data", "blob", "image"))), None)
        if not (zc and xc and yc and dc):
            continue
        zq, xq, yq, dq = [cols[cols_l.index(c)] for c in (zc, xc, yc, dc)]
        for ry in (tms_y, y):
            try:
                r = con.execute(
                    "select %s from %s where %s=? and %s=? and %s=?" %
                    ('"%s"' % dq, '"%s"' % tname.replace("'", ""),
                     '"%s"' % zq, '"%s"' % xq, '"%s"' % yq), (z, x, ry)).fetchone()
            except sqlite3.Error:
                r = None
            if r and r[0]:
                return r[0]
    return None


def mbtiles_lookup(path, z, x, y):
    """从 MBTiles / SQLite 瓦片库取瓦片。

    兼容三种常见结构：
      · tiles(zoom_level, tile_column, tile_row, tile_data) —— 标准 MBTiles（TMS，y 自下而上）
      · images(tile_id, tile_data) + map(zoom_level, tile_column, tile_row, tile_id)
      · 自定义表里直接存 png 二进制
    返回 (bytes, ctype) 或 (None, reason)。
    """
    if not os.path.isfile(path):
        return None, "瓦片库不存在"
    try:
        con = sqlite3.connect("file:%s?mode=ro" % path.replace("\\", "/"), uri=True)
    except sqlite3.Error as e:
        return None, "打开失败: %s" % e
    try:
        con.text_factory = bytes
        names = _mbtiles_schema(con) or set()
        # 矢量瓦片库（pbf/mvt）无法直接绘制为图片 → 明确报因，前端回退矢量示意
        fmt = (_mbtiles_format(con) or "").lower()
        if fmt in ("pbf", "mvt", "mapbox vector tiles"):
            return None, "矢量瓦片库（%s）暂不支持渲染，请使用栅格瓦片库（png/jpg）" % fmt
        tms_y = (1 << z) - 1 - y          # 标准 MBTiles 用 TMS 行序
        blob = None
        if "tiles" in names:
            for row_y in (tms_y, y):      # 先 TMS，再退化为 XYZ
                try:
                    r = con.execute(
                        "select tile_data from tiles where zoom_level=? and "
                        "tile_column=? and tile_row=?", (z, x, row_y)).fetchone()
                except sqlite3.Error:
                    r = None
                if r and r[0]:
                    blob = r[0]
                    break
        elif "map" in names and "images" in names:
            for row_y in (tms_y, y):
                try:
                    r = con.execute(
                        "select i.tile_data from map m join images i "
                        "on i.tile_id=m.tile_id where m.zoom_level=? and "
                        "m.tile_column=? and m.tile_row=?", (z, x, row_y)).fetchone()
                except sqlite3.Error:
                    r = None
                if r and r[0]:
                    blob = r[0]
                    break
        if not blob:
            blob = _generic_tile_scan(con, names, z, x, y)   # 非常规结构兜底
        if not blob:
            return None, "瓦片库中无此瓦片"
        if isinstance(blob, str):
            blob = blob.encode("latin-1", "ignore")
        # 可能是 gzip 压缩的 pbf（矢量）
        if blob[:2] == b"\x1f\x8b":
            try:
                blob = gzip.decompress(blob)
            except OSError:
                pass
        ctype = "image/png"
        if blob[:3] == b"\xff\xd8\xff":
            ctype = "image/jpeg"
        elif blob[:4] == b"RIFF":
            ctype = "image/webp"
        elif blob[:5] == b"\x89PNG\r\n":
            ctype = "image/png"
        elif blob[:2] == b"\x1f\x8b" or (len(blob) > 4 and blob[0] in (0x0a, 0x1e)):
            # gzip 未解开 / MVT 裸流（pbf）→ 不是可渲染图片，明确报因
            return None, "瓦片为矢量格式（pbf/mvt），暂不支持渲染，请使用栅格瓦片库"
        return blob, ctype
    finally:
        con.close()


# --------------------------------------------------------------------------
# 在线瓦片抓取 + 磁盘缓存
# --------------------------------------------------------------------------
def _tile_url(src, z, x, y):
    s = SOURCES.get(src)
    if not s or not s.get("url"):
        return None
    tpl = s["url"]
    if s.get("axis") == "zxy":
        return tpl.format(z=z, x=x, y=y)
    return tpl.format(z=z, x=x, y=y)


def _cache_file(home, src, z, x, y):
    ext = "png"
    p = os.path.join(cache_dir(home), src, str(z), str(x))
    return os.path.join(p, "%d.%s" % (y, ext))


def _mem_get(key):
    with _LOCK:
        v = _MEM.get(key)
        if v:
            _MEM_ORDER.remove(key)
            _MEM_ORDER.append(key)
        return v


def _mem_put(key, val):
    with _LOCK:
        _MEM[key] = val
        _MEM_ORDER.append(key)
        while len(_MEM_ORDER) > _MEM_MAX:
            _MEM.pop(_MEM_ORDER.pop(0), None)


def fetch_online(url, timeout=4.0):
    """抓取一张在线瓦片。失败返回 (None, 原因)，绝不抛异常。"""
    import urllib.request
    import urllib.error
    req = urllib.request.Request(url, headers={
        "User-Agent": "FDAD-DCT-BS/3.0.11 (offline-capable map client)",
        "Accept": "image/png,image/jpeg,image/webp,*/*",
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = r.read()
        if not data:
            return None, "空响应"
        return data, "ok"
    except urllib.error.HTTPError as e:
        return None, "HTTP %s" % e.code
    except Exception as e:                      # noqa: BLE001 - 网络异常种类多，统一降级
        return None, "%s: %s" % (type(e).__name__, e)


def get_tile(home, src, z, x, y, allow_net=True):
    """取瓦片。返回 (data, ctype, source) 或 (None, reason, None)。

    优先级：内存 → 磁盘缓存 → 本地瓦片库 → 在线抓取（抓到的写回缓存）。
    """
    src = (src or DEFAULT_SOURCE).upper()
    if src not in SOURCES:
        return None, "未知底图源: %s" % src, None
    spec = SOURCES[src]
    key = (src, z, x, y)
    hit = _mem_get(key)
    if hit:
        return hit[0], hit[1], key[2] and "mem"

    # 1) 磁盘缓存
    cf = _cache_file(home, src, z, x, y)
    if os.path.isfile(cf) and os.path.getsize(cf) > 0:
        try:
            with open(cf, "rb") as fh:
                data = fh.read()
            _mem_put(key, (data, "image/png"))
            return data, "image/png", "cache"
        except OSError:
            pass

    # 2) 本地瓦片库（离线源直接走这里；在线源也可作为兜底）
    dbs = find_local_tile_dbs(home)
    if spec.get("mbtiles") and not dbs:
        return None, "未找到本地瓦片库：请将 map/*.mbtiles 或 map.sqlitedb 放入程序目录", None
    for db in dbs:
        data, ctype = mbtiles_lookup(db, z, x, y)
        if data:
            _mem_put(key, (data, ctype))
            return data, ctype, os.path.basename(db)

    # 3) 在线抓取
    if spec.get("online") and allow_net:
        # 连续失败后短暂熔断，避免每次滚动都卡在超时上
        st = _NET_STATE
        if st["fail"] >= 3 and (time.time() - st["lastFail"]) < 20:
            return None, "在线源暂不可达（已熔断 %ds）" % int(20 - (time.time() - st["lastFail"])), None
        url = _tile_url(src, z, x, y)
        data, why = fetch_online(url)
        if data:
            st["fail"] = 0
            st["lastOk"] = time.time()
            try:
                os.makedirs(os.path.dirname(cf), exist_ok=True)
                with open(cf, "wb") as fh:
                    fh.write(data)
            except OSError:
                pass
            _mem_put(key, (data, "image/png"))
            return data, "image/png", "net"
        st["fail"] += 1
        st["lastFail"] = time.time()
        return None, "在线抓取失败: %s" % why, None

    return None, "该底图源无在线数据且本地无缓存", None


def net_status():
    st = _NET_STATE
    return {
        "fails": st["fail"],
        "online": st["fail"] < 3,
        "lastOk": int(st["lastOk"] * 1000) if st["lastOk"] else 0,
        "lastFail": int(st["lastFail"] * 1000) if st["lastFail"] else 0,
    }


def cache_stats(home):
    d = os.path.join(home, _CACHE_DIRNAME)
    n, size = 0, 0
    if os.path.isdir(d):
        for dp, _dn, fn in os.walk(d):
            for f in fn:
                n += 1
                try:
                    size += os.path.getsize(os.path.join(dp, f))
                except OSError:
                    pass
    return {"tiles": n, "sizeKB": round(size / 1024.0, 1), "dir": _CACHE_DIRNAME}


def config_payload(home, current=None):
    """前端启动时拉取：可用底图源 / 默认源 / 默认视口 / 离线瓦片库状态。"""
    dbs = find_local_tile_dbs(home)
    srcs = []
    for k, v in SOURCES.items():
        srcs.append({
            "id": k, "name": v["name"], "short": v["short"], "kind": v["kind"],
            "online": bool(v.get("online")), "overlay": v.get("layer") == "overlay",
            "minZoom": v.get("minZoom", 1), "maxZoom": v.get("maxZoom", 19),
            "attribution": v.get("attribution", ""), "note": v.get("note", ""),
            "available": bool((not v.get("online")) or True),
            "tiles": (len(dbs) > 0) if v.get("mbtiles") else None,
        })
    return {
        "sources": srcs,
        "default": current if current in SOURCES else DEFAULT_SOURCE,
        "extent": DEFAULT_EXTENT,
        "tileSize": 256,
        "tileUrl": "/api/map/tile?src={src}&z={z}&x={x}&y={y}",
        "localTileDbs": [os.path.basename(p) for p in dbs],
        "cache": cache_stats(home),
        "net": net_status(),
        "original": {
            "type": "SATELLITE_BING",
            "database": "./map.sqlitedb",
            "zoomMin": 3, "zoomMax": 18,
            "note": "原程序（Qt）配置；map.sqlitedb 在发布包中缺失，故改为多源+离线兜底。",
        },
    }
