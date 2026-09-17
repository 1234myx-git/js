# -*- coding: utf-8 -*-
"""Stateless helpers for the T-series radar protocol.

The network link manager imports this module so frame packing, stream
splitting, CRC checks, and binary payload parsing can be tested without
opening sockets.
"""
import struct

FRAME_HEAD = b"\x55\xaa\x55\xaa"

CMD_HEARTBEAT = 0x00000001
CMD_LOGIN = 0x00000002
CMD_SETREG = 0x00000040
CMD_GETREG = 0x00000041
CMD_SETJSON = 0x00000080
CMD_GETJSON = 0x00000081
CMD_SETSELECT = 0x00000082
CMD_GETSELECT = 0x00000083
CMD_UPLOAD_TARGET3 = 0x00030001
CMD_UPLOAD_TRACK3 = 0x00030002
CMD_REQUEST_RTK = 0x00010005
CMD_UPLOAD_RTK = 0x00010006

REG_USER_CFG0 = 0x00000440
REG_WORKING_MODE = 0x00000401

HEARTBEAT_INTERVAL = 10.0
TRACK_V3_HDR = 40
TRACK_V3_REC = 64
TARGET_V3_HDR = 32
TARGET_V3_REC = 24

TRACK_TYPE_NAMES = {
    0: "识别未完成",
    1: "人",
    2: "车",
    3: "无人机",
    4: "飞鸟",
    5: "未识别",
}


def crc16_modbus(data):
    """Return CRC16-MODBUS for *data*."""
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc & 0xFFFF


def build_frame(cmd, payload=b"", frame_id=0):
    """Pack one protocol frame."""
    body = struct.pack(">II", cmd, frame_id & 0xFFFFFFFF) + payload
    return (
        FRAME_HEAD
        + struct.pack(">I", len(body) + 2)
        + body
        + struct.pack(">H", crc16_modbus(body))
    )


def feed_frames(buf):
    """Split a byte stream into protocol frames.

    Returns ``(frames, rest)``. Each frame is ``(cmd, frame_id, payload, crc_ok)``.
    """
    frames = []
    while True:
        i = buf.find(FRAME_HEAD)
        if i < 0:
            return frames, b""
        buf = buf[i:]
        if len(buf) < 12:
            return frames, buf
        (length,) = struct.unpack(">I", buf[4:8])
        if length < 10 or length > 2_000_000:
            buf = buf[2:]
            continue
        total = 8 + length
        if len(buf) < total:
            return frames, buf
        body = buf[8:total - 2]
        (crc_val,) = struct.unpack(">H", buf[total - 2:total])
        cmd, fid = struct.unpack(">II", body[:8])
        frames.append((cmd, fid, body[8:], crc16_modbus(body) == crc_val))
        buf = buf[total:]


def parse_track_v3(payload):
    """Parse UPLOAD_TRACK_V3 payload into ``(frame_id, count, first_target)``."""
    if len(payload) < TRACK_V3_HDR:
        return None, None, None
    _utc_us, frame_id, _ts_ms = struct.unpack(">qqq", payload[:24])
    (count,) = struct.unpack(">i", payload[36:40])
    tgt = None
    if count > 0 and len(payload) >= TRACK_V3_HDR + TRACK_V3_REC:
        rec = payload[TRACK_V3_HDR:TRACK_V3_HDR + TRACK_V3_REC]
        x, y, z, vx, vy, vz, tid = struct.unpack(">iiiiiii", rec[:28])
        snr, rcs = struct.unpack(">hh", rec[28:32])
        tgt = {
            "x": x / 100.0,
            "y": y / 100.0,
            "z": z / 100.0,
            "vx": vx / 100.0,
            "vy": vy / 100.0,
            "vz": vz / 100.0,
            "id": tid & 0xFFFFFFFF,
            "snr": snr / 100.0,
            "rcs": rcs / 100.0,
            "type": TRACK_TYPE_NAMES.get(rec[38], "未知(%d)" % rec[38]),
        }
    return frame_id, count, tgt


def parse_target_v3(payload):
    """Parse UPLOAD_TARGET_V3 payload into ``(frame_id, count, first_target)``."""
    if len(payload) < TARGET_V3_HDR:
        return None, None, None
    _utc_us, frame_id = struct.unpack(">qq", payload[:16])
    (count,) = struct.unpack(">i", payload[28:32])
    tgt = None
    if count > 0 and len(payload) >= TARGET_V3_HDR + TARGET_V3_REC:
        rec = payload[TARGET_V3_HDR:TARGET_V3_HDR + TARGET_V3_REC]
        x, y, z = struct.unpack(">iii", rec[:12])
        (snr,) = struct.unpack(">H", rec[16:18])
        tgt = {
            "x": x / 100.0,
            "y": y / 100.0,
            "z": z / 100.0,
            "snr": snr / 100.0,
            "type": "-",
        }
    return frame_id, count, tgt


def parse_getreg_reply(payload):
    """Parse GETREG reply payload into ``(register_address, register_value)``."""
    if len(payload) < 18:
        return None, None
    cnt, addr, val = struct.unpack(">III", payload[6:18])
    if cnt != 1 or addr == 0 or addr > 0x0000FFFF:
        return None, None
    return addr, val
