/* ==========================================================================
   离线降级数据源 (Offline Fallback)
   --------------------------------------------------------------------------
   当页面脱离 server.py 单独打开（无后端）时启用：
     · 内置设备拓扑（与 config/device_config.json 一致）
     · 依据真实 trackLogT 录制的统计特征合成航迹流
     · 本地警区判定引擎（点在多边形内）
   启用后 UI 与联机模式完全一致，仅数据来源不同。
   ========================================================================== */
(function (global) {
  'use strict';

  const RAD = Math.PI / 180;
  const EARTH_R = 6371000;

  /* ---------------- 与后端一致的常量 ---------------- */
  const TARGET_TYPES = {
    0: '未识别', 1: '人', 2: '车', 3: '无人机',
    4: '鸟', 5: '鸟群', 6: '民航', 7: '未知',
  };
  const THREAT_LEVELS = ['无', '低', '中', '高', '紧急'];
  const EMPTY_MARK = 65535;

  const userData = { username: 'admin', password: 'Qwe1234' };

  /* ---------------- 设备拓扑（源自 device_config.json） ---------------- */
  // 离线演示模式同样支持"参数保存后重启不丢失"：
  // 设备增删改与系统设置写入 localStorage，页面加载时恢复（对齐 server.py 的
  // config/device_config.json 持久化行为），修复"保存后退出又重置"的问题。
  const DEVCFG_KEY = 'fdad_offline_device_regions';
  const SYS_KEY = 'fdad_offline_system';
  const DEVCFG_FIX_KEY = 'fdad_offline_devcfg_fix';
  function persistDevices() {
    try { localStorage.setItem(DEVCFG_KEY, JSON.stringify(DEVICES.regions)); } catch (e) { /* 忽略 */ }
  }
  /** 一次性数据修正（2026-09-16 缺陷）：旧版「周扫1s」按钮把协议 0x401 高 8 位的
      转速码 0x04 误当秒数写进 hardware.scanRate（=4），扫描线便按 4 秒/圈转。
      前端映射已修（data-scan="1"），这里把 localStorage 里已写脏的历史值订正为 1s。
      用 marker 保证只跑一次，将来若真新增「周扫4s」档不会被反复改写。 */
  function migrateLegacyScanRate() {
    try {
      if (localStorage.getItem(DEVCFG_FIX_KEY) === '1') return;
      let hit = 0;
      for (const reg of (DEVICES.regions || [])) {
        for (const rd of (reg.radars || [])) {
          const hw = rd && rd.hardware;
          if (hw && Number(hw.scanRate) === 4) { hw.scanRate = 1; hit++; }
        }
      }
      if (hit) persistDevices();
      localStorage.setItem(DEVCFG_FIX_KEY, '1');
    } catch (e) { /* 忽略 */ }
  }
  function loadPersistedDevices() {
    try {
      const s = localStorage.getItem(DEVCFG_KEY);
      if (!s) return;
      const regions = JSON.parse(s);
      if (Array.isArray(regions) && regions.length) {
        DEVICES.regions.splice(0, DEVICES.regions.length, ...regions);
      }
    } catch (e) { /* 忽略 */ }
  }
  function loadPersistedSystem() {
    try {
      const s = localStorage.getItem(SYS_KEY);
      if (s && SYSTEM && typeof SYSTEM === 'object') deepMerge(SYSTEM, JSON.parse(s));
    } catch (e) { /* 忽略 */ }
  }

  const RADAR_T20 = {
    id: '{4b416062-d978-47df-8d75-34cf84f0d3a1}', name: 'T20', model: 'BWR-T20', sn: 'sn1234',
    enable: true, source: 'config',
    azimuth_coverage: 360, detection_range: 20000,
    coord: { lat: 44.15910968, lon: 80.41397825, azi: 183.0772 },
    nwk: { ip: '121.196.203.166', port: 6056, conv: 0, proto: 'TCP' },
    hardware: {
      freq: 2, cfar: 1, speed: 0, rcs: 0, workingMode: 1,
      scanRangeLow: 0, scanRangeHigh: 360, angleRangeLow: 0, angleRangeHigh: 360,
      heightRangeLow: -1000, heightRangeHigh: 10000,
      speedRangeLow: 0, speedRangeHigh: 1000, rcsRangeLow: 0, rcsRangeHigh: 10000,
    },
    display: { tail: 60, site: 0, aocLow: 0, aocHigh: 360, pitchWaveLevel: 1, typeFiltering: 0 },
  };

  const DEVICES = {
    regions: [{
      id: '{6c01f677-ba8e-439e-943f-73828a504f08}', name: '塔城地区',
      createTime: 1769073137091,
      radars: [
        RADAR_T20,
        {
          id: '{a1f30c7e-2b41-4d9a-9c07-5e6b21d8f034}', name: 'T18-东哨', model: 'BWR-T18',
          sn: 'snT18021', enable: true, source: 'demo',
          azimuth_coverage: 360, detection_range: 12000,
          coord: { lat: 44.1846, lon: 80.5231, azi: 270 },
          nwk: { ip: '192.168.8.101', port: 5001, conv: 0, proto: 'TCP' },
          hardware: {
            freq: 4, cfar: 1, speed: 0, rcs: 0, workingMode: 1,
            scanRangeLow: 0, scanRangeHigh: 360, angleRangeLow: 0, angleRangeHigh: 360,
            heightRangeLow: -500, heightRangeHigh: 6000,
            speedRangeLow: 0, speedRangeHigh: 800, rcsRangeLow: 0, rcsRangeHigh: 10000,
          },
          display: { tail: 40, site: 0, aocLow: 0, aocHigh: 360, pitchWaveLevel: 1, typeFiltering: 0 },
        },
        {
          id: '{c7d92b55-8f10-4a6e-b3f1-2d9a7c40e881}', name: 'G06-西南哨', model: 'BWR-G06',
          sn: 'snG06047', enable: true, source: 'demo',
          azimuth_coverage: 360, detection_range: 6000,
          coord: { lat: 44.1271, lon: 80.3312, azi: 45 },
          nwk: { ip: '192.168.8.102', port: 5001, conv: 0, proto: 'UDP' },
          hardware: {
            freq: 3, cfar: 1, speed: 0, rcs: 0, workingMode: 1,
            scanRangeLow: 0, scanRangeHigh: 360, angleRangeLow: 0, angleRangeHigh: 360,
            heightRangeLow: -300, heightRangeHigh: 4000,
            speedRangeLow: 0, speedRangeHigh: 600, rcsRangeLow: 0, rcsRangeHigh: 10000,
          },
          display: { tail: 40, site: 0, aocLow: 0, aocHigh: 360, pitchWaveLevel: 1, typeFiltering: 0 },
        },
      ],
      cameras: [
        {
          id: '{5e7d1c02-3a48-4b19-8f62-9d0a1e6b3c44}', name: '摄像机#0001', source: 'demo',
          enable: true, regionId: '{6c01f677-ba8e-439e-943f-73828a504f08}',
          radarId: '{4b416062-d978-47df-8d75-34cf84f0d3a1}',
          coord: { lat: 44.15910968, lon: 80.41397825, alt: 12 },
          trackMode: 1, calibrated: true,
          ptz: { pan: 183.1, tilt: 2.4, zoom: 12, focus: 42, iris: 55 },
          fov: { horizontal: 6.2, vertical: 3.5, ccdWidth: 6.4, ccdHeight: 3.6, minFocus: 6 },
          nwk: { ip: '192.168.8.150', port: 8000, proto: 'TCP' },
        },
        {
          id: '{9b3e5f71-6c24-4a08-b7d5-1e8f2a4c6b19}', name: '摄像机#0002', source: 'demo',
          enable: true, regionId: '{6c01f677-ba8e-439e-943f-73828a504f08}',
          radarId: '{a1f30c7e-2b41-4d9a-9c07-5e6b21d8f034}',
          coord: { lat: 44.1846, lon: 80.5231, alt: 10 },
          trackMode: 0, calibrated: false,
          ptz: { pan: 268, tilt: 1.2, zoom: 4, focus: 30, iris: 48 },
          fov: { horizontal: 18.5, vertical: 10.4, ccdWidth: 6.4, ccdHeight: 3.6, minFocus: 6 },
          nwk: { ip: '192.168.8.151', port: 8000, proto: 'TCP' },
        },
      ],
      alarmAreas: [
        {
          id: '{e11c4a90-7d31-4c85-9a2b-6f0e5d7a1b20}', name: '核心保护区', type: 'SHIELD',
          regionId: '{6c01f677-ba8e-439e-943f-73828a504f08}', createTime: 1769073200000,
          enable: true, color: '#ff3b30',
          points: [
            { lat: 44.1745, lon: 80.3980 }, { lat: 44.1745, lon: 80.4300 },
            { lat: 44.1437, lon: 80.4300 }, { lat: 44.1437, lon: 80.3980 },
          ],
        },
        {
          id: '{f42a8b16-9c05-4e7d-8a13-7b3c9d5e0a77}', name: '外围警戒区', type: 'SHIELD',
          regionId: '{6c01f677-ba8e-439e-943f-73828a504f08}', createTime: 1769073300000,
          enable: true, color: '#ffb020',
          points: [
            { lat: 44.2060, lon: 80.3480 }, { lat: 44.2060, lon: 80.4880 },
            { lat: 44.1120, lon: 80.4880 }, { lat: 44.1120, lon: 80.3480 },
          ],
        },
      ],
      spectrums: [{
        id: '{7c2f9d40-5b18-4e63-a0d7-3f1b8c5e29a6}', name: '频谱侦测#1', source: 'demo',
        enable: true, regionId: '{6c01f677-ba8e-439e-943f-73828a504f08}',
        coord: { lat: 44.1520, lon: 80.4260, alt: 8 },
        nwk: { ip: '127.0.0.1', port: 6667 },
        jammer: false, band: [300, 6000], deviceType: 'Drone IFF Base Station',
      }],
    }],
  };

  // 离线演示模式的警区启停状态持久化到 localStorage：
  // 演示数据此前仅存内存，刷新即重置 —— 表现为"刷新后未记录警区启用/停用状态"（2026-09-16 修复）。
  // 在线模式由服务端落盘 config/device_config.json，与此互不影响。
  const AREA_STATE_KEY = 'fdad_offline_area_state';
  function persistAreaState() {
    try {
      const m = {};
      DEVICES.regions.forEach(r => (r.alarmAreas || []).forEach(a => { m[a.id] = (a.enable !== false); }));
      localStorage.setItem(AREA_STATE_KEY, JSON.stringify(m));
    } catch (e) { /* 隐私模式等场景忽略 */ }
  }
  function restoreAreaState() {
    try {
      const raw = localStorage.getItem(AREA_STATE_KEY);
      if (!raw) return;
      const m = JSON.parse(raw) || {};
      DEVICES.regions.forEach(r => (r.alarmAreas || []).forEach(a => {
        if (Object.prototype.hasOwnProperty.call(m, a.id)) a.enable = !!m[a.id];
      }));
    } catch (e) { /* 数据损坏则忽略，用默认演示状态 */ }
  }
  restoreAreaState();

  const SYSTEM = {
    window: { logoWidth: 46, logoHeight: 46, title: '无人机全域反制中枢' },
    map: { database: './map.sqlitedb', type: 'SATELLITE_BING', background: '#070b12', zoomMin: 3, zoomMax: 18 },
    nwk: { tcpAddr: '0.0.0.0', tcpPort: 5001, udpAddr: '0.0.0.0', udpPort: 5002 },
    uvbs: { trackCacheLength: 0, minWindowLength: 5 },
    radarOption: {
      models: ['BWR-G12', 'BWR-G06', 'BWR-G03', 'BWR-G01', 'BWR-S01', 'BWR-A01', 'BWR-FP',
        'BWR-T10', 'BWR-T18', 'BWR-T20', 'BWR-A10', 'BWR-A15', 'BWR-T15SE'],
      modes: [true, true, true, false], trackDuration: 12, trackSelectMode: 1, trackStyle: 0,
      isRelativePos: false,
      freqMaps: [{ model: 'G01', maxfreq: 5 }, { model: 'T20', maxfreq: 7 }],
    },
    cameraOptions: { displayMethod: 0 },
    functionSwitch: {
      alarmArea: true, camera: true, spectrum: true, UVIFF: false,
      dataPlayback: true, debugMode: false, touchScreenMode: false, rcsDisplay: false,
    },
    userData, version: 'v3.0.11',
  };

  // 录制会话清单（依据真实 trackLogT 目录文件）
  const SESSIONS = [
    ['trackLog_20260912_121614', '2026-09-12', 35.6, 241],
    ['trackLog_20260910_172840', '2026-09-10', 10240.4, 70744],
    ['trackLog_20260909_123205', '2026-09-09', 10242.0, 70726],
    ['trackLog_20260909_115052', '2026-09-09', 10240.0, 71158],
    ['trackLog_20260909_112845', '2026-09-09', 10242.0, 71311],
    ['trackLog_20260908_122754', '2026-09-08', 10240.5, 70590],
    ['trackLog_20260905_220100', '2026-09-05', 10241.1, 70929],
    ['trackLog_20260615_112518', '2026-06-15', 7756.6, 54352],
    ['trackLog_20260529_124332', '2026-05-29', 10242.1, 71344],
    ['trackLog_20260526_010429', '2026-05-26', 10242.4, 71373],
    ['trackLog_20260525_214704', '2026-05-25', 10241.0, 71449],
  ].map(([name, date, sizeKB, rows]) => ({
    name, date, sizeKB, rows,
    file: name + '.csv',
    startTs: Date.parse(date.replace(/-/g, '/') + ' 21:47:14') + (rows % 97) * 1000,
    endTs: Date.parse(date.replace(/-/g, '/') + ' 21:47:14') + (rows % 97) * 1000 + rows * 14,
    startTime: date + ' 21:47:14',
    endTime: date + ' 22:04:28',
    duration: Math.round(rows * 0.0145 * 10) / 10,
  }));

  const TOTAL_ROWS = SESSIONS.reduce((s, x) => s + x.rows, 0);

  /* ---------------- 几何 ---------------- */
  function destPoint(lat, lon, bearingDeg, distM) {
    const br = bearingDeg * RAD, p1 = lat * RAD, l1 = lon * RAD, dr = distM / EARTH_R;
    const p2 = Math.asin(Math.sin(p1) * Math.cos(dr) + Math.cos(p1) * Math.sin(dr) * Math.cos(br));
    const l2 = l1 + Math.atan2(Math.sin(br) * Math.sin(dr) * Math.cos(p1),
      Math.cos(dr) - Math.sin(p1) * Math.sin(p2));
    return [p2 / RAD, (l2 / RAD + 540) % 360 - 180];
  }

  function pointInPolygon(lat, lon, poly) {
    const n = poly.length;
    if (n < 3) return false;
    let inside = false, j = n - 1;
    for (let i = 0; i < n; i++) {
      const yi = poly[i].lat, xi = poly[i].lon, yj = poly[j].lat, xj = poly[j].lon;
      if (((yi > lat) !== (yj > lat)) && (lon < (xj - xi) * (lat - yi) / ((yj - yi) || 1e-12) + xi)) inside = !inside;
      j = i;
    }
    return inside;
  }

  /* ---------------- 航迹合成器 ---------------- */
  const TRACKS = new Map();
  let nextId = 500;
  let alarmSeq = 0;
  const ALARMS = [];
  const SPECTRUM = [];
  const EVENTS = [];

  // 类型分布（贴近真实录制 694,728 行统计：无人机≈14%、民航≈7%、鸟≈6%、鸟群≈1%，其余未识别）
  // 补入 人/车/未知 少量样本：保证 8 类目标（含各自图形与标牌）在演示中都能看到
  const TYPE_POOL = [
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,          // 未识别
    3, 3, 3,                                            // 无人机
    6, 6,                                               // 民航
    4, 4,                                               // 鸟
    5,                                                  // 鸟群
    1, 2, 7,                                            // 人 / 车 / 未知
  ];
  function pickType() { return TYPE_POOL[(Math.random() * TYPE_POOL.length) | 0]; }

  // 各类别的典型物理特征（RCS ㎡ / 高度 m / 速度 m/s），与识别库一致
  const TYPE_PHYSICS = {
    0: { rcs: [0.01, 8], h: [20, 900], v: [2, 20] },
    1: { rcs: [0.2, 1.2], h: [0, 4], v: [0.6, 3] },
    2: { rcs: [1, 20], h: [0, 4], v: [3, 30] },
    3: { rcs: [0.01, 1.5], h: [20, 600], v: [3, 20] },
    4: { rcs: [0.003, 0.06], h: [30, 460], v: [5, 20] },
    5: { rcs: [0.05, 2], h: [15, 230], v: [3, 24] },
    6: { rcs: [0.5, 120], h: [15, 2300], v: [3, 26] },
    7: { rcs: [0.01, 5], h: [10, 800], v: [2, 20] },
  };

  function spawnTrack() {
    const id = nextId++;
    const dist = 400 + Math.pow(Math.random(), 0.55) * 19000;
    const azi = Math.random() * 360;
    const typeIdx = pickType();
    const ph = TYPE_PHYSICS[typeIdx] || TYPE_PHYSICS[0];
    const rnd = (r) => r[0] + Math.random() * (r[1] - r[0]);
    const speed = rnd(ph.v);
    const speedDir = Math.random() * 360;
    const t = {
      id, dist, azi, typeIdx,
      speed, speedDir,
      snr: 20 + Math.random() * 55,
      rcs: rnd(ph.rcs),
      height: rnd(ph.h),
      flag: Math.random() < 0.26 ? 1 : 0,
      age: 0,
      life: 60 + Math.random() * 400,
      turn: (Math.random() - 0.5) * 2.2,
      climbing: (Math.random() - 0.5) * 1.6,
    };
    TRACKS.set(id, t);
    return t;
  }

  function stepTrack(t, dt) {
    t.age += dt;
    t.speedDir += t.turn * dt * 3;
    const adv = t.speed * dt * 3.2;
    const [lat, lon] = destPoint(RADAR_T20.coord.lat, RADAR_T20.coord.lon, t.azi, t.dist);
    // 以当前位置反推新位置（保持极坐标一致性）
    const dx = adv * Math.sin(t.speedDir * RAD);
    const dy = adv * Math.cos(t.speedDir * RAD);
    const mPerLat = 111320, mPerLon = 111320 * Math.cos(RADAR_T20.coord.lat * RAD);
    const nlat = lat + dy / mPerLat, nlon = lon + dx / mPerLon;
    const dLat = nlat - RADAR_T20.coord.lat, dLon = nlon - RADAR_T20.coord.lon;
    t.dist = Math.max(80, Math.hypot(dLat * mPerLat, dLon * mPerLon));
    t.azi = (Math.atan2(dLon * mPerLon, dLat * mPerLat) / RAD + 360) % 360;
    t.snr = Math.max(12, Math.min(78, t.snr + (Math.random() - 0.5) * 4));
    if (t.age > t.life || t.dist > 26000) return false;
    return true;
  }

  function buildTrack(t) {
    const [lat, lon] = destPoint(RADAR_T20.coord.lat, RADAR_T20.coord.lon, t.azi, t.dist);
    if (t.height == null) t.height = (Math.random() - 0.15) * 420;
    const height = t.height;
    return {
      id: t.id,
      azimuth: Number(t.azi.toFixed(3)),
      pitch: Number((Math.atan2(height, Math.max(1, t.dist)) / RAD).toFixed(4)),
      distance: Number(t.dist.toFixed(2)),
      height: Number(height.toFixed(2)),
      speed: Number(t.speed.toFixed(3)),
      speedDir: Number((((t.speedDir % 360) + 360) % 360).toFixed(2)),
      snr: Number(t.snr.toFixed(2)),
      rcs: Number(t.rcs.toFixed(3)),
      typeIdx: t.typeIdx,
      type: TARGET_TYPES[t.typeIdx],
      ri: t.flag ? null : 16000 + ((Math.random() * 6000) | 0),
      di: t.flag ? null : 10 + ((Math.random() * 120) | 0),
      beam: t.flag ? null : 10 + ((Math.random() * 5) | 0),
      flag: t.flag,
      lon: Number(lon.toFixed(6)),
      lat: Number(lat.toFixed(6)),
      radarId: RADAR_T20.id,
      radarName: RADAR_T20.name,
    };
  }

  function evaluateAlarm(track) {
    const areas = DEVICES.regions.flatMap(r => (r.alarmAreas || []).filter(a => a.enable));
    let hit = null;
    for (const a of areas) {
      if (pointInPolygon(track.lat, track.lon, a.points || [])) {
        hit = a;
        if (a.name.indexOf('核心') >= 0) break;
      }
    }
    // 威胁权重与 datastore.TYPE_THREAT_WEIGHT 一致（无人机最高，民航次之）
    const typeW = { 3: 3, 6: 2.2, 5: 2, 4: 1.4, 2: 1.2, 1: 1, 0: 0.8, 7: 0.8 }[track.typeIdx] || 0.8;
    const distW = Math.max(0, 1 - Math.min(track.distance, 20000) / 20000);
    const spdW = Math.min(track.speed, 40) / 40;
    let score = typeW * 2 + distW * 2 + spdW;
    if (hit) score += 2;
    const level = score >= 6 ? 4 : score >= 4.6 ? 3 : score >= 3.2 ? 2 : score >= 1.8 ? 1 : 0;
    // 仅"无人机"或闯入警区的目标才报警（民航只提示、不告警）
    if (!hit && track.typeIdx !== 3) return null;
    if (track.typeIdx === 6 && !hit) return null;
    if (level < 1) return null;
    return { area: hit, level };
  }

  function pushAlarm(track, ev, ts) {
    for (const a of ALARMS) {
      if (a.trackId === track.id && ts - a.endTs <= 8000) {
        a.endTs = ts;
        a.lastDistance = track.distance; a.lastAzimuth = track.azimuth;
        a.lastHeight = track.height; a.lastSpeed = track.speed;
        a.lon = track.lon; a.lat = track.lat;
        if (ev.level > a.level) { a.level = ev.level; a.levelName = THREAT_LEVELS[ev.level]; }
        return a;
      }
    }
    alarmSeq += 1;
    const a = {
      alarmId: alarmSeq, trackId: track.id, startTs: ts, endTs: ts,
      radarId: track.radarId, radarName: track.radarName,
      regionId: DEVICES.regions[0].id, regionName: DEVICES.regions[0].name,
      areaId: ev.area ? ev.area.id : null, areaName: ev.area ? ev.area.name : '-',
      typeIdx: track.typeIdx, type: track.type,
      level: ev.level, levelName: THREAT_LEVELS[ev.level],
      distance: track.distance, azimuth: track.azimuth, pitch: track.pitch,
      height: track.height, speed: track.speed, speedDir: track.speedDir,
      snr: track.snr, rcs: track.rcs, lon: track.lon, lat: track.lat,
      lastDistance: track.distance, lastAzimuth: track.azimuth,
      lastHeight: track.height, lastSpeed: track.speed,
    };
    ALARMS.unshift(a);
    if (ALARMS.length > 1200) ALARMS.pop();
    return a;
  }

  /* ---------------- 帧生成 ---------------- */
  let frameNum = 0;
  let playing = true;
  let speedMul = 1;
  let cursor = 0;
  let curSession = 'trackLog_20260525_214704';
  let lastTick = 0;
  let listeners = [];
  let timer = null;

  const DRONE_NAMES = ['DJI Mavic 3', 'DJI Phantom 4', 'DJI Air 2S', 'Autel EVO II', 'FPV 5.8G 自制机', '未知机型'];

  function tick() {
    const now = Date.now();
    const dt = lastTick ? Math.min(0.6, (now - lastTick) / 1000) : 0.1;
    lastTick = now;
    if (!playing) return;

    frameNum += 1;
    // 待机（主雷达 WORKING_MODE 0x401=0）：实体雷达停止工作、设备不发送，
    // 平台不接收任何目标信息 → 帧内无航迹/无告警（2026-09-16 需求）；
    // 重新开机后恢复目标模拟。
    const rdPri = DEVICES.regions[0].radars.find(r => r && r.source === 'config') || DEVICES.regions[0].radars[0];
    const standby = !!(rdPri && rdPri.hardware && Number(rdPri.hardware.workingMode) === 0);
    let tracks = [];
    const alarms = [];
    if (!standby) {
      // 维持 30~90 批目标，模拟真实密度
      const want = 34 + ((Math.sin(frameNum / 40) + 1) / 2) * 52;
      const alive = [...TRACKS.values()].filter(t => {
        if (!stepTrack(t, dt * speedMul)) { TRACKS.delete(t.id); return false; }
        return true;
      });
      while (alive.length < want) alive.push(spawnTrack());

      tracks = alive.map(buildTrack);
      for (const tr of tracks) {
        const ev = evaluateAlarm(tr);
        if (ev) alarms.push(pushAlarm(tr, ev, now));
      }
    }

    // 频谱侦测（约 5% 帧产生新目标）
    const spectrum = [];
    if (Math.random() < 0.06) {
      const s = {
        spectrumId: DEVICES.regions[0].spectrums[0].id,
        spectrumName: DEVICES.regions[0].spectrums[0].name,
        droneId: 'DR' + String((Math.random() * 99999) | 0).padStart(5, '0'),
        droneType: DRONE_NAMES[(Math.random() * DRONE_NAMES.length) | 0],
        frequence: [2400, 2450, 5800, 5825, 900, 433][(Math.random() * 6) | 0],
        azimuth: Number((Math.random() * 360).toFixed(1)),
        startTs: now, endTs: now, targetType: '无人机',
        rssi: Number((-95 + Math.random() * 50).toFixed(1)),
      };
      SPECTRUM.unshift(s);
      if (SPECTRUM.length > 400) SPECTRUM.pop();
      spectrum.push(s);
    }

    cursor += tracks.length;
    if (cursor > TOTAL_ROWS) { cursor = 0; }

    // 设备在线状态
    DEVICES.regions[0].radars.forEach(r => { r.online = true; r.frameNum = frameNum; r.trackCount = tracks.length; });
    DEVICES.regions[0].cameras.forEach(c => { c.online = true; });
    DEVICES.regions[0].spectrums.forEach(s => { s.online = true; s.detected = SPECTRUM.length; });

    const frame = {
      type: 'frame', ts: now, frameNum, realFrameNum: frameNum,
      session: curSession, radarId: RADAR_T20.id, radarName: RADAR_T20.name,
      tracks, alarms, spectrum, cursor, total: TOTAL_ROWS,
    };
    listeners.forEach(cb => { try { cb(frame); } catch (e) { /* ignore */ } });
  }

  /* ---------------- 统计 ---------------- */
  function stats() {
    const radars = DEVICES.regions.flatMap(r => r.radars);
    const cams = DEVICES.regions.flatMap(r => r.cameras);
    return {
      radarTotal: radars.length,
      radarOnline: radars.filter(r => r.online).length,
      cameraTotal: cams.length,
      cameraOnline: cams.filter(c => c.online).length,
      cameraRecording: cams.filter(c => c.recording).length,
      alarmCount: ALARMS.length,
      sessionCount: SESSIONS.length,
      totalTrackRows: TOTAL_ROWS,
    };
  }

  function devicesPayload() {
    return JSON.parse(JSON.stringify({
      ok: true,
      regions: DEVICES.regions.map(r => ({
        ...r,
        cameras: r.cameras.map(c => ({
          ...c,
          online: !!c.online, recording: !!c.recording, tracking: c.tracking || null,
        })),
        spectrums: r.spectrums.map(s => ({
          ...s, online: !!s.online, jamming: !!s.jamming, detected: SPECTRUM.length,
        })),
      })),
      system: SYSTEM,
    }));
  }

  function engineStatus() {
    return {
      playing, speed: speedMul, loop: true, session: curSession,
      cursor, frameNum, total: TOTAL_ROWS,
      progress: Number(((cursor / TOTAL_ROWS) * 100).toFixed(2)),
    };
  }

  function logEvent(level, module, message) {
    EVENTS.unshift({
      ts: Date.now(),
      time: new Date().toLocaleString('zh-CN', { hour12: false }),
      level, module, message,
    });
    if (EVENTS.length > 400) EVENTS.pop();
  }

  /* ---------------- 用户与权限（离线演示） ---------------- */
  const USERS_KEY = 'fdad_offline_users';
  const PWD_KEY = 'fdad_offline_pwd';          // 离线改密覆盖（key=用户名）
  function USERS_LOCAL(v) {
    if (v !== undefined) { try { localStorage.setItem(USERS_KEY, JSON.stringify(v)); } catch (e) { /* 忽略 */ } }
    try { const s = localStorage.getItem(USERS_KEY); if (s) return JSON.parse(s); } catch (e2) { /* 忽略 */ }
    return [{ name: 'admin', realName: '系统管理员', role: 'admin', perms: ['*'],
              phone: '', unit: '', dept: '', title: '', avatar: '' }];
  }
  function USER_FIND(name) {
    const list = USERS_LOCAL();
    for (let i = 0; i < list.length; i++) if (list[i].name === name) return list[i];
    return null;
  }
  const PROFILE_FIELDS = ['realName', 'phone', 'unit', 'dept', 'title', 'avatar'];
  const USER_MODULES = [
    { key: 'targetInfo', name: '目标信息' }, { key: 'alarmInfo', name: '报警信息' },
    { key: 'radars', name: '雷达列表' }, { key: 'cameras', name: '光电列表' },
    { key: 'alarmArea', name: '警区管理' }, { key: 'deviceMgr', name: '设备管理' },
    { key: 'spectrum', name: '侦测反制' }, { key: 'playback', name: '数据回放' },
    { key: 'config', name: '系统设置' }, { key: 'users', name: '用户与权限' },
  ];
  const USER_ROLES = { admin: '管理员', operator: '操作员', viewer: '查看' };
  const USER_ROLE_DEFAULT = {
    admin: ['*'],
    operator: ['targetInfo', 'alarmInfo', 'radars', 'cameras', 'alarmArea', 'deviceMgr', 'spectrum', 'playback'],
    viewer: ['targetInfo', 'alarmInfo'],
  };
  function usersPayload() {
    return { ok: true, users: USERS_LOCAL(), modules: USER_MODULES,
             roles: USER_ROLES, roleDefaultPerms: USER_ROLE_DEFAULT };
  }

  /* ---------------- 雷达链路（T 系列协议参数 · 离线演示） ---------------- */
  function radarLinkPayload() {
    const radars = DEVICES.regions.flatMap(r => r.radars || []).map(rd => ({
      id: rd.id, name: rd.name, proto: (rd.nwk && rd.nwk.proto) || 'TCP',
      target: ((rd.nwk && rd.nwk.ip) || '192.168.8.100') + ':' + ((rd.nwk && rd.nwk.port) || 5001),
      mode: '-', online: false, rxBytes: 0, frames: 0, lastPacketAgo: null, lastErr: '',
      loggedIn: false, rxFrameId: null, lastTargets: null, crcErr: 0, protoFrames: 0,
      protocol: {
        role: '上位机=客户端 · 雷达=服务端',
        frameHead: '0x55AA55AA',
        crc: 'CRC16-MODBUS',
        heartbeat: '10秒',
      },
    }));
    return { ok: true, link: { listen: { tcp: 5001, udp: 5002 }, radars, onlineCount: 0 } };
  }

  /* ---------------- 请求路由（与 server.py 对齐） ---------------- */
  function handle(path, body) {
    const [p, qs] = path.split('?');
    const q = {};
    (qs || '').split('&').filter(Boolean).forEach(kv => {
      const [k, v] = kv.split('=');
      q[decodeURIComponent(k)] = decodeURIComponent(v || '');
    });

    if (p === '/api/health') return { ok: true, ts: Date.now(), offline: true };

    // 离线演示模式同样支持"刷新后免登录"：本地 token 为 'offline' 即视为有效会话
    if (p === '/api/session/check') {
      const tk = (body && body.token) || '';
      if (tk === 'offline') {
        return { ok: true, user: (userData && userData.username) || 'admin', offline: true };
      }
      return { ok: false, error: '离线演示会话已失效，请重新登录' };
    }

    if (p === '/api/login') {
      const u = (body && body.username || '').trim();
      const pw = body && body.password || '';
      if (!u) return { ok: false, error: '用户名为空！' };
      if (!pw) return { ok: false, error: '密码为空！' };
      if (u !== userData.username) return { ok: false, error: '用户名不存在！' };
      // 离线改密覆盖优先（登录用户点击本人卡片 → 修改密码后生效）
      let effPwd = userData.password;
      try {
        const ov = JSON.parse(localStorage.getItem(PWD_KEY) || '{}');
        if (ov && ov[u]) effPwd = ov[u];
      } catch (e) { /* 忽略 */ }
      if (pw !== effPwd) return { ok: false, error: '密码错误！' };
      return { ok: true, token: 'offline', user: u, version: SYSTEM.version, system: SYSTEM };
    }

    if (p === '/api/system/config') return { ok: true, system: SYSTEM, targetTypes: TARGET_TYPES, threatLevels: THREAT_LEVELS };
    if (p === '/api/devices') return devicesPayload();
    if (p === '/api/stats') return { ok: true, stats: stats(), engine: engineStatus() };
    if (p === '/api/radarlink') return radarLinkPayload();
    if (p === '/api/tracks/latest') return { ok: true, frame: null };
    if (p === '/api/events') return { ok: true, events: EVENTS };

    if (p === '/api/alarms') {
      let out = ALARMS.slice();
      if (q.type) out = out.filter(a => a.type === q.type);
      if (q.level) out = out.filter(a => a.level >= Number(q.level));
      if (q.trackId) out = out.filter(a => String(a.trackId) === q.trackId);
      if (q.areaId) out = out.filter(a => a.areaId === q.areaId);
      const lim = Number(q.limit || 200);
      return { ok: true, alarms: out.slice(0, lim), total: ALARMS.length };
    }

    if (p === '/api/spectrum') return { ok: true, targets: SPECTRUM.slice(0, 300), total: SPECTRUM.length };
    if (p === '/api/playback/sessions') return { ok: true, sessions: SESSIONS, engine: engineStatus() };
    if (p === '/api/playback/data') return { ok: true, points: synthHistory(q), session: SESSIONS.find(s => s.name === q.session) || SESSIONS[0], scanned: 0 };
    if (p === '/api/logs') return { ok: true, logs: [] };
    if (p === '/api/logs/content') return { ok: false, error: '离线模式无日志文件' };

    // ---- 地图底图：离线演示模式不联网，仅提供内置矢量底图 ----
    if (p === '/api/map/config') return { ok: true, map: MAP_CONFIG() };

    // ---- 目标识别数据库 ----
    if (p === '/api/recognition/db') return { ok: true, db: RECOGNITION_DB };
    if (p === '/api/recognition/stats') return { ok: true, stats: recognitionStats() };

    // ---- 授权：离线模式为内置试用态 ----
    if (p === '/api/license/status') return { ok: true, license: LICENSE_STATE() };
    if (p === '/api/license/machine') return { ok: true, machineCode: OFFLINE_MACHINE, fingerprint: { note: '离线演示模式' } };

    return { ok: false, error: 'offline: unknown api ' + p };
  }

  /* ---------------- 地图 / 识别库 / 授权（离线演示） ---------------- */
  const OFFLINE_MACHINE = 'DEMO-OFFL-INE0-WEB1';

  function MAP_CONFIG() {
    return {
      sources: [
        { id: 'SATELLITE', name: '卫星影像（Esri）', short: '卫星', kind: 'raster', online: true, overlay: false, minZoom: 3, maxZoom: 19, attribution: 'Esri', note: '离线演示模式不可用，将回退矢量底图。' },
        { id: 'HYBRID', name: '卫星 + 地名标注', short: '混合', kind: 'raster', online: true, overlay: true, minZoom: 3, maxZoom: 19, attribution: 'Esri', note: '' },
        { id: 'STREET', name: '街道图（OSM）', short: '街道', kind: 'raster', online: true, overlay: false, minZoom: 3, maxZoom: 19, attribution: 'OSM', note: '' },
        { id: 'SCHEMA', name: '矢量示意底图（内置离线）', short: '示意', kind: 'vector', online: false, overlay: false, minZoom: 1, maxZoom: 19, attribution: '内置', note: '完全离线可用。' },
        { id: 'OFFLINE', name: '本地离线瓦片（MBTiles）', short: '离线', kind: 'raster', online: false, overlay: false, minZoom: 1, maxZoom: 19, attribution: '本地', tiles: false, note: '离线演示模式无本地瓦片库；部署后端后将 map/*.mbtiles 放入程序目录即可加载。' },
      ],
      default: 'SCHEMA',
      extent: { lat1: 44.230173892894435, lat2: 44.116782527823266, lon1: 80.17007905809479, lon2: 80.30430402451235 },
      tileSize: 256,
      tileUrl: '/api/map/tile?src={src}&z={z}&x={x}&y={y}',
      localTileDbs: [],
      cache: { tiles: 0, sizeKB: 0, dir: '.cache/tiles' },
      net: { online: false, fails: 0 },
      offline: true,
    };
  }

  function LICENSE_STATE() {
    return {
      state: 'trial', licensed: false, inTrial: true, trialDays: 30,
      trialLeft: 30, edition: 0, editionName: '演示版',
      machineCode: OFFLINE_MACHINE, expire: null, expireText: '永久',
      daysLeft: null, perpetual: false,
      note: '离线演示模式：授权校验需启动后端服务。',
    };
  }

  function recognitionStats() {
    const byType = {};
    let total = 0, auto = 0, radar = 0, none = 0;
    for (const t of TRACKS.values()) {
      if (!t) continue;
      total++;
      byType[t.type] = (byType[t.type] || 0) + 1;
      const s = t.recognition && t.recognition.source;
      if (s === 'auto') auto++;
      else if (s === 'radar') radar++;
      else none++;
    }
    return { total, byType, source: { auto, radar, none }, dbVersion: (RECOGNITION_DB.version || '-') };
  }

  const RECOGNITION_DB = {
    version: '1.2.0', updated: '2026-09-15',
    _note: '离线演示模式内置摘要；完整识别库由后端 /api/recognition/db 提供。',
    categories: {
      0: { name: '未识别', en: 'UnDetected', threat: 1, color: '#5d7a9e' },
      1: { name: '人', en: 'Pedestrians', threat: 1, ground: true, color: '#c9a227' },
      2: { name: '车', en: 'Vehicles', threat: 1, ground: true, color: '#a8763e' },
      3: { name: '无人机', en: 'Drones', threat: 3, color: '#ff4257' },
      4: { name: '鸟', en: 'Birds', threat: 1, color: '#2ee6a8' },
      5: { name: '鸟群', en: 'MultiBirds', threat: 2, color: '#39a0ed' },
      6: { name: '民航', en: 'Airplane', threat: 2, color: '#ffb454' },
      7: { name: '未知', en: 'Unknown', threat: 1, color: '#8fa3cc' },
    },
  };

  /** 生成历史查询数据（用于警区查询/历史轨迹查询） */
  function synthHistory(q) {
    const n = Math.min(Number(q.limit || 800), 4000);
    const start = Number(q.startTs || Date.now() - 900000);
    const out = [];
    const bases = [...TRACKS.values()].slice(0, 40);
    for (let i = 0; i < n; i++) {
      const t = (bases[i % Math.max(1, bases.length)] || { azi: Math.random() * 360, dist: 3000, speed: 10, typeIdx: 0, snr: 30, rcs: 1, flag: 0, height: 120 });
      const dist = Math.max(150, t.dist + (Math.random() - 0.5) * 1500);
      const azi = (t.azi + (Math.random() - 0.5) * 8 + 360) % 360;
      const [lat, lon] = destPoint(RADAR_T20.coord.lat, RADAR_T20.coord.lon, azi, dist);
      out.push({
        ts: start + i * 120,
        trackId: t.id || (100 + i % 30),
        azimuth: Number(azi.toFixed(3)),
        pitch: Number((Math.atan2(t.height || 120, dist) / RAD).toFixed(4)),
        distance: Number(dist.toFixed(2)),
        height: Number((t.height || 120).toFixed(2)),
        speed: Number((t.speed || 10).toFixed(3)),
        speedDir: Number((t.speedDir || 90).toFixed(2)),
        snr: Number((t.snr || 30).toFixed(2)),
        rcs: Number((t.rcs || 1).toFixed(3)),
        type: TARGET_TYPES[t.typeIdx || 0],
        ri: t.flag ? null : 18000, di: t.flag ? null : 60, beam: t.flag ? null : 12,
        lon: Number(lon.toFixed(6)), lat: Number(lat.toFixed(6)),
      });
    }
    return out;
  }

  function handlePost(path, body) {
    const p = path.split('?')[0];

    if (p === '/api/devices/mutate') {
      const { op, kind, regionId, itemId, item, name } = body || {};
      const reg = DEVICES.regions.find(r => r.id === regionId) || DEVICES.regions[0];
      if (kind === 'region') {
        if (op === 'add') {
          if (!name) return { ok: false, error: '区域未设置，请选择区域后重试！' };
          if (DEVICES.regions.some(r => r.name === name)) return { ok: false, error: '名称重复，请修改名称后重试！' };
          DEVICES.regions.push({ name, id: '{' + uid() + '}', createTime: Date.now(), radars: [], alarmAreas: [], cameras: [], spectrums: [] });
        } else if (op === 'delete') {
          const i = DEVICES.regions.indexOf(reg);
          if (i >= 0) DEVICES.regions.splice(i, 1);
        } else if (op === 'update' && name) reg.name = name;
        persistDevices();
        return devicesPayload();
      }
      const KEY = { radar: 'radars', camera: 'cameras', alarmArea: 'alarmAreas', spectrum: 'spectrums' }[kind];
      const coll = reg[KEY];
      const label = { radar: '雷达名称', camera: '光电名称', alarmArea: '警区名称', spectrum: '侦测名称' }[kind] || '名称';
      if (op === 'add') {
        if (!item || !item.name) return { ok: false, error: label + '未设置！' };
        if (coll.some(x => x.name === item.name)) return { ok: false, error: label + '重复，请修改名称后重试！' };
        item.id = '{' + uid() + '}';
        item.regionId = reg.id;
        item.source = 'user';
        coll.push(item);
      } else if (op === 'delete') {
        const i = coll.findIndex(x => x.id === itemId);
        if (i >= 0) coll.splice(i, 1);
      } else if (op === 'update') {
        const it = coll.find(x => x.id === itemId);
        if (!it) return { ok: false, error: '设备不存在' };
        deepMerge(it, item || {});
      } else {
        return { ok: false, error: '未知操作: ' + op };
      }
      persistDevices();                 // 持久化：刷新/重启后仍保留用户修改
      persistAreaState();
      return devicesPayload();
    }

    if (p === '/api/system/config') {
      Object.keys(body || {}).forEach(k => {
        if (SYSTEM[k] && typeof SYSTEM[k] === 'object') Object.assign(SYSTEM[k], body[k]);
      });
      try { localStorage.setItem(SYS_KEY, JSON.stringify(SYSTEM)); } catch (e) { /* 忽略 */ }
      return { ok: true, system: SYSTEM };
    }

    // ---- 授权：离线演示模式无法真正校验注册码 ----
    if (p === '/api/license/activate') {
      const code = ((body || {}).code || '').trim();
      if (!code) return { ok: false, error: '请输入注册码！' };
      return { ok: false, error: '离线演示模式不校验注册码，请启动后端服务后再注册。' };
    }
    if (p === '/api/license/deactivate') {
      return { ok: false, error: '离线演示模式无需取消授权。' };
    }
    if (p === '/api/system/shutdown') {
      return { ok: false, error: '离线演示模式没有后端进程可停止。' };
    }

    if (p === '/api/playback/control') {
      const a = body.action;
      if (a === 'play') playing = true;
      else if (a === 'pause') playing = false;
      else if (a === 'reset') { cursor = 0; frameNum = 0; TRACKS.clear(); }
      else if (a === 'select') { curSession = body.name || curSession; cursor = 0; frameNum = 0; TRACKS.clear(); }
      if (body.speed) speedMul = Math.max(0.1, Math.min(64, Number(body.speed)));
      return { ok: true, engine: engineStatus() };
    }

    if (p === '/api/camera/ptz') {
      const cam = DEVICES.regions.flatMap(r => r.cameras).find(c => c.id === body.cameraId);
      if (cam) ['pan', 'tilt', 'zoom', 'focus', 'iris'].forEach(k => {
        if (body[k] != null) cam.ptz[k] = Number(body[k]);
      });
      return { ok: true, ptz: cam ? cam.ptz : {} };
    }
    if (p === '/api/camera/track') {
      const cam = DEVICES.regions.flatMap(r => r.cameras).find(c => c.id === body.cameraId);
      if (cam) cam.tracking = body.trackId || null;
      return { ok: true, tracking: cam ? cam.tracking : null };
    }
    if (p === '/api/camera/calibrate') {
      const cam = DEVICES.regions.flatMap(r => r.cameras).find(c => c.id === body.cameraId);
      if (cam) cam.calibrated = !!body.value;
      return { ok: true, calibrated: cam ? cam.calibrated : false };
    }
    if (p === '/api/camera/record') {
      const cam = DEVICES.regions.flatMap(r => r.cameras).find(c => c.id === body.cameraId);
      if (cam) cam.recording = !!body.value;
      return { ok: true, recording: cam ? cam.recording : false };
    }
    if (p === '/api/spectrum/jam') {
      const sp = DEVICES.regions.flatMap(r => r.spectrums).find(s => s.id === body.spectrumId);
      if (sp) sp.jamming = !!body.value;
      return { ok: true, jamming: sp ? sp.jamming : false };
    }
    if (p === '/api/alarms/clear') {
      const n = ALARMS.length;
      ALARMS.length = 0;
      return { ok: true, cleared: n };
    }
    if (p === '/api/radar/command') {
      // 离线演示：仅应答，不实际下发（真实下发由在线模式 TCP 完成）；
      // 但工作状态（WORKING_MODE 0x401 / scanRate）必须随设备拓扑一起落盘，
      // 否则刷新页面后 loadPersistedDevices() 用旧快照覆盖 → 待机被还原成启动
      // （2026-09-16 修复：对齐在线模式 server 端 sync_radar_working_mode 持久化）。
      const rd = DEVICES.regions.flatMap(r => r.radars || []).find(x => x.id === body.radarId);
      if (!rd) return { ok: false, error: '雷达不存在' };
      const v = body.value || '2';
      const hw = rd.hardware || (rd.hardware = {});
      if (body.action === 'start') {
        hw.workingMode = 1;                                   // 1=周扫
        hw.scanRate = Number(String(v).replace(/s$/i, '')) || hw.scanRate || 2;
      } else if (body.action === 'stop') {
        hw.workingMode = 0;                                   // 0=待机
      }
      if (body.action === 'start' || body.action === 'stop') persistDevices();
      const act = body.action === 'start' ? `启动周扫 ${/^\d+$/.test(v) ? v + 's' : v}` :
                  body.action === 'stop' ? '停止扫描（待机）' : `读取寄存器 ${body.value || ''}`;
      return { ok: true, message: `离线演示 · 已模拟下发：${act}（T 系列协议 SETREG 0x00000401）` };
    }

    // ---- 用户管理（离线演示：本地模拟，localStorage 持久化） ----
    if (p === '/api/users/list') return usersPayload();    if (p === '/api/users/save') {
      const u = body.user || {};
      if (!u.name) return { ok: false, error: '用户名不能为空' };
      const store = USERS_LOCAL();
      let it = store.find(x => x.name === u.name);
      if (!it) { it = { name: u.name, role: 'operator', perms: [] }; store.push(it); }
      it.role = u.role || it.role;
      it.perms = u.perms || it.perms;
      PROFILE_FIELDS.forEach(f => { if (f in u) it[f] = u[f] || ''; });
      USERS_LOCAL(store);
      return { ok: true, ...usersPayload() };
    }
    if (p === '/api/users/delete') {
      const store = USERS_LOCAL().filter(x => x.name !== body.name);
      if (body.name === 'admin') return { ok: false, error: '内置管理员不可删除' };
      USERS_LOCAL(store);
      return { ok: true, ...usersPayload() };
    }

    // ---- 登录用户自助：个人资料查询 / 修改（与 server.py 对齐） ----
    if (p === '/api/user/profile') {
      const me = (body && body.token === 'offline')
        ? ((userData && userData.username) || 'admin') : '';
      if (!me) return { ok: false, error: '离线演示会话已失效，请重新登录' };
      let it = USER_FIND(me);
      if (!it) { it = { name: me, realName: me, role: 'admin', perms: ['*'] }; const st = USERS_LOCAL(); st.push(it); USERS_LOCAL(st); }
      if (body.profile) {
        const pf = body.profile || {};
        if (pf.avatar && pf.avatar.length > 16384) return { ok: false, error: '头像数据过大，请更换图片' };
        const st = USERS_LOCAL();
        const tgt = st.find(x => x.name === me) || it;
        PROFILE_FIELDS.forEach(f => { if (f in pf) tgt[f] = pf[f] || ''; });
        USERS_LOCAL(st);
        return { ok: true, user: tgt };
      }
      return { ok: true, user: it };
    }

    // ---- 登录用户自助：修改密码（与 server.py 对齐） ----
    if (p === '/api/account/password') {
      const me = (body && body.token === 'offline')
        ? ((userData && userData.username) || 'admin') : '';
      if (!me) return { ok: false, error: '离线演示会话已失效，请重新登录' };
      let effPwd = userData.password;
      try {
        const ov = JSON.parse(localStorage.getItem(PWD_KEY) || '{}');
        if (ov && ov[me]) effPwd = ov[me];
      } catch (e) { /* 忽略 */ }
      if ((body.oldPassword || '') !== effPwd) return { ok: false, error: '旧密码错误' };
      const np = body.newPassword || '';
      if (np.length < 6) return { ok: false, error: '新密码长度至少 6 位' };
      let ov2 = {};
      try { ov2 = JSON.parse(localStorage.getItem(PWD_KEY) || '{}'); } catch (e2) { /* 忽略 */ }
      ov2[me] = np;
      localStorage.setItem(PWD_KEY, JSON.stringify(ov2));
      return { ok: true };
    }

    if (p === '/api/ping') return { ok: true, ts: Date.now() };

    // 未在此列出的路由（如 /api/login、/api/devices 等）回落到通用路由，
    // 避免「首个 POST 请求即触发降级」时误报 unknown api。
    const shared = handle(path, body);
    if (shared && shared.ok !== false) return shared;

    return { ok: false, error: 'offline: unknown api ' + p };
  }

  function uid() {
    return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, c => {
      const r = Math.random() * 16 | 0;
      return (c === 'x' ? r : (r & 0x3 | 0x8)).toString(16);
    });
  }

  function deepMerge(dst, src) {
    Object.keys(src).forEach(k => {
      if (src[k] && typeof src[k] === 'object' && !Array.isArray(src[k]) && dst[k] && typeof dst[k] === 'object') {
        deepMerge(dst[k], src[k]);
      } else dst[k] = src[k];
    });
  }

  /* ---------------- 对外接口 ---------------- */
  // 启动恢复：把上次会话保存的设备拓扑 / 系统设置读回内存（重启不重置）
  loadPersistedDevices();
  migrateLegacyScanRate();      // 读回后先订正历史脏值（旧版档位码误写）
  loadPersistedSystem();

  const OFFLINE = {
    TARGET_TYPES, THREAT_LEVELS, SESSIONS, SYSTEM, userData,
    stats, devicesPayload, engineStatus,
    handle, handlePost,
    isOffline: true,

    /** 启动本地模拟流，返回一个与 EventSource 兼容的句柄 */
    stream(handlers) {
      logEvent('WARN', '系统', '未检测到后端服务，已切换至离线演示数据源');
      if (handlers.onOpen) handlers.onOpen();
      setTimeout(() => {
        if (handlers.onHello) {
          handlers.onHello({ type: 'hello', engine: engineStatus(), stats: stats(), frame: null });
        }
      }, 80);
      if (listeners.indexOf(handlers.onFrame) < 0) listeners.push(handlers.onFrame);
      if (!timer) {
        lastTick = 0;
        timer = setInterval(tick, 120);
      }
      return {
        close() {
          const i = listeners.indexOf(handlers.onFrame);
          if (i >= 0) listeners.splice(i, 1);
        },
      };
    },
  };

  global.OFFLINE = OFFLINE;
})(window);
