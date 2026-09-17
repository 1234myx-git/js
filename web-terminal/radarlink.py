# -*- coding: utf-8 -*-
"""Radar data link manager.

This module keeps socket lifecycle, online state, and command dispatch in
``RadarLink``. Stateless T-series protocol helpers live in ``radar_protocol``.
"""
import json
import os
import socket
import struct
import threading
import time

from radar_protocol import (
    CMD_GETJSON, CMD_GETREG, CMD_GETSELECT, CMD_HEARTBEAT, CMD_LOGIN,
    CMD_REQUEST_RTK, CMD_SETJSON, CMD_SETREG, CMD_SETSELECT, CMD_UPLOAD_RTK,
    CMD_UPLOAD_TARGET3, CMD_UPLOAD_TRACK3, FRAME_HEAD, HEARTBEAT_INTERVAL,
    REG_USER_CFG0, REG_WORKING_MODE, build_frame, crc16_modbus, feed_frames,
    parse_getreg_reply, parse_target_v3, parse_track_v3,
)

ONLINE_TIMEOUT = 30.0
RECONNECT_DELAY = 5.0
CONNECT_TIMEOUT = 5.0
RECV_TIMEOUT = 5.0


def _now_ms():
    return int(time.time() * 1000)


class RadarLink:
    """Radar link manager: active client connections plus passive listeners."""

    def __init__(self, base_dir, store, log=print):
        self.base_dir = base_dir
        self.store = store
        self.log = log
        self._stop = threading.Event()
        self._threads = []
        self._lock = threading.Lock()
        self._socks = {}
        cfg = store.config.get("system", {}).get("nwk", {}) or {}
        self.tcp_listen_port = int(cfg.get("tcpPort") or 5001)
        self.udp_listen_port = int(cfg.get("udpPort") or 5002)
        self.links = {}
        self.radars = []
        self.names = {}
        self._last_connect = {}
        self._connected = {}
        for reg in store.config.get("regions", []):
            for rd in reg.get("radars", []):
                if not rd.get("enable", True):
                    continue
                rid = rd.get("id")
                nwk = rd.get("nwk", {}) or {}
                name = rd.get("name", "?")
                self.names[rid] = name
                self.radars.append((rid, name, nwk, (nwk.get("proto") or "TCP").upper()))
                self.links[rid] = {
                    "mode": "-",
                    "ip": nwk.get("ip", ""),
                    "port": nwk.get("port", 0),
                    "rxBytes": 0,
                    "frames": 0,
                    "lastPacket": 0,
                    "lastErr": "",
                    "since": 0,
                    "loggedIn": False,
                    "txFid": 0,
                    "lastHeartbeat": 0,
                    "rxFrameId": None,
                    "lastTargets": None,
                    "lastTarget": None,
                    "crcErr": 0,
                    "protoFrames": 0,
                }
        self.wire_log = os.path.join(base_dir, "logs", "radarlink_wire.log")
        self._wire_lines = 0
        try:
            os.makedirs(os.path.dirname(self.wire_log), exist_ok=True)
        except OSError:
            pass

    def _wire_dump(self, rid, direction, data):
        if self._wire_lines > 400 or not data:
            return
        self._wire_lines += 1
        name = self.names.get(rid, rid[:8])
        try:
            with open(self.wire_log, "a", encoding="utf-8") as f:
                f.write("%s %s %s len=%d head=%s\n" %
                        (time.strftime("%Y-%m-%d %H:%M:%S"), name, direction,
                         len(data), data[:512].hex()))
        except OSError:
            pass

    def start(self):
        if self._threads:
            return
        for rid, name, nwk, proto in self.radars:
            target = self._udp_client_loop if proto == "UDP" else self._tcp_client_loop
            t = threading.Thread(target=target, args=(rid, name, nwk), daemon=True)
            t.start()
            self._threads.append(t)
        for target in (self._tcp_server_loop, self._udp_server_loop, self._watchdog_loop):
            t = threading.Thread(target=target, daemon=True)
            t.start()
            self._threads.append(t)

    def stop(self):
        self._stop.set()
        with self._lock:
            socks = list(self._socks.values())
            self._socks.clear()
        for sock in socks:
            try:
                sock.close()
            except OSError:
                pass

    def _mark_online(self, rid, mode):
        now = _now_ms()
        with self._lock:
            lk = self.links.get(rid)
            if lk is not None:
                lk["mode"] = mode
                lk["since"] = lk.get("since") or now
                lk["lastPacket"] = lk.get("lastPacket") or now
                lk["lastErr"] = ""
        st = self.store.radar_state.setdefault(
            rid, {"online": False, "lastPacket": 0, "frameNum": 0})
        st["online"] = True
        st["lastPacket"] = now

    def _mark_offline(self, rid, reason=""):
        with self._lock:
            lk = self.links.get(rid)
            if lk is not None:
                lk["lastErr"] = reason
                lk["since"] = 0
                lk["mode"] = "-"
                lk["loggedIn"] = False
        st = self.store.radar_state.setdefault(
            rid, {"online": False, "lastPacket": 0, "frameNum": 0})
        st["online"] = False
        if reason:
            st["lastErr"] = reason

    def _on_data(self, rid, mode, n):
        with self._lock:
            lk = self.links.get(rid)
            if lk is not None:
                lk["rxBytes"] += n
                lk["frames"] += 1
                lk["lastPacket"] = _now_ms()
                if lk.get("lastErr"):
                    lk["lastErr"] = ""
        st = self.store.radar_state.setdefault(
            rid, {"online": False, "lastPacket": 0, "frameNum": 0})
        st["online"] = True
        st["lastPacket"] = _now_ms()
        st["frameNum"] = st.get("frameNum", 0) + 1

    def _tcp_client_loop(self, rid, name, nwk):
        ip = nwk.get("ip", "")
        port = int(nwk.get("port") or 6056)
        sock = None
        while not self._stop.is_set():
            try:
                sock = socket.create_connection((ip, port), timeout=CONNECT_TIMEOUT)
                sock.settimeout(RECV_TIMEOUT)
                self._last_connect[rid] = _now_ms()
                self._connected[rid] = True
                with self._lock:
                    self._socks[rid] = sock
                self._mark_online(rid, "client->%s:%d" % (ip, port))
                self.log("  [链路] 已连接雷达 %s (%s:%d)" % (name, ip, port))
                self._send_frame(rid, CMD_LOGIN, struct.pack(">II", 0x00000003, 0x00000000))
                self.log("  [链路] 雷达 %s 已发送登录指令（LOGIN 0x02 管理员）" % name)
                buf = b""
                first = True
                last_hb = _now_ms()
                while not self._stop.is_set():
                    try:
                        chunk = sock.recv(65536)
                    except socket.timeout:
                        chunk = None
                    now = _now_ms()
                    if now - last_hb >= HEARTBEAT_INTERVAL * 1000:
                        self._send_frame(rid, CMD_HEARTBEAT, b"\x00" * 8)
                        last_hb = now
                    if chunk == b"":
                        raise ConnectionError("peer closed")
                    if chunk:
                        if first:
                            self._wire_dump(rid, "RX-first", chunk)
                            first = False
                        buf += chunk
                        self._on_data(rid, "client", len(chunk))
                        self._feed(rid, buf[-1048576:])
                sock.close()
            except Exception as e:
                self._connected[rid] = False
                self._mark_offline(rid, "%s(%s:%d)" % (e, ip, port))
                self._stop.wait(RECONNECT_DELAY)
            finally:
                with self._lock:
                    if self._socks.get(rid) is sock:
                        self._socks.pop(rid, None)

    def _udp_client_loop(self, rid, name, nwk):
        ip = nwk.get("ip", "")
        port = int(nwk.get("port") or 6056)
        while not self._stop.is_set():
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                s.sendto(b"FDAD-PING", (ip, port))
                s.close()
            except Exception:
                pass
            self._stop.wait(RECONNECT_DELAY)

    def _tcp_server_loop(self):
        try:
            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 0)
            srv.bind(("0.0.0.0", self.tcp_listen_port))
            srv.listen(4)
            srv.settimeout(1.0)
        except OSError as e:
            self.log("  [链路] TCP %d 监听失败：%s" % (self.tcp_listen_port, e))
            return
        while not self._stop.is_set():
            try:
                conn, addr = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            rid = self._match_radar(addr[0])
            threading.Thread(target=self._serve_peer, args=(conn, addr, rid), daemon=True).start()
        srv.close()

    def _serve_peer(self, conn, addr, rid):
        conn.settimeout(RECV_TIMEOUT)
        self.log("  [链路] 对端接入 %s:%d（TCP 监听口）" % addr[:2])
        try:
            while not self._stop.is_set():
                try:
                    chunk = conn.recv(65536)
                except socket.timeout:
                    continue
                if not chunk:
                    break
                if rid:
                    self._on_data(rid, "server", len(chunk))
                    self._feed(rid, chunk)
        finally:
            if rid:
                self._mark_offline(rid, "对端 %s 断开" % addr[0])
            conn.close()

    def _udp_server_loop(self):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.bind(("0.0.0.0", self.udp_listen_port))
            s.settimeout(1.0)
        except OSError as e:
            self.log("  [链路] UDP %d 监听失败：%s" % (self.udp_listen_port, e))
            return
        while not self._stop.is_set():
            try:
                data, addr = s.recvfrom(65536)
            except socket.timeout:
                continue
            except OSError:
                break
            rid = self._match_radar(addr[0])
            if rid:
                self._on_data(rid, "udp", len(data))
                self._feed(rid, data)
        s.close()

    def _watchdog_loop(self):
        while not self._stop.is_set():
            now = _now_ms()
            with self._lock:
                items = [(rid, dict(lk)) for rid, lk in self.links.items()]
            for rid, lk in items:
                st = self.store.radar_state.get(rid, {})
                if not st.get("online"):
                    continue
                if self._connected.get(rid):
                    continue
                last = lk.get("lastPacket") or lk.get("since") or 0
                if last and now - last > ONLINE_TIMEOUT * 1000:
                    self._mark_offline(rid, "超过 %d 秒未收到数据" % int(ONLINE_TIMEOUT))
            self._stop.wait(5.0)

    def _match_radar(self, ip):
        for rid, _name, nwk, _proto in self.radars:
            if nwk.get("ip") == ip:
                return rid
        return self.radars[0][0] if self.radars else None

    def _try_parse(self, rid, tail):
        if b"{" not in tail:
            return
        for line in tail.splitlines()[-8:]:
            line = line.strip().rstrip(b",")
            if not line.startswith(b"{") or not line.endswith(b"}"):
                continue
            try:
                obj = json.loads(line.decode("utf-8", "replace"))
                if isinstance(obj, dict) and ("ID" in obj or "id" in obj):
                    st = self.store.radar_state.setdefault(
                        rid, {"online": False, "lastPacket": 0, "frameNum": 0})
                    st["liveTrack"] = obj
            except Exception:
                pass

    def _next_fid(self, rid):
        with self._lock:
            lk = self.links.get(rid)
            if lk is None:
                return 0
            lk["txFid"] = ((lk.get("txFid") or 0) + 1) & 0xFFFFFFFF
            return lk["txFid"]

    def _send_frame(self, rid, cmd, payload=b""):
        with self._lock:
            sock = self._socks.get(rid)
        if sock is None:
            return False
        try:
            sock.sendall(build_frame(cmd, payload, self._next_fid(rid)))
            return True
        except OSError as e:
            self.log("  [链路] 发送指令失败：%s" % e)
            return False

    def _feed(self, rid, tail):
        frames, _rest = feed_frames(tail)
        for cmd, fid, payload, crc_ok in frames:
            with self._lock:
                lk = self.links.get(rid)
                if lk is not None:
                    lk["protoFrames"] = lk.get("protoFrames", 0) + 1
                    if not crc_ok:
                        lk["crcErr"] = lk.get("crcErr", 0) + 1
            if not crc_ok:
                continue
            self._handle_frame(rid, cmd, fid, payload)
        self._try_parse(rid, tail)

    def _handle_frame(self, rid, cmd, fid, payload):
        st = self.store.radar_state.setdefault(
            rid, {"online": False, "lastPacket": 0, "frameNum": 0})
        with self._lock:
            lk = self.links.get(rid)
        if lk is None:
            return
        name = self.names.get(rid, rid[:8])

        if cmd == CMD_LOGIN:
            ok = len(payload) >= 6 and struct.unpack(">H", payload[4:6])[0] == 0
            with self._lock:
                lk["loggedIn"] = ok
            self.log("  [链路] 雷达 %s 登录%s" % (name, "成功（协议 LOGIN）" if ok else "失败"))

        elif cmd == CMD_HEARTBEAT:
            with self._lock:
                lk["lastHeartbeat"] = _now_ms()

        elif cmd == CMD_UPLOAD_TRACK3:
            frame_id, count, tgt = parse_track_v3(payload)
            if frame_id is not None:
                with self._lock:
                    lk["rxFrameId"] = frame_id
                    lk["lastTargets"] = count
                    lk["lastTarget"] = tgt
                st["liveTrack"] = {"frameId": frame_id, "targets": count,
                                   "first": tgt, "proto": "TRACK_V3"}

        elif cmd == CMD_UPLOAD_TARGET3:
            frame_id, count, tgt = parse_target_v3(payload)
            if frame_id is not None:
                with self._lock:
                    lk["rxFrameId"] = frame_id
                    lk["lastTargets"] = count
                    lk["lastTarget"] = tgt
                st["liveTrack"] = {"frameId": frame_id, "targets": count,
                                   "first": tgt, "proto": "TARGET_V3"}

        elif cmd in (CMD_SETREG, CMD_GETREG):
            ok = len(payload) >= 6 and struct.unpack(">H", payload[4:6])[0] == 0
            self.log("  [链路] 雷达 %s 寄存器指令回复：%s" %
                     (name, "成功" if ok else "失败"))
            if ok and cmd == CMD_GETREG:
                addr, val = parse_getreg_reply(payload)
                if addr is not None:
                    with self._lock:
                        lk["regAddr"], lk["regValue"] = addr, val
                        if addr == REG_WORKING_MODE:
                            lk["workingMode"] = val & 0xFF
                            lk["scanRateCode"] = (val >> 8) & 0xFF
                    if addr == REG_WORKING_MODE:
                        synced = self.store.sync_radar_working_mode(rid, val)
                        if synced is not None:
                            self.log("  [链路] 雷达 %s 运行状态校验：WORKING_MODE=0x%08x，平台显示已同步"
                                     % (name, val))

        elif cmd == CMD_UPLOAD_RTK:
            if len(payload) >= 28:
                lat, lon, hdt = struct.unpack(">qqq", payload[:24])
                st["rtk"] = {"lat": lat / 1e9, "lon": lon / 1e9, "hdt": hdt / 1e9}

    def send_command(self, rid, action, value=None):
        if not self._connected.get(rid):
            return False, "雷达未连接（TCP）"
        if action == "start":
            rate = {
                "1": 0x04,
                "2": 0x01,
                "4": 0x02,
                "3": 0x03,
                "1s": 0x04,
                "2s": 0x01,
                "4s": 0x02,
                "3s": 0x03,
            }.get(str(value).lower(), 0x01)
            payload = struct.pack(">III", 1, REG_WORKING_MODE, (rate << 8) | 0x01)
            sent = self._send_frame(rid, CMD_SETREG, payload)
            desc = "启动周扫 %s（WORKING_MODE=0x%08x）" % (value, (rate << 8) | 0x01)
        elif action == "stop":
            payload = struct.pack(">III", 1, REG_WORKING_MODE, 0x00000000)
            sent = self._send_frame(rid, CMD_SETREG, payload)
            desc = "停止扫描进入待机（WORKING_MODE=0x00000000）"
        elif action == "getreg":
            addr = REG_USER_CFG0 if str(value) in ("user", "0x440", "440") else REG_WORKING_MODE
            payload = struct.pack(">II", 1, addr)
            sent = self._send_frame(rid, CMD_GETREG, payload)
            desc = "读取寄存器 0x%08x" % addr
        else:
            return False, "未知指令：%s" % action
        if not sent:
            return False, "发送失败（链路中断）"
        return True, desc

    def status(self):
        now = _now_ms()
        out = []
        for rid, name, nwk, proto in self.radars:
            lk = self.links.get(rid, {})
            st = self.store.radar_state.get(rid, {})
            online = bool(st.get("online"))
            ago = (now - lk.get("lastPacket", 0)) / 1000.0 if lk.get("lastPacket") else -1
            out.append({
                "id": rid,
                "name": name,
                "proto": proto,
                "target": "%s:%s" % (nwk.get("ip", "-"), nwk.get("port", "-")),
                "mode": lk.get("mode", "-"),
                "online": online,
                "rxBytes": lk.get("rxBytes", 0),
                "frames": lk.get("frames", 0),
                "lastPacketAgo": round(ago, 1) if ago >= 0 else None,
                "lastErr": lk.get("lastErr", ""),
                "loggedIn": bool(lk.get("loggedIn")),
                "rxFrameId": lk.get("rxFrameId"),
                "lastTargets": lk.get("lastTargets"),
                "crcErr": lk.get("crcErr", 0),
                "protoFrames": lk.get("protoFrames", 0),
                "workingMode": lk.get("workingMode"),
                "scanRate": {0x04: 1, 0x01: 2, 0x02: 4, 0x03: 3}.get(lk.get("scanRateCode")),
                "protocol": {
                    "role": "上位机=客户端 / 雷达=服务端",
                    "frameHead": "0x55AA55AA",
                    "crc": "CRC16-MODBUS",
                    "heartbeat": "%d秒" % int(HEARTBEAT_INTERVAL),
                },
            })
        return {"listen": {"tcp": self.tcp_listen_port, "udp": self.udp_listen_port},
                "radars": out,
                "onlineCount": sum(1 for r in out if r["online"])}
