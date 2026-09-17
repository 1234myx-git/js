/* ==========================================================================
   战术态势渲染引擎 (Tactical Situation Renderer)
   --------------------------------------------------------------------------
   对应原 Qt 程序：Staging/Window/GeoMap.cpp + qgeoview_custom/*
     · QGVC::TrackItem       —— 航迹符号 + 尾迹 + 速度矢量
     · QGVC::TrackLabelItem  —— 航迹标牌（批号 / 类型 / 距离 / 方位）
     · AlarmAreaDrawWidget   —— 警区多边形
     · QGVWidgetScale        —— 距离比例尺
     · MapMouseInfoWidget    —— 鼠标经纬度(DMS/DDD)
     · MapMousePostionWidget —— 鼠标相对雷达 距离/方位
   两种显示模式：
     PPI  极坐标（距离环 + 方位刻度，雷达同心圆扫描）
     GEO  地理坐标（经纬网 + 雷达威力扇区 + 警区）
   ========================================================================== */
(function (global) {
  'use strict';

  const RAD = Math.PI / 180;

  // 目标类型 → 配色（类型码 0~7，与 config/target_db.json 及原程序枚举一致）
  const TYPE_STYLE = {
    0: { name: '未识别', color: '#5d7a9e', ring: '#5d7a9e' },
    1: { name: '人',     color: '#c9a227', ring: '#c9a227' },
    2: { name: '车',     color: '#a8763e', ring: '#a8763e' },
    3: { name: '无人机', color: '#ff4257', ring: '#ff4257' },
    4: { name: '鸟',     color: '#2ee6a8', ring: '#2ee6a8' },
    5: { name: '鸟群',   color: '#39a0ed', ring: '#39a0ed' },
    6: { name: '民航',   color: '#ffb454', ring: '#ffb454' },
    7: { name: '未知',   color: '#8fa3cc', ring: '#8fa3cc' },
  };

  const THREAT_COLOR = ['#5d7a9e', '#2ee6a8', '#ffb020', '#ff7a1a', '#ff2d55'];

  const THEMES = {
    dark: {
      bg: '#060d18', bgAlt: '#0b1524', grid: '#152338', gridMajor: '#1f3450',
      // 圈层颜色与扫描示意同色相（青色 56,225,255 = T.radar/sweep），仅透明度区分主次
      ring: 'rgba(56,225,255,0.30)', ringMajor: 'rgba(56,225,255,0.55)',
      sweep: 'rgba(56,225,255,0.26)',
      text: '#cfe2f5', textDim: '#7e97b2', axis: '#28506f',
      radar: '#38e1ff', track: '#8fa3bd', sel: '#ffd166', tail: 'rgba(143,163,189,'
    },
    light: {
      bg: '#f4f7fb', bgAlt: '#ffffff', grid: '#dbe4ef', gridMajor: '#c2d0e0',
      ring: 'rgba(30,120,180,0.30)', ringMajor: 'rgba(30,120,180,0.55)',
      sweep: 'rgba(30,120,180,0.16)',
      text: '#1d2a3a', textDim: '#61748c', axis: '#8fa8c0',
      radar: '#0aa2c0', track: '#31506f', sel: '#d68000', tail: 'rgba(49,80,111,'
    },
    color: {
      bg: '#070d20', bgAlt: '#0e1730', grid: '#182445', gridMajor: '#243760',
      ring: 'rgba(90,220,255,0.30)', ringMajor: 'rgba(90,220,255,0.55)',
      sweep: 'rgba(90,220,255,0.28)',
      text: '#dbe6f5', textDim: '#8296b6', axis: '#2f4d78',
      radar: '#59e5ff', track: '#a8b8d4', sel: '#ffd166', tail: 'rgba(168,184,212,'
    }
  };

  function fmtDist(m) {
    if (!isFinite(m)) return '-';            // 数据缺失/NaN → 显示占位，不出现 "NaN m"
    if (m >= 1000) return (m / 1000).toFixed(m >= 10000 ? 1 : 2) + ' km';
    return Math.round(m) + ' m';
  }

  /** 从主题色里抽出 "r,g,b"（供只改透明度、不改色相的渐变使用 —— 保证无色差） */
  function rgbOf(col, fallback) {
    const m = /rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)/.exec(String(col || ''));
    return m ? (m[1] + ',' + m[2] + ',' + m[3]) : (fallback || '56,225,255');
  }

  /** 从主题色里抽出透明度并适度增强，保证扫描线"看得见但不刺眼" */
  function alphaOf(col, fallback) {
    const m = /rgba?\([^)]*?,\s*([\d.]+)\s*\)/.exec(String(col || ''));
    const a = m ? parseFloat(m[1]) : NaN;
    const base = (isFinite(a) && a > 0) ? a : (fallback == null ? 0.26 : fallback);
    return Math.max(0.08, Math.min(0.62, base * 1.7));
  }

  /** 兼容探测威力字段的两种拼写（服务端/配置为 snake_case，历史代码为 camelCase） */
  function detRange(rd) {
    if (!rd) return NaN;
    const v = rd.detectionRange != null ? rd.detectionRange : rd.detection_range;
    return Number(v);
  }

  function dms(v, isLat) {
    const h = isLat ? (v >= 0 ? 'N' : 'S') : (v >= 0 ? 'E' : 'W');
    v = Math.abs(v);
    const d = Math.floor(v);
    const m = Math.floor((v - d) * 60);
    const s = ((v - d - m / 60) * 3600).toFixed(2);
    return { str: `${d}°${String(m).padStart(2, '0')}'${s}"${h}`, d, m, s, h };
  }

  /* ========================================================================
     TacticalView
     ======================================================================== */
  class TacticalView {
    constructor(canvas, opts) {
      this.cv = canvas;
      this.ctx = canvas.getContext('2d');
      this.opts = Object.assign({
        mode: 'GEO',          // PPI | GEO（默认 GEO 地理，2026-09-16 需求）
        range: 12000,         // 视场半径对应的地面距离(m)：滚轮/按钮缩放改变它
        radarRange: 20000,    // 雷达最大探测距离(m)：决定"威力圈"外圈，随缩放同步变化
        center: { lat: 44.15910968, lon: 80.41397825 },
        theme: 'dark',
        showRings: true, showGrid: true, showTail: true, showLabel: true,
        showAlarmArea: true, showCamera: true, showPin: true, showSweep: true,
        showUnresolved: true,   // 显示 flag=1 未解析点
        showTiles: true,        // GEO 模式下叠加卫星/街道瓦片底图
        mapSource: 'SATELLITE',
        deviceFilter: 'all',    // all | none | radar:<id> | camera:<id> | area:<id>
        tailLength: 3000,     // 全生命完整轨迹（自目标出现至消失）；仅作极端情形的安全上限
        trackDuration: 12,      // 目标驻留秒数（对齐原 CS 程序 radarOption.trackDuration）
        typeFilter: [],         // 需要隐藏的类型 idx 列表
        selected: null,
      }, opts || {});

      this.tracks = new Map();     // id -> {points:[], cur:{}}
      this._panPx = { x: 0, y: 0 };// PPI 模式左键拖动的像素偏移
      this.tiles = new Map();      // 'src/z/x/y' -> {img, ok, miss}
      this.mapSources = {};        // 由 /api/map/config 注入
      this.tilesReady = false;
      this.tileFallback = false;   // 瓦片取不到 → 用内置矢量底图
      this.pins = [];
      this.devices = { radars: [], cameras: [], alarmAreas: [], spectrums: [] };
      this.mouse = null;
      this.hover = null;
      this.rot = 0;
      this.anim = 0;
      this.sweepAnim = 0;          // 扫描线相位：仅雷达处于扫描态时推进（待机冻结）
      this._dpr = 1;
      this._pan = null;
      this._onMove = this._onMove.bind(this);
      this._onLeave = this._onLeave.bind(this);
      this._onClick = this._onClick.bind(this);
      this._onWheel = this._onWheel.bind(this);
      this._onDown = this._onDown.bind(this);
      this._onUp = this._onUp.bind(this);
      this.cv.addEventListener('mousemove', this._onMove);
      this.cv.addEventListener('mouseleave', this._onLeave);
      this.cv.addEventListener('click', this._onClick);
      this.cv.addEventListener('wheel', this._onWheel, { passive: false });
      this.cv.addEventListener('mousedown', this._onDown);
      global.addEventListener('mouseup', this._onUp);
      this.cv.addEventListener('dblclick', () => {
        // 双击复位：PPI 清空拖动偏移（雷途回到画面中心）
        this._panPx = { x: 0, y: 0 };
      });
      this.resize();
      this.loop();
    }

    setTheme(t) { this.opts.theme = t; }

    setMode(m) {
      this.opts.mode = m;
      if (m === 'PPI') this.opts.range = Math.min(this.opts.range, 20000);
      this.tileFallback = false;
    }

    setMapSources(cfg) {
      this.mapSources = {};
      const list = (cfg && cfg.sources) || [];
      list.forEach(s => { this.mapSources[s.id] = s; });
      this.mapExtent = cfg && cfg.extent;
      // 叠加型底图（如「混合」= 卫星影像 + 地名标注）需要先铺一层底图再叠标注，
      // 否则只会画出半透明标注层 —— 看起来就是"地图没显示"。
      this.overlayIds = list.filter(s => s.overlay).map(s => s.id);
      this.baseIds = list.filter(s => s.kind !== 'vector' && !s.overlay).map(s => s.id);
      if (cfg && cfg.default) this.opts.mapSource = cfg.default;
      if (cfg && cfg.land) { /* reserved */ }
    }

    setMapSource(id) {
      this.opts.mapSource = id;
      this.tileFallback = false;
      this.tiles.clear();
    }

    /* ---------------- 滚轮缩放 / 拖拽平移 ---------------- */
    _onWheel(e) {
      e.preventDefault();
      const dir = e.deltaY > 0 ? 1 : -1;            // 下滚 → 缩小（量程变大）
      const f = dir > 0 ? 1.15 : 1 / 1.15;
      this.zoomBy(f, e.offsetX, e.offsetY);
    }

    /** 以 (px,py) 为锚点缩放。GEO 下同时平移中心，保证"鼠标底下那个点不动"。 */
    zoomBy(f, px, py) {
      const minR = 150, maxR = this.opts.mode === 'PPI' ? 20000 : 500000;
      const before = this.opts.range;
      const after = Math.max(minR, Math.min(maxR, before * f));
      if (after === before) return;
      if (this.opts.mode === 'GEO' && px != null && py != null) {
        const anchor = this.fromScreen(px, py);      // 缩放前锚点地理坐标
        this.opts.range = after;
        const now = this.fromScreen(px, py);         // 缩放后同一屏幕点对应的坐标
        const c = this.opts.center;
        c.lat += anchor.lat - now.lat;
        c.lon += anchor.lon - now.lon;
      } else {
        this.opts.range = after;
      }
      this.onZoom && this.onZoom(this.opts.range);
    }

    _onDown(e) {
      if (e.button !== 0) return;               // 仅左键拖动
      this._pan = {
        x: e.offsetX, y: e.offsetY,
        c: Object.assign({}, this.opts.center),
        p: Object.assign({}, this._panPx || { x: 0, y: 0 }),
        mode: this.opts.mode,
      };
      this._panMoved = false;
      this.cv.style.cursor = 'grabbing';
    }

    _onUp() {
      if (this._pan) {
        this._pan = null;
        this.cv.style.cursor = this.hover ? 'pointer' : 'grab';
      }
    }

    resize() {
      const r = this.cv.getBoundingClientRect();
      this._dpr = Math.min(global.devicePixelRatio || 1, 2);
      this.cv.width = Math.max(1, Math.round(r.width * this._dpr));
      this.cv.height = Math.max(1, Math.round(r.height * this._dpr));
      this.W = r.width; this.H = r.height;
    }

    /* ---------------- 坐标变换 ---------------- */
    _scalePPI() {
      // 半径占最短边的 44%
      const R = Math.min(this.W, this.H) * 0.44;
      return R / this.opts.range;
    }

    /** 画布内可用的最大像素半径（对角线一半） */
    _visFit() { return Math.hypot(this.W, this.H) / 2; }

    /** 雷达威力圈半径（米）：由主雷达探测距离决定 */
    _radarRange() {
      const r = Number(this.opts.radarRange);
      return (r > 0 && isFinite(r)) ? r : 5000;   // 威力为空 → 按 5km 标定
    }

    /** 主雷达是否处于扫描态（WORKING_MODE 0x401：0=待机 1=周扫）。
        待机时扫描线冻结（2026-09-16 需求：点击待机扫描线停止转动，与实体雷达同步）。 */
    _sweepOn() {
      const rs = (this.devices && this.devices.radars) || [];
      const primary = rs.find(r => r && r.source === 'config') || rs[0];
      const hw = primary && primary.hardware;
      return !hw || Number(hw.workingMode) !== 0;  // 无雷达/参数未知 → 默认扫描
    }

    /** 周扫周期（秒）：主雷达 hardware.scanRate（周扫1s/2s/3s…），兜底 2s。
        扫描线整圈旋转时间与之同步（2026-09-16 需求：选档位后扫描线一周 = 所选周扫时间）。 */
    _scanRateSec() {
      const rs = (this.devices && this.devices.radars) || [];
      const primary = rs.find(r => r && r.source === 'config') || rs[0];
      const sr = primary && primary.hardware ? Number(primary.hardware.scanRate) : 0;
      return (sr >= 1 && sr <= 12) ? sr : 2;
    }

    /** 方位刻度盘 / 扫描扇区的基准半径
        优先贴合"威力圈"（因此随缩放同步变化），超出视野时收到画布边缘 */
    _frameR() {
      const powerR = this._radarRange() * this._scalePPI();
      const edge = Math.min(this.W, this.H) / 2 - 16;   // 留出方位数字的位置
      return Math.max(28, Math.min(powerR, edge));
    }

    /** 设备符号随缩放的同步系数：以 12km 量程为基准，限幅避免过大/过小 */
    _devK() {
      return Math.max(0.8, Math.min(2.4, 12000 / Math.max(150, this.opts.range)));
    }

    /** 圈层/方位刻度/扫描线的共同中心：
     *  GEO 模式锚定主雷达站点坐标（缩放平移后圈层与雷达精确对齐）；
     *  PPI 模式为画布中心 + 左键拖动像素偏移。 */
    _radarCenter(pan) {
      if (this.opts.mode === 'GEO') {
        const rs = (this.devices && this.devices.radars) || [];
        const rd = rs.find(r => r && r.coord) || rs[0];
        if (rd && rd.coord) return this.toScreen(rd.coord.lat, rd.coord.lon, 0, 0);
      }
      return [this.W / 2 + pan.x, this.H / 2 + pan.y];
    }

    toScreen(lat, lon, dist, azi) {
      const cx = this.W / 2, cy = this.H / 2;
      if (this.opts.mode === 'PPI') {
        const p = this._panPx || { x: 0, y: 0 };
        const a = (azi - 90) * RAD;
        const r = dist * this._scalePPI();
        return [cx + p.x + r * Math.cos(a), cy + p.y + r * Math.sin(a)];
      }
      // GEO：以雷达为中心的正形投影
      const c = this.opts.center;
      const mPerLat = 111320;
      const mPerLon = 111320 * Math.cos(c.lat * RAD);
      const scale = this._scalePPI();
      const dx = (lon - c.lon) * mPerLon * scale;
      const dy = (c.lat - lat) * mPerLat * scale;
      return [cx + dx, cy + dy];
    }

    fromScreen(x, y) {
      const cx = this.W / 2, cy = this.H / 2;
      const scale = this._scalePPI();
      const dx = (x - cx) / scale, dy = (y - cy) / scale;
      const c = this.opts.center;
      const mPerLat = 111320;
      const mPerLon = 111320 * Math.cos(c.lat * RAD);
      return { lat: c.lat - dy / mPerLat, lon: c.lon + dx / mPerLon };
    }

    /* ---------------- 数据注入 ---------------- */
    pushFrame(frame) {
      // 待机（主雷达 WORKING_MODE 0x401=0）：实体雷达停止工作、设备不发送，
      // 平台不接收任何目标信息 → 主界面所有目标（含轨迹线/标牌/信息卡）清除；
      // 期间到达的任何帧一律不显示，重新开机后按新帧恢复（2026-09-16 需求）。
      if (!this._sweepOn()) { this.tracks.clear(); return; }
      if (!frame || !frame.tracks) return;
      const tl = this.opts.tailLength;
      const seen = new Set();
      for (const t of frame.tracks) {
        seen.add(t.id);
        let e = this.tracks.get(t.id);
        if (!e) { e = { points: [], cur: null, seenWall: 0 }; this.tracks.set(t.id, e); }
        e.cur = t;
        e.seenWall = Date.now();   // 墙钟最后上报时刻（对数据时间戳跳变免疫，防闪烁）
        e.radarId = t.radarId;
        // 完整轨迹：仅在位置有变化时追加轨迹点（悬停/静止目标不堆叠重复点），
        // 轨迹自目标出现起持续累积，随目标消失一并移除（2026-09-16 需求）
        const lp = e.points[e.points.length - 1];
        const moved = !lp ||
          Math.abs((lp.lat || 0) - (t.lat || 0)) > 1e-6 ||
          Math.abs((lp.lon || 0) - (t.lon || 0)) > 1e-6 ||
          Math.abs((lp.dist || 0) - (t.distance || 0)) > 0.5 ||
          Math.abs((lp.azi || 0) - (t.azimuth || 0)) > 0.05;
        if (moved) {
          e.points.push({ lat: t.lat, lon: t.lon, dist: t.distance, azi: t.azimuth, ts: t.ts });
          if (e.points.length > tl) e.points.shift();
        }
      }
      // 目标驻留策略（对齐原 CS 架构）：目标最后一次上报后仍显示
      // opts.trackDuration 秒并线性渐隐，超时移除；历史目标走「报警信息/数据回放」。
      // 2026-09-16 闪烁修复：改用墙钟计时 —— 旧逻辑按"缺帧计数"衰减（雷达偶发丢帧
      // 即明显变暗又变亮＝闪烁），且用数据时间戳判移除（时间戳跳变会瞬间删目标再
      // 重建，轨迹清零重来）。
      const durS = Math.max(2, Number(this.opts.trackDuration) || 12);
      const nowWall = Date.now();
      for (const [id, e] of this.tracks) {
        if (!e.cur) continue;
        if (seen.has(id)) continue;
        if (nowWall - (e.seenWall || nowWall) > durS * 1000) this.tracks.delete(id);
      }
    }

    setDevices(d) {
      this.devices = d;
      // 主雷达探测距离 → 威力圈半径（外圈据此随缩放同步变化）
      const rs = (d && d.radars) || [];
      const primary = rs.find(r => r && r.source === 'config') || rs[0];
      const rr = primary && detRange(primary);
      if (rr > 0 && isFinite(rr)) this.opts.radarRange = rr;
    }

    clearTracks() { this.tracks.clear(); }

    /* ---------------- 主绘制 ---------------- */
    loop(ts) {
      this.anim += 1;
      // 扫描线相位按真实时间推进：整圈（360°）恰好等于所选周扫档位时间
      // （2026-09-16 需求：页面扫描线旋转一周时间同步为周扫时间；
      //  此前为固定 1.6°/帧，与档位无关）。待机时相位冻结 → 扫描线停转。
      const now = (typeof ts === 'number' && isFinite(ts)) ? ts
        : (global.performance ? global.performance.now() : Date.now());
      const dt = (this._lastTs != null) ? Math.max(0, Math.min(now - this._lastTs, 250)) : 16.7;
      this._lastTs = now;
      if (this._sweepOn()) {
        this.sweepAnim += 360 * dt / (this._scanRateSec() * 1000);
        if (this.sweepAnim >= 3600) this.sweepAnim %= 360;   // 防浮点无界增长
      }
      if (!global.document.hidden) this.draw();   // 页面后台挂起时跳过渲染，节省 CPU
      requestAnimationFrame((t) => this.loop(t));
    }

    draw() {
      if (!this.W || !this.H || this.W < 20 || this.H < 20) return;   // 容器未布局（隐藏中）
      const ctx = this.ctx, T = THEMES[this.opts.theme] || THEMES.dark;
      ctx.save();
      ctx.scale(this._dpr, this._dpr);
      ctx.clearRect(0, 0, this.W, this.H);
      ctx.fillStyle = T.bg;
      ctx.fillRect(0, 0, this.W, this.H);

      const pan = this.opts.mode === 'PPI' ? (this._panPx || { x: 0, y: 0 }) : { x: 0, y: 0 };
      // 圈层/扫描中心：GEO 模式锚定主雷达站点坐标，缩放平移后不再偏移
      const [cx, cy] = this._radarCenter(pan);

      // 底图（仅 GEO）：先铺瓦片/矢量底图，再画网格与图元，保证叠加顺序正确
      if (this.opts.mode === 'GEO') this._drawBasemap(ctx, T);

      // 背景格子已按需求取消（PPI / GEO 均不再绘制底纹网格）
      if (this.opts.showRings) this._drawRings(ctx, T, cx, cy);
      if (this.opts.showGrid) this._drawAzimuth(ctx, T, cx, cy);
      if (this.opts.showAlarmArea) this._drawAlarmAreas(ctx, T);
      this._drawRadars(ctx, T);
      if (this.opts.showCamera) this._drawCameras(ctx, T);
      this._drawSpectrums(ctx, T);
      if (this.opts.showPin) this._drawPins(ctx, T);
      if (this.opts.showSweep) this._drawSweep(ctx, T, cx, cy);   // PPI / GEO 均显示动态扫描
      this._drawTracks(ctx, T);
      this._drawScaleBar(ctx, T);
      this._drawNorthIndicator(ctx, T);   // 指北图示（2026-09-16 需求）
      this._drawCursorInfo(ctx, T);
      ctx.restore();
    }

    /* ---------------- 底图：在线瓦片 + 离线矢量兜底 ---------------- */
    _drawBasemap(ctx, T) {
      if (!this.opts.showTiles) { this._drawVectorBasemap(ctx, T); return; }
      // 瓦片曾经抓取失败 → 冷却一段时间后自动重试一次，
      // 避免"开局瞬间断网"就把底图永久锁死在矢量兜底上（表现为"地图不显示"）。
      if (this.tileFallback) {
        const offline = !!(global.API && global.API.MODE && global.API.MODE.offline);
        const now = Date.now();
        if (offline || !this._tileRetryAt || now < this._tileRetryAt) {
          this._drawVectorBasemap(ctx, T);
          if (!offline) this._drawBasemapNotice(ctx, T);
          return;
        }
        this.tileFallback = false;      // 冷却结束 → 清掉失败标记与失败瓦片，重新尝试
        this._tileRetryAt = null;
        this.tiles.clear();
      }
      const spec = this.mapSources[this.opts.mapSource];
      // 矢量源 / 取不到瓦片 / 离线演示模式 → 用内置矢量底图
      if (!spec || spec.kind === 'vector') {
        this._drawVectorBasemap(ctx, T);
        return;
      }
      let drawn = 0;
      if (spec.overlay) {
        // 「混合」等标注层：先画卫星影像底图，再把地名/边界叠在上面
        const baseId = this._baseSourceId();
        const bspec = baseId ? this.mapSources[baseId] : null;
        if (bspec && bspec.kind !== 'vector') drawn += this._drawTiles(ctx, T, bspec, baseId);
        drawn += this._drawTiles(ctx, T, spec, this.opts.mapSource);
      } else {
        drawn = this._drawTiles(ctx, T, spec, this.opts.mapSource);
      }
      if (drawn === 0) {
        this._drawVectorBasemap(ctx, T);
        this._drawBasemapNotice(ctx, T);
      }
    }

    /** 叠加层的底图：优先卫星影像，其次第一个非叠加的栅格源 */
    _baseSourceId() {
      const ids = this.baseIds || [];
      return ids.indexOf('SATELLITE') >= 0 ? 'SATELLITE' : (ids[0] || null);
    }

    _tileImage(src, z, x, y) {
      const key = src + '/' + z + '/' + x + '/' + y;
      let e = this.tiles.get(key);
      if (e) return e;
      e = { img: null, ok: false, miss: false };
      this.tiles.set(key, e);
      // 离线演示模式（后端不可达）→ 直接标记缺失，走矢量底图
      if (global.API && global.API.MODE && global.API.MODE.offline) {
        e.miss = true; this.tileFallback = true;
        this._tileRetryAt = Date.now() + 15000;
        return e;
      }
      const img = new global.Image();
      img.crossOrigin = 'anonymous';
      img.onload = () => { e.ok = true; };
      img.onerror = () => { e.miss = true; };
      img.src = '/api/map/tile?src=' + encodeURIComponent(src) +
                '&z=' + z + '&x=' + x + '&y=' + y;
      e.img = img;
      if (this.tiles.size > 600) {                 // 限制缓存，防内存膨胀
        const first = this.tiles.keys().next().value;
        this.tiles.delete(first);
      }
      return e;
    }

    /** 按当前比例尺选取缩放级别并铺瓦片。返回实际绘制的瓦片数。
        srcId 显式传入，便于「混合」底图先铺一层卫星影像再叠标注层。 */
    _drawTiles(ctx, T, spec, srcId) {
      const src = srcId || this.opts.mapSource;
      const scale = this._scalePPI();              // px / m
      const mpp = 1 / scale;                       // m / px
      const c = this.opts.center;
      const latRad = c.lat * RAD;
      const native0 = 156543.03392 * Math.cos(latRad);   // z=0 时 m/px（Web Mercator）
      let z = Math.round(Math.log2(native0 / mpp));
      z = Math.max(spec.minZoom || 1, Math.min(spec.maxZoom || 19, z));
      if (z < 0) return 0;
      const nativeZ = native0 / Math.pow(2, z);
      const px = 256 * nativeZ / mpp;              // 一张瓦片在屏幕上的边长
      if (!isFinite(px) || px <= 0) return 0;

      const n = Math.pow(2, z);
      const projX = (lon) => (lon + 180) / 360 * n;
      const projY = (lat) => {
        const r = Math.max(-85, Math.min(85, lat)) * RAD;
        return (1 - Math.log(Math.tan(r) + 1 / Math.cos(r)) / Math.PI) / 2 * n;
      };
      const cwx = projX(c.lon), cwy = projY(c.lat);
      const cx = this.W / 2, cy = this.H / 2;
      const tx0 = Math.floor(cwx - cx / px), ty0 = Math.floor(cwy - cy / px);
      const nx = Math.ceil(this.W / px) + 1, ny = Math.ceil(this.H / px) + 1;
      let drawn = 0, miss = 0;
      ctx.save();
      for (let ty = ty0; ty < ty0 + ny; ty++) {
        for (let tx = tx0; tx < tx0 + nx; tx++) {
          if (tx < 0 || ty < 0 || tx >= n || ty >= n) continue;
          const e = this._tileImage(src, z, tx, ty);
          if (e.miss) { miss++; continue; }
          if (!e.ok || !e.img) continue;
          const sx = cx + (tx - cwx) * px;
          const sy = cy + (ty - cwy) * px;
          try {
            // 略微放大 0.5px，消除瓦片之间的一像素接缝
            ctx.drawImage(e.img, sx, sy, px + 0.5, px + 0.5);
            drawn++;
          } catch (err) { /* 跨域/解码异常忽略 */ }
        }
      }
      ctx.restore();
      // 大面积缺片 → 判定为在线源不可用，回退矢量底图（15s 后自动重试）
      if (miss > 0 && drawn === 0 && miss >= 3) {
        this.tileFallback = true;
        this._tileRetryAt = Date.now() + 15000;
      }
      return drawn;
    }

    /** 内置离线矢量底图：地形色带渐变背景，完全无需网络。
     *  2026-09-16（批次 50）：经纬网及其标注整体取消 ——
     *  竖直经线与北向扫描线近乎平行，扫描尾迹渐变扫过时经线被局部增亮、
     *  未覆盖处极淡，呈"扫描线左侧断续虚线"观感（用户反馈），故彻底移除；
     *  距离/方位参照由圈层 + 方位刻度 + 比例尺承担。 */
    _drawVectorBasemap(ctx, T) {
      const dark = this.opts.theme !== 'light';
      ctx.save();
      // 底色（略带地形层次）
      const grd = ctx.createLinearGradient(0, 0, 0, this.H);
      if (dark) { grd.addColorStop(0, '#0d1420'); grd.addColorStop(1, '#0a1018'); }
      else { grd.addColorStop(0, '#eef3f9'); grd.addColorStop(1, '#e3ebf4'); }
      ctx.fillStyle = grd;
      ctx.fillRect(0, 0, this.W, this.H);
      ctx.restore();
    }

    _drawBasemapNotice(ctx, T) {
      const dark = this.opts.theme !== 'light';
      const spec = this.mapSources[this.opts.mapSource] || {};
      const nm = spec.short || this.opts.mapSource || '底图';
      // 离线源且后端报告无本地瓦片库 → 给出可操作的放置指引（2026-09-16 离线加载问题）
      const label = (spec.mbtiles && spec.tiles === false)
        ? nm + '：未找到本地瓦片库 · 请将 map/*.mbtiles 或 map.sqlitedb 放入程序目录后重启'
        : nm + ' 底图暂不可达 · 已回退内置矢量底图（自动重试中）';
      ctx.save();
      ctx.font = '11px "Microsoft YaHei", system-ui, sans-serif';
      const w = ctx.measureText(label).width + 16;
      ctx.fillStyle = dark ? 'rgba(255,180,84,.14)' : 'rgba(200,120,0,.13)';
      ctx.strokeStyle = dark ? 'rgba(255,180,84,.55)' : 'rgba(190,110,0,.5)';
      ctx.lineWidth = 1;
      ctx.beginPath();
      if (ctx.roundRect) ctx.roundRect(10, 10, w, 22, 4);
      else ctx.rect(10, 10, w, 22);
      ctx.fill(); ctx.stroke();
      ctx.fillStyle = dark ? '#ffb454' : '#a8620a';
      ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
      ctx.fillText(label, 18, 21);
      ctx.restore();
    }

    /** 距离环
        关键：环的半径 = 距离 × 比例尺，随缩放同步缩放；
        最外侧强调圈 = 雷达威力圈（探测距离 × 比例尺）。
        2026-09-16：威力圈以外的圈层一律不显示（原"圈外淡网格"取消）。 */
    /** 圈层步进公共计算（_drawRings / _drawAzimuth 共用）：
        硬性下限：缩放到任何级别，圈层间距不小于 2km（2026-09-16 需求） */
    _ringSpec() {
      const scale = this._scalePPI();                 // px / m
      const visFit = this._visFit();
      const visDist = visFit / scale;                 // 视野半径(m)
      const geo = this.opts.mode === 'GEO';
      const steps = geo
        ? [500, 1000, 2000, 5000, 10000, 20000, 25000, 50000, 100000, 200000, 500000]
        : [100, 200, 500, 1000, 2000, 2500, 5000, 10000, 20000, 50000];
      let stepM = steps[steps.length - 1];
      for (const s of steps) { if (this.opts.range / s <= 6) { stepM = s; break; } }
      if (visDist / stepM > 14) {
        for (const s of steps) { if (visDist / s <= 8) { stepM = s; break; } }
      }
      stepM = Math.max(stepM, 2000);
      const powerM = this._radarRange();
      const dMax = Math.min(Math.floor(visDist / stepM),
                            Math.floor((powerM + 1) / stepM)) * stepM;
      return { scale, visFit, stepM, dMax, powerM, powerR: powerM * scale };
    }

    /** 圈层距离标签格式（对齐原程序 FDAD-DCTv3.0.11："5.00Km" / "500m"），
        _drawAzimuth 分割弧线中点标注专用（北轴圈顶标注已取消） */
    _fmtRingDist(d) {
      return d >= 1000 ? (d / 1000).toFixed(2) + 'Km' : Math.round(d) + 'm';
    }

    _drawRings(ctx, T, cx, cy) {
      const sp = this._ringSpec();
      const { scale, visFit, stepM, dMax, powerM, powerR } = sp;

      ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
      ctx.font = '11px ui-monospace, Consolas, monospace';
      for (let d = stepM; d <= dMax + 1; d += stepM) {
        const r = d * scale;
        if (r > visFit) break;
        if (d > powerM + 1) break;                    // 超出探测威力 → 不显示
        // 圈层样式对齐原程序（2026-09-16 需求）：由内到外每一个圈层颜色/线宽保持一致，
        // 细实线、无主次环之分、无渐变
        ctx.strokeStyle = T.ringMajor;
        ctx.lineWidth = 1.2;
        ctx.beginPath(); ctx.arc(cx, cy, r, 0, Math.PI * 2); ctx.stroke();
        // 北轴圈顶距离标注已按 2026-09-16 需求取消（弧中点标注保留，避免圈顶与
        // 0°/180° 方位标注及扫描线拥挤）
      }

      // 雷达威力圈：真正的"最外侧圆圈"，半径 = 探测距离 × 当前比例尺 → 与缩放同步
      if (powerR >= 16 && powerR <= visFit * 1.02) {
        ctx.strokeStyle = hexA(T.radar, 0.85); ctx.lineWidth = 2.6;
        ctx.beginPath(); ctx.arc(cx, cy, powerR, 0, Math.PI * 2); ctx.stroke();
        ctx.font = '11px "Microsoft YaHei", system-ui, sans-serif';
        ctx.fillStyle = hexA(T.radar, 0.95);
        ctx.fillText('威力圈 ' + fmtDist(powerM), cx + 6, cy - powerR - 9);
      }
    }

    _drawAzimuth(ctx, T, cx, cy) {
      // 8 扇区辐射线（2026-09-16 需求，对齐原程序）：每 45° 一条（0/45/…/315），
      // 自中心到威力圈；每个圈层与辐射线交点标注方位 "45.0°"（与原程序一致）。
      // 2026-09-16 需求：每个圈层被扇区分割的每段弧中点（22.5°+n×45°）标示该圈距离
      const sp = this._ringSpec();
      const R = Math.min(sp.powerM * sp.scale, sp.visFit);
      if (R < 24) return;
      ctx.strokeStyle = T.ringMajor; ctx.lineWidth = 1;
      ctx.font = '10.5px ui-monospace, Consolas, monospace';
      ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      for (let a = 0; a < 360; a += 45) {
        const rad = (a - 90) * RAD;
        const ca = Math.cos(rad), sa = Math.sin(rad);
        ctx.beginPath(); ctx.moveTo(cx, cy);
        ctx.lineTo(cx + R * ca, cy + R * sa);
        ctx.stroke();
        // 弧段中点角：22.5° + n×45°（距离标注位置，与交点方位标注错开）
        const ram = (a + 22.5 - 90) * RAD;
        const cam = Math.cos(ram), sam = Math.sin(ram);
        for (let d = sp.stepM; d <= sp.dMax + 1; d += sp.stepM) {
          const r = d * sp.scale;
          if (r > R - 16 || r < 34) continue;         // 中心与外缘附近不放标注
          ctx.fillStyle = T.ringMajor;
          ctx.fillText(a.toFixed(1) + '°', cx + (r + 2) * ca, cy + (r + 2) * sa);
          // 分割弧线上的距离标注（该圈层的距离值，随缩放同步）
          ctx.fillText(this._fmtRingDist(d), cx + (r + 2) * cam, cy + (r + 2) * sam);
        }
      }
    }

    /** 动态扫描线（PPI / GEO 通用）
        两条硬性要求：
          1) 半径恒等于威力圈半径（探测距离 × 当前比例尺），缩放/平移时比例不变；
             雷达威力为空时按 5km 标定（见 _radarRange 兜底）。
          2) 只用一个色相、只变透明度 —— 不做任何描边，彻底去掉"右侧深色线条"与色差。
        实现：整个扇区一次填充，用角向渐变做"尾端透明 → 前沿最亮"的均匀渐隐
        （createConicGradient 的 0 角在 +x 轴、顺时针递增，与画布角度一致）；
        老浏览器退化为多层薄扇形叠加。 */
    _drawSweep(ctx, T, cx, cy) {
      const R = Math.max(28, this._radarRange() * this._scalePPI());
      // 扫描前沿角 = 相位（度，整圈 = 周扫档位时间；待机时相位冻结）
      const head = (((this.sweepAnim % 360) + 360) % 360 - 90) * RAD;
      const span = 0.46;                                   // 尾迹角宽（弧度）
      const rgb = rgbOf(T.sweep);                          // 只取色相
      const peak = alphaOf(T.sweep);                       // 峰值透明度
      ctx.save();
      ctx.beginPath();
      ctx.moveTo(cx, cy);
      ctx.arc(cx, cy, R, head - span, head);
      ctx.closePath();
      if (ctx.createConicGradient) {
        const g = ctx.createConicGradient(head - span, cx, cy);
        g.addColorStop(0, 'rgba(' + rgb + ',0)');
        g.addColorStop(span / (Math.PI * 2) * 0.45, 'rgba(' + rgb + ',' + (peak * 0.12).toFixed(3) + ')');
        g.addColorStop(span / (Math.PI * 2), 'rgba(' + rgb + ',' + peak.toFixed(3) + ')');
        g.addColorStop(1, 'rgba(' + rgb + ',' + peak.toFixed(3) + ')');
        ctx.fillStyle = g;
        ctx.fill();
      } else {
        // 退化路径：多层薄扇形叠加，相邻轻微重叠以消除缝隙
        const N = 48;
        for (let i = 0; i < N; i++) {
          const t0 = i / N;
          const al = peak * Math.pow(t0, 1.9);
          if (al < 0.004) continue;
          ctx.beginPath();
          ctx.moveTo(cx, cy);
          ctx.arc(cx, cy, R, head - span * (1 - t0), head - span * (1 - (i + 1) / N) + 0.012);
          ctx.closePath();
          ctx.fillStyle = 'rgba(' + rgb + ',' + al.toFixed(3) + ')';
          ctx.fill();
        }
      }
      ctx.restore();
    }

    /** 告警区域顶点投影：PPI 把经纬度换算成方位/距离，GEO 直接用经纬度 */
    _areaPoint(lat, lon) {
      if (this.opts.mode !== 'PPI') return this.toScreen(lat, lon, 0, 0);
      const c = this.opts.center;
      const mPerLat = 111320, mPerLon = 111320 * Math.cos(c.lat * RAD);
      const dy = (lat - c.lat) * mPerLat, dx = (lon - c.lon) * mPerLon;
      const dist = Math.hypot(dx, dy);
      const azi = (Math.atan2(dx, dy) / RAD + 360) % 360;
      return this.toScreen(0, 0, dist, azi);
    }

    /** 告警区域：PPI 与 GEO 两种模式都绘制（同一套经纬度顶点，各自投影） */
    _drawAlarmAreas(ctx, T) {
      const TYPE_LABEL = { SHIELD: '警戒区', SEA: '海面区域', LAND: '陆地区域', NOFLY: '禁飞区' };
      const geoMode = this.opts.mode === 'GEO';
      const f = this.opts.deviceFilter || 'all';
      for (const aa of this.devices.alarmAreas) {
        if (!aa.points || aa.points.length < 3) continue;
        if (aa.enable === false) continue;      // 停用的警区：不告警、不上图
        if (f === 'none') continue;
        if (f.indexOf('radar:') === 0 || f.indexOf('camera:') === 0) continue;
        if (f.indexOf('area:') === 0 && f.slice(5) !== aa.id) continue;
        const col = aa.color || '#ff3b30';
        const pts = aa.points.map(p => this._areaPoint(p.lat, p.lon));

        // Path2D：填充/描边共用同一条路径，避免"当前路径残留"把别的线条一起描出来
        const poly = new Path2D();
        pts.forEach(([x, y], i) => { if (i === 0) poly.moveTo(x, y); else poly.lineTo(x, y); });
        poly.closePath();

        ctx.save();
        // 只描边、不填充：警区面积往往很大（数百 px²），填充会在态势图上形成
        // 一大块半透明"背景方框"，既遮挡底图又让整体画面出现色差（需求：去掉背景方框）。
        ctx.strokeStyle = hexA(col, 0.90);
        ctx.lineWidth = geoMode ? 1.8 : 1.5;
        ctx.stroke(poly);
        // 外圈细虚线，强化"区域"语义（同时替代原来的填充，让范围依旧一眼可辨）
        ctx.setLineDash([9, 5]);
        ctx.strokeStyle = hexA(col, 0.42);
        ctx.lineWidth = 1;
        ctx.stroke(poly);
        ctx.setLineDash([]);

        // 顶点标记：便于核对边界取点（仅 GEO，且点数不多时）
        if (geoMode && pts.length <= 40) {
          ctx.fillStyle = hexA(col, .85);
          for (const [x, y] of pts) {
            ctx.beginPath(); ctx.arc(x, y, 2.2, 0, Math.PI * 2); ctx.fill();
          }
        }

        // 名称：贴在区域顶边内侧并按序错开，避免多个区域标签互相重叠
        const ys = pts.map(p => p[1]);
        const xs = pts.map(p => p[0]);
        const topY = Math.min.apply(null, ys);
        const midX = (Math.min.apply(null, xs) + Math.max.apply(null, xs)) / 2;
        const idx = this.devices.alarmAreas.indexOf(aa);
        const lx = midX, ly = topY + 14 + (idx % 2) * 20;
        const label = aa.name;
        ctx.font = (geoMode ? 'bold ' : '') + '11px "Microsoft YaHei", system-ui, sans-serif';
        ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
        // 标牌底衬收紧到文字尺寸，避免出现"方框感"
        const w = ctx.measureText(label).width + 10;
        ctx.fillStyle = hexA(T.bgAlt, 0.72);
        const bg = new Path2D();
        if (ctx.roundRect) bg.roundRect(lx - w / 2, ly - 8, w, 16, 3);
        else bg.rect(lx - w / 2, ly - 8, w, 16);
        ctx.fill(bg);
        ctx.fillStyle = hexA(col, 1);
        ctx.fillText(label, lx, ly);
        ctx.restore();
      }
    }

    _drawRadars(ctx, T) {
      const c = this.opts.center;
      const f = this.opts.deviceFilter || 'all';
      const k = this._devK();                     // 符号/标牌随缩放同步
      for (const rd of this.devices.radars) {
        if (f === 'none') continue;
        if (f.indexOf('radar:') === 0 && f.slice(6) !== rd.id) continue;
        if (f.indexOf('camera:') === 0 || f.indexOf('area:') === 0) continue;
        const online = rd.online;
        const col = online ? T.radar : '#5a6b80';
        let x, y;
        if (this.opts.mode === 'PPI' && rd.coord) {
          // PPI：按各雷达相对主雷达（画面中心）的方位/距离投影，避免全部叠在中心
          const c = this.opts.center;
          const mPerLat = 111320, mPerLon = 111320 * Math.cos(c.lat * RAD);
          const dx = (rd.coord.lon - c.lon) * mPerLon;
          const dy = (rd.coord.lat - c.lat) * mPerLat;
          const dist = Math.hypot(dx, dy);
          const azi = (Math.atan2(dx, dy) / RAD + 360) % 360;
          [x, y] = this.toScreen(0, 0, dist, azi);
        } else {
          [x, y] = this.toScreen(rd.coord.lat, rd.coord.lon, 0, 0);
        }

        // 探测威力扇区
        const detR = detRange(rd);
        if (detR > 0) {
          const scale = this._scalePPI();
          const rr = detR * scale;
          const cov = rd.azimuthCoverage || rd.azimuth_coverage || 360;
          const a0 = ((rd.coord.azi || 0) - cov / 2 - 90) * RAD;
          const a1 = ((rd.coord.azi || 0) + cov / 2 - 90) * RAD;
          ctx.beginPath();
          ctx.moveTo(x, y);
          ctx.arc(x, y, rr, a0, a1);
          ctx.closePath();
          ctx.fillStyle = hexA(online ? '#35e08a' : '#5a6b80', 0.055);
          ctx.fill();
          // 虚线轮廓已按 2026-09-16 反馈移除：放大后非主雷达的威力圈虚线弧
          // 会被误认为"扫描线左侧的虚线"，仅保留淡填充示意覆盖范围。
        }

        // 站点符号：同心方框（尺寸随缩放同步）
        const s = 9 * k;
        ctx.strokeStyle = col; ctx.fillStyle = hexA(col, 0.16);
        ctx.lineWidth = 1.8;
        ctx.beginPath();
        ctx.moveTo(x, y - s); ctx.lineTo(x + s, y); ctx.lineTo(x, y + s);
        ctx.lineTo(x - s, y); ctx.closePath();
        ctx.fill(); ctx.stroke();
        ctx.beginPath(); ctx.arc(x, y, 3 * k, 0, Math.PI * 2);
        ctx.fillStyle = col; ctx.fill();

        // 标牌
        const fs = Math.max(10, Math.round(11 * k));
        ctx.font = fs + 'px "Microsoft YaHei", system-ui, sans-serif';
        ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
        ctx.fillStyle = col;
        ctx.fillText(rd.name, x + s + 4, y - 4 * k);
        ctx.fillStyle = T.textDim;
        ctx.font = Math.max(9, fs - 1) + 'px ui-monospace, Consolas, monospace';
        ctx.fillText(`${rd.model} · ${fmtDist(detR)}`, x + s + 4, y + 9 * k);
      }
    }

    _drawCameras(ctx, T) {
      const f = this.opts.deviceFilter || 'all';
      const k = this._devK();
      for (const cm of this.devices.cameras) {
        if (!cm.coord) continue;
        if (f === 'none') continue;
        if (f.indexOf('camera:') === 0 && f.slice(7) !== cm.id) continue;
        if (f.indexOf('radar:') === 0 || f.indexOf('area:') === 0) continue;
        const [x, y] = this.toScreen(cm.coord.lat, cm.coord.lon, 0, 0);
        const online = cm.online;
        const col = online ? '#4fc3f7' : '#5a6b80';
        const pan = (cm.ptz && cm.ptz.pan) || 0;
        const hf = ((cm.fov && cm.fov.horizontal) || 8) * (cm.ptz && cm.ptz.zoom > 1 ? Math.max(0.15, 6 / Math.max(1, cm.ptz.zoom)) : 1);
        const scale = this._scalePPI();
        const rr = 2600 * scale;               // 视场半径保持地理含义
        const a0 = (pan - hf / 2 - 90) * RAD, a1 = (pan + hf / 2 - 90) * RAD;
        ctx.beginPath(); ctx.moveTo(x, y);
        ctx.arc(x, y, rr, a0, a1); ctx.closePath();
        ctx.fillStyle = hexA(col, 0.14); ctx.fill();
        ctx.strokeStyle = hexA(col, 0.7); ctx.lineWidth = 1; ctx.stroke();

        // 相机三角符号（随缩放同步）
        ctx.fillStyle = col;
        ctx.beginPath();
        ctx.moveTo(x, y - 6 * k); ctx.lineTo(x + 5.5 * k, y + 4 * k); ctx.lineTo(x - 5.5 * k, y + 4 * k);
        ctx.closePath(); ctx.fill();
        ctx.font = Math.max(9, Math.round(10 * k)) + 'px "Microsoft YaHei", system-ui, sans-serif';
        ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
        ctx.fillText(cm.name, x + 9 * k, y + 22 * k);   // 下移：避免与同址雷达标牌重叠
      }
    }

    /** 频谱侦测设备：按自身 coord 精确定位（菱形符号 + 标牌）。
        侦测范围圈（虚线）已按 2026-09-16 反馈移除：大半径虚线圆弧会被
        误认为"扫描线左侧的虚线"。 */
    _drawSpectrums(ctx, T) {
      const f = this.opts.deviceFilter || 'all';
      const k = this._devK();
      for (const sp of this.devices.spectrums || []) {
        if (!sp.coord) continue;
        if (f === 'none') continue;
        if (f.indexOf('radar:') === 0 || f.indexOf('camera:') === 0 || f.indexOf('area:') === 0) continue;
        if (f.indexOf('spectrum:') === 0 && f.slice(9) !== sp.id) continue;
        const [x, y] = this.toScreen(sp.coord.lat, sp.coord.lon, 0, 0);
        const online = sp.online;
        const col = online ? '#b388ff' : '#5a6b80';

        // 菱形符号（随缩放同步）
        ctx.save();
        ctx.translate(x, y); ctx.rotate(Math.PI / 4);
        ctx.fillStyle = col;
        ctx.fillRect(-4.2 * k, -4.2 * k, 8.4 * k, 8.4 * k);
        if (sp.jammer) {           // 带反制能力 → 外圈红色描边
          ctx.strokeStyle = 'rgba(255,59,48,.9)'; ctx.lineWidth = 1.6;
          ctx.strokeRect(-6.4 * k, -6.4 * k, 12.8 * k, 12.8 * k);
        }
        ctx.restore();

        // 标牌
        ctx.font = Math.max(9, Math.round(10 * k)) + 'px "Microsoft YaHei", system-ui, sans-serif';
        ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
        ctx.fillStyle = col;
        ctx.fillText(sp.jammer ? sp.name + ' · 反制' : (sp.name || '侦测'), x + 9 * k, y - 7 * k);
      }
    }

    _drawPins(ctx, T) {
      for (const p of this.pins) {
        const [x, y] = this.toScreen(p.lat, p.lon, 0, 0);
        ctx.fillStyle = '#ffd166';
        ctx.beginPath(); ctx.arc(x, y, 4, 0, Math.PI * 2); ctx.fill();
      }
    }

    _drawTracks(ctx, T) {
      const sel = this.opts.selected;
      let drawn = 0;
      for (const [id, e] of this.tracks) {
        const t = e.cur;
        if (!t) continue;
        if (this.opts.typeFilter.includes(t.typeIdx)) continue;
        if (!this.opts.showUnresolved && t.flag === 1) continue;
        if (++drawn > 900) break;

        const st = TYPE_STYLE[t.typeIdx] || TYPE_STYLE[0];
        // 驻留期渐隐（2026-09-16 闪烁修复）：按墙钟时间 —— 最后上报后 1.5s 宽限内
        // 全亮（偶发丢帧不再变暗），之后线性渐隐至 0.15，驻留期满移除。
        const durS = Math.max(2, Number(this.opts.trackDuration) || 12);
        const dwellMs = durS * 1000, GRACE_MS = 1500;
        const gapMs = Date.now() - (e.seenWall || 0);
        if (gapMs > dwellMs) { this.tracks.delete(id); continue; }
        const alpha = gapMs > GRACE_MS
          ? Math.max(0.15, 1 - (gapMs - GRACE_MS) / Math.max(1, dwellMs - GRACE_MS))
          : 1;
        const isSel = sel === t.id;
        const col = isSel ? T.sel : st.color;

        // 轨迹线（2026-09-16 终版：连成一条「从出现到消失」的完整坐标线）——
        // ①历史点逐点连线成一条完整轨迹线（不再按点数截断，避免尾端被裁造成"整条线在动"）；
        // ②覆盖目标自出现至消失的全部历史点；
        // ③线宽（2026-09-16 加宽）：普通 2.2px / 选中 2.8px，round 连接，随驻留期渐隐。
        if (this.opts.showTail && e.points.length > 1) {
          ctx.beginPath();
          for (let i = 0; i < e.points.length; i++) {
            const p = e.points[i];
            const xy = this.opts.mode === 'PPI'
              ? this.toScreen(0, 0, p.dist, p.azi)
              : this.toScreen(p.lat, p.lon, 0, 0);
            if (i === 0) ctx.moveTo(xy[0], xy[1]); else ctx.lineTo(xy[0], xy[1]);
          }
          ctx.lineJoin = 'round'; ctx.lineCap = 'round';
          ctx.strokeStyle = hexA(col, (isSel ? 1 : 0.9) * alpha);
          ctx.lineWidth = isSel ? 2.8 : 2.2;   // 2026-09-16 加宽：1.2/1.6 → 2.2/2.8（更清晰）
          ctx.stroke();
        }

        const [x, y] = this.opts.mode === 'PPI'
          ? this.toScreen(0, 0, t.distance, t.azimuth)
          : this.toScreen(t.lat, t.lon, 0, 0);

        // 速度矢量（目标"带点的小尾巴"）已按 2026-09-16 反馈整体移除：
        // 只保留航迹尾线；目标图形本身就压在航迹最新点上（见下）。

        // 航迹符号：按目标类别显示专属图形（无人机四旋翼 / 鸟·鸟群飞鸟 / 民航飞机 / 人 / 车）
        // 图形绘制在航迹最新一个点上：e.cur 与 e.points 的尾点同源（pushFrame 同帧写入），
        // 因此图形恒压在航迹最前端，与最新航迹点严格重合。
        ctx.save();
        ctx.globalAlpha = alpha;
        const s = isSel ? 7.5 : 6;
        this._drawGlyph(ctx, t.typeIdx, x, y, s, col, isSel);
        // 无人机告警脉冲外环已按 2026-09-16 反馈移除（红色圆框不再显示）
        if (isSel) {
          ctx.strokeStyle = T.sel; ctx.lineWidth = 1.2;
          ctx.beginPath();
          ctx.rect(x - s - 6, y - s - 6, (s + 6) * 2, (s + 6) * 2);
          ctx.stroke();
        }
        ctx.restore();

        // 标牌：所有侦测到的目标统一显示「目标类型 + 批号」（2026-09-16 需求：
        // 此前民航/鸟群/未识别等受缩放条件限制不显示，现全部显示，选中加粗）
        if (this.opts.showLabel) {
          const darkTheme = this.opts.theme !== 'light';
          const label = `${t.type || ''} ${t.id || ''}`.trim();
          if (label) {
            ctx.save();
            // 标牌字体（2026-09-16 需求）：微软雅黑 + 加粗，全部目标统一
            ctx.font = 'bold 12px "Microsoft YaHei", "微软雅黑", system-ui, sans-serif';
            ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
            const lx = x + s + 6, ly = y;
            ctx.fillStyle = darkTheme ? col : darken(col, 0.35);
            ctx.fillText(label, lx, ly);
            ctx.restore();
          }
        }
      }
    }

    /**
     * 类别专属图形（typeIdx 对应原程序 pqtargetmodeldata.cpp 枚举）：
     *   0/7 三角(未识别/未知) · 1 人 · 2 车 · 3 四旋翼无人机 · 4 鸟 · 5 鸟群 · 6 民航飞机
     */
    _drawGlyph(ctx, typeIdx, x, y, s, col, isSel) {
      ctx.strokeStyle = col; ctx.lineWidth = isSel ? 1.9 : 1.4;
      ctx.lineJoin = 'round'; ctx.lineCap = 'round';
      ctx.fillStyle = hexA(col, isSel ? 0.85 : 0.62);
      if (typeIdx === 3) {
        // 四旋翼无人机：机身 + 四臂 + 旋翼
        ctx.beginPath();
        ctx.moveTo(x - s * 0.55, y - s * 0.55); ctx.lineTo(x + s * 0.55, y + s * 0.55);
        ctx.moveTo(x + s * 0.55, y - s * 0.55); ctx.lineTo(x - s * 0.55, y + s * 0.55);
        ctx.stroke();
        ctx.beginPath(); ctx.rect(x - s * 0.42, y - s * 0.42, s * 0.84, s * 0.84);
        ctx.fill(); ctx.stroke();
        for (const [cx, cy] of [[x - s, y - s], [x + s, y - s], [x - s, y + s], [x + s, y + s]]) {
          ctx.beginPath(); ctx.arc(cx, cy, s * 0.4, 0, Math.PI * 2); ctx.stroke();
        }
      } else if (typeIdx === 4 || typeIdx === 5) {
        // 鸟：体+头+喙+尾+翅；鸟群 = 三只小鸟编队
        if (typeIdx === 4) this._bird(ctx, x, y, s);
        else {
          this._bird(ctx, x - s * 0.85, y - s * 0.5, s * 0.52);
          this._bird(ctx, x + s * 0.9, y - s * 0.4, s * 0.52);
          this._bird(ctx, x, y + s * 0.55, s * 0.52);
        }
      } else if (typeIdx === 6) {
        // 民航：机身 + 后掠翼 + 尾翼
        ctx.beginPath();
        ctx.moveTo(x, y - s * 1.35);
        ctx.lineTo(x + s * 0.28, y - s * 0.35);
        ctx.lineTo(x + s * 1.35, y + s * 0.3);
        ctx.lineTo(x + s * 1.35, y + s * 0.58);
        ctx.lineTo(x + s * 0.22, y + s * 0.28);
        ctx.lineTo(x + s * 0.3, y + s * 0.95);
        ctx.lineTo(x + s * 0.62, y + s * 1.2);
        ctx.lineTo(x, y + s);
        ctx.lineTo(x - s * 0.62, y + s * 1.2);
        ctx.lineTo(x - s * 0.3, y + s * 0.95);
        ctx.lineTo(x - s * 0.22, y + s * 0.28);
        ctx.lineTo(x - s * 1.35, y + s * 0.58);
        ctx.lineTo(x - s * 1.35, y + s * 0.3);
        ctx.lineTo(x - s * 0.28, y - s * 0.35);
        ctx.closePath(); ctx.fill(); ctx.stroke();
      } else if (typeIdx === 1) {
        // 人：头 + 肩身
        ctx.beginPath(); ctx.arc(x, y - s * 0.6, s * 0.42, 0, Math.PI * 2); ctx.fill();
        ctx.beginPath();
        ctx.moveTo(x - s * 0.75, y + s * 0.95);
        ctx.quadraticCurveTo(x - s * 0.75, y - s * 0.12, x, y - s * 0.12);
        ctx.quadraticCurveTo(x + s * 0.75, y - s * 0.12, x + s * 0.75, y + s * 0.95);
        ctx.closePath(); ctx.fill();
      } else if (typeIdx === 2) {
        // 车：座舱 + 车身 + 车轮
        ctx.beginPath();
        ctx.rect(x - s * 0.62, y - s * 0.85, s * 1.24, s * 0.75);
        ctx.rect(x - s * 1.12, y - s * 0.2, s * 2.24, s * 0.95);
        ctx.fill(); ctx.stroke();
        ctx.fillStyle = col;
        ctx.beginPath(); ctx.arc(x - s * 0.62, y + s * 0.82, s * 0.28, 0, Math.PI * 2); ctx.fill();
        ctx.beginPath(); ctx.arc(x + s * 0.62, y + s * 0.82, s * 0.28, 0, Math.PI * 2); ctx.fill();
      } else {
        // 未识别 / 未知：三角
        ctx.beginPath();
        ctx.moveTo(x, y - s * 1.05);
        ctx.lineTo(x + s * 1.05, y + s * 0.85);
        ctx.lineTo(x - s * 1.05, y + s * 0.85);
        ctx.closePath(); ctx.fill(); ctx.stroke();
      }
    }

    /** 飞鸟轮廓（体 + 头 + 喙 + 尾 + 翅），供 鸟/鸟群 复用 */
    _bird(ctx, x, y, s) {
      ctx.beginPath();
      ctx.ellipse(x, y, s * 0.95, s * 0.5, 0, 0, Math.PI * 2);
      ctx.moveTo(x + s * 1.35, y - s * 0.18);
      ctx.arc(x + s * 0.95, y - s * 0.28, s * 0.4, 0, Math.PI * 2);
      ctx.moveTo(x + s * 1.28, y - s * 0.42);
      ctx.lineTo(x + s * 1.85, y - s * 0.52);
      ctx.lineTo(x + s * 1.32, y - s * 0.05);
      ctx.closePath();
      ctx.moveTo(x - s * 0.9, y + s * 0.05);
      ctx.lineTo(x - s * 1.7, y - s * 0.4);
      ctx.lineTo(x - s * 1.55, y + s * 0.5);
      ctx.closePath();
      ctx.moveTo(x - s * 0.15, y - s * 0.25);
      ctx.lineTo(x - s * 0.55, y - s * 1.35);
      ctx.lineTo(x + s * 0.5, y - s * 0.4);
      ctx.closePath();
      ctx.fill(); ctx.stroke();
    }

    _drawScaleBar(ctx, T) {
      // QGVWidgetScale：左下角比例尺
      const scale = this._scalePPI();
      if (!scale) return;
      const targets = [100, 200, 500, 1000, 2000, 5000, 10000, 20000, 50000];
      let m = 1000;
      for (const t of targets) { if (t * scale <= 160) m = t; }
      const px = m * scale;
      const x0 = 16, y0 = this.H - 26;
      ctx.strokeStyle = T.text; ctx.lineWidth = 1.4;
      ctx.beginPath();
      ctx.moveTo(x0, y0 - 5); ctx.lineTo(x0, y0); ctx.lineTo(x0 + px, y0); ctx.lineTo(x0 + px, y0 - 5);
      ctx.stroke();
      ctx.font = '11px ui-monospace, Consolas, monospace';
      ctx.textAlign = 'left'; ctx.textBaseline = 'bottom';
      ctx.fillStyle = T.text;
      ctx.fillText(fmtDist(m), x0 + px + 6, y0);
      ctx.fillStyle = T.textDim;
      ctx.fillText(this.opts.mode === 'PPI' ? 'PPI 极坐标' : 'GEO 地理坐标', x0, y0 - 10);
    }

    _drawCursorInfo(ctx, T) {
      // 鼠标移动十字线已取消（需求变更）；鼠标位置信息仍显示在左下角信息栏
    }

    /** 指北图示（2026-09-16 需求）：主页面左上角常驻小指北针。
     *  PPI / GEO 两种模式均为北朝上投影（正北 = 屏幕正上方），
     *  箭头指上 + "N" 标识；配色随主题（箭头用雷达同色相，文字用主题前景色）。
     *  位置避开：左缘手柄（垂直居中）、顶部标题（水平居中）、右上图层卡。 */
    _drawNorthIndicator(ctx, T) {
      const x = 46;                  // 中轴
      const yTip = 26;               // 箭头顶点
      ctx.save();
      ctx.lineCap = 'round'; ctx.lineJoin = 'round';
      // 箭杆（正北方向 = 屏幕正上方）
      ctx.strokeStyle = T.textDim;
      ctx.lineWidth = 1.6;
      ctx.beginPath();
      ctx.moveTo(x, yTip + 36);
      ctx.lineTo(x, yTip + 12);
      ctx.stroke();
      // 箭头（实心三角，指向上）
      ctx.fillStyle = T.radar;
      ctx.beginPath();
      ctx.moveTo(x, yTip);
      ctx.lineTo(x - 6.5, yTip + 14);
      ctx.lineTo(x, yTip + 10);
      ctx.lineTo(x + 6.5, yTip + 14);
      ctx.closePath();
      ctx.fill();
      // "N" 标识（罗盘惯例：N 在箭头正上方）
      ctx.fillStyle = T.text;
      ctx.font = 'bold 12px ui-monospace, Consolas, monospace';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'bottom';
      ctx.fillText('N', x, yTip - 6);
      ctx.restore();
    }

    /* ---------------- 交互 ---------------- */
    _onMove(ev) {
      const r = this.cv.getBoundingClientRect();
      const x = ev.clientX - r.left, y = ev.clientY - r.top;

      // 拖拽平移：GEO 移动地理中心；PPI 整体平移雷达画面（像素偏移）
      if (this._pan) {
        if (this._pan.mode === 'GEO') {
          const scale = this._scalePPI();
          const c0 = this._pan.c;
          const mPerLat = 111320;
          const mPerLon = 111320 * Math.cos(c0.lat * RAD);
          this.opts.center = {
            lat: c0.lat + (y - this._pan.y) / scale / mPerLat,
            lon: c0.lon - (x - this._pan.x) / scale / mPerLon,
          };
        } else {
          this._panPx = {
            x: this._pan.p.x + (x - this._pan.x),
            y: this._pan.p.y + (y - this._pan.y),
          };
        }
        if (Math.hypot(x - this._pan.x, y - this._pan.y) > 3) this._panMoved = true;
      }

      const geo = this.fromScreen(x, y);
      const c = this.opts.center;
      const mPerLat = 111320, mPerLon = 111320 * Math.cos(c.lat * RAD);
      const dy = (geo.lat - c.lat) * mPerLat;
      const dx = (geo.lon - c.lon) * mPerLon;
      const dist = Math.hypot(dx, dy);
      const azi = (Math.atan2(dx, dy) / RAD + 360) % 360;
      this.mouse = { x, y, lat: geo.lat, lon: geo.lon, dist, azi };

      // 命中最邻近航迹（命中半径 20px，便于点选）
      let best = null, bd = 20;
      for (const [id, e] of this.tracks) {
        const t = e.cur; if (!t) continue;
        const xy = this.opts.mode === 'PPI'
          ? this.toScreen(0, 0, t.distance, t.azimuth)
          : this.toScreen(t.lat, t.lon, 0, 0);
        const d = Math.hypot(xy[0] - x, xy[1] - y);
        if (d < bd) { bd = d; best = t; }
      }
      this.hover = best;
      // 手型光标：悬停目标 → pointer；其余（含 PPI）→ grab；拖拽中 → grabbing
      this.cv.style.cursor = this._pan ? 'grabbing' : (best ? 'pointer' : 'grab');
      if (this.opts.onHover) this.opts.onHover(best, this.mouse);
    }

    _onLeave() { this.mouse = null; this.hover = null; if (this.opts.onHover) this.opts.onHover(null, null); }

    _onClick() {
      if (this._panMoved) { this._panMoved = false; return; }   // 拖拽平移后不触发选中
      if (this.opts.onSelect) this.opts.onSelect(this.hover, this.mouse);
    }

    addPin(lat, lon) { this.pins.push({ lat, lon }); if (this.pins.length > 40) this.pins.shift(); }
    clearPins() { this.pins = []; }

    /** 计算适合当前所有目标的量程（PPI 对齐档位按钮，且不超过雷达威力圈） */
    autoRange() {
      let max = 3000;
      for (const e of this.tracks.values()) if (e.cur) max = Math.max(max, e.cur.distance);
      const ppi = this.opts.mode === 'PPI';
      const steps = ppi
        ? [3000, 6000, 12000, 20000]
        : [3000, 6000, 12000, 20000, 30000, 50000];
      for (const s of steps) if (max <= s * 0.86) { this.opts.range = s; return s; }
      this.opts.range = ppi ? 20000 : 50000;
      return this.opts.range;
    }
  }

  /* ---------------- 工具 ---------------- */
  function hexA(hex, a) {
    if (!hex) return `rgba(255,255,255,${a})`;
    if (hex.startsWith('rgba')) return hex;
    const h = hex.replace('#', '');
    const n = h.length === 3
      ? h.split('').map(c => parseInt(c + c, 16))
      : [parseInt(h.slice(0, 2), 16), parseInt(h.slice(2, 4), 16), parseInt(h.slice(4, 6), 16)];
    return `rgba(${n[0]},${n[1]},${n[2]},${a})`;
  }

  /** 把 #rrggbb 颜色按比例调暗（k∈[0,1)，越大越暗）——亮色主题下保证标牌文字可读 */
  function darken(hex, k) {
    const h = String(hex || '').replace('#', '');
    const n = h.length === 3
      ? h.split('').map(c => parseInt(c + c, 16))
      : [parseInt(h.slice(0, 2), 16), parseInt(h.slice(2, 4), 16), parseInt(h.slice(4, 6), 16)];
    if (n.some(isNaN)) return hex;
    return 'rgb(' + n.map(v => Math.max(0, Math.round(v * (1 - k)))).join(',') + ')';
  }

  global.TacticalView = TacticalView;
  global.TACTICAL = { TYPE_STYLE, THEMES, THREAT_COLOR, fmtDist, dms, hexA };
})(window);
