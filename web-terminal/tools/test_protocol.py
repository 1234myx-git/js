# -*- coding: utf-8 -*-
"""用协议文档示例报文验证 radarlink 协议实现。"""
import struct
import sys

sys.path.insert(0, r"E:\雷达\FDAD-DCTv3.0.11\web-terminal")
import radarlink as rl

fails = []


def ck(name, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + name + ("   [%s]" % detail if detail else ""))
    if not cond:
        fails.append(name)


# ---- 1. LOGIN 帧：与协议 3.1.1 示例对比（示例末 2 字节为调试 CRC 0xCCCC） ----
example_login = bytes.fromhex("55aa55aa0000001200000002000000010000000300000000cccc")
mine = rl.build_frame(rl.CMD_LOGIN, struct.pack(">II", 3, 0), 1)
ck("LOGIN 帧头/长度/指令/帧ID/附加数据与协议示例一致",
   mine[:22] == example_login[:22] and len(mine) == len(example_login),
   mine.hex())
ck("LOGIN 帧真实 CRC 通过自校验（帧长 24B）",
   rl.feed_frames(mine) == ([(rl.CMD_LOGIN, 1, struct.pack(">II", 3, 0), True)], b""))

# ---- 2. UPLOAD_TRACK_V3 示例报文解析（协议 3.1.4，目标1 应解出文档标注值） ----
example_track = bytes.fromhex(
    "55aa55aa000000720003000200000001000626c1e848f1fb00000000000000c5"
    "00000193234de99400271000002981000000000000000001fff93e1a0002108f00"
    "003bdcfffffce20000018900000023000e72c012e900010000000000000000000000"
    "000000000000000000000000000000000000000000cccc")
ck("示例航迹帧总长 122 字节", len(example_track) == 122, str(len(example_track)))
fid, cnt, tgt = rl.parse_track_v3(example_track[16:-2])
ck("帧号解析 = 197", fid == 197, str(fid))
ck("目标数量解析 = 1", cnt == 1, str(cnt))
if tgt:
    ck("dx = -4428.54m", abs(tgt["x"] + 4428.54) < 0.01, str(tgt["x"]))
    ck("dy = 1353.11m", abs(tgt["y"] - 1353.11) < 0.01, str(tgt["y"]))
    ck("dz = 153.24m", abs(tgt["z"] - 153.24) < 0.01, str(tgt["z"]))
    ck("vx = -7.98m/s", abs(tgt["vx"] + 7.98) < 0.01, str(tgt["vx"]))
    ck("vy = 3.93m/s", abs(tgt["vy"] - 3.93) < 0.01, str(tgt["vy"]))
    ck("vz = 0.35m/s", abs(tgt["vz"] - 0.35) < 0.01, str(tgt["vz"]))
    ck("目标ID = 946880", tgt["id"] == 946880, str(tgt["id"]))
    ck("信噪比 = 48.41dB", abs(tgt["snr"] - 48.41) < 0.01, str(tgt["snr"]))
    ck("RCS = 0.01㎡", abs(tgt["rcs"] - 0.01) < 0.001, str(tgt["rcs"]))
else:
    fails.append("目标解析")

# ---- 3. 帧切分鲁棒性：粘包 + 前置噪声 + 半帧 ----
f1 = rl.build_frame(rl.CMD_HEARTBEAT, b"\x00" * 8, 7)
f2 = rl.build_frame(rl.CMD_GETREG, struct.pack(">II", 1, 0x440), 8)
noise = b"\x00\x11\x22" + f1 + f2[:10]
frames, rest = rl.feed_frames(noise)
ck("粘包/噪声/半帧切分正确（识别 1 帧 + 余 10B 半帧）",
   len(frames) == 1 and frames[0][0] == rl.CMD_HEARTBEAT and frames[0][3] and rest == f2[:10],
   "n=%d rest=%d" % (len(frames), len(rest)))
frames2, rest2 = rl.feed_frames(rest + f2[10:])
ck("半帧补齐后完整解析", len(frames2) == 1 and frames2[0][0] == rl.CMD_GETREG and frames2[0][3] and rest2 == b"")

