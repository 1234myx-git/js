# -*- coding: utf-8 -*-
"""
FDAD-DCT B/S 终端 —— 数据层
============================
职责：
  1. 加载设备拓扑配置（区域 / 雷达 / 光电 / 警区 / 频谱侦测）
  2. 扫描并解析原始轨迹日志 CSV（对应原程序 trackLogT 目录，每行一个目标点）
  3. 按雷达扫描帧（refreshTime）聚合目标，形成可推流的帧数据
  4. 警区判定引擎：点在多边形内判定 + 目标类型/威胁等级评估，产出报警记录
  5. 频谱侦测目标（drone_analysis / spectrum_target 表结构）仿真
  6. 数据回放：按会话（一次录制）读取历史帧

数据来源与原程序一致：
  原 Qt 程序 → bwr::net::PrjTcpClient 收包 → 解析为 TrackLogDataV3 → 写 SQLite(track3_data)
              → 同时导出 CSV(trackLogT/trackLog_YYYYMMDD_HHMMSS.csv)
  本模块直接消费这些 CSV 与 JSON 配置，无需原程序在运行。
"""

import os
import csv
import glob
import json
import math
import time
import threading
import random
from datetime import datetime

# --------------------------------------------------------------------------
# 常量：目标类型
# --------------------------------------------------------------------------
# 权威依据：原程序 translations/lang_zh_CN.ts 中 PQTargetModelData 的条目顺序
#   （pqtargetmodeldata.cpp line 24~31，依次为 UnDetected/Pedestrians/Vehicles/
#     Drones/Birds/MultiBirds/Airplane/Unknown），据此确定类型码 0~7。
TARGET_TYPES = {
    0: "未识别",   # UnDetected
    1: "人",       # Pedestrians
    2: "车",       # Vehicles
    3: "无人机",   # Drones
    4: "鸟",       # Birds
    5: "鸟群",     # MultiBirds
    6: "民航",     # Airplane
    7: "未知",     # Unknown
}

# 别名（英文名/历史名/同义词）→ 类型码，用于兼容不同来源与历史数据
TARGET_ALIASES = {
    0: ["UnDetected", "UNKNOWN_TYPE", "None", "无"],
    1: ["Pedestrians", "Pedestrian", "人员", "行人", "人"],
    2: ["Vehicles", "Vehicle", "车辆", "汽车", "车"],
    3: ["Drones", "Drone", "UAV", "无人机", "疑似无人机", "无人机目标", "低慢小"],
    4: ["Birds", "Bird", "鸟", "飞鸟"],
    5: ["MultiBirds", "MultiBird", "Flock", "鸟群", "群目标"],
    6: ["Airplane", "Aircraft", "民航", "飞机", "固定翼", "客机"],
    7: ["Unknown", "未知", "其他"],
}

# 威胁权重（用于报警等级评估）：无人机最高
TYPE_THREAT_WEIGHT = {3: 3.0, 6: 2.2, 5: 2.0, 4: 1.4, 2: 1.2, 1: 1.0, 0: 0.8, 7: 0.8}

TYPE_NAME_TO_IDX = {v: k for k, v in TARGET_TYPES.items()}
for _idx, _names in TARGET_ALIASES.items():
    for _n in _names:
        TYPE_NAME_TO_IDX.setdefault(_n, _idx)
TYPE_NAME_TO_IDX["未识别"] = 0

# 威胁等级（对应翻译 "Menace"）
THREAT_LEVELS = ["无", "低", "中", "高", "紧急"]


def canon_type(name):
    """把任意来源的类别名称归一化为 0~7 的类型码。

    依次尝试：精确匹配 → 乱码还原（Latin-1/CP1252 误读的 GBK）→ 包含匹配。
    归一化失败一律返回 0（未识别），避免误判。
    """
    n = (name or "").strip().strip('"').strip("'")
    if not n:
        return 0
    if n in TYPE_NAME_TO_IDX:
        return TYPE_NAME_TO_IDX[n]
    # 兼容：GBK 字节被按 Latin-1/CP1252 解码造成的乱码
    for enc in ("latin-1", "cp1252"):
        try:
            fixed = n.encode(enc, "ignore").decode("gbk", "ignore").strip()
        except Exception:
            continue
        if fixed and fixed in TYPE_NAME_TO_IDX:
            return TYPE_NAME_TO_IDX[fixed]
    # 兼容：包含关系（按名称长度优先，避免"鸟"抢先匹配"鸟群"）
    for key in sorted(TYPE_NAME_TO_IDX, key=len, reverse=True):
        if len(key) >= 2 and key in n:
            return TYPE_NAME_TO_IDX[key]
    return 0


# --------------------------------------------------------------------------
# 雷达识别数据库：参数与目标特征区间
# --------------------------------------------------------------------------
CONFIG_DIR = os.path.join(
    os.environ.get("FDAD_HOME") or os.path.dirname(os.path.abspath(__file__)), "config")
TARGET_DB_PATH = os.path.join(CONFIG_DIR, "target_db.json")

DEFAULT_RADAR_SPEC = {
    "model": "BWR-T20", "alias": "T20V", "name": "T20V型低空监视雷达",
    "rangeMax": 20000, "altMax": 3000, "blindZone": 50,
    "elevMin": -5, "elevMax": 60, "speedMin": 1, "speedMax": 150,
    "refreshSec": 2.0, "rpm": 30, "maxTracks": 500,
    "rcsAnchors": [
        {"rcs": 0.001, "range": 6300}, {"rcs": 0.01, "range": 10000},
        {"rcs": 0.1, "range": 14500}, {"rcs": 1.0, "range": 20000},
        {"rcs": 5.0, "range": 20000},
    ],
}


