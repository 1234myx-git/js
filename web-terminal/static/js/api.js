/* ==========================================================================
   API 通信层
   --------------------------------------------------------------------------
   · REST  —— 设备拓扑 / 报警查询 / 频谱 / 回放控制 / 系统设置
   · SSE   —— /api/stream 实时推流，等价于原程序 PrjTcpClient 的 TCP 收包通道
   ========================================================================== */
(function (global) {
  'use strict';

  const BASE = '';

  /** 离线降级状态（未部署 server.py 时自动启用） */
  const MODE = { offline: false };
  let offlineNotified = false;

  function fallbackToOffline() {
    if (MODE.offline) return;
    MODE.offline = true;
    if (!offlineNotified && global.OFFLINE) {
      offlineNotified = true;
      window.dispatchEvent(new CustomEvent('fdad-offline'));
    }
  }

  function isConnError(e) {
    return !e || e.name === 'TypeError' || /Failed to fetch|NetworkError|Load failed/i.test(e.message || '');
  }

  async function req(path, opts) {
    if (MODE.offline) {
      const body = opts && opts.body ? safeParse(opts.body) : null;
      const method = (opts && opts.method) || 'GET';
      return method === 'POST'
        ? global.OFFLINE.handlePost(path, body)
        : global.OFFLINE.handle(path, body);
    }
    let res;
    try {
      res = await fetch(BASE + path, Object.assign({
        headers: { 'Content-Type': 'application/json' },
      }, opts || {}));
    } catch (e) {
      // 后端未启动 / 不可达 → 切换离线数据源
      if (isConnError(e) && global.OFFLINE) {
        fallbackToOffline();
        const method = (opts && opts.method) || 'GET';
        const body = opts && opts.body ? safeParse(opts.body) : null;
        return method === 'POST'
          ? global.OFFLINE.handlePost(path, body)
          : global.OFFLINE.handle(path, body);
      }
      throw e;
    }
    if (!res.ok) {
      let msg = res.status + ' ' + res.statusText;
      try { const j = await res.json(); if (j && j.error) msg = j.error; } catch (e) { /* ignore */ }
      throw new Error(msg);
    }
    const ct = res.headers.get('Content-Type') || '';
    if (ct.indexOf('application/json') >= 0) return res.json();
    return res.text();
  }

  function safeParse(s) {
    try { return JSON.parse(s); } catch (e) { return null; }
  }

  const API = {
    get: (p) => req(p),
    post: (p, body) => req(p, { method: 'POST', body: JSON.stringify(body || {}) }),

    // ---- 认证 ----
    login: (username, password) => API.post('/api/login', { username, password }),
    sessionCheck: (token) => API.post('/api/session/check', { token }),

    // ---- 系统 ----
    systemConfig: () => API.get('/api/system/config'),
    saveSystemConfig: (patch) => API.post('/api/system/config', patch),
    stats: () => API.get('/api/stats'),
    events: () => API.get('/api/events'),
    health: () => API.get('/api/health'),
    shutdown: () => API.post('/api/system/shutdown', {}),

    // ---- 地图底图 ----
    mapConfig: () => API.get('/api/map/config'),

    // ---- 目标识别数据库 ----
    recognitionDb: () => API.get('/api/recognition/db'),
    recognitionStats: () => API.get('/api/recognition/stats'),

    // ---- 授权 / 注册码 ----
    licenseStatus: () => API.get('/api/license/status'),
    licenseMachine: () => API.get('/api/license/machine'),
    licenseActivate: (code) => API.post('/api/license/activate', { code }),
    licenseDeactivate: () => API.post('/api/license/deactivate', {}),

    // ---- 设备 ----
    devices: () => API.get('/api/devices'),
    mutate: (body) => API.post('/api/devices/mutate', body),

    // ---- 目标 / 报警 ----
    latestFrame: () => API.get('/api/tracks/latest'),
    alarms: (params) => {
      const q = Object.entries(params || {})
        .filter(([, v]) => v !== '' && v !== null && v !== undefined)
        .map(([k, v]) => encodeURIComponent(k) + '=' + encodeURIComponent(v)).join('&');
      return API.get('/api/alarms' + (q ? '?' + q : ''));
    },
    clearAlarms: () => API.post('/api/alarms/clear', {}),

    // ---- 频谱 ----
    spectrum: () => API.get('/api/spectrum'),
    jam: (spectrumId, value) => API.post('/api/spectrum/jam', { spectrumId, value }),

    // ---- 光电 ----
    ptz: (cameraId, patch) => API.post('/api/camera/ptz', Object.assign({ cameraId }, patch)),
    cameraTrack: (cameraId, trackId) => API.post('/api/camera/track', { cameraId, trackId }),
    cameraCalibrate: (cameraId, value) => API.post('/api/camera/calibrate', { cameraId, value }),
    cameraRecord: (cameraId, value) => API.post('/api/camera/record', { cameraId, value }),

    // ---- 回放 ----
    sessions: () => API.get('/api/playback/sessions'),
    playbackControl: (body) => API.post('/api/playback/control', body),
    playbackData: (params) => {
      const q = Object.entries(params || {})
        .filter(([, v]) => v !== '' && v !== null && v !== undefined)
        .map(([k, v]) => encodeURIComponent(k) + '=' + encodeURIComponent(v)).join('&');
      return API.get('/api/playback/data' + (q ? '?' + q : ''));
    },

    // ---- 日志 ----
    logs: () => API.get('/api/logs'),
    logContent: (name, limit) => API.get('/api/logs/content?name=' + encodeURIComponent(name) +
      (limit ? '&limit=' + limit : '')),

    /* ------------------------------------------------------------------
       SSE 实时流（后端不可达时自动降级为本地模拟流）
       ------------------------------------------------------------------ */
    stream(handlers) {
      if (MODE.offline && global.OFFLINE) return global.OFFLINE.stream(handlers);

      let es;
      try {
        es = new EventSource(BASE + '/api/stream');
      } catch (e) {
        fallbackToOffline();
        return global.OFFLINE.stream(handlers);
      }
      let opened = false;
      es.onmessage = (ev) => {
        let msg;
        try { msg = JSON.parse(ev.data); } catch (e) { return; }
        opened = true;
        if (msg.type === 'hello') {
          handlers.onHello && handlers.onHello(msg);
        } else if (msg.type === 'frame') {
          handlers.onFrame && handlers.onFrame(msg);
        }
      };
      es.onopen = () => { opened = true; handlers.onOpen && handlers.onOpen(); };
      es.onerror = () => {
        if (!opened) {
          // 从未成功连接 → 判定后端不可用，切离线
          try { es.close(); } catch (e) { /* ignore */ }
          fallbackToOffline();
          return global.OFFLINE.stream(handlers);
        }
        handlers.onError && handlers.onError();
      };
      return { close: () => { try { es.close(); } catch (e) { /* ignore */ } } };
    },

    get offline() { return MODE.offline; },
  };

  API.MODE = MODE;              // 供渲染层判断是否走离线底图
  global.API = API;
})(window);