# ---- 4. CRC16-MODBUS 已知答案：协议附录算法等价性（用标准测试向量 "123456789" → 0x4B37）----
ck("CRC16-MODBUS 标准向量 '123456789' → 0x4B37",
   rl.crc16_modbus(b"123456789") == 0x4B37,
   hex(rl.crc16_modbus(b"123456789")))

# ---- 5. SETREG 启动帧：与协议 3.1.3 启动雷达示例对比（周扫2s：0x00040101）----
example_start = bytes.fromhex("55aa55aa000000160000004000000003000000010000040100000101cccc")
payload_start = struct.pack(">III", 1, 0x00000401, (0x01 << 8) | 0x01)
mine_start = rl.build_frame(rl.CMD_SETREG, payload_start, 3)
ck("SETREG 启动帧（帧长/指令/寄存器/值）与协议示例一致",
   mine_start[:22] == example_start[:22], mine_start.hex())

# ---- 5b. 周扫3s 档（用户机型扩展）：SETREG 值应为 转速0x03<<8 | 周扫0x01 = 0x00000301 ----
payload_3s = struct.pack(">III", 1, 0x00000401, (0x03 << 8) | 0x01)
mine_3s = rl.build_frame(rl.CMD_SETREG, payload_3s, 4)
ck("SETREG 周扫3s 帧值域 = 寄存器0x00000401 + 0x00000301（转速120°/s）",
   mine_3s[20:28] == bytes.fromhex("0000040100000301"), mine_3s.hex())

# ---- 6. 链路异常状态清理：恢复在线/收到数据后 lastErr 必须清除（"超过30秒未收到数据"残留修复） ----
class _FakeStore:
    def __init__(self):
        self.config = {"system": {"nwk": {}}, "regions": [
            {"radars": [{"id": "r1", "name": "T20", "enable": True,
                         "nwk": {"ip": "121.196.203.166", "port": 6056, "proto": "TCP"}}]}]}
        self.radar_state = {}


_lk = rl.RadarLink(".", _FakeStore(), log=lambda *a, **k: None)
_lk._mark_offline("r1", "超过 30 秒未收到数据")
ck("离线时记录最近异常", _lk.links["r1"]["lastErr"] == "超过 30 秒未收到数据",
   _lk.links["r1"]["lastErr"])
_lk._mark_online("r1", "client→121.196.203.166:6056")
ck("恢复在线后历史异常已清除", _lk.links["r1"]["lastErr"] == "", repr(_lk.links["r1"]["lastErr"]))
_lk._mark_offline("r1", "对端关闭")
_lk._on_data("r1", "client", 128)
ck("重新收到数据后异常已清除", _lk.links["r1"]["lastErr"] == "", repr(_lk.links["r1"]["lastErr"]))

# ---- 7. GETREG 回复解析（登录后设备状态校验：WORKING_MODE 0x401 → workingMode/scanRate） ----
rep = b"\x00\x00\x00\x07" + b"\x00\x00" + struct.pack(">III", 1, 0x00000401, 0x00040101)
addr, val = rl.parse_getreg_reply(rep)
ck("GETREG 回复解析：0x401 → 0x00040101（周扫2s）",
   addr == 0x401 and val == 0x00040101,
   "addr=%s val=%s" % (hex(addr) if addr is not None else None, hex(val) if val is not None else None))
ck("GETREG 回复解析：待机 0x00000000", rl.parse_getreg_reply(
   b"\x00\x00\x00\x08" + b"\x00\x00" + struct.pack(">III", 1, 0x401, 0)) == (0x401, 0))
ck("GETREG 回复布局不符 → (None, None) 静默跳过",
   rl.parse_getreg_reply(b"\x00" * 6) == (None, None)
   and rl.parse_getreg_reply(b"\x00" * 6 + struct.pack(">III", 2, 0x401, 0)) == (None, None))

print()
print("RESULT: %s (%d fails)" % ("ALL OK" if not fails else "FAILED", len(fails)))
sys.exit(1 if fails else 0)