def load_target_db(path=None):
    """读取目标识别数据库（config/target_db.json）"""
    p = path or TARGET_DB_PATH
    try:
        with open(p, "r", encoding="utf-8") as fh:
            db = json.load(fh)
        db.setdefault("radar", {})
        db.setdefault("categories", {})
        db.setdefault("classify", {})
        db.setdefault("gates", {})
        return db
    except Exception:
        return {"radar": dict(DEFAULT_RADAR_SPEC), "categories": {},
                "classify": {}, "gates": {}, "_fallback": True}


TARGET_DB = load_target_db()


def rcs_detection_range(rcs, spec=None):
    """按规格书锚点估算某 RCS 下的最大探测距离（对数插值，量程封顶）。"""
    sp = spec or TARGET_DB.get("radar") or DEFAULT_RADAR_SPEC
    anchors = sorted(sp.get("rcsAnchors") or DEFAULT_RADAR_SPEC["rcsAnchors"],
                     key=lambda a: a["rcs"])
    if not anchors or rcs is None or rcs <= 0:
        return 0.0
    if rcs <= anchors[0]["rcs"]:
        return float(anchors[0]["range"])
    if rcs >= anchors[-1]["rcs"]:
        return float(min(anchors[-1]["range"], sp.get("rangeMax", 20000)))
    for a, b in zip(anchors, anchors[1:]):
        if a["rcs"] <= rcs <= b["rcs"]:
            t = (math.log10(rcs) - math.log10(a["rcs"])) / (math.log10(b["rcs"]) - math.log10(a["rcs"]))
            return round(a["range"] + t * (b["range"] - a["range"]), 1)
    return float(sp.get("rangeMax", 20000))


def extract_features(rcs, snr, height, speed):
    """把原始量测换算为识别库使用的标准化特征。

    关键：RCS 与高度跨度数个数量级（0.001~200 ㎡、0~3000 m），
    必须取对数后才能用高斯核刻画类内分布；否则小目标会被大目标"吃掉"。
    """
    def _f(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    r, s = _f(rcs), _f(snr)
    h, v = _f(height), _f(speed)
    return {
        "logRcs": math.log10(r) if (r is not None and r > 0) else None,
        "snr": s if (s is not None and s > 0) else None,
        "logH": math.log10(1.0 + h) if (h is not None and h >= 0) else None,
        "speed": v if (v is not None and v >= 0) else None,
    }


def _gauss(x, p50, sigma):
    """标准高斯核。用 p10~p90 反推 sigma（该区间含 80% 概率 → 半宽 = 1.2816σ）。"""
    if x is None or sigma <= 0:
        return None
    z = (x - p50) / sigma
    return math.exp(-0.5 * z * z)


def _band(rng):
    """由 p10/p50/p90 推 (p50, sigma)。"""
    p10, p50, p90 = rng.get("p10"), rng.get("p50"), rng.get("p90")
    if p50 is None:
        return None, 0.0
    span = abs((p90 if p90 is not None else p50) - (p10 if p10 is not None else p50))
    # 下限保护：避免某些类样本过窄导致核退化成一个点
    sigma = max(span / 2.5632, abs(p50) * 0.08 + 0.05)
    return p50, sigma


def _softmax(scores, temp=1.0):
    if not scores:
        return {}
    mx = max(scores.values())
    exps = {k: math.exp((v - mx) * temp) for k, v in scores.items()}
    tot = sum(exps.values()) or 1.0
    return {k: v / tot for k, v in exps.items()}


def classify_target(rcs, snr, dist, height, speed, type_idx=0, db=None):
    """基于识别数据库的物理特征分类（贝叶斯加权高斯似然 + 类别先验）。

    返回 dict：{ idx, name, confidence, source, reason, probs, scores,
                 suggest, mismatch, rangeEst, features }
      source = 'radar'  → 沿用雷达回报类别，并给出与识别库的一致性
      source = 'auto'   → 雷达未识别，由识别库按物理特征判定
      source = 'none'   → 特征不足/未达阈值，保持"未识别"（附 suggest 参考）
    """
    d = db if db is not None else TARGET_DB
    cats = d.get("categories") or {}
    cfg = d.get("classify") or {}
    gates = d.get("gates") or {}

    weights = cfg.get("weights") or {"logRcs": 0.50, "snr": 0.25, "logH": 0.15, "speed": 0.10}
    priors = cfg.get("priors") or {}
    prior_w = float(cfg.get("priorWeight", 0.35))
    temp = float(cfg.get("temperature", 5.0))
    min_conf = float(cfg.get("minConfidence", 0.45))
    min_margin = float(cfg.get("minMargin", 0.08))

    feats = extract_features(rcs, snr, height, speed)
    rcs_v = 0.0
    try:
        rcs_v = float(rcs or 0)
    except (TypeError, ValueError):
        rcs_v = 0.0
    est_range = rcs_detection_range(rcs_v, d.get("radar")) if rcs_v > 0 else 0.0
    radar_name = TARGET_TYPES.get(type_idx, "未识别")

    # ---- 量程门限：物理上不可能的回波不参与判别 ----
    rmax = float(gates.get("rangeMax", 20000))
    rmin = float(gates.get("rangeMin", 50))
    try:
        dist_v = float(dist or 0)
    except (TypeError, ValueError):
        dist_v = 0.0
    if dist_v and (dist_v > rmax * 1.02 or dist_v < rmin):
        return {"idx": type_idx, "name": radar_name, "confidence": 0.0, "source": "none",
                "reason": "超出量程门限（%.0f m），不参与识别" % dist_v,
                "probs": {}, "scores": {}, "suggest": None, "mismatch": False,
                "rangeEst": est_range, "features": feats}

    # ---- 候选集：地面目标仅在低空低速时参与 ----
    try:
        h_v = float(height or 0)
        s_v = float(speed or 0)
    except (TypeError, ValueError):
        h_v = s_v = 0.0
    ground = (0 < h_v < 30) and (0 <= s_v < 45)
    cand_ids = [c for c in (cfg.get("candidates") or [3, 4, 5, 6])
                if (cats.get(str(c)) or {}).get("features")]
    if ground:
        cand_ids += [c for c in (cfg.get("groundCandidates") or [1, 2])
                     if (cats.get(str(c)) or {}).get("features")]

    # ---- 逐类计算加权对数似然 ----
    loglik = {}
    for cid in cand_ids:
        f = cats[str(cid)]["features"]
        acc, wsum = 0.0, 0.0
        for key, ww in weights.items():
            rng = f.get(key)
            if not rng:
                continue
            p50, sigma = _band(rng)
            g = _gauss(feats.get(key), p50, sigma)
            if g is None:
                continue
            # 概率密度下限，避免单个特征为 0 就一票否决
            acc += ww * math.log(max(g, 1e-6))
            wsum += ww
        if not wsum:
            continue
        ll = acc / wsum
        pr = float(priors.get(str(cid), 1.0)) or 1e-6
        loglik[cid] = ll + prior_w * math.log(pr)

    probs = _softmax(loglik, temp) if loglik else {}
    probs = {k: round(v, 4) for k, v in probs.items()}
    scores = {k: round(math.exp(v), 4) for k, v in loglik.items()}

    ranked = sorted(probs.items(), key=lambda kv: kv[1], reverse=True)
    best = ranked[0][0] if ranked else None
    p_best = ranked[0][1] if ranked else 0.0
    p_second = ranked[1][1] if len(ranked) > 1 else 0.0
    margin = p_best - p_second
    suggest = {"idx": best, "name": TARGET_TYPES.get(best, "未识别"),
               "confidence": round(p_best, 3)} if best is not None else None

    # ---- 情况一：雷达已给出可信类别 → 保留，附一致性 ----
    if type_idx in (1, 2, 3, 4, 5, 6):
        cons = probs.get(type_idx, 0.0)
        mismatch = bool(best is not None and best != type_idx
                        and p_best >= 0.6 and cons < 0.25)
        if mismatch:
            reason = "雷达回报「%s」，但识别库倾向「%s」（%.0f%%）" % (
                radar_name, TARGET_TYPES.get(best, "未识别"), p_best * 100)
        else:
            reason = "雷达回报类别（识别库一致性 %.0f%%）" % (cons * 100)
        return {"idx": type_idx, "name": radar_name,
                "confidence": round(max(cons, 0.5), 3), "source": "radar",
                "reason": reason, "probs": probs, "scores": scores,
                "suggest": suggest, "mismatch": mismatch,
                "rangeEst": est_range, "features": feats}

    # ---- 情况二：雷达未识别 → 按物理特征自动判别 ----
    if not probs:
        return {"idx": 0, "name": "未识别", "confidence": 0.0, "source": "none",
                "reason": "特征不足（无有效 RCS/SNR），无法自动判别",
                "probs": {}, "scores": {}, "suggest": None, "mismatch": False,
                "rangeEst": est_range, "features": feats}

    if p_best < min_conf or margin < min_margin:
        return {"idx": 0, "name": "未识别", "confidence": round(p_best, 3), "source": "none",
                "reason": "特征置信度不足（最高 %.0f%% / 区分度 %.0f%%，低于阈值）" % (
                    p_best * 100, margin * 100),
                "probs": probs, "scores": scores, "suggest": suggest,
                "mismatch": False, "rangeEst": est_range, "features": feats}

    return {"idx": best, "name": TARGET_TYPES.get(best, "未识别"),
            "confidence": round(p_best, 3), "source": "auto",
            "reason": "识别库自动判别「%s」（置信度 %.0f%%，区分度 %.0f%%）" % (
                TARGET_TYPES.get(best, "未识别"), p_best * 100, margin * 100),
            "probs": probs, "scores": scores, "suggest": suggest,
            "mismatch": False, "rangeEst": est_range, "features": feats}

# CSV 列顺序（TrackLogDataV3 导出格式）
CSV_FIELDS = [
    "Time", "TimeStamp", "ID", "Azimuth", "Pitch", "Distance", "Height",
    "Speed", "SpeedDir", "SNR", "RCS2", "RCS6", "Type", "RI", "DI",
    "Beam", "Flag", "Lon", "Lat",
]

EMPTY_MARK = 65535  # RI/DI 无效标记

EARTH_R = 6371000.0  # 地球平均半径(m)


def fmt_time(ms):
    """毫秒时间戳 → 'YYYY-MM-DD HH:MM:SS'"""
    if not ms:
        return "-"
    return datetime.fromtimestamp(ms / 1000.0).strftime("%Y-%m-%d %H:%M:%S")


# --------------------------------------------------------------------------
# 几何工具
# --------------------------------------------------------------------------
def haversine(lat1, lon1, lat2, lon2):
    """两点间大圆距离(m)"""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_R * math.asin(min(1.0, math.sqrt(a)))


def bearing(lat1, lon1, lat2, lon2):
    """方位角(°)，正北为 0，顺时针"""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def dest_point(lat, lon, bearing_deg, dist_m):
    """由起点 + 方位 + 距离推算终点经纬度"""
    br = math.radians(bearing_deg)
    p1 = math.radians(lat)
    l1 = math.radians(lon)
    dr = dist_m / EARTH_R
    p2 = math.asin(math.sin(p1) * math.cos(dr) + math.cos(p1) * math.sin(dr) * math.cos(br))
    l2 = l1 + math.atan2(math.sin(br) * math.sin(dr) * math.cos(p1),
                         math.cos(dr) - math.sin(p1) * math.sin(p2))
    return math.degrees(p2), (math.degrees(l2) + 540.0) % 360.0 - 180.0


def point_in_polygon(lat, lon, polygon):
    """射线法：判断 (lat,lon) 是否落在 polygon [{lat,lon}...] 内
    经度缩放为 x，纬度缩放为 y，保证平面判定正确。"""
    n = len(polygon)
    if n < 3:
        return False
    inside = False
    j = n - 1
    for i in range(n):
        yi = polygon[i]["lat"]
        xi = polygon[i]["lon"]
        yj = polygon[j]["lat"]
        xj = polygon[j]["lon"]
        if ((yi > lat) != (yj > lat)) and \
           (lon < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def dms(value, is_lat):
    """十进制度 → 度分秒"""
    hemi = ("N" if value >= 0 else "S") if is_lat else ("E" if value >= 0 else "W")
    v = abs(value)
    d = int(v)
    m = int((v - d) * 60)
    s = (v - d - m / 60.0) * 3600
    return d, m, round(s, 2), hemi


# --------------------------------------------------------------------------
# CSV 扫描与会话索引
# --------------------------------------------------------------------------
def _open_text(path):
    """多编码兜底打开：utf-8-sig → gbk → latin-1"""
    for enc in ("utf-8-sig", "gbk", "utf-8", "latin-1"):
        try:
            fh = open(path, "r", encoding=enc, newline="")
            fh.read(2048)
            fh.seek(0)
            return fh, enc
        except (UnicodeDecodeError, LookupError):
            try:
                fh.close()
            except Exception:
                pass
    fh = open(path, "r", encoding="latin-1", newline="")
    return fh, "latin-1"


def parse_row(row):
    """一行 CSV → 紧凑列表（数值化，减少内存与序列化开销）"""
    try:
        ts = int(row[1])
    except (ValueError, IndexError):
        return None
    try:
        tname = (row[12] or "").strip()
        tidx = canon_type(tname)
        return [
            ts,
            int(float(row[2] or 0)),
            float(row[3] or 0),      # 方位
            float(row[4] or 0),      # 俯仰
            float(row[5] or 0),      # 距离
            float(row[6] or 0),      # 高度
            float(row[7] or 0),      # 速度
            float(row[8] or 0),      # 速度方向
            float(row[9] or 0),      # SNR
            float(row[11] or 0),     # RCS(6)
            tidx,
            int(float(row[13] or EMPTY_MARK)),   # RI
            int(float(row[14] or EMPTY_MARK)),   # DI
            int(float(row[15] or -1)),           # Beam
            int(float(row[16] or 0)),            # Flag
            float(row[17] or 0),     # Lon
            float(row[18] or 0),     # Lat
        ]
    except (ValueError, IndexError):
        return None


class TrackSession:
    """一个轨迹日志文件 = 一次录制会话"""

    def __init__(self, path):
        self.path = path
        self.file = os.path.basename(path)
        self.name = os.path.splitext(self.file)[0]
        self.size = os.path.getsize(path)
        self.rows = 0
        self.start_ts = None
        self.end_ts = None
        self.radar_name = None
        self._scan_header()

    def _scan_header(self):
        """快速扫描首末时间戳与行数（分块读取，避免整文件载入）"""
        fh, _enc = _open_text(self.path)
        try:
            rdr = csv.reader(fh)
            header = next(rdr, None)
            if header and "TimeStamp" in header:
                global CSV_FIELDS
                CSV_FIELDS = [h.strip() for h in header]
            first = last = None
            n = 0
            for row in rdr:
                if len(row) < 19:
                    continue
                n += 1
                if first is None:
                    try:
                        first = int(row[1])
                    except ValueError:
                        pass
                try:
                    last = int(row[1])
                except ValueError:
                    pass
            self.rows = n
            self.start_ts, self.end_ts = first, last
        finally:
            fh.close()
        # 录像文件名含雷达名（如 trackLog_20260909_112845）→ 归属首个雷达
        self.radar_name = self.name

    def to_dict(self):
        dur = 0.0
        if self.start_ts and self.end_ts and self.end_ts > self.start_ts:
            dur = (self.end_ts - self.start_ts) / 1000.0
        return {
            "name": self.name,
            "file": self.file,
            "rows": self.rows,
            "sizeKB": round(self.size / 1024.0, 1),
            "startTs": self.start_ts,
            "endTs": self.end_ts,
            "startTime": fmt_time(self.start_ts),
            "endTime": fmt_time(self.end_ts),
            "date": self._fmt_date(),
            "duration": round(dur, 1),
        }

    def _fmt_date(self):
        if not self.start_ts:
            return "-"
        return datetime.fromtimestamp(self.start_ts / 1000.0).strftime("%Y-%m-%d")

    def iter_rows(self):
        """逐行产出解析后的目标点"""
        fh, _enc = _open_text(self.path)
        try:
            rdr = csv.reader(fh)
            next(rdr, None)
            for row in rdr:
                if len(row) < 19:
                    continue
                rec = parse_row(row)
                if rec:
                    yield rec
        finally:
            fh.close()


# --------------------------------------------------------------------------
# 主数据仓库
# --------------------------------------------------------------------------
class DataStore:
    def __init__(self, root_dir, track_dirs=None):
        self.root = root_dir
        self.config_dir = os.path.join(root_dir, "config")
        self.config = self._load_config()
        self.sessions = []
        self.sessions_by_name = {}
        self._lock = threading.RLock()
        self._skip_confirmed = False

        # 轨迹数据源目录（原程序 trackLogT 等）
        if track_dirs is None:
            env = os.environ.get("FDAD_TRACKS")
            cands = ([env] if env else []) + [
                os.path.join(os.path.dirname(root_dir), "FDAD-DCTv3.0.11", "trackLogT"),
                os.path.join(os.path.dirname(root_dir), "trackLogT"),
                os.path.join(root_dir, "trackLogT"),
            ]
            track_dirs = [d for d in cands if d and os.path.isdir(d)]
        self.track_dirs = track_dirs
        self.scan_sessions()
        # 运行时状态
        self.radar_state = {}     # radarId -> {online, lastPacket, frameNum, ...}
        self.camera_state = {}
        self.spectrum_state = {}
        self.alarms = []          # 报警记录（最新在前）
        self.alarm_seq = 0
        self.spectrum_targets = []
        self.events = []          # 系统事件日志
        self._init_states()
        self._migrate_legacy_scan_rate()   # 放最后：迁移日志依赖 _lock/events 已就绪

    # ---------------- 配置 ----------------
    def _load_config(self):
        p = os.path.join(self.config_dir, "device_config.json")
        with open(p, "r", encoding="utf-8") as fh:
            return json.load(fh)

    def _migrate_legacy_scan_rate(self):
        """一次性数据修正（2026-09-16 缺陷）。

        旧版前端「周扫1s」按钮把协议 0x401 高 8 位的转速码 0x04 误当成秒数写进
        hardware.scanRate（=4），使扫描线按 4 秒/圈旋转。前端映射已修（data-scan="1"），
        但历史上已被写脏的配置需要在服务端一并订正，否则用户仍看到"选了 1s 却 4s 一圈"。

        说明：平台 UI 从未提供「周扫4s」档，因此存量 scanRate==4 只可能来自该缺陷；
        用 config 内的 marker 保证只迁移一次，将来若真正新增 4s 档不会被反复改写。
        """
        try:
            migr = self.config.setdefault("_migr", {})
            if migr.get("scan_rate_4to1"):
                return
            hit = 0
            for reg in self.config.get("regions", []):
                for rd in reg.get("radars", []):
                    hw = rd.get("hardware")
                    if not isinstance(hw, dict):
                        continue
                    try:
                        if int(hw.get("scanRate", 0)) == 4:
                            hw["scanRate"] = 1
                            hit += 1
                    except (TypeError, ValueError):
                        continue
            migr["scan_rate_4to1"] = 1
            self.save_config()
            if hit:
                self.log_event("INFO", "雷达", "历史数据订正：%d 台雷达周扫档位 4s→1s（旧版档位码误写修复）" % hit)
        except Exception:
            pass                                          # 迁移失败不阻断启动

    def save_config(self):
        p = os.path.join(self.config_dir, "device_config.json")
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(self.config, fh, ensure_ascii=False, indent=2)

    def _init_states(self):
        for reg in self.config["regions"]:
            for rd in reg["radars"]:
                self.radar_state[rd["id"]] = {
                    "online": False, "frameNum": 0, "realFrameNum": 0,
                    "lastPacket": 0, "trackCount": 0, "refreshTime": 0,
                    "boundaryA": 0.0, "boundaryB": 360.0, "direction": 0,
                    "version": 3, "sweep": (rd["coord"]["azi"] or 0.0),
                }
            for cm in reg["cameras"]:
                self.camera_state[cm["id"]] = {
                    "online": False, "recording": False, "tracking": None,
                    "lastPacket": 0,
                }
            for sp in reg["spectrums"]:
                self.spectrum_state[sp["id"]] = {
                    "online": False, "jamming": bool(sp.get("jammer")),
                    "detected": 0, "lastPacket": 0,
                }

    # ---------------- 会话扫描 ----------------
    def scan_sessions(self):
        found = []
        for d in self.track_dirs:
            for p in sorted(glob.glob(os.path.join(d, "*.csv")), reverse=True):
                try:
                    found.append(TrackSession(p))
                except Exception:
                    continue
        with self._lock:
            self.sessions = found
            self.sessions_by_name = {s.name: s for s in found}
        return len(found)

    # ---------------- 设备查询 ----------------
    def all_radars(self):
        out = []
        for reg in self.config["regions"]:
            for rd in reg["radars"]:
                out.append((reg, rd))
        return out

    def get_radar(self, rid):
        for reg, rd in self.all_radars():
            if rd["id"] == rid:
                return reg, rd
        return None, None

    def primary_radar(self):
        """主雷达 = 配置里 source=config 的那台（原程序真实设备）"""
        for reg, rd in self.all_radars():
            if rd.get("source") == "config":
                return reg, rd
        rs = self.all_radars()
        return rs[0] if rs else (None, None)

    def sync_radar_working_mode(self, rid, reg_value):
        """设备运行状态校验（2026-09-16 需求：登录后先校验设备运行状态，再匹配平台显示）：
        把雷达实际 WORKING_MODE(0x401) 寄存器值同步进平台设备参数并持久化，
        前端随后经 /api/stats·radarLink 拉取，将扫描控制按钮/扫描线/目标显示对齐设备实际状态。"""
        reg, rd = self.get_radar(rid)
        if not rd:
            return None
        v = int(reg_value) & 0xFFFFFFFF
        mode = v & 0xFF                                   # 7~0 位：0=待机 1=周扫
        rate = {0x04: 1, 0x01: 2, 0x02: 4, 0x03: 3}.get((v >> 8) & 0xFF)
        hw = rd.setdefault("hardware", {})
        hw["workingMode"] = mode
        if rate:
            hw["scanRate"] = rate
        try:
            self.save_config()
        except Exception:
            pass                                          # 持久化失败不阻断链路
        self.log_event("INFO", "雷达", "设备状态校验：%s WORKING_MODE=0x%08x（%s）" % (
            rd["name"], v, ("周扫 %ss" % rate) if (mode and rate) else
            ("待机" if mode == 0 else "模式 %d" % mode)))
        return mode

    def devices_payload(self):
        """设备树 + 拓扑 + 状态"""
        regions = []
        for reg in self.config["regions"]:
            radars = []
            for rd in reg["radars"]:
                st = self.radar_state.get(rd["id"], {})
                radars.append({
                    "id": rd["id"], "name": rd["name"], "model": rd["model"],
                    "sn": rd["sn"], "enable": rd["enable"], "source": rd.get("source", "demo"),
                    "azimuthCoverage": rd["azimuth_coverage"],
                    "detectionRange": rd["detection_range"],
                    "coord": rd["coord"], "nwk": rd["nwk"],
                    "hardware": rd["hardware"], "display": rd["display"],
                    "online": st.get("online", False),
                    "frameNum": st.get("frameNum", 0),
                    "trackCount": st.get("trackCount", 0),
                    "lastPacket": st.get("lastPacket", 0),
                })
            cameras = []
            for cm in reg["cameras"]:
                st = self.camera_state.get(cm["id"], {})
                cameras.append({**cm, "online": st.get("online", False),
                                "recording": st.get("recording", False),
                                "tracking": st.get("tracking")})
            spectrums = []
            for sp in reg["spectrums"]:
                st = self.spectrum_state.get(sp["id"], {})
                spectrums.append({**sp, "online": st.get("online", False),
                                  "jamming": st.get("jamming", False),
                                  "detected": st.get("detected", 0)})
            regions.append({
                "id": reg["id"], "name": reg["name"],
                "radars": radars, "cameras": cameras,
                "alarmAreas": reg.get("alarmAreas", []),
                "spectrums": spectrums,
            })
        return {"regions": regions, "system": self.config["system"]}

    def stats(self):
        ras = self.all_radars()
        total_r = len(ras)
        online_r = sum(1 for _r, rd in ras if self.radar_state.get(rd["id"], {}).get("online"))
        cams = [c for reg in self.config["regions"] for c in reg["cameras"]]
        online_c = sum(1 for c in cams if self.camera_state.get(c["id"], {}).get("online"))
        rec = sum(1 for c in cams if self.camera_state.get(c["id"], {}).get("recording"))
        return {
            "radarTotal": total_r, "radarOnline": online_r,
            "cameraTotal": len(cams), "cameraOnline": online_c,
            "cameraRecording": rec,
            "alarmCount": len(self.alarms),
            "sessionCount": len(self.sessions),
            "totalTrackRows": sum(s.rows for s in self.sessions),
        }

    # ---------------- 识别数据库 ----------------
    def recognition_db(self):
        """返回识别数据库（含雷达参数与各类别特征区间）"""
        return TARGET_DB

    def reload_recognition_db(self):
        """重新加载识别数据库（用于在线更新后热生效）"""
        global TARGET_DB
        TARGET_DB = load_target_db()
        self.log_event("INFO", "识别", "识别数据库已重新加载（版本 %s）" %
                       (TARGET_DB.get("version") or "未知"))
        return TARGET_DB

    def recognition_stats(self):
        """识别统计：类别分布 + 识别库信息 + RCS-探测距离对照"""
        dist = {i: 0 for i in TARGET_TYPES}
        auto = 0
        total = 0
        sources = {"radar": 0, "auto": 0, "none": 0}
        for a in self.alarms:
            i = a.get("typeIdx", 0)
            dist[i] = dist.get(i, 0) + 1
            src = a.get("recSource") or "none"
            sources[src] = sources.get(src, 0) + 1
            if src == "auto":
                auto += 1
            total += 1
        spec = TARGET_DB.get("radar") or DEFAULT_RADAR_SPEC
        curve = []
        for rcs in (0.001, 0.01, 0.05, 0.1, 0.5, 1.0, 5.0, 20.0, 100.0):
            curve.append({"rcs": rcs, "range": rcs_detection_range(rcs, spec)})
        return {
            "dbVersion": TARGET_DB.get("version"),
            "dbUpdated": TARGET_DB.get("updated"),
            "dbFallback": bool(TARGET_DB.get("_fallback")),
            "categories": [{"idx": i, "name": n} for i, n in sorted(TARGET_TYPES.items())],
            "radar": spec,
            "rcsCurve": curve,
            "alarmTypeDist": [{"idx": i, "name": TARGET_TYPES[i], "count": dist.get(i, 0)}
                              for i in sorted(dist)],
            "autoIdentified": auto,
            "alarmTotal": total,
            "sources": sources,
            "classify": TARGET_DB.get("classify") or {},
        }

    # ---------------- 警区判定 ----------------
    def _alarm_areas(self):
        out = []
        for reg in self.config["regions"]:
            for aa in reg.get("alarmAreas", []):
                if aa.get("enable", True):
                    out.append((reg, aa))
        return out

    def evaluate_alarm(self, track, radar, region):
        """对单个目标点做警区/威胁判定。返回报警记录或 None。"""
        lon = track[15]
        lat = track[16]
        if lat == 0 and lon == 0:
            return None
        dist = track[4]
        speed = track[6]
        height = track[5]

        # 雷达门限：量程 / 盲区 / 高度 超出视为不可信回波
        g = TARGET_DB.get("gates") or {}
        if g:
            if dist < g.get("rangeMin", 50) or dist > g.get("rangeMax", 20000):
                return None
            if height is not None and abs(height) > g.get("altMax", 3000):
                return None

        # 识别库复核：对雷达"未识别"目标按物理特征自动判别，提升类别准确率
        rec = classify_target(track[9], track[8], dist, height, speed, track[10])
        type_idx = rec["idx"]
        type_name = rec["name"]

        hit_area = None
        for _reg, aa in self._alarm_areas():
            if point_in_polygon(lat, lon, aa.get("points", [])):
                hit_area = aa
                # 优先选核心区（面积小/命名为核心）→ 简化：取第一个命中，随后按优先级覆盖
                if "核心" in aa.get("name", ""):
                    break

        # 威胁评估：类型权重 + 距离权重 + 速度权重
        type_w = TYPE_THREAT_WEIGHT.get(type_idx, 0.8)
        dist_w = max(0.0, 1.0 - min(dist, 20000.0) / 20000.0)
        spd_w = min(speed, 40.0) / 40.0
        score = type_w * 2.0 + dist_w * 2.0 + spd_w * 1.0
        if hit_area:
            score += 2.0
        level = 0
        if score >= 6.0:
            level = 4
        elif score >= 4.6:
            level = 3
        elif score >= 3.2:
            level = 2
        elif score >= 1.8:
            level = 1

        # 仅"无人机/鸟群"类目标或"闯入警区"才产生报警
        if not hit_area and type_idx not in (3, 5):
            return None
        if level < 1:
            return None

        return {
            "trackId": track[1],
            "radarId": radar["id"],
            "radarName": radar["name"],
            "regionId": region["id"],
            "regionName": region["name"],
            "areaId": hit_area["id"] if hit_area else None,
            "areaName": hit_area["name"] if hit_area else "-",
            "typeIdx": type_idx,
            "type": type_name,
            "level": level,
            "levelName": THREAT_LEVELS[level],
            "distance": round(dist, 1),
            "azimuth": round(track[2], 2),
            "pitch": round(track[3], 3),
            "height": round(track[5], 1),
            "speed": round(speed, 2),
            "speedDir": round(track[7], 1),
            "snr": round(track[8], 2),
            "rcs": round(track[9], 3),
            "lon": round(lon, 6),
            "lat": round(lat, 6),
            "ts": track[0],
            # 识别库复核结果
            "recSource": rec.get("source"),
            "recConfidence": rec.get("confidence"),
            "recReason": rec.get("reason"),
            "radarTypeIdx": track[10],
            "radarType": TARGET_TYPES.get(track[10], "未识别"),
            "rangeEst": rec.get("rangeEst"),
        }

    def push_alarm(self, rec):
        """写入报警表，同一 trackId 在时间窗内合并为一条（记录开始/结束时间）"""
        with self._lock:
            now = rec["ts"]
            for a in self.alarms[:400]:
                if a["trackId"] == rec["trackId"] and a["radarId"] == rec["radarId"]:
                    if now - a["endTs"] <= 8000:      # 8s 内视为同一次报警
                        a["endTs"] = now
                        a["lastDistance"] = rec["distance"]
                        a["lastAzimuth"] = rec["azimuth"]
                        a["lastHeight"] = rec["height"]
                        a["lastSpeed"] = rec["speed"]
                        a["level"] = max(a["level"], rec["level"])
                        a["levelName"] = THREAT_LEVELS[a["level"]]
                        a["lon"] = rec["lon"]
                        a["lat"] = rec["lat"]
                        return a
            self.alarm_seq += 1
            a = {
                "alarmId": self.alarm_seq,
                "trackId": rec["trackId"],
                "startTs": now, "endTs": now,
                "radarId": rec["radarId"], "radarName": rec["radarName"],
                "regionId": rec["regionId"], "regionName": rec["regionName"],
                "areaId": rec["areaId"], "areaName": rec["areaName"],
                "typeIdx": rec["typeIdx"], "type": rec["type"],
                "level": rec["level"], "levelName": rec["levelName"],
                "distance": rec["distance"], "azimuth": rec["azimuth"],
                "pitch": rec["pitch"], "height": rec["height"],
                "speed": rec["speed"], "speedDir": rec["speedDir"],
                "snr": rec["snr"], "rcs": rec["rcs"],
                "lon": rec["lon"], "lat": rec["lat"],
                "lastDistance": rec["distance"], "lastAzimuth": rec["azimuth"],
                "lastHeight": rec["height"], "lastSpeed": rec["speed"],
            }
            self.alarms.insert(0, a)
            if len(self.alarms) > 5000:
                del self.alarms[5000:]
            return a

    # ---------------- 事件日志 ----------------
    def log_event(self, level, module, message):
        with self._lock:
            self.events.insert(0, {
                "ts": int(time.time() * 1000),
                "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "level": level, "module": module, "message": message,
            })
            if len(self.events) > 800:
                del self.events[800:]

    # ---------------- 频谱侦测仿真 ----------------
    def simulate_spectrum(self, ts):
        """无人机关联识别（对应 drone_analysis / spectrum_target 表）"""
        out = []
        for reg in self.config["regions"]:
            for sp in reg["spectrums"]:
                st = self.spectrum_state.get(sp["id"], {})
                if not st.get("online"):
                    continue
                if random.random() < 0.06:
                    entry = {
                        "spectrumId": sp["id"], "spectrumName": sp["name"],
                        "droneId": "DR%05d" % random.randint(1, 99999),
                        "droneType": random.choice([
                            "DJI Mavic 3", "DJI Phantom 4", "DJI Air 2S",
                            "Autel EVO II", "FPV 5.8G 自制机", "未知机型"]),
                        "frequence": random.choice([2400, 2450, 5800, 5825, 900, 433]),
                        "azimuth": round(random.uniform(0, 360), 1),
                        "startTs": ts, "endTs": ts,
                        "targetType": "无人机",
                        "rssi": round(random.uniform(-95, -45), 1),
                    }
                    self.spectrum_targets.insert(0, entry)
                    st["detected"] = st.get("detected", 0) + 1
                    out.append(entry)
        if len(self.spectrum_targets) > 2000:
            del self.spectrum_targets[2000:]
        return out


# --------------------------------------------------------------------------
# 回放引擎：顺序读取真实 CSV，按原始时间节奏（可倍速）推帧
# --------------------------------------------------------------------------
class ReplayEngine:
    def __init__(self, store):
        self.store = store
        self.session = None
        self.speed = 1.0          # 倍速（默认 1x，匹配雷达周扫实时节奏）
        self.playing = False
        self.cursor = 0           # 已推送行数
        self.frame_num = 0
        self.last_frame = None    # 最近一帧（供新客户端立即出图）
        self.loop = True
        self._listeners = []      # 回调列表

    def use_default_session(self):
        """默认取行数最多的一次录制（数据最完整）"""
        if not self.store.sessions:
            return None
        best = max(self.store.sessions, key=lambda s: s.rows)
        self.session = best
        return best

    def select(self, name):
        s = self.store.sessions_by_name.get(name)
        if s:
            self.session = s
            self.reset()
            return True
        return False

    # ------------- 主循环 -------------
    def run_forever(self):
        while True:
            if not self.session:
                self.use_default_session()
                if not self.session:
                    time.sleep(2.0)
                    continue
            if not self.playing:
                time.sleep(0.15)
                continue

            rows = self._read_chunk()
            if not rows:
                if self.loop and self.session:
                    self.reset()
                    continue
                self.playing = False
                continue

            frame = self._build_frame(rows)
            self.last_frame = frame
            for cb in list(self._listeners):
                try:
                    cb(frame)
                except Exception:
                    pass

            # 节流：按原始帧间隔 / 倍速
            delay = 0.10 / max(0.1, self.speed)
            time.sleep(delay)

    def reset(self):
        """重置回放游标（重播 / 切换会话）"""
        self.cursor = 0
        self.frame_num = 0
        self.last_frame = None
        self._gen = None
        self._pending = None

    def _read_chunk(self):
        """读取下一帧的目标集合（按 100ms 时间桶聚合）"""
        if not self.session:
            return []
        # 首次或会话切换时重建生成器
        if getattr(self, "_gen", None) is None or \
                getattr(self, "_gen_session", None) is not self.session:
            self._gen = self.session.iter_rows()
            self._gen_session = self.session
            self._pending = None

        rows = []
        bucket = None
        pending = getattr(self, "_pending", None)
        if pending is not None:
            self._pending = None
            bucket = pending[0] // 100
            rows.append(pending)

        for rec in self._gen:
            if bucket is None:
                bucket = rec[0] // 100
            if rec[0] // 100 != bucket:
                self._pending = rec        # 留到下个帧
                return rows
            rows.append(rec)

        self._gen = None                   # 文件读尽
        return rows

    def _build_frame(self, rows):
        """把一批目标点组装成雷达帧（含报警判定）"""
        self.frame_num += 1
        self.cursor += len(rows)
        ts = rows[0][0] if rows else int(time.time() * 1000)

        region, radar = self.store.primary_radar()
        if radar is None:
            return None

        tracks = []
        alarms = []
        gates = TARGET_DB.get("gates") or {}
        for r in rows:
            # 识别库复核：按物理特征给出建议类别与置信度
            rec = classify_target(r[9], r[8], r[4], r[5], r[6], r[10])
            valid = True
            if gates:
                if r[4] < gates.get("rangeMin", 50) or r[4] > gates.get("rangeMax", 20000):
                    valid = False
                elif abs(r[5]) > gates.get("altMax", 3000):
                    valid = False
            t = {
                "id": r[1], "azimuth": round(r[2], 3), "pitch": round(r[3], 4),
                "distance": round(r[4], 2), "height": round(r[5], 2),
                "speed": round(r[6], 3), "speedDir": round(r[7], 2),
                "snr": round(r[8], 2), "rcs": round(r[9], 3),
                "typeIdx": rec["idx"], "type": rec["name"],
                "radarTypeIdx": r[10], "radarType": TARGET_TYPES.get(r[10], "未识别"),
                "recSource": rec.get("source"), "recConfidence": rec.get("confidence"),
                "recReason": rec.get("reason"), "rangeEst": rec.get("rangeEst"),
                "valid": valid,
                "ri": None if r[11] >= EMPTY_MARK else r[11],
                "di": None if r[12] >= EMPTY_MARK else r[12],
                "beam": None if r[13] < 0 else r[13],
                "flag": r[14],
                "lon": round(r[15], 6), "lat": round(r[16], 6),
                "radarId": radar["id"],
            }
            tracks.append(t)
            arec = self.store.evaluate_alarm(r, radar, region)
            if arec:
                a = self.store.push_alarm(arec)
                alarms.append(a)

        st = self.store.radar_state[radar["id"]]
        st["online"] = True
        st["frameNum"] += 1
        st["realFrameNum"] = self.frame_num
        st["refreshTime"] = ts
        st["lastPacket"] = ts
        st["trackCount"] = len(tracks)
        st["boundaryA"] = round((ts // 100) % 360, 1)
        st["direction"] = self.frame_num % 2

        for cm in [c for reg in self.store.config["regions"] for c in reg["cameras"]]:
            cs = self.store.camera_state[cm["id"]]
            cs["online"] = True
            cs["lastPacket"] = ts

        for reg in self.store.config["regions"]:
            for sp in reg["spectrums"]:
                self.store.spectrum_state[sp["id"]]["online"] = True
                self.store.spectrum_state[sp["id"]]["lastPacket"] = ts
        spectrum = self.store.simulate_spectrum(ts)

        return {
            "type": "frame",
            "ts": ts,
            "frameNum": self.frame_num,
            "realFrameNum": self.frame_num,
            "session": self.session.name if self.session else None,
            "radarId": radar["id"],
            "radarName": radar["name"],
            "tracks": tracks,
            "alarms": alarms,
            "spectrum": spectrum,
            "cursor": self.cursor,
            "total": self.session.rows if self.session else 0,
        }

    def add_listener(self, cb):
        self._listeners.append(cb)

    def remove_listener(self, cb):
        if cb in self._listeners:
            self._listeners.remove(cb)
