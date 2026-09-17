/* ==========================================================================
   功能面板 (Dock Panels)
   --------------------------------------------------------------------------
   对应原 Qt 程序右侧各组面板：
     targetInfo  → AlarmInfoPanel「实时目标信息」+ 侦测数据 / 解析数据 / UV信息
     alarmInfo   → AlarmInfoPanel「实时报警信息 / 警区查询 / 历史Cfar点查询 / 历史轨迹查询」
     radars      → RadarListPanel「雷达列表」+ NewRadarFrame「雷达设置」
     cameras     → CameraListPanel + CameraPreviewPanel「光电显示 & 控制」
     alarmArea   → AlarmAreaPanel「警区列表 / 警区设置」
     spectrum    → SpectrumControlPanel / SpectrumListPanel「侦测反制」
     playback    → PlaybackListPanel「数据回放」
     config      → SystemConfigWidget「系统设置」
   ========================================================================== */
(function (global) {
  'use strict';

  const T = () => global.TACTICAL;
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, c => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const fmtD = (m) => T().fmtDist(m);

  let ctx = null;      // 应用上下文（由 app.js 注入）
  let activePane = 'targetInfo';

  /* ========================================================================
     通用 UI 片段
     ======================================================================== */
  function card(title, icon, body, right) {
    return `<div class="card">
      <div class="card-h">
        <svg viewBox="0 0 24 24"><use href="#${icon}"/></svg>
        <span>${esc(title)}</span><span class="grow"></span>${right || ''}
      </div>
      <div class="card-b">${body}</div>
    </div>`;
  }

  function kv(pairs) {
    return '<dl class="kv">' + pairs.map(([k, v, hi]) =>
      `<dt>${esc(k)}</dt><dd class="${hi ? 'hi' : ''}">${v == null || v === '' ? '-' : esc(v)}</dd>`
    ).join('') + '</dl>';
  }

  function emptyRow(cols, text) {
    return `<tr><td class="empty txt" colspan="${cols}">${esc(text)}</td></tr>`;
  }

  function levelPill(level, name) {
    return `<span class="lv-bar lv-${level}"></span><span class="pill ${
      ['gray', 'green', 'orange', 'orange', 'red'][level] || 'gray'}">${esc(name)}</span>`;
  }

  function typePill(idx, name) {
    // 颜色与态势图 TYPE_STYLE / 识别库一致（类型码 0~7）
    const cls = { 0: 'gray', 1: 'gold', 2: 'brown', 3: 'red', 4: 'green', 5: 'blue', 6: 'orange', 7: 'gray' }[idx] || 'gray';
    return `<span class="pill ${cls}">${esc(name)}</span>`;
  }

  /* ========================================================================
     1. 目标信息（实时目标 / 侦测数据 / 解析数据 / UV信息）
     ======================================================================== */
  const TargetPane = {
    mount(el) {
      el.innerHTML = `
        <div class="card">
          <div class="card-h"><svg viewBox="0 0 24 24"><use href="#i-target"/></svg>
            <span>实时目标信息</span><span class="grow"></span>
            <span class="mono" style="font-size:11px;color:var(--fg-3)" id="tpCount">0 批</span>
          </div>
          <div class="card-b" style="padding:7px">
            <div class="field-row" style="margin-bottom:6px">
              <select class="inp" id="tpFilterType">
                <option value="">全部类型</option>
                <option value="3">无人机</option>
                <option value="6">民航</option>
                <option value="5">鸟群</option>
                <option value="4">鸟</option>
                <option value="2">车</option>
                <option value="1">人</option>
                <option value="0">未识别</option>
              </select>
              <input class="inp" id="tpSearch" placeholder="批号筛选">
            </div>
            <div class="tbl-wrap" style="max-height:236px">
              <table class="tbl">
                <thead><tr>
                  <th>批号</th><th>类型</th><th>距离(m)</th><th>方位(°)</th><th>高度(m)</th><th>速度(m/s)</th><th>SNR</th>
                </tr></thead>
                <tbody id="tpTbody"><tr><td class="empty txt" colspan="7">等待数据…</td></tr></tbody>
              </table>
            </div>
          </div>
        </div>

        <div class="card" id="tpSelWrap" style="display:none">
          <div class="card-h"><svg viewBox="0 0 24 24"><use href="#i-search"/></svg>
            <span>选中目标详情</span><span class="grow"></span>
            <button class="btn sm ghost" id="tpCamTrack">引导相机</button>
          </div>
          <div class="card-b" id="tpSelBody"></div>
        </div>

        <div class="card">
          <div class="card-h"><svg viewBox="0 0 24 24"><use href="#i-wave"/></svg><span>侦测数据 / 解析数据</span></div>
          <div class="card-b" id="tpDetect"></div>
        </div>

        <div class="card">
          <div class="card-h"><svg viewBox="0 0 24 24"><use href="#i-grid"/></svg><span>UV 信息</span></div>
          <div class="card-b" id="tpUV"></div>
        </div>`;

      el.querySelector('#tpFilterType').onchange = renderTargetTable;
      el.querySelector('#tpSearch').oninput = renderTargetTable;
      el.querySelector('#tpCamTrack').onclick = () => {
        if (!ctx.selectedTrack) return ctx.toast('提示', '请先在地图或列表中选择一个目标');
        const cam = (ctx.devices.regions[0] || {}).cameras?.[0];
        if (!cam) return ctx.toast('提示', '暂无光电设备');
        global.API.cameraTrack(cam.id, ctx.selectedTrack.id).then(() => {
          ctx.toast('光电', `相机跟踪[Track:${ctx.selectedTrack.id}]，已引导 ${cam.name}`);
          Panels.refresh();
        }).catch(e => ctx.toast('错误', e.message, 'error'));
      };
    },
    update() { renderTargetTable(); renderSelected(); renderDetect(); },
  };

  function renderTargetTable() {
    const el = document.getElementById('tpTbody');
    if (!el) return;
    const f = ctx.frame;
    const list = (f && f.tracks) || [];
    const sel = ctx.selectedTrack;
    const ft = document.getElementById('tpFilterType');
    const sq = document.getElementById('tpSearch');
    const fv = ft ? ft.value : '';
    const qv = sq ? (sq.value || '').trim() : '';

    let rows = list;
    if (fv !== '') rows = rows.filter(t => String(t.typeIdx) === fv);
    if (qv) rows = rows.filter(t => String(t.id).indexOf(qv) >= 0);
    rows = rows.slice().sort((a, b) => a.distance - b.distance);

    const cnt = document.getElementById('tpCount');
    if (cnt) cnt.textContent = list.length + ' 批';

    if (!rows.length) { el.innerHTML = emptyRow(7, list.length ? '无匹配目标' : '等待数据…'); return; }
    el.innerHTML = rows.slice(0, 200).map(t => `
      <tr data-tid="${t.id}" class="${sel && sel.id === t.id ? 'sel' : ''}">
        <td>${t.id}</td>
        <td class="txt">${typePill(t.typeIdx, t.type)}</td>
        <td>${fmtD(t.distance).replace(' km', 'k')}</td>
        <td>${t.azimuth.toFixed(1)}</td>
        <td>${t.height.toFixed(1)}</td>
        <td>${t.speed.toFixed(2)}</td>
        <td>${t.snr.toFixed(1)}</td>
      </tr>`).join('');

    // 单击行即选定目标：事件委托绑定在 tbody 上（tbody 不随行重建替换），
    // 行节点被每帧重建也不会丢监听 —— 杜绝"点一次没反应、要再点一次"的体验
    if (!el.__rowDelegated) {
      el.__rowDelegated = true;
      el.addEventListener('click', (ev) => {
        const tr = ev.target.closest('tr[data-tid]');
        if (!tr) return;
        const f = ctx.frame;
        let rws = (f && f.tracks) || [];
        const ftEl = document.getElementById('tpFilterType');
        const sqEl = document.getElementById('tpSearch');
        if (ftEl && ftEl.value !== '') rws = rws.filter(t => String(t.typeIdx) === ftEl.value);
        if (sqEl && (sqEl.value || '').trim()) rws = rws.filter(t => String(t.id).indexOf(sqEl.value.trim()) >= 0);
        rws = rws.slice().sort((a, b) => a.distance - b.distance);
        const t = rws.find(x => String(x.id) === tr.dataset.tid);
        if (t) { ctx.selectTrack(t); renderTargetTable(); renderSelected(); renderDetect(); }
      });
    }
  }

  function renderSelected() {
    const t = ctx.selectedTrack;
    const wrap = document.getElementById('tpSelWrap');
    const body = document.getElementById('tpSelBody');
    if (!wrap || !body) return;
    if (!t) { wrap.style.display = 'none'; return; }
    wrap.style.display = '';
    const rcs = t.rcs > 0 ? t.rcs.toFixed(3) + ' m²' : '-';
    body.innerHTML = kv([
      ['批号 (Track)', String(t.id)],
      ['类型', typePill(t.typeIdx, t.type)],
      ['所属雷达', t.radarName || ctx.primaryRadarName || '-'],
      ['距离(m)', t.distance.toFixed(2), true],
      ['方位(°)', t.azimuth.toFixed(3)],
      ['俯仰(°)', t.pitch.toFixed(4)],
      ['高度(m)', t.height.toFixed(2)],
      ['速度(m/s)', t.speed.toFixed(3)],
      ['速度方向(°)', t.speedDir.toFixed(2)],
      ['信噪比 SNR', t.snr.toFixed(2)],
      ['RCS', rcs],
      ['坐标(纬度,经度)', t.lat.toFixed(6) + ', ' + t.lon.toFixed(6)],
    ]);
  }

  function renderDetect() {
    const el = document.getElementById('tpDetect');
    if (!el) return;
    const t = ctx.selectedTrack || (ctx.frame && ctx.frame.tracks && ctx.frame.tracks[0]);
    if (!t) { el.innerHTML = '<div style="color:var(--fg-3);font-size:12px">无数据</div>'; return; }
    el.innerHTML = kv([
      ['数据来源', t.flag === 1 ? '原始侦测包' : '解析后目标'],
      ['RI', t.ri == null ? '—' : t.ri],
      ['DI', t.di == null ? '—' : t.di],
      ['波位 Beam', t.beam == null ? '—' : t.beam],
      ['多普勒', t.doppler == null ? '—' : t.doppler],
      ['谱宽 DW', t.dw == null ? '—' : t.dw],
      ['脉冲 Pulse', t.pulse == null ? '—' : t.pulse],
    ]);
  }

  /* ========================================================================
     2. 报警信息（实时报警 / 警区查询 / 历史Cfar点查询 / 历史轨迹查询）
     ======================================================================== */
  const AlarmPane = {
    mount(el) {
      const areas = allAreas();
      el.innerHTML = `
        <div class="card">
          <div class="card-h"><svg viewBox="0 0 24 24"><use href="#i-alarm"/></svg>
            <span>实时报警信息</span><span class="grow"></span>
            <button class="btn sm ghost" id="alClear">清空</button>
          </div>
          <div class="card-b" style="padding:7px">
            <div class="field-row" style="margin-bottom:6px">
              <select class="inp" id="alLevel">
                <option value="">全部等级</option>
                <option value="4">紧急</option><option value="3">高</option>
                <option value="2">中</option><option value="1">低</option>
              </select>
              <select class="inp" id="alType">
                <option value="">全部类型</option>
                <option value="无人机">无人机</option>
                <option value="民航">民航</option>
                <option value="鸟群">鸟群</option><option value="鸟">鸟</option>
                <option value="车">车</option><option value="人">人</option>
                <option value="未识别">未识别</option>
              </select>
              <label class="chk" title="开启后告警不再弹出提示，仅保留角标与列表">
                <input type="checkbox" id="alQuiet"> 静默提示
              </label>
            </div>
            <div class="tbl-wrap" style="max-height:260px">
              <table class="tbl">
                <thead><tr><th>序号</th><th>报警ID</th><th>轨迹ID</th><th>类型</th><th>等级</th><th>开始时间</th><th>雷达</th><th>警区</th></tr></thead>
                <tbody id="alTbody"><tr><td class="empty txt" colspan="8">暂无报警</td></tr></tbody>
              </table>
            </div>
          </div>
        </div>

        <div class="card">
          <div class="card-h"><svg viewBox="0 0 24 24"><use href="#i-search"/></svg><span>警区查询</span></div>
          <div class="card-b">
            <div class="field-row">
              <select class="inp" id="qArea"><option value="">全部警区</option>${
                areas.map(a => `<option value="${a.id}">${esc(a.name)}</option>`).join('')}</select>
              <input class="inp mono" id="qLimit" value="100" title="条数上限">
            </div>
            <div class="field-row" style="margin-top:8px">
              <input class="inp mono" id="qStart" placeholder="开始 2026-01-24 21:47:14">
              <input class="inp mono" id="qEnd" placeholder="结束 2026-01-24 22:00:00">
            </div>
            <div class="btn-group" style="margin-top:9px">
              <button class="btn primary" id="qRun"><svg viewBox="0 0 24 24"><use href="#i-search"/></svg>查询</button>
              <button class="btn" id="qNow">最近10分钟</button>
              <button class="btn" id="qCfar">历史Cfar点查询</button>
              <button class="btn" id="qTrack">历史轨迹查询</button>
            </div>
            <div id="qResult" style="margin-top:9px"></div>
          </div>
        </div>`;

      el.querySelector('#alClear').onclick = () => {
        global.API.clearAlarms().then(r => { ctx.alarms = []; Panels.refresh(); ctx.toast('报警', `已清空 ${r.cleared} 条报警记录`); });
      };
      el.querySelector('#alLevel').onchange = renderAlarmTable;
      el.querySelector('#alType').onchange = renderAlarmTable;
      const qk = el.querySelector('#alQuiet');
      if (qk) {
        qk.checked = ctx.alertMode && ctx.alertMode !== 'flash';
        qk.onchange = () => {
          if (ctx.setAlertMode) ctx.setAlertMode(qk.checked ? 'quiet' : 'flash');
        };
      }
      el.querySelector('#qRun').onclick = () => runQuery(el, 'area');
      el.querySelector('#qNow').onclick = () => {
        const now = Date.now();
        el.querySelector('#qStart').value = toStr(now - 10 * 60 * 1000);
        el.querySelector('#qEnd').value = toStr(now + 60000);
        runQuery(el, 'area');
      };
      el.querySelector('#qCfar').onclick = () => runQuery(el, 'cfar');
      el.querySelector('#qTrack').onclick = () => runQuery(el, 'track');
    },
    update() { renderAlarmTable(); },
  };

  function allAreas() {
    const out = [];
    (ctx.devices.regions || []).forEach(r => (r.alarmAreas || []).forEach(a => out.push(a)));
    return out;
  }

  function toStr(ms) {
    const d = new Date(ms);
    const p = n => String(n).padStart(2, '0');
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
  }

  let alarmSig = '';
  function renderAlarmTable(force) {
    const el = document.getElementById('alTbody');
    if (!el) return;
    const lv = document.getElementById('alLevel');
    const ty = document.getElementById('alType');
    let rows = ctx.alarms || [];
    if (lv && lv.value) rows = rows.filter(a => a.level >= Number(lv.value));
    if (ty && ty.value) rows = rows.filter(a => a.type === ty.value);
    const view = rows.slice(0, 300);
    // 内容未变化就不重绘：避免每秒多次重建表格导致滚动条跳动、无法点选
    const sig = view.map(a => a.alarmId + ':' + a.endTs).join('|');
    if (!force && sig === alarmSig) return;
    alarmSig = sig;
    if (!view.length) { el.innerHTML = emptyRow(8, '暂无报警'); return; }
    // 记住滚动位置，重绘后还原（用户查看历史告警时不被"顶回顶部"）
    const wrap = el.closest('.tbl-wrap');
    const keepTop = wrap ? wrap.scrollTop : 0;
    const keepFocus = document.activeElement && el.contains(document.activeElement);
    el.innerHTML = view.map((a, i) => `
      <tr data-tid="${a.trackId}">
        <td>${i + 1}</td>
        <td>${a.alarmId}</td>
        <td>${a.trackId}</td>
        <td class="txt">${typePill(a.typeIdx, a.type)}</td>
        <td class="txt">${levelPill(a.level, a.levelName)}</td>
        <td>${new Date(a.startTs).toLocaleTimeString('zh-CN', { hour12: false })}</td>
        <td class="txt">${esc(a.radarName)}</td>
        <td class="txt">${esc(a.areaName)}</td>
      </tr>`).join('');
    // 单击行即选定：事件委托绑定在 tbody 上（行重建不丢监听，杜绝点击被吞）
    el.__alarmView = view;
    if (!el.__rowDelegated) {
      el.__rowDelegated = true;
      el.addEventListener('click', (ev) => {
        const tr = ev.target.closest('tr[data-tid]');
        if (!tr) return;
        const f = ctx.frame;
        const vw = el.__alarmView || [];
        const t = f && f.tracks.find(x => String(x.id) === tr.dataset.tid);
        const a = vw.find(x => String(x.trackId) === tr.dataset.tid);
        if (t) ctx.selectTrack(t);
        else if (a) ctx.toast('报警', `报警 #${a.alarmId} 轨迹 ${a.trackId} 已过期，最新位置 ${a.lat.toFixed(5)}, ${a.lon.toFixed(5)}`);
      });
    }
    if (wrap && keepTop) wrap.scrollTop = keepTop;
    if (keepFocus && el.firstElementChild) { /* 保持键盘焦点在表格内 */ }
  }

  function runQuery(el, kind) {
    const ses = ctx.playbackSession;
    const startS = el.querySelector('#qStart').value.trim();
    const endS = el.querySelector('#qEnd').value.trim();
    const params = {
      session: ses,
      limit: parseInt(el.querySelector('#qLimit').value, 10) || 200,
    };
    if (startS) params.startTs = Date.parse(startS.replace(/-/g, '/'));
    if (endS) params.endTs = Date.parse(endS.replace(/-/g, '/'));
    const box = el.querySelector('#qResult');
    box.innerHTML = '<div style="color:var(--fg-3);font-size:12px">查询中…</div>';

    global.API.playbackData(params).then(r => {
      const pts = r.points || [];
      const label = { area: '警区查询', cfar: '历史Cfar点查询', track: '历史轨迹查询' }[kind];
      if (!pts.length) { box.innerHTML = `<div style="color:var(--fg-3);font-size:12px">${label}：无匹配数据</div>`; return; }

      // 按批号聚合
      const byId = new Map();
      pts.forEach(p => {
        if (!byId.has(p.trackId)) byId.set(p.trackId, []);
        byId.get(p.trackId).push(p);
      });

      const head = `<div style="font-size:11.5px;color:var(--fg-2);margin-bottom:6px">
        ${label} · 命中 <b style="color:var(--accent)">${pts.length}</b> 个点 /
        <b style="color:var(--accent)">${byId.size}</b> 批目标
        <span style="color:var(--fg-3)">（会话 ${esc(r.session ? r.session.name : '-')}）</span></div>`;

      const rows = [...byId.entries()].slice(0, 60).map(([tid, arr]) => {
        const p0 = arr[0], pN = arr[arr.length - 1];
        return `<tr>
          <td>${tid}</td>
          <td class="txt">${typePill(0, pN.type)}</td>
          <td>${arr.length}</td>
          <td>${p0.distance.toFixed(0)}→${pN.distance.toFixed(0)}</td>
          <td>${pN.azimuth.toFixed(1)}</td>
          <td>${pN.height.toFixed(0)}</td>
          <td>${pN.speed.toFixed(1)}</td>
          <td>${new Date(p0.ts).toLocaleTimeString('zh-CN', { hour12: false })}</td>
        </tr>`;
      }).join('');

      box.innerHTML = head + `<div class="tbl-wrap" style="max-height:220px">
        <table class="tbl"><thead><tr>
          <th>轨迹ID</th><th>类型</th><th>点数</th><th>距离(m)</th><th>方位(°)</th><th>高度(m)</th><th>速度(m/s)</th><th>首帧</th>
        </tr></thead><tbody>${rows}</tbody></table></div>`;

      ctx.toast(label, `命中 ${pts.length} 个点，覆盖 ${byId.size} 批目标`);
    }).catch(e => { box.innerHTML = `<div style="color:var(--danger);font-size:12px">查询失败：${esc(e.message)}</div>`; });
  }

  /* ========================================================================
     3. 雷达列表 / 雷达设置
     ======================================================================== */
  const RadarPane = {
    mount(el) {
      el.innerHTML = `
        <div class="card">
          <div class="card-h"><svg viewBox="0 0 24 24"><use href="#i-radar"/></svg>
            <span>雷达列表</span><span class="grow"></span></div>
          <div class="card-b" style="padding:7px">
            <div class="tbl-wrap" style="max-height:280px">
              <table class="tbl"><thead><tr>
                <th>名称</th><th>型号</th><th>IP</th><th>端口</th><th>状态</th><th>探测威力</th><th>目标数</th>
              </tr></thead><tbody id="rdTbody"></tbody></table>
            </div>
          </div>
        </div>
        <div id="rdDetail"></div>`;
      // 「添加雷达」按钮已按 2026-09-16 需求移至「设备管理」菜单（dmAddRadar）
    },
    update() { renderRadarList(); renderRadarDetail(); },
  };

  /* ========================================================================
     3.5 设备管理：设备添加 + 平台监听（自左侧雷达列表迁入）
     ======================================================================== */
  const DeviceMgrPane = {
    mount(el) {
      el.innerHTML = `
        <div class="card">
          <div class="card-h"><svg viewBox="0 0 24 24"><use href="#i-plus"/></svg><span>设备添加</span></div>
          <div class="card-b btn-group">
            <button class="btn primary" id="dmAddRadar"><svg viewBox="0 0 24 24"><use href="#i-radar"/></svg>添加雷达</button>
            <button class="btn primary" id="dmAddCamera"><svg viewBox="0 0 24 24"><use href="#i-camera"/></svg>添加光电</button>
          </div>
        </div>
        <div class="card">
          <div class="card-h"><svg viewBox="0 0 24 24"><use href="#i-radar"/></svg><span>设备列表</span><span class="grow"></span>
            <span class="pill blue" id="dmDevCount">-</span></div>
          <div class="card-b" id="dmDevList"></div>
        </div>
        <div class="card">
          <div class="card-h"><svg viewBox="0 0 24 24"><use href="#i-link"/></svg>
            <span>平台监听</span><span class="grow"></span>
            <span class="pill blue mono" id="dmListenPort">-</span>
          </div>
          <div class="card-b" id="dmListen"></div>
        </div>`;
      el.querySelector('#dmAddRadar').onclick = () => showRadarForm(null);
      el.querySelector('#dmAddCamera').onclick = () => showCameraForm(null);
      // 设备列表：单击行即选定该设备为监听对象（列表替代下拉，2026-09-16 需求）；
      // 行内「删除」按钮先于行选定处理（2026-09-16 需求：删除自雷达/光电列表移入）
      el.querySelector('#dmDevList').addEventListener('click', (ev) => {
        const delBtn = ev.target.closest('[data-dm-del]');
        if (delBtn) {
          const kind = delBtn.dataset.kind === 'radar' ? 'radar' : 'camera';
          const id = delBtn.dataset.dmDel;
          const regions = ctx.devices.regions || [];
          let name = '';
          for (const r of regions) {
            const it = (kind === 'radar' ? (r.radars || []) : (r.cameras || [])).find(x => x.id === id);
            if (it) { name = it.name; break; }
          }
          if (!confirm(`删除${kind === 'radar' ? '雷达' : '光电'}「${name}」？`)) return;
          global.API.mutate({ op: 'delete', kind, regionId: regionIdOf(id), itemId: id })
            .then(() => {
              ctx.toast('设备管理', '已删除 ' + name);
              if (dmMonId === id) { dmMonId = null; try { localStorage.removeItem('fdad_dm_mon'); } catch (e) { /* ignore */ } }
              ctx.reloadDevices();
            })
            .catch(e => ctx.toast('错误', e.message, 'error'));
          return;
        }
        const row = ev.target.closest('[data-rid]');
        if (!row || !row.dataset.rid) return;
        dmMonId = row.dataset.rid;
        try { localStorage.setItem('fdad_dm_mon', dmMonId); } catch (e) { /* ignore */ }
        this.update();
      });
      this.update();
    },
    update() { renderDeviceMgrList(); renderDeviceMgrListen(); },
  };

  /* 设备列表（右侧面板内）：雷达 + 光电逐行显示，单击行选定监听设备 */
  function renderDeviceMgrList() {
    const el = document.getElementById('dmDevList');
    if (!el) return;
    const cnt = document.getElementById('dmDevCount');
    const regions = ctx.devices.regions || [];
    const rads = regions.flatMap(r => (r.radars || []).map(rd => ({ rd, kind: '雷达' })));
    const cams = regions.flatMap(r => (r.cameras || []).map(c => ({ rd: c, kind: '光电' })));
    if (cnt) cnt.textContent = '雷达 ' + rads.length + ' · 光电 ' + cams.length;
    const all = rads.concat(cams);
    if (!all.length) { el.innerHTML = '<div class="side-empty">暂无设备</div>'; return; }
    el.innerHTML = all.map(({ rd, kind }) => {
      const sel = rd.id === dmMonId && kind === '雷达';
      return `<div class="side-row${sel ? ' sel' : ''}" data-rid="${kind === '雷达' ? esc(rd.id) : ''}"` +
          ` style="cursor:${kind === '雷达' ? 'pointer' : 'default'}">` +
        `<i class="dot" style="background:${rd.online ? '#35e08a' : '#5a6b80'}"></i>` +
        `<span class="txt">${esc(rd.name)} <small style="opacity:.6">${kind} · ${esc((rd.nwk && rd.nwk.ip) || '-')}</small></span>` +
        `<b>${rd.online ? '在线' : '离线'}</b>` +
        // 删除按钮（2026-09-16 需求：自雷达/光电列表面板移至设备管理）
        `<button class="btn sm danger" data-dm-del="${esc(rd.id)}" data-kind="${kind === '雷达' ? 'radar' : 'camera'}"` +
        ` title="删除${kind}">删除</button></div>`;
    }).join('');
  }

  /* 平台监听（2026-09-16 重构）：设备在上方「设备列表」中单击选定，此处只显示
     所选设备的链路状态详情。选中记忆 localStorage（fdad_dm_mon），设备被删后回落第一台。 */
  let dmMonId = null;
  function monKvHtml(r) {
    const pc = r.protocol || {};
    const on = r.online;
    return `<div class="side-kv"><span>链路</span><b>${esc(r.mode || '-')}</b></div>
      <div class="side-kv"><span>收帧/字节</span><b>${r.frames} / ${r.rxBytes}</b></div>
      <div class="side-kv"><span>最后数据</span><b>${r.lastPacketAgo == null ? '-' : r.lastPacketAgo + ' 秒前'}</b></div>
      ${on ? `<div class="side-kv"><span>数据状态</span><b>${r.frames === 0 ? '已连接 · 等待雷达上报' : '正常上报'}</b></div>` : ''}
      <div class="side-kv"><span>协议角色</span><b>${esc(pc.role || '上位机=客户端 · 雷达=服务端')}</b></div>
      <div class="side-kv"><span>帧头/校验</span><b>${esc(pc.frameHead || '0x55AA55AA')} · ${esc(pc.crc || 'CRC16-MODBUS')}</b></div>
      <div class="side-kv"><span>心跳周期</span><b>${esc(pc.heartbeat || '10秒')}</b></div>
      ${r.loggedIn != null ? `<div class="side-kv"><span>登录状态</span><b>${r.loggedIn ? '已登录' : '未登录'}</b></div>` : ''}
      ${r.rxFrameId != null ? `<div class="side-kv"><span>最新数据帧号</span><b>${r.rxFrameId}</b></div>` : ''}
      ${r.lastTargets != null ? `<div class="side-kv"><span>最新帧目标数</span><b>${r.lastTargets}</b></div>` : ''}
      ${r.lastErr ? `<div class="side-kv"><span>最近异常</span><b>${esc(r.lastErr)}</b></div>` : ''}`;
  }
  function renderDeviceMgrListen() {
    const el = document.getElementById('dmListen');
    if (!el) return;
    const rl = ctx.radarLink;
    if (!rl) { el.innerHTML = '<div class="side-empty">链路未启用</div>'; return; }
    document.getElementById('dmListenPort').textContent =
      'TCP:' + rl.listen.tcp + ' / UDP:' + rl.listen.udp;
    const list = rl.radars || [];
    if (!list.length) { el.innerHTML = '<div class="side-empty">暂无雷达</div>'; return; }
    let selId = dmMonId;
    try { selId = selId || localStorage.getItem('fdad_dm_mon'); } catch (e) { /* ignore */ }
    if (!list.some(r => r.id === selId)) selId = list[0].id;
    dmMonId = selId;
    try { localStorage.setItem('fdad_dm_mon', selId); } catch (e) { /* ignore */ }
    const cur = list.find(r => r.id === selId) || list[0];
    // 监听对象在「设备列表」中单击选定；此处仅刷新所选设备的状态详情
    el.innerHTML = `<div style="display:flex;align-items:center;gap:6px;margin:2px 0 6px">
        <i class="dot" style="background:${cur.online ? '#35e08a' : '#5a6b80'}"></i>
        <span class="txt">${esc(cur.name)} <small style="opacity:.6">${esc(cur.target)}</small></span>
        <span class="grow"></span><b>${cur.online ? '在线' : '离线'}</b></div>` + monKvHtml(cur);
  }

  function showCameraForm() {
    ctx.toast('提示', '添加光电：请填写名称、坐标与网络参数（演示版简化入口）');
  }

  function renderRadarList() {
    const el = document.getElementById('rdTbody');
    if (!el) return;
    const rows = [];
    (ctx.devices.regions || []).forEach(r => (r.radars || []).forEach(rd => rows.push({ r, rd })));
    if (!rows.length) { el.innerHTML = emptyRow(7, '暂无雷达'); return; }
    el.innerHTML = rows.map(({ rd }) => `
      <tr data-rid="${rd.id}" class="${ctx.selectedRadarId === rd.id ? 'sel' : ''}">
        <td class="txt">${esc(rd.name)}${rd.source === 'demo' ? ' <span class="pill blue">演示</span>' : ''}</td>
        <td>${esc(rd.model)}</td>
        <td>${esc(rd.nwk.ip)}</td>
        <td>${rd.nwk.port}</td>
        <td class="txt"><span class="pill ${rd.online ? 'green' : 'gray'}">${rd.online ? '在线' : '离线'}</span></td>
        <td>${((rd.detectionRange != null ? rd.detectionRange : rd.detection_range) / 1000).toFixed(0)} km</td>
        <td>${rd.trackCount || 0}</td>
      </tr>`).join('');
    // 单击行即选定雷达：事件委托绑定在 tbody 上（行重建不丢监听）
    if (!el.__rowDelegated) {
      el.__rowDelegated = true;
      el.addEventListener('click', (ev) => {
        const tr = ev.target.closest('tr[data-rid]');
        if (!tr) return;
        ctx.selectedRadarId = tr.dataset.rid;
        renderRadarList(); renderRadarDetail();
        const f = (ctx.devices.regions || []).flatMap(r => r.radars).find(x => x.id === tr.dataset.rid);
        if (f && f.coord) ctx.tactical.opts.center = { lat: f.coord.lat, lon: f.coord.lon };
        if (f) ctx.toast('雷达', `已切换视角至 ${f.name}`);
      });
    }
  }

  function renderRadarDetail() {
    const el = document.getElementById('rdDetail');
    if (!el) return;
    if (!ctx.selectedRadarId) { el.innerHTML = ''; return; }
    const rd = (ctx.devices.regions || []).flatMap(r => r.radars).find(x => x.id === ctx.selectedRadarId);
    if (!rd) { el.innerHTML = ''; return; }
    const hw = rd.hardware || {}, dp = rd.display || {};
    el.innerHTML = card('雷达设置 · ' + rd.name, 'i-radar',
      kv([
        ['雷达名称', rd.name],
        ['雷达型号', rd.model],
        ['序列号 SN', rd.sn],
        ['探测威力', fmtD(rd.detectionRange != null ? rd.detectionRange : rd.detection_range)],
        ['扫描范围', ((rd.azimuthCoverage != null ? rd.azimuthCoverage : rd.azimuth_coverage) || 360).toFixed(1) + '°'],
        ['中心指向', (rd.coord.azi || 0).toFixed(3) + '°'],
        ['坐标', rd.coord.lat.toFixed(6) + ', ' + rd.coord.lon.toFixed(6)],
        ['通信协议', rd.nwk.proto],
        ['IP 地址', rd.nwk.ip],
        ['端口', rd.nwk.port],
        ['工作模式', hw.workingMode],
        ['CFAR 等级', hw.cfar],
        ['频率档位', hw.freq],
        ['扫描范围(°）', hw.scanRangeLow + ' ~ ' + hw.scanRangeHigh],
        ['角度范围(°）', hw.angleRangeLow + ' ~ ' + hw.angleRangeHigh],
        ['高度范围(m)', hw.heightRangeLow + ' ~ ' + hw.heightRangeHigh],
        ['速度范围(m/s)', hw.speedRangeLow + ' ~ ' + hw.speedRangeHigh],
        ['RCS 范围(m²)', hw.rcsRangeLow + ' ~ ' + hw.rcsRangeHigh],
        ['尾迹长度', dp.tail],
        ['帧号', rd.frameNum],
      ]) +
      // 扫描控制（T 系列机扫雷达网络通信协议 v3.0.0：SETREG 写 WORKING_MODE 0x00000401）
      // 周扫档位只做参数选择、不联动开机（2026-09-16 需求）：档位高亮=已选参数，
      // 启动需单独点「开机」；扫描运行中档位仍锁定（协议限制，先待机再换档）
      // ⚠ data-scan 一律是「秒数」，点击后直接写入 hardware.scanRate（全局按 秒/圈 消费）。
      //   协议 0x401 高 8 位的转速码（0x04=360°/s 即周扫1s、0x01=180°/s 即2s、0x03=120°/s 即3s、
      //   0x02=90°/s 即4s）只在 radarlink.send_command 下发时换算，**不得混进 scanRate**
      //   （2026-09-16 修订：周扫1s 曾误写 data-scan="4"，导致扫描线按 4 秒一圈转）。
      `<div class="field" style="margin-top:8px"><label>扫描控制 · WORKING_MODE 0x401（帧头 0x55AA55AA · CRC16-MODBUS）</label>` +
      `<div class="seg" id="rdScanSeg">
         <button data-scan="stop" class="${Number(hw.workingMode) === 0 ? 'on' : ''}">${Number(hw.workingMode) === 0 ? '开机' : '待机'}</button>
         <button data-scan="1" class="${(Number(hw.scanRate) || 2) === 1 ? 'on' : ''}${Number(hw.workingMode) === 0 ? '' : ' locked'}">周扫1s</button>
         <button data-scan="2" class="${(Number(hw.scanRate) || 2) === 2 ? 'on' : ''}${Number(hw.workingMode) === 0 ? '' : ' locked'}">周扫2s</button>
         <button data-scan="3" class="${(Number(hw.scanRate) || 2) === 3 ? 'on' : ''}${Number(hw.workingMode) === 0 ? '' : ' locked'}">周扫3s</button>
       </div></div>` +
      `<div class="btn-group" style="margin-top:10px">
         <button class="btn sm" data-act="edit">配置</button>
       </div>`, '');
    // 详情卡每帧重建（帧号刷新），按钮监听用事件委托绑在稳定的 #rdDetail 容器上，
    // 避免"按下→抬起之间节点被替换 → click 不派发"造成的要点两次才生效
    if (!el.__detailDelegated) {
      el.__detailDelegated = true;
      el.addEventListener('click', (ev) => {
        const cur = (ctx.devices.regions || []).flatMap(r => r.radars)
          .find(x => x.id === ctx.selectedRadarId);
        if (!cur) return;
        const scanBtn = ev.target.closest('#rdScanSeg button[data-scan]');
        if (scanBtn) {
          const hw0 = cur.hardware || (cur.hardware = {});
          const standby = Number(hw0.workingMode) === 0;
          const isToggle = scanBtn.dataset.scan === 'stop';
          // 周扫档位仅待机态可选（2026-09-16 需求）：扫描运行中点击档位
          // 只提示不下发，不直接启动/切换扫描
          if (!isToggle && !standby) {
            ctx.toast('扫描控制', '扫描运行中，请先待机后再选择周扫档位', 'warn');
            return;
          }
          if (!isToggle) {
            // 周扫档位只做参数选择、不联动开机（2026-09-16 需求，批次 44）：
            // 记录所选档位并持久化，启动需单独点击「开机」
            // data-scan = 秒数（1/2/3…），越界/非法值一律回落到 2s，防止协议转速码误入 scanRate
            const prevRate = Number(hw0.scanRate) || 2;
            const picked = Number(scanBtn.dataset.scan);
            hw0.scanRate = (picked >= 1 && picked <= 12) ? picked : 2;
            renderRadarDetail();
            global.API.mutate({ op: 'update', kind: 'radar', regionId: regionIdOf(cur.id),
              itemId: cur.id, item: { hardware: { scanRate: hw0.scanRate } } })
              .then(r => {
                if (!r || !r.ok) {
                  hw0.scanRate = prevRate;                    // 保存失败回滚，不允许假"已选"
                  renderRadarDetail();
                  ctx.toast('警告', (r && r.error) || '档位保存失败（配置未写入）', 'warn');
                  return;
                }
                ctx.toast('扫描控制', '周扫档位已选 ' + hw0.scanRate + 's，点「开机」后按此档启动');
              })
              .catch(e => {
                hw0.scanRate = prevRate; renderRadarDetail();
                ctx.toast('警告', e.message, 'warn');
              });
            return;
          }
          // 待机/开机互切（2026-09-16 需求）：待机态点「开机」→ 按所选档位启动；
          // 扫描态点「待机」→ 下发停止、扫描线停转。
          const act = standby ? 'start' : 'stop';
          const value = act === 'start' ? String(hw0.scanRate || 2) : 'stop';
          global.API.post('/api/radar/command', { radarId: cur.id, action: act, value })
            .then(r => {
              ctx.toast('雷达', r.message || '指令已下发');
              hw0.workingMode = act === 'stop' ? 0 : 1;      // 与实体雷达参数同步
              if (act === 'start') hw0.scanRate = Number(value) || 2;
              // 待机：主界面所有目标立即清除（设备不发送、平台不接收，2026-09-16 需求）
              if (act === 'stop' && ctx.tactical) ctx.tactical.clearTracks();
              renderRadarDetail();   // 重建按钮组：待机↔开机 文案与高亮即时同步
            })
            .catch(e => ctx.toast('错误', e.message, 'error'));
          return;
        }
        if (ev.target.closest('[data-act=edit]')) { showRadarForm(cur); return; }
        // 「删除雷达」已按 2026-09-16 需求移至「设备管理」菜单（设备列表行内删除按钮）
      });
    }
  }

  function regionIdOf(itemId) {
    for (const r of (ctx.devices.regions || [])) {
      const all = [...(r.radars || []), ...(r.cameras || []), ...(r.alarmAreas || []), ...(r.spectrums || [])];
      if (all.some(x => x.id === itemId)) return r.id;
    }
    return (ctx.devices.regions[0] || {}).id;
  }

  function showRadarForm(rd) {
    const models = (ctx.system.radarOption && ctx.system.radarOption.models) || ['BWR-T20'];
    const v = rd || {
      name: '', model: models[models.length - 1], sn: '',
      azimuth_coverage: 360, detection_range: 12000,
      coord: { lat: ctx.tactical.opts.center.lat, lon: ctx.tactical.opts.center.lon, azi: 0 },
      nwk: { ip: '192.168.8.100', port: 5001, proto: 'TCP' },
      hardware: {
        freq: 2, cfar: 1, speed: 0, rcs: 0, workingMode: 1,
        scanRangeLow: 0, scanRangeHigh: 360, angleRangeLow: 0, angleRangeHigh: 360,
        heightRangeLow: -1000, heightRangeHigh: 10000,
        speedRangeLow: 0, speedRangeHigh: 1000, rcsRangeLow: 0, rcsRangeHigh: 10000,
      },
      display: { tail: 60, site: 0, aocLow: 0, aocHigh: 360, pitchWaveLevel: 1, typeFiltering: 0 },
    };
    ctx.modal({
      title: '雷达设置', icon: 'i-radar',
      body: `
        <div class="field"><label>雷达名称 *</label><input class="inp" id="fName" value="${esc(v.name)}"></div>
        <div class="field-row">
          <div class="field"><label>雷达型号</label><select class="inp" id="fModel">${
            models.map(m => `<option ${m === v.model ? 'selected' : ''}>${esc(m)}</option>`).join('')}</select></div>
          <div class="field"><label>序列号 SN</label><input class="inp mono" id="fSn" value="${esc(v.sn)}"></div>
        </div>
        <div class="field-row">
          <div class="field"><label>通信协议</label><select class="inp" id="fProto">
            <option ${v.nwk.proto === 'TCP' ? 'selected' : ''}>TCP</option>
            <option ${v.nwk.proto === 'UDP' ? 'selected' : ''}>UDP</option></select></div>
          <div class="field"><label>IP 地址</label><input class="inp mono" id="fIp" value="${esc(v.nwk.ip)}"></div>
          <div class="field"><label>端口</label><input class="inp mono" id="fPort" value="${v.nwk.port}"></div>
        </div>
        <div class="field-row">
          <div class="field"><label>探测威力(m)</label><input class="inp mono" id="fRange" value="${v.detection_range}"></div>
          <div class="field"><label>扫描范围(°）</label><input class="inp mono" id="fCov" value="${v.azimuth_coverage}"></div>
          <div class="field"><label>中心指向(°）</label><input class="inp mono" id="fAzi" value="${v.coord.azi}"></div>
        </div>
        <div class="field-row">
          <div class="field"><label>纬度</label><input class="inp mono" id="fLat" value="${v.coord.lat}"></div>
          <div class="field"><label>经度</label><input class="inp mono" id="fLon" value="${v.coord.lon}"></div>
        </div>
        <div class="field-row">
          <div class="field"><label>工作模式</label><input class="inp mono" id="fMode" readonly
            title="运行状态由「扫描控制」待机/开机管理，此处仅展示" value="${v.hardware.workingMode}"></div>
          <div class="field"><label>CFAR</label><input class="inp mono" id="fCfar" value="${v.hardware.cfar}"></div>
          <div class="field"><label>频率档位</label><input class="inp mono" id="fFreq" value="${v.hardware.freq}"></div>
        </div>
        <div class="field-row">
          <div class="field"><label>尾迹长度</label><input class="inp mono" id="fTail" value="${v.display.tail}"></div>
          <div class="field"><label>高度下限(m)</label><input class="inp mono" id="fHlo" value="${v.hardware.heightRangeLow}"></div>
          <div class="field"><label>高度上限(m)</label><input class="inp mono" id="fHhi" value="${v.hardware.heightRangeHigh}"></div>
        </div>
        <div style="font-size:11px;color:var(--fg-3);margin-top:4px">
          本地配置与雷达配置不匹配时，以雷达上报参数为准。
        </div>`,
      buttons: [
        { text: '取消', cls: '' },
        {
          text: '保存', cls: 'primary', close: false, onClick: () => {
            const area = document.getElementById('fName');
            const name = area.value.trim();
            if (!name) return ctx.toast('警告', '雷达名称未设置！', 'warn');
            const numOr = (id, fb) => { const n = Number(val(id)); return isFinite(n) ? n : fb; };
            // 只提交表单实际编辑的字段（2026-09-16 修复「保存参数重置已保存数据」）：
            // workingMode/scanRate 等运行状态由扫描控制管理、其余 hardware/display
            // 参数保持现值 —— 后端（server deep_update / 离线 deepMerge）按字段合并，
            // 未提交的字段不会被覆盖。此前每次保存都用硬编码默认值重建整个
            // hardware/display，并把待机(0) 经 `|| 1` 强制成启动(1)。
            const item = {
              name, model: val('fModel'), sn: val('fSn'),
              nwk: { ip: val('fIp'), port: numOr('fPort', 5001), proto: val('fProto'), conv: 0 },
              detection_range: numOr('fRange', 12000),
              azimuth_coverage: numOr('fCov', 360),
              coord: {
                lat: numOr('fLat', 0), lon: numOr('fLon', 0),
                azi: numOr('fAzi', 0),
              },
              hardware: {
                cfar: numOr('fCfar', 1),
                freq: numOr('fFreq', 1),
                heightRangeLow: numOr('fHlo', rd ? rd.hardware.heightRangeLow : -1000),
                heightRangeHigh: numOr('fHhi', rd ? rd.hardware.heightRangeHigh : 10000),
              },
              display: { tail: numOr('fTail', 60) },
            };
            if (!rd) {          // 新增雷达：补全默认 hardware/display（workingMode 默认周扫）
              item.hardware = Object.assign({
                freq: 2, cfar: 1, speed: 0, rcs: 0, workingMode: 1, scanRate: 2,
                scanRangeLow: 0, scanRangeHigh: 360, angleRangeLow: 0, angleRangeHigh: 360,
                heightRangeLow: -1000, heightRangeHigh: 10000,
                speedRangeLow: 0, speedRangeHigh: 1000, rcsRangeLow: 0, rcsRangeHigh: 10000,
              }, item.hardware);
              item.display = Object.assign({
                tail: 60, site: 0, aocLow: 0, aocHigh: 360, pitchWaveLevel: 1, typeFiltering: 0,
              }, item.display);
            }
            const body = rd
              ? { op: 'update', kind: 'radar', regionId: regionIdOf(rd.id), itemId: rd.id, item }
              : { op: 'add', kind: 'radar', regionId: (ctx.devices.regions[0] || {}).id, item };
            global.API.mutate(body)
              .then(r => {
                if (!r || !r.ok) {          // 保存失败必须显式报错，不允许假"已保存"
                  ctx.toast('警告', (r && r.error) || '保存失败（配置未写入）', 'warn');
                  return;
                }
                ctx.closeModal();
                ctx.toast('雷达', '雷达配置已保存（持久化，重启不丢失）');
                ctx.reloadDevices();
              })
              .catch(e => ctx.toast('警告', e.message, 'warn'));
            return false;
          }
        },
      ],
    });
    function val(id) { return document.getElementById(id).value.trim(); }
  }

  /* ========================================================================
     4. 光电列表 + 光电显示 & 控制
     ======================================================================== */
  const CameraPane = {
    mount(el) {
      el.innerHTML = `
        <div class="card">
          <div class="card-h"><svg viewBox="0 0 24 24"><use href="#i-camera"/></svg>
            <span>光电列表</span><span class="grow"></span></div>
          <div class="card-b" style="padding:7px">
            <div class="tbl-wrap" style="max-height:150px">
              <table class="tbl"><thead><tr>
                <th>名称</th><th>状态</th><th>跟踪模式</th><th>标校</th><th>录制</th>
              </tr></thead><tbody id="cmTbody"></tbody></table>
            </div>
          </div>
        </div>

        <div class="card">
          <div class="card-h"><svg viewBox="0 0 24 24"><use href="#i-camera"/></svg>
            <span>光电显示 &amp; 控制</span><span class="grow"></span>
            <span class="pill blue" id="cmName">-</span>
          </div>
          <div class="card-b">
            <div class="field-row" style="margin-bottom:8px">
              <div class="seg wrap" id="cmSelectSeg" style="flex:1.4" title="单击选择光电设备"></div>
              <select class="inp" id="cmDisplay">
                <option value="1">单屏模式</option><option value="4" selected>四屏模式</option>
                <option value="6">六屏模式</option><option value="8">八屏模式</option>
                <option value="16">十六屏模式</option>
              </select>
            </div>
            <div class="video-grid vg-4" id="cmGrid"></div>
            <div style="margin-top:8px" class="btn-group">
              <button class="btn sm" id="cmSnap"><svg viewBox="0 0 24 24"><use href="#i-crop"/></svg>视频截屏</button>
              <button class="btn sm" id="cmSave"><svg viewBox="0 0 24 24"><use href="#i-save"/></svg>视频保存</button>
              <button class="btn sm" id="cmRecord">开始录制</button>
              <button class="btn sm" id="cmCalib">光电标校</button>
            </div>
          </div>
        </div>

        <div class="card">
          <div class="card-h"><svg viewBox="0 0 24 24"><use href="#i-camera"/></svg><span>云台控制 (PTZ)</span></div>
          <div class="card-b">
            <div class="ptz-pad">
              <button data-ptz="up-left" title="左上"></button>
              <button data-ptz="up" title="上"><svg viewBox="0 0 24 24"><use href="#i-up"/></svg></button>
              <button data-ptz="up-right" title="右上"></button>
              <button data-ptz="left" title="左"><svg viewBox="0 0 24 24"><use href="#i-left"/></svg></button>
              <button data-ptz="home" class="home" title="归位">归位</button>
              <button data-ptz="right" title="右"><svg viewBox="0 0 24 24"><use href="#i-right"/></svg></button>
              <button data-ptz="down-left" title="左下"></button>
              <button data-ptz="down" title="下"><svg viewBox="0 0 24 24"><use href="#i-down"/></svg></button>
              <button data-ptz="down-right" title="右下"></button>
            </div>
            <div style="margin-top:12px">
              <div class="slider-row"><label>缩放</label><input type="range" id="sZoom" min="1" max="60" step="0.5"><span class="val" id="vZoom">-</span></div>
              <div class="slider-row"><label>聚焦</label><input type="range" id="sFocus" min="0" max="100" step="1"><span class="val" id="vFocus">-</span></div>
              <div class="slider-row"><label>光圈</label><input type="range" id="sIris" min="0" max="100" step="1"><span class="val" id="vIris">-</span></div>
            </div>
            <div class="field-row" style="margin-top:6px">
              <div class="field"><label>跟踪模式</label>
                <select class="inp" id="cmTrackMode">
                  <option value="0">雷达引导</option><option value="1" selected>自动跟踪</option><option value="2">手动跟踪</option>
                </select></div>
              <div class="field"><label>方位(°）</label><input class="inp mono" id="cmPan" readonly></div>
            </div>
            <div class="field-row">
              <div class="field"><label>俯仰(°）</label><input class="inp mono" id="cmTilt" readonly></div>
              <div class="field"><label>水平视场角</label><input class="inp mono" id="cmHFov" readonly></div>
            </div>
            <div id="cmFov" style="margin-top:6px"></div>
          </div>
        </div>`;
      // 「添加光电」按钮已按 2026-09-16 需求移至「设备管理」菜单（dmAddCamera）
      // 设备选择改为单击选择（2026-09-16 需求）：下拉框改为按钮组，单击即切换选中光电
      el.querySelector('#cmSelectSeg').addEventListener('click', (ev) => {
        const b = ev.target.closest('button[data-cid]');
        if (!b || b.dataset.cid === ctx.selectedCameraId) return;
        ctx.selectedCameraId = b.dataset.cid;
        Panels.refresh();
      });
      el.querySelector('#cmDisplay').onchange = () => buildVideoGrid();
      el.querySelector('#cmRecord').onclick = () => {
        const c = curCam(); if (!c) return;
        ctx.cameraRecording = !ctx.cameraRecording;
        global.API.cameraRecord(c.id, ctx.cameraRecording).then(() => { Panels.refresh(); ctx.toast('光电', (ctx.cameraRecording ? '开始' : '停止') + '录制 ' + c.name); });
      };
      el.querySelector('#cmCalib').onclick = () => {
        const c = curCam(); if (!c) return;
        global.API.cameraCalibrate(c.id, !c.calibrated).then(() => { ctx.reloadDevices(); ctx.toast('光电', `${c.name} 标校${c.calibrated ? '已清除' : '完成'}`); });
      };
      el.querySelector('#cmSnap').onclick = () => snapFrame();
      el.querySelector('#cmSave').onclick = () => ctx.toast('光电', '视频保存：已加入录制队列（演示）');

      el.querySelectorAll('.ptz-pad button[data-ptz]').forEach(b => {
        b.onclick = () => ptzMove(b.dataset.ptz);
      });
      ['sZoom', 'sFocus', 'sIris'].forEach(id => {
        const s = el.querySelector('#' + id);
        s.oninput = () => { document.getElementById('v' + id.slice(1)).textContent = s.value; };
        s.onchange = () => {
          const c = curCam(); if (!c) return;
          const patch = {};
          patch[id.slice(1).toLowerCase()] = Number(s.value);
          global.API.ptz(c.id, patch).then(() => ctx.reloadDevices());
        };
      });
      el.querySelector('#cmTrackMode').onchange = () => {
        const c = curCam(); if (!c) return;
        const mode = Number(el.querySelector('#cmTrackMode').value);
        const map = { 0: '摄像机进入手动引导模式。', 1: '摄像机进入自动跟踪模式。', 2: '摄像机进入手动跟踪模式。' };
        global.API.ptz(c.id, { pan: c.ptz.pan }).then(() => ctx.toast('光电', map[mode]));
      };
    },
    update() { renderCameraList(); renderCameraControls(); buildVideoGrid(); },
  };

  function curCam() {
    const all = (ctx.devices.regions || []).flatMap(r => r.cameras || []);
    return all.find(c => c.id === ctx.selectedCameraId) || all[0];
  }

  function renderCameraList() {
    const el = document.getElementById('cmTbody');
    if (!el) return;
    const all = (ctx.devices.regions || []).flatMap(r => r.cameras || []);
    if (!all.length) { el.innerHTML = emptyRow(5, '暂无光电设备'); return; }
    el.innerHTML = all.map(c => `
      <tr data-cid="${c.id}" class="${curCam() && curCam().id === c.id ? 'sel' : ''}">
        <td class="txt">${esc(c.name)}</td>
        <td class="txt"><span class="pill ${c.online ? 'green' : 'gray'}">${c.online ? '在线' : '离线'}</span></td>
        <td class="txt">${['雷达引导', '自动跟踪', '手动跟踪'][c.trackMode] || '-'}</td>
        <td class="txt"><span class="pill ${c.calibrated ? 'green' : 'orange'}">${c.calibrated ? '已标校' : '未标校'}</span></td>
        <td class="txt">${c.recording ? '<span class="pill red">● REC</span>' : '<span class="pill gray">—</span>'}</td>
      </tr>`).join('');
    // 单击行即选定光电：事件委托绑定在 tbody 上（行每帧重建也不丢监听）
    if (!el.__rowDelegated) {
      el.__rowDelegated = true;
      el.addEventListener('click', (ev) => {
        const tr = ev.target.closest('tr[data-cid]');
        if (!tr) return;
        ctx.selectedCameraId = tr.dataset.cid;
        Panels.refresh();
      });
    }
  }

  function renderCameraControls() {
    const c = curCam();
    const seg = document.getElementById('cmSelectSeg');
    if (!seg) return;
    const all = (ctx.devices.regions || []).flatMap(r => r.cameras || []);
    // 设备选择按钮组：单击即选中（选中态高亮），替代原下拉框
    seg.innerHTML = all.map(x =>
      `<button data-cid="${x.id}" class="${c && x.id === c.id ? 'on' : ''}">${esc(x.name)}</button>`).join('');
    if (!c) return;
    document.getElementById('cmName').textContent = c.name;
    const p = c.ptz || {};
    document.getElementById('sZoom').value = p.zoom || 1;
    document.getElementById('sFocus').value = p.focus || 0;
    document.getElementById('sIris').value = p.iris || 0;
    document.getElementById('vZoom').textContent = (p.zoom || 1).toFixed(1) + 'x';
    document.getElementById('vFocus').textContent = (p.focus || 0).toFixed(0);
    document.getElementById('vIris').textContent = (p.iris || 0).toFixed(0);
    document.getElementById('cmPan').value = (p.pan || 0).toFixed(3);
    document.getElementById('cmTilt').value = (p.tilt || 0).toFixed(3);
    const hf = fovOf(c);
    document.getElementById('cmHFov').value = hf.toFixed(2) + '°';
    document.getElementById('cmFov').innerHTML = kv([
      ['垂直视场角', (c.fov ? c.fov.vertical : 0).toFixed(2) + '°'],
      ['CCD 宽度', (c.fov ? c.fov.ccdWidth : 0) + ' mm'],
      ['CCD 高度', (c.fov ? c.fov.ccdHeight : 0) + ' mm'],
      ['最小焦距', (c.fov ? c.fov.minFocus : 0) + ' mm'],
    ]);
    const btn = document.getElementById('cmRecord');
    if (btn) {
      btn.textContent = c.recording ? '停止录制' : '开始录制';
      btn.className = 'btn sm' + (c.recording ? ' danger' : '');
    }
  }

  function fovOf(c) {
    const base = (c.fov && c.fov.horizontal) || 8;
    const z = (c.ptz && c.ptz.zoom) || 1;
    return z > 1 ? base * Math.max(0.12, 6 / z) : base;
  }

  function ptzMove(dir) {
    const c = curCam(); if (!c) return;
    const step = 3.0;
    const cur = { pan: c.ptz.pan || 0, tilt: c.ptz.tilt || 0 };
    const d = {
      up: [0, step], down: [0, -step], left: [-step, 0], right: [step, 0],
      'up-left': [-step, step], 'up-right': [step, step],
      'down-left': [-step, -step], 'down-right': [step, -step],
      home: [-(cur.pan - 0), -(cur.tilt - 0)],
    }[dir] || [0, 0];
    const pan = (cur.pan + d[0] + 360) % 360;
    const tilt = Math.max(-90, Math.min(90, cur.tilt + d[1]));
    global.API.ptz(c.id, { pan, tilt }).then(() => { ctx.reloadDevices(); });
  }

  /* --- 模拟视频画面（原程序为 HVideoSDK / IrcNetSDK 实时码流） --- */
  const vidAnim = new Map();
  let vidSig = '';
  function buildVideoGrid() {
    const grid = document.getElementById('cmGrid');
    if (!grid) return;
    const sel = document.getElementById('cmDisplay');
    const n = Number(sel ? sel.value : 4);
    const all = (ctx.devices.regions || []).flatMap(r => r.cameras || []);
    // 仅在显示模式 / 相机集合变化时重建，避免频繁重建造成闪烁
    const sig = n + '|' + all.map(c => c.id).join(',');
    if (sig === vidSig && grid.children.length) return;
    vidSig = sig;

    grid.className = 'video-grid vg-' + n;
    const cells = [];
    for (let i = 0; i < n; i++) {
      const cam = all[i % Math.max(1, all.length)];
      cells.push(`<div class="vcell" data-cam="${cam ? cam.id : ''}">
        <canvas></canvas>
        <div class="vlabel">${cam ? esc(cam.name) : 'CAM' + (i + 1)}</div>
        <div class="vtime mono">${new Date().toLocaleTimeString('zh-CN', { hour12: false })}</div>
      </div>`);
    }
    grid.innerHTML = cells.join('');
    for (const id of vidAnim.values()) cancelAnimationFrame(id);
    vidAnim.clear();
    grid.querySelectorAll('.vcell').forEach(cell => drawVideoCell(cell));
  }
  function resetVideoGrid() { vidSig = ''; }

  function drawVideoCell(cell) {
    const cv = cell.querySelector('canvas');
    if (!cv) return;
    const cvs = ctx.camerasForView || [];
    let w = 0, h = 0;
    function frame() {
      const r = cv.getBoundingClientRect();
      if (!r.width) { vidAnim.set(cv, requestAnimationFrame(frame)); return; }
      const dpr = Math.min(devicePixelRatio || 1, 2);
      if (w !== r.width || h !== r.height) {
        w = r.width; h = r.height;
        cv.width = w * dpr; cv.height = h * dpr;
      }
      const g = cv.getContext('2d');
      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      const camId = cell.getAttribute('data-cam');
      const cam = (ctx.devices.regions || []).flatMap(x => x.cameras || []).find(x => x.id === camId);
      const t0 = performance.now() / 1000;

      // 夜视/红外风格底噪
      g.fillStyle = '#060a10';
      g.fillRect(0, 0, w, h);
      // 地平线
      const hy = h * 0.62;
      g.fillStyle = 'rgba(28,52,44,0.55)';
      g.beginPath(); g.moveTo(0, hy);
      for (let x = 0; x <= w; x += 8) {
        g.lineTo(x, hy + Math.sin((x * 0.02) + t0 * 0.4) * 5 + Math.sin(x * 0.07) * 2);
      }
      g.lineTo(w, h); g.lineTo(0, h); g.closePath(); g.fill();
      // 天空渐变
      const sky = g.createLinearGradient(0, 0, 0, hy);
      sky.addColorStop(0, 'rgba(10,22,34,1)');
      sky.addColorStop(1, 'rgba(20,44,52,1)');
      g.fillStyle = sky; g.fillRect(0, 0, w, hy);
      // 噪点
      for (let i = 0; i < 90; i++) {
        const x = Math.random() * w, y = Math.random() * h;
        g.fillStyle = `rgba(120,${180 + Math.random() * 60 | 0},${140 + Math.random() * 60 | 0},${Math.random() * 0.10})`;
        g.fillRect(x, y, 1.4, 1.4);
      }
      // 十字光标 + OSD
      g.strokeStyle = 'rgba(120,230,180,0.55)'; g.lineWidth = 1;
      g.beginPath();
      g.moveTo(w / 2, h / 2 - 22); g.lineTo(w / 2, h / 2 - 7);
      g.moveTo(w / 2, h / 2 + 7); g.lineTo(w / 2, h / 2 + 22);
      g.moveTo(w / 2 - 22, h / 2); g.lineTo(w / 2 - 7, h / 2);
      g.moveTo(w / 2 + 7, h / 2); g.lineTo(w / 2 + 22, h / 2);
      g.stroke();
      // 跟踪框：若有选中目标
      const t = ctx.selectedTrack;
      if (t && cam && ctx.selectedCameraId === cam.id) {
        const bx = w / 2 + Math.sin(t0 * 0.6) * 8;
        const by = h / 2 + Math.cos(t0 * 0.45) * 6;
        const bw = 34, bh = 22;
        g.strokeStyle = '#ff3b30'; g.lineWidth = 1.6;
        g.strokeRect(bx - bw / 2, by - bh / 2, bw, bh);
        g.font = '9px monospace'; g.fillStyle = '#ff6b60';
        g.fillText(`TRK ${t.id}`, bx - bw / 2, by - bh / 2 - 3);
        g.fillStyle = 'rgba(255,59,48,0.18)';
        g.fillRect(bx - bw / 2, by - bh / 2, bw, bh);
      }
      // OSD 文本
      g.font = '9.5px monospace';
      g.fillStyle = 'rgba(150,255,200,0.85)';
      if (cam) {
        g.fillText(`ZOOM ${((cam.ptz && cam.ptz.zoom) || 1).toFixed(1)}x`, 6, 24);
        g.fillText(`AZ ${((cam.ptz && cam.ptz.pan) || 0).toFixed(1)}°`, 6, 36);
        g.fillText(`EL ${((cam.ptz && cam.ptz.tilt) || 0).toFixed(1)}°`, 6, 48);
        g.fillText(cam.calibrated ? 'CAL OK' : 'CAL --', 6, 60);
      }
      g.fillStyle = 'rgba(150,255,200,0.65)';
      g.fillText('SIMULATED FEED', w - 88, h - 8);
      vidAnim.set(cv, requestAnimationFrame(frame));
    }
    frame();
  }

  function snapFrame() {
    const cv = document.querySelector('#cmGrid .vcell canvas');
    if (!cv) return;
    const name = 'snapshot_' + Date.now() + '.png';
    try {
      const a = document.createElement('a');
      a.href = cv.toDataURL('image/png');
      a.download = name;
      a.click();
      ctx.toast('光电', '视频截屏已保存：' + name);
    } catch (e) { ctx.toast('光电', '截屏失败：' + e.message, 'error'); }
  }

  /* ========================================================================
     5. 警区列表 / 警区设置
     ======================================================================== */
  const AreaPane = {
    mount(el) {
      el.innerHTML = `
        <div class="card">
          <div class="card-h"><svg viewBox="0 0 24 24"><use href="#i-shield"/></svg>
            <span>警区列表</span><span class="grow"></span>
            <button class="btn sm primary" id="aaAdd">添加警区</button>
          </div>
          <div class="card-b" style="padding:7px">
            <div class="tbl-wrap" style="max-height:170px">
              <table class="tbl"><thead><tr><th>区域名</th><th>类型</th><th>顶点</th><th>状态</th></tr></thead>
              <tbody id="aaTbody"></tbody></table>
            </div>
          </div>
        </div>
        <div class="card">
          <div class="card-h"><svg viewBox="0 0 24 24"><use href="#i-crop"/></svg>
            <span>警区绘制</span><span class="grow"></span>
            <span class="pill gray" id="aaDrawState">未开始</span>
          </div>
          <div class="card-b">
            <div style="font-size:11.5px;color:var(--fg-2);line-height:1.7;margin-bottom:8px">
              在态势图上 <b style="color:var(--accent)">依次点击</b> 添加顶点，至少 3 个点后点击「完成」。
            </div>
            <div class="field"><label>警区名称</label><input class="inp" id="aaName" placeholder="例如：核心保护区"></div>
            <div class="field-row">
              <div class="field"><label>警区类型</label><select class="inp" id="aaType">
                <option value="SHIELD">屏蔽区</option><option value="SEA">海面区域</option></select></div>
              <div class="field"><label>颜色</label><input class="inp" id="aaColor" type="color" value="#ff3b30" style="padding:2px"></div>
            </div>
            <div class="btn-group">
              <button class="btn primary" id="aaStart">开始绘制</button>
              <button class="btn" id="aaUndo">撤销顶点</button>
              <button class="btn" id="aaFinish">完成</button>
              <button class="btn danger" id="aaReset">重置</button>
            </div>
            <div id="aaPts" style="margin-top:8px;font-family:var(--font-mono);font-size:11px;color:var(--fg-2);max-height:110px;overflow:auto"></div>
          </div>
        </div>
        <div id="aaDetail"></div>`;

      el.querySelector('#aaAdd').onclick = () => {
        el.querySelector('#aaName').focus();
        ctx.toast('警区', '请填写名称后点击「开始绘制」在图上取点');
      };
      el.querySelector('#aaStart').onclick = () => {
        ctx.areaDraw = { points: [], active: true };
        el.querySelector('#aaDrawState').textContent = '绘制中';
        el.querySelector('#aaDrawState').className = 'pill orange';
        ctx.tactical.opts.onSelect = onAreaClick;
        renderAreaPts();
        ctx.toast('警区', '绘制已开始，请在态势图上点击取点');
      };
      el.querySelector('#aaUndo').onclick = () => {
        if (ctx.areaDraw && ctx.areaDraw.points.length) { ctx.areaDraw.points.pop(); renderAreaPts(); }
      };
      el.querySelector('#aaFinish').onclick = () => {
        const d = ctx.areaDraw;
        if (!d || !d.points.length) return ctx.toast('警告', '请选择一种警区类型并绘制。', 'warn');
        if (d.points.length < 3) return ctx.toast('警告', '警区未绘制完成。', 'warn');
        const name = el.querySelector('#aaName').value.trim();
        if (!name) return ctx.toast('警告', '警区名称未设置！', 'warn');
        const item = {
          name, type: el.querySelector('#aaType').value,
          color: el.querySelector('#aaColor').value,
          points: d.points.slice(), enable: true,
        };
        global.API.mutate({ op: 'add', kind: 'alarmArea', regionId: (ctx.devices.regions[0] || {}).id, item })
          .then(r => {
            if (!r || !r.ok) { ctx.toast('警告', (r && r.error) || '警区创建失败', 'warn'); return; }
            ctx.areaDraw = null;
            ctx.tactical.opts.onSelect = (t) => ctx.selectTrack(t);
            ctx.toast('警区', '警区「' + name + '」已创建');
            ctx.reloadDevices();
          })
          .catch(e => ctx.toast('警告', e.message, 'warn'));
      };
      el.querySelector('#aaReset').onclick = () => {
        ctx.areaDraw = { points: [], active: true };
        renderAreaPts();
      };
    },
    update() { renderAreaList(); renderAreaDetail(); renderAreaPts(); },
  };

  function onAreaClick() {
    const m = ctx.tactical.mouse;
    if (!m || !ctx.areaDraw || !ctx.areaDraw.active) return;
    ctx.areaDraw.points.push({ lat: Number(m.lat.toFixed(6)), lon: Number(m.lon.toFixed(6)) });
    renderAreaPts();
  }

  function renderAreaPts() {
    const el = document.getElementById('aaPts');
    if (!el) return;
    const d = ctx.areaDraw;
    if (!d) { el.innerHTML = '<span style="color:var(--fg-3)">未开始绘制</span>'; return; }
    el.innerHTML = d.points.map((p, i) =>
      `<div>#${i + 1} &nbsp; ${p.lat.toFixed(6)}, ${p.lon.toFixed(6)}</div>`).join('') ||
      '<span style="color:var(--fg-3)">尚未取点</span>';
    const st = document.getElementById('aaDrawState');
    if (st) { st.textContent = d.points.length + ' 点'; st.className = 'pill ' + (d.points.length >= 3 ? 'green' : 'orange'); }
    // 同步到地图预览
    if (d.points.length >= 2) {
      ctx.devices.__draft = { id: '__draft', name: '绘制中', color: '#35e08a', points: d.points };
      ctx.applyAreaDraft();
    }
  }

  let areaListSig = null;    // 警区列表内容签名（未变化则不重建 DOM）
  function renderAreaList() {
    const el = document.getElementById('aaTbody');
    if (!el) return;
    const rows = [];
    (ctx.devices.regions || []).forEach(r => (r.alarmAreas || []).forEach(a => rows.push(a)));
    // 内容未变化就不重建表格。警区面板每个刷新周期（每 3 帧）都会走到这里，
    // 若无条件 innerHTML 重建，行/按钮的 DOM 节点会在鼠标"按下→抬起"之间被替换，
    // 浏览器因此不派发 click —— 表现就是"点「停用」没反应"（本批修复的根因）。
    const sig = rows.map(a =>
      [a.id, a.name, a.type, (a.points || []).length, a.enable === false ? 0 : 1].join(':')).join('|') +
      '|' + (ctx.selectedAreaId || '');
    if (sig === areaListSig) return;
    areaListSig = sig;
    if (!rows.length) { el.innerHTML = emptyRow(4, '暂无特殊区，点击上方按钮添加'); return; }
    el.innerHTML = rows.map(a => `
      <tr data-aid="${a.id}" class="${ctx.selectedAreaId === a.id ? 'sel' : ''}">
        <td class="txt">${esc(a.name)}</td>
        <td class="txt">${a.type === 'SEA' ? '海面区域' : '屏蔽区'}</td>
        <td>${(a.points || []).length}</td>
        <td class="txt"><span class="pill ${a.enable ? 'green' : 'gray'}">${a.enable ? '启用' : '停用'}</span></td>
      </tr>`).join('');
    // 警区选择 = 单击行即选中。事件委托绑定在 tbody 上（tbody 本身不随重建替换），
    // 行节点怎么重建都不会丢监听 —— 从机制上杜绝"点击被吞"（2026-09-16 需求）
    if (!el.__areaRowDelegated) {
      el.__areaRowDelegated = true;
      el.addEventListener('click', (ev) => {
        const tr = ev.target.closest('tr[data-aid]');
        if (!tr) return;
        ctx.selectedAreaId = tr.dataset.aid;
        renderAreaList();
        renderAreaDetail();
      });
    }
  }

  let areaDetailSig = null;  // 警区详情卡内容签名（未变化则不重建 DOM，避免按钮点击被吞）
  function renderAreaDetail() {
    const el = document.getElementById('aaDetail');
    if (!el) return;
    const a = allAreas().find(x => x.id === ctx.selectedAreaId);
    if (!a) {
      if (areaDetailSig !== '') { areaDetailSig = ''; el.innerHTML = ''; }
      return;
    }
    const sig = [a.id, a.name, a.type, (a.points || []).length,
                 a.enable === false ? 0 : 1, ctx.selectedAreaId].join(':');
    if (sig === areaDetailSig) return;
    areaDetailSig = sig;
    el.innerHTML = card('警区设置 · ' + a.name, 'i-shield',
      kv([
        ['警区名称', a.name],
        ['警区类型', a.type === 'SEA' ? '海面区域' : '屏蔽区'],
        ['顶点数', (a.points || []).length],
        ['状态', a.enable ? '启用' : '停用'],
        ['经度范围', (a.points || []).length ? Math.min(...a.points.map(p => p.lon)).toFixed(5) + ' ~ ' + Math.max(...a.points.map(p => p.lon)).toFixed(5) : '-'],
        ['纬度范围', (a.points || []).length ? Math.min(...a.points.map(p => p.lat)).toFixed(5) + ' ~ ' + Math.max(...a.points.map(p => p.lat)).toFixed(5) : '-'],
      ]) +
      `<div class="btn-group" style="margin-top:10px">
        <button class="btn sm" data-act="toggle">${a.enable ? '停用' : '启用'}</button>
        <button class="btn sm danger" data-act="del">删除警区</button>
      </div>`);
    // 停用 / 启用 双向切换：按钮文字随状态翻转，列表状态列随 reloadDevices 同步刷新
    el.querySelector('[data-act=toggle]').onclick = () => {
      const next = a.enable !== false;          // 当前启用 → 即将停用
      global.API.mutate({ op: 'update', kind: 'alarmArea', regionId: regionIdOf(a.id), itemId: a.id, item: { enable: !next } })
        .then(() => {
          ctx.toast('警区', `警区「${a.name}」已${next ? '停用' : '启用'}`);
          return ctx.reloadDevices();           // 重新拉取 → 列表徽标 + 态势图警区图形同步
        })
        .catch(e => ctx.toast('错误', '警区状态更新失败：' + e.message, 'error'));
    };
    el.querySelector('[data-act=del]').onclick = () => {
      if (!confirm(`删除警区「${a.name}」？`)) return;
      global.API.mutate({ op: 'delete', kind: 'alarmArea', regionId: regionIdOf(a.id), itemId: a.id })
        .then(() => { ctx.toast('警区', '已删除 ' + a.name); ctx.reloadDevices(); })
        .catch(e => ctx.toast('错误', '删除警区失败：' + e.message, 'error'));
    };
  }

  /* ========================================================================
     6. 侦测反制 (频谱)
     ======================================================================== */
  const SpectrumPane = {
    mount(el) {
      el.innerHTML = `
        <div class="card">
          <div class="card-h"><svg viewBox="0 0 24 24"><use href="#i-spectrum"/></svg>
            <span>频谱侦测</span><span class="grow"></span>
            <span class="pill blue" id="spState">启动中</span>
          </div>
          <div class="card-b">
            <canvas class="spec-canvas" id="spCanvas"></canvas>
            <div class="freq-axis"><span>300 MHz</span><span>1.5 GHz</span><span>3 GHz</span><span>4.5 GHz</span><span>6 GHz</span></div>
            <div class="btn-group" style="margin-top:9px">
              <button class="btn primary" id="spJamOn"><svg viewBox="0 0 24 24"><use href="#i-wave"/></svg>开启干扰</button>
              <button class="btn danger" id="spJamOff">关闭干扰</button>
            </div>
            <div id="spDevList" style="margin-top:9px"></div>
          </div>
        </div>
        <div class="card">
          <div class="card-h"><svg viewBox="0 0 24 24"><use href="#i-target"/></svg>
            <span>无人机关联识别</span><span class="grow"></span>
            <span class="mono" style="font-size:11px;color:var(--fg-3)" id="spCount">0</span>
          </div>
          <div class="card-b" style="padding:7px">
            <div class="tbl-wrap" style="max-height:270px">
              <table class="tbl"><thead><tr>
                <th>无人机ID</th><th>机型</th><th>频点(MHz)</th><th>方位(°)</th><th>RSSI</th><th>时间</th>
              </tr></thead><tbody id="spTbody"><tr><td class="empty txt" colspan="6">暂无侦测目标</td></tr></tbody></table>
            </div>
          </div>
        </div>`;
      el.querySelector('#spJamOn').onclick = () => setJam(true);
      el.querySelector('#spJamOff').onclick = () => setJam(false);
    },
    update() { renderSpectrum(); renderSpectrumTable(); }
  };

  function spDevices() {
    return (ctx.devices.regions || []).flatMap(r => r.spectrums || []);
  }

  function setJam(on) {
    const list = spDevices();
    if (!list.length) return ctx.toast('提示', '暂无侦测设备');
    Promise.all(list.map(s => global.API.jam(s.id, on)))
      .then(() => {
        ctx.toast(on ? '侦测' : '侦测', on ? '已开启干扰' : '已关闭干扰', on ? 'warn' : '');
        ctx.reloadDevices();
      })
      .catch(e => ctx.toast('错误', e.message, 'error'));
  }

  function renderSpectrum() {
    const cv = document.getElementById('spCanvas');
    if (!cv) return;
    const r = cv.getBoundingClientRect();
    if (!r.width) return;
    const dpr = Math.min(devicePixelRatio || 1, 2);
    cv.width = r.width * dpr; cv.height = r.height * dpr;
    const g = cv.getContext('2d');
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    const W = r.width, H = r.height;
    g.fillStyle = '#05080d'; g.fillRect(0, 0, W, H);

    // 网格
    g.strokeStyle = 'rgba(40,70,100,0.55)'; g.lineWidth = 0.6;
    for (let i = 0; i <= 8; i++) { const x = i * W / 8; g.beginPath(); g.moveTo(x, 0); g.lineTo(x, H); g.stroke(); }
    for (let i = 0; i <= 4; i++) { const y = i * H / 4; g.beginPath(); g.moveTo(0, y); g.lineTo(W, y); g.stroke(); }

    // 频谱噪声底 + 无人机信号峰
    const t = performance.now() / 1000;
    const jamming = spDevices().some(s => s.jamming);
    g.beginPath();
    for (let x = 0; x <= W; x++) {
      const n = Math.sin(x * 0.13 + t * 2) * 4 + Math.sin(x * 0.41 + t * 5) * 2.5 + (Math.random() - 0.5) * 4;
      const y = H * 0.66 + n;
      if (x === 0) g.moveTo(x, y); else g.lineTo(x, y);
    }
    g.lineTo(W, H); g.lineTo(0, H); g.closePath();
    const grad = g.createLinearGradient(0, H * 0.5, 0, H);
    grad.addColorStop(0, 'rgba(53,224,138,0.35)');
    grad.addColorStop(1, 'rgba(53,224,138,0.02)');
    g.fillStyle = grad; g.fill();
    g.strokeStyle = '#35e08a'; g.lineWidth = 1.2; g.stroke();

    // 信号峰（来自侦测目标）
    const targets = ctx.spectrumTargets || [];
    targets.slice(0, 12).forEach(s => {
      const f = Math.max(300, Math.min(6000, s.frequence));
      const x = (f - 300) / (6000 - 300) * W;
      const amp = Math.min(1, Math.max(0.12, (s.rssi + 100) / 55));
      const ph = H * 0.66 - amp * H * 0.55;
      g.beginPath();
      g.moveTo(x - 12, H * 0.66); g.lineTo(x, ph); g.lineTo(x + 12, H * 0.66);
      g.closePath();
      g.strokeStyle = '#ff3b30'; g.lineWidth = 1.2; g.stroke();
      g.fillStyle = 'rgba(255,59,48,0.24)'; g.fill();
      g.font = '8.5px monospace'; g.fillStyle = '#ff8a80';
      g.textAlign = 'center';
      g.fillText(String(s.frequence), x, ph - 3);
      g.textAlign = 'left';
    });

    // 干扰压制区
    if (jamming) {
      const bw = W * 0.42;
      g.fillStyle = 'rgba(255,59,48,0.12)';
      g.fillRect(W * 0.28, 0, bw, H);
      g.strokeStyle = 'rgba(255,59,48,0.7)'; g.setLineDash([5, 4]); g.lineWidth = 1;
      g.strokeRect(W * 0.28, 0, bw, H);
      g.setLineDash([]);
      g.font = 'bold 10px monospace'; g.fillStyle = '#ff5a50';
      g.fillText('JAMMING', W * 0.28 + 6, 14);
    }

    const st = document.getElementById('spState');
    if (st) {
      const on = spDevices().some(s => s.online);
      st.textContent = on ? (jamming ? '干扰中' : '侦测中') : '离线';
      st.className = 'pill ' + (jamming ? 'red' : on ? 'green' : 'gray');
    }
  }

  function renderSpectrumTable() {
    const el = document.getElementById('spTbody');
    if (!el) return;
    const list = ctx.spectrumTargets || [];
    const c = document.getElementById('spCount');
    if (c) c.textContent = list.length;
    if (!list.length) { el.innerHTML = emptyRow(6, '暂无侦测目标'); return; }
    el.innerHTML = list.slice(0, 200).map(s => `
      <tr>
        <td>${esc(s.droneId)}</td>
        <td class="txt">${esc(s.droneType)}</td>
        <td>${s.frequence}</td>
        <td>${s.azimuth}</td>
        <td>${s.rssi} dBm</td>
        <td>${new Date(s.startTs).toLocaleTimeString('zh-CN', { hour12: false })}</td>
      </tr>`).join('');
  }

  /* ========================================================================
     7. 数据回放
     ======================================================================== */
  const PlaybackPane = {
    mount(el) {
      el.innerHTML = `
        <div class="card">
          <div class="card-h"><svg viewBox="0 0 24 24"><use href="#i-play"/></svg>
            <span>数据回放</span><span class="grow"></span>
            <span class="pill blue" id="pbState">--</span>
          </div>
          <div class="card-b">
            <div class="field"><label>日期 / 录制会话</label><select class="inp" id="pbSession"></select></div>
            <div class="timeline">
              <input type="range" id="pbSeek" min="0" max="100" value="0" step="0.1">
              <div class="tl-marks"><span id="pbCur">0</span><span id="pbTotal">0</span></div>
            </div>
            <div class="btn-group" style="justify-content:center;margin:6px 0 10px">
              <button class="btn" id="pbPrev" title="上一组数据"><svg viewBox="0 0 24 24"><use href="#i-prev"/></svg></button>
              <button class="btn primary" id="pbPlay"><svg viewBox="0 0 24 24"><use href="#i-play"/></svg>播放</button>
              <button class="btn" id="pbPause"><svg viewBox="0 0 24 24"><use href="#i-pause"/></svg>暂停</button>
              <button class="btn" id="pbReset"><svg viewBox="0 0 24 24"><use href="#i-reset"/></svg>重置</button>
              <button class="btn" id="pbNext" title="下一组数据"><svg viewBox="0 0 24 24"><use href="#i-next"/></svg></button>
            </div>
            <div class="field-row">
              <div class="field"><label>倍速</label><select class="inp" id="pbSpeed">
                <option value="0.5">0.5x</option><option value="1" selected>1x</option>
                <option value="2">2x</option><option value="4">4x</option>
                <option value="8">8x</option><option value="16">16x</option></select></div>
              <div class="field"><label>循环</label><select class="inp" id="pbLoop">
                <option value="1" selected>循环播放</option><option value="0">播完停止</option></select></div>
            </div>
            <div id="pbInfo" style="margin-top:8px"></div>
          </div>
        </div>
        <div class="card">
          <div class="card-h"><svg viewBox="0 0 24 24"><use href="#i-clock"/></svg><span>录制会话</span></div>
          <div class="card-b" style="padding:7px">
            <div class="tbl-wrap" style="max-height:250px">
              <table class="tbl"><thead><tr><th>会话</th><th>日期</th><th>时长(s)</th><th>航迹点</th><th>大小</th></tr></thead>
              <tbody id="pbSessTbody"><tr><td class="empty txt" colspan="5">加载中…</td></tr></tbody></table>
            </div>
          </div>
        </div>`;

      const $ = id => el.querySelector('#' + id);
      $('pbSession').onchange = () => {
        global.API.playbackControl({ action: 'select', name: $('pbSession').value })
          .then(() => { ctx.playbackSession = $('pbSession').value; ctx.tactical.clearTracks(); ctx.toast('回放', '已切换录制会话，正在重新加载…'); refreshPlayback(); });
      };
      $('pbPlay').onclick = () => global.API.playbackControl({ action: 'play' }).then(refreshPlayback);
      $('pbPause').onclick = () => global.API.playbackControl({ action: 'pause' }).then(refreshPlayback);
      $('pbReset').onclick = () => { ctx.tactical.clearTracks(); global.API.playbackControl({ action: 'reset' }).then(refreshPlayback); };
      $('pbSpeed').onchange = () => global.API.playbackControl({ action: 'play', speed: Number($('pbSpeed').value) }).then(refreshPlayback);
      $('pbLoop').onchange = () => global.API.playbackControl({ loop: $('pbLoop').value === '1' }).then(refreshPlayback);
      $('pbNext').onclick = () => stepSession(1);
      $('pbPrev').onclick = () => stepSession(-1);
      $('pbSeek').onchange = () => {
        // 拖动到某个进度 → 通过选择会话 + 倍速快速推进（演示版按比例定位）
        const pct = Number($('pbSeek').value);
        ctx.tactical.clearTracks();
        global.API.playbackControl({ action: 'reset' }).then(() => refreshPlayback());
        ctx.toast('回放', `已跳转到约 ${pct.toFixed(1)}% 位置`);
      };
    },
    update() { refreshPlayback(); }
  };

  let pbSessionsLoaded = false;
  function refreshPlayback() {
    const sel = document.getElementById('pbSession');
    if (!sel) return;
    const fill = (sessions, eng) => {
      if (!pbSessionsLoaded) {
        sel.innerHTML = sessions.map(s =>
          `<option value="${s.name}">${s.date} ${s.name.replace('trackLog_', '')}</option>`).join('');
        pbSessionsLoaded = true;
        const tb = document.getElementById('pbSessTbody');
        tb.innerHTML = sessions.map(s => `
          <tr data-name="${s.name}">
            <td>${esc(s.name.replace('trackLog_', ''))}</td>
            <td>${s.date}</td>
            <td>${s.duration.toFixed(1)}</td>
            <td>${s.rows}</td>
            <td>${(s.sizeKB / 1024).toFixed(1)} MB</td>
          </tr>`).join('');
        // 单击行即切换会话：事件委托绑定在 tbody 上（与其他列表一致）
        if (!tb.__rowDelegated) {
          tb.__rowDelegated = true;
          tb.addEventListener('click', (ev) => {
            const tr = ev.target.closest('tr[data-name]');
            if (!tr) return;
            sel.value = tr.dataset.name;
            global.API.playbackControl({ action: 'select', name: tr.dataset.name })
              .then(() => { ctx.tactical.clearTracks(); ctx.toast('回放', '已切换到 ' + tr.dataset.name); refreshPlayback(); });
          });
        }
      }
      if (eng) {
        if (eng.session) sel.value = eng.session;
        const st = document.getElementById('pbState');
        st.textContent = eng.playing ? '播放中' : '已暂停';
        st.className = 'pill ' + (eng.playing ? 'green' : 'orange');
        document.getElementById('pbSeek').value = eng.progress;
        document.getElementById('pbCur').textContent = eng.cursor;
        document.getElementById('pbTotal').textContent = eng.total;
        document.getElementById('pbInfo').innerHTML = kv([
          ['当前会话', eng.session || '-'],
          ['已推送航迹点', eng.cursor],
          ['总航迹点', eng.total],
          ['进度', eng.progress.toFixed(2) + ' %'],
          ['帧号', eng.frameNum],
          ['倍速', eng.speed.toFixed(1) + 'x'],
        ]);
        ctx.playbackSession = eng.session;
      }
    };
    if (ctx.sessions) fill(ctx.sessions, ctx.engine);
    else global.API.sessions().then(r => {
      ctx.sessions = r.sessions || [];
      fill(ctx.sessions, r.engine);
    }).catch(() => { /* ignore */ });
  }

  function stepSession(dir) {
    const list = (ctx.sessions || []).map(s => s.name);
    if (!list.length) return;
    const i = Math.max(0, list.indexOf(ctx.playbackSession));
    const ni = Math.min(list.length - 1, Math.max(0, i + dir));
    if (ni === i) return ctx.toast('回放', dir > 0 ? 'This is already the last data set!' : 'This is already the first data set!');
    ctx.tactical.clearTracks();
    global.API.playbackControl({ action: 'select', name: list[ni] })
      .then(() => { ctx.toast('回放', '已切换到 ' + list[ni]); refreshPlayback(); });
  }

  /* ========================================================================
     8. 系统设置（SystemConfigWidget）
     ======================================================================== */
  const ConfigPane = {
    mount(el) {
      el.innerHTML = `
        <div class="seg wrap" id="cfMenu" style="margin-bottom:8px">
          <button data-sec="map" class="on">地图设置</button>
          <button data-sec="net">网络设置</button>
          <button data-sec="sw">功能开关</button>
          <button data-sec="theme">界面主题</button>
          <button data-sec="cert">软件认证</button>
          <button data-sec="users">用户管理</button>
        </div>

        <div data-cfsec="map">
        <div class="card">
          <div class="card-h"><svg viewBox="0 0 24 24"><use href="#i-map"/></svg><span>地图设置</span></div>
          <div class="card-b">
            <div class="field"><label>地图类型</label><select class="inp" id="cfMapType">
              <option value="SATELLITE_BING">卫星地图（Bing）</option>
              <option value="HYBRID_BING">混合地图（Bing）</option>
              <option value="SCHEMA_BING">路网地图（Bing）</option>
              <option value="SATELLITE">卫星地图</option>
              <option value="HYBRID">混合地图</option>
              <option value="SCHEMA">路网地图</option>
              <option value="OFFLINE">离线地图</option>
            </select></div>
            <div class="field"><label>背景颜色</label>
              <div class="seg" id="cfBg">
                <button data-c="#070b12" class="on" style="background:#070b12;color:#8fa3bd">黑</button>
                <button data-c="#0a1a12" style="background:#0a1a12;color:#8fa3bd">绿</button>
                <button data-c="#0a1020" style="background:#0a1020;color:#8fa3bd">蓝</button>
                <button data-c="#f4f7fb" style="background:#f4f7fb;color:#33475f">白</button>
              </div></div>
            <div class="field"><label>离线地图路径</label>
              <div class="field-row"><input class="inp mono" id="cfOffline" value="./map.sqlitedb">
              <button class="btn" style="flex:none">...</button></div></div>
            <div class="btn-group">
              <button class="btn" id="cfReload">重新加载离线地图</button>
              <button class="btn" id="cfSaveTheme">保存地图设置</button>
            </div>
          </div>
        </div>
        </div>

        <div data-cfsec="net" style="display:none">
        <div class="card">
          <div class="card-h"><svg viewBox="0 0 24 24"><use href="#i-link"/></svg><span>网络设置</span></div>
          <div class="card-b">
            <div class="field-row">
              <div class="field"><label>TCP 地址</label><input class="inp mono" id="cfTcpAddr" value="0.0.0.0"></div>
              <div class="field"><label>TCP 端口</label><input class="inp mono" id="cfTcpPort" value="5001"></div>
            </div>
            <div class="field-row">
              <div class="field"><label>UDP 地址</label><input class="inp mono" id="cfUdpAddr" value="0.0.0.0"></div>
              <div class="field"><label>UDP 端口</label><input class="inp mono" id="cfUdpPort" value="5002"></div>
            </div>
            <div class="field"><label>设备型号</label><select class="inp" id="cfDevType">
              <option>无人机敌我识别基站</option><option>频谱侦测设备</option></select></div>
            <div class="field"><label>串口状态</label>
              <div class="field-row">
                <input class="inp mono" id="cfSerial" value="没有端口被打开。" readonly>
                <button class="btn" style="flex:none" id="cfScanPort">扫描端口</button>
                <button class="btn" style="flex:none" id="cfOpenPort">打开端口</button>
              </div></div>
            <div class="btn-group">
              <button class="btn primary" id="cfSaveNet">重启网络服务</button>
            </div>
          </div>
        </div>
        </div>

        <div data-cfsec="sw" style="display:none">
        <div class="card">
          <div class="card-h"><svg viewBox="0 0 24 24"><use href="#i-grid"/></svg><span>功能开关</span></div>
          <div class="card-b" id="cfSwitch"></div>
        </div>
        </div>

        <div data-cfsec="theme" style="display:none">
        <div class="card">
          <div class="card-h"><svg viewBox="0 0 24 24"><use href="#i-palette"/></svg><span>界面主题</span></div>
          <div class="card-b">
            <div class="seg" id="cfTheme">
              <button data-t="dark" class="on">深色（默认）</button>
              <button data-t="color">多色</button>
              <button data-t="light">亮色</button>
            </div>
            <div style="font-size:11px;color:var(--fg-3);margin-top:7px">
              对应原程序 ExtensionManager 的三套皮肤：Dark / Multi-Color / Light。
            </div>
          </div>
        </div>
        </div>

        <div data-cfsec="cert" style="display:none">
        <div class="card">
          <div class="card-h"><svg viewBox="0 0 24 24"><use href="#i-info"/></svg><span>软件认证</span></div>
          <div class="card-b">
            <div class="field-row">
              <div class="field"><label>剩余有效天数</label><input class="inp mono" id="cfDays" value="365 天" readonly></div>
              <div class="field"><label>认证码</label><input class="inp mono" id="cfAuth" placeholder="输入认证码"></div>
            </div>
            <button class="btn primary" id="cfCert">认证</button>
          </div>
        </div>
        </div>

        <div data-cfsec="users" style="display:none">
        <div class="card">
          <div class="card-h"><svg viewBox="0 0 24 24"><use href="#i-user"/></svg>
            <span>用户管理</span><span class="grow"></span>
            <button class="btn sm primary" id="cfUserAdd">添加用户</button>
          </div>
          <div class="card-b" id="cfUsers"></div>
        </div>
        </div>`;

      // 设置菜单切换（项目太多 → 以菜单分页显示，2026-09-16 需求）
      el.querySelectorAll('#cfMenu button').forEach(b => {
        b.onclick = () => {
          el.querySelectorAll('#cfMenu button').forEach(x => x.classList.toggle('on', x === b));
          el.querySelectorAll('[data-cfsec]').forEach(s => {
            s.style.display = s.dataset.cfsec === b.dataset.sec ? '' : 'none';
          });
          if (b.dataset.sec === 'users') renderCfUsers();
        };
      });

      const $ = s => el.querySelector(s);
      $('#cfSaveTheme').onclick = () => {
        global.API.saveSystemConfig({
          map: { type: $('#cfMapType').value, background: curBg, database: $('#cfOffline').value },
        }).then(() => { ctx.toast('系统设置', '地图设置已保存'); ctx.reloadSystem(); });
      };
      $('#cfReload').onclick = () => ctx.toast('系统设置', '离线地图已重新加载（演示）');
      $('#cfSaveNet').onclick = () => {
        global.API.saveSystemConfig({
          nwk: {
            tcpAddr: $('#cfTcpAddr').value, tcpPort: Number($('#cfTcpPort').value),
            udpAddr: $('#cfUdpAddr').value, udpPort: Number($('#cfUdpPort').value),
          },
        }).then(() => ctx.toast('系统设置', '网络服务已重启，监听 ' + $('#cfTcpAddr').value + ':' + $('#cfTcpPort').value));
      };
      $('#cfScanPort').onclick = () => {
        const ports = ['COM1', 'COM3', 'COM5', 'COM7'];
        $('#cfSerial').value = '发现端口：' + ports.join(', ');
      };
      $('#cfOpenPort').onclick = () => {
        const v = $('#cfSerial').value;
        if (v.indexOf('COM') >= 0) { $('#cfSerial').value = (v.split('，')[0] || 'COM1') + ' 已打开。'; }
        else $('#cfSerial').value = '没有端口被打开。';
      };
      $('#cfCert').onclick = () => {
        const code = $('#cfAuth').value.trim();
        if (!code) return ctx.toast('提示', '认证码无效！', 'warn');
        if (code.length >= 6) ctx.toast('提示', '认证成功！');
        else ctx.toast('提示', '认证失败！', 'error');
      };
      $('#cfUserAdd').onclick = () => cfUserForm(null);
      let curBg = '#070b12';
      el.querySelectorAll('#cfBg button').forEach(b => {
        b.onclick = () => {
          el.querySelectorAll('#cfBg button').forEach(x => x.classList.remove('on'));
          b.classList.add('on');
          curBg = b.dataset.c;
          ctx.tactical.opts.bgOverride = curBg;
          document.querySelector('#tactical').style.background = curBg;
        };
      });
      el.querySelectorAll('#cfTheme button').forEach(b => {
        b.onclick = () => {
          el.querySelectorAll('#cfTheme button').forEach(x => x.classList.remove('on'));
          b.classList.add('on');
          ctx.setTheme(b.dataset.t);
        };
      });
    },
    update() { renderConfigSwitches(); }
  };

  /* ---------------- 用户管理（用户及权限配置，走 /api/users/*） ---------------- */
  function renderCfUsers() {
    const el = document.getElementById('cfUsers');
    if (!el) return;
    global.API.post('/api/users/list', {}).then(r => {
      if (!r.ok) { el.innerHTML = `<div class="side-empty">${esc(r.error || '无权限或未加载')}</div>`; return; }
      const names = {};
      (r.modules || []).forEach(m => { names[m.key] = m.name; });
      el.innerHTML = `
        <div class="tbl-wrap" style="max-height:340px">
          <table class="tbl"><thead><tr>
            <th>用户名</th><th>姓名</th><th>联系电话</th><th>单位 / 部门 / 职务</th><th>角色</th><th>模块权限</th><th>操作</th>
          </tr></thead><tbody>
          ${(r.users || []).map(u => `
            <tr data-u="${esc(u.name)}">
              <td class="txt">${esc(u.name)}</td>
              <td>${esc(u.realName || '-')}</td>
              <td class="mono">${esc(u.phone || '-')}</td>
              <td class="txt">${esc([u.unit, u.dept, u.title].filter(Boolean).join(' / ') || '-')}</td>
              <td>${esc((r.roles || {})[u.role] || u.role)}</td>
              <td class="txt">${(u.perms || []).indexOf('*') >= 0 ? '全部模块' :
                (u.perms || []).map(p => names[p] || p).join('、') || '-'}</td>
              <td><span class="btn-group">
                <button class="btn sm" data-act="edit">编辑</button>
                <button class="btn sm danger" data-act="del">删除</button>
              </span></td>
            </tr>`).join('')}
          </tbody></table>
        </div>`;
      el.querySelectorAll('tr[data-u]').forEach(tr => {
        tr.querySelector('[data-act=edit]').onclick = () =>
          cfUserForm((r.users || []).find(x => x.name === tr.dataset.u), r);
        tr.querySelector('[data-act=del]').onclick = () => {
          if (!confirm(`删除用户「${tr.dataset.u}」？`)) return;
          global.API.post('/api/users/delete', { name: tr.dataset.u }).then(x => {
            if (!x.ok) return ctx.toast('错误', x.error || '删除失败', 'error');
            ctx.toast('用户管理', '已删除 ' + tr.dataset.u);
            renderCfUsers();
          });
        };
      });
    }).catch(e => { el.innerHTML = `<div class="side-empty">${esc(e.message)}</div>`; });
  }

  function cfUserForm(u, payload) {
    const roles = (payload && payload.roles) || { admin: '管理员', operator: '操作员', viewer: '查看' };
    const modules = (payload && payload.modules) || [];
    const roleDefault = (payload && payload.roleDefaultPerms) || {};
    const perms = u ? (u.perms || []) : (roleDefault.operator || []);
    ctx.modal({
      title: u ? '编辑用户 · ' + u.name : '添加用户', icon: 'i-user',
      body: `
        <div class="field"><label>用户名 *</label><input class="inp" id="ufName" value="${esc(u ? u.name : '')}" ${u ? 'readonly' : ''}></div>
        <div class="field"><label>${u ? '新密码（留空不修改）' : '初始密码 *'}</label><input class="inp" type="password" id="ufPass"></div>
        <div class="field"><label>姓名</label><input class="inp" id="ufRealName" value="${esc(u ? (u.realName || '') : '')}" placeholder="真实姓名"></div>
        <div class="field"><label>联系电话</label><input class="inp" id="ufPhone" value="${esc(u ? (u.phone || '') : '')}" placeholder="手机 / 座机号"></div>
        <div class="field"><label>单位</label><input class="inp" id="ufUnit" value="${esc(u ? (u.unit || '') : '')}" placeholder="所属单位"></div>
        <div class="field"><label>部门</label><input class="inp" id="ufDept" value="${esc(u ? (u.dept || '') : '')}" placeholder="所在部门"></div>
        <div class="field"><label>职务</label><input class="inp" id="ufTitle" value="${esc(u ? (u.title || '') : '')}" placeholder="职务 / 岗位"></div>
        <div class="field"><label>角色</label><select class="inp" id="ufRole">
          ${Object.keys(roles).map(k => `<option value="${k}" ${u && u.role === k ? 'selected' : ''}>${esc(roles[k])}</option>`).join('')}
        </select></div>
        <div class="field"><label>模块权限（勾选该用户可访问的菜单）</label>
          <div id="ufPerms">${modules.map(m => `
            <label class="layer-row"><input type="checkbox" value="${m.key}"
              ${perms.indexOf('*') >= 0 || perms.indexOf(m.key) >= 0 ? 'checked' : ''}> ${esc(m.name)}</label>`).join('')}
          </div></div>`,
      ok: () => {
        const name = document.getElementById('ufName').value.trim();
        const pass = document.getElementById('ufPass').value;
        const role = document.getElementById('ufRole').value;
        const sel = Array.prototype.slice.call(document.querySelectorAll('#ufPerms input:checked')).map(x => x.value);
        if (!name) { ctx.toast('提示', '用户名不能为空！', 'warn'); return false; }
        global.API.post('/api/users/save', {
          user: {
            name, role, perms: sel,
            realName: document.getElementById('ufRealName').value.trim(),
            phone: document.getElementById('ufPhone').value.trim(),
            unit: document.getElementById('ufUnit').value.trim(),
            dept: document.getElementById('ufDept').value.trim(),
            title: document.getElementById('ufTitle').value.trim(),
          }, password: pass || undefined,
        }).then(x => {
          if (!x.ok) { ctx.toast('错误', x.error || '保存失败', 'error'); return; }
          ctx.toast('用户管理', (u ? '已更新 ' : '已添加 ') + name);
          renderCfUsers();
        });
        return true;
      },
    });
    // 角色切换 → 预填角色默认权限
    const roleSel = document.getElementById('ufRole');
    if (roleSel) roleSel.onchange = () => {
      const def = roleDefault[roleSel.value] || [];
      const all = def.indexOf('*') >= 0;
      document.querySelectorAll('#ufPerms input').forEach(cb => {
        cb.checked = all || def.indexOf(cb.value) >= 0;
      });
    };
  }

  function renderConfigSwitches() {
    const el = document.getElementById('cfSwitch');
    if (!el) return;
    const fs = (ctx.system && ctx.system.functionSwitch) || {};
    const labels = {
      alarmArea: '警区功能', camera: '光电功能', spectrum: '频谱侦测',
      UVIFF: 'UV 敌我识别', dataPlayback: '数据回放',
      debugMode: '调试模式', touchScreenMode: '触摸屏模式', rcsDisplay: 'RCS 显示',
    };
    el.innerHTML = Object.keys(labels).map(k => `
      <label class="layer-row" style="justify-content:space-between">
        <span>${labels[k]}</span>
        <input type="checkbox" data-sw="${k}" ${fs[k] ? 'checked' : ''}>
      </label>`).join('');
    el.querySelectorAll('input[data-sw]').forEach(cb => {
      cb.onchange = () => {
        const patch = { functionSwitch: {} };
        patch.functionSwitch[cb.dataset.sw] = cb.checked;
        global.API.saveSystemConfig(patch).then(() => {
          ctx.reloadSystem();
          ctx.toast('系统设置', `${labels[cb.dataset.sw]}已${cb.checked ? '开启' : '关闭'}`);
        });
      };
    });
  }

  /* ========================================================================
     面板调度
     ======================================================================== */
  const PANES = {
    targetInfo: TargetPane,
    alarmInfo: AlarmPane,
    radars: RadarPane,
    cameras: CameraPane,
    alarmArea: AreaPane,
    deviceMgr: DeviceMgrPane,
    spectrum: SpectrumPane,
    playback: PlaybackPane,
    config: ConfigPane,
  };

  const Panels = {
    init(context) { ctx = context; },
    get ctx() { return ctx; },
    get active() { return activePane; },

    render(pane) {
      if (pane) activePane = pane;
      const host = document.getElementById('dockBody');
      const P = PANES[activePane];
      if (!P) { host.innerHTML = ''; return; }
      host.innerHTML = '';
      const wrap = document.createElement('div');
      wrap.className = 'dock-pane on';
      host.appendChild(wrap);
      P.mount(wrap);
      P.update();
      // 同步 tab 高亮
      document.querySelectorAll('#dockTabs .dock-tab').forEach(t =>
        t.classList.toggle('on', t.dataset.pane === activePane));
    },

    /** 每帧增量刷新（仅刷新当前面板，避免整页重建） */
    update() {
      const P = PANES[activePane];
      if (P && P.update) {
        try { P.update(); } catch (e) { /* 面板未挂载 */ }
      }
    },

    /** 清空面板（退出登录时调用）：卸载 DOM 并复位到默认面板，
        否则下次登录会看到上一次会话遗留的告警/目标列表 */
    clear() {
      const host = document.getElementById('dockBody');
      if (host) host.innerHTML = '';
      activePane = 'targetInfo';
      alarmSig = '';                    // 复位"内容未变则不重绘"的缓存，避免下次登录表格空白
      areaListSig = null;               // 警区列表/详情卡签名一并复位（下次登录强制重绘）
      areaDetailSig = null;
      document.querySelectorAll('#dockTabs .dock-tab').forEach(t =>
        t.classList.remove('on'));
    },
  };

  /** 手动强制刷新当前面板（供面板内部事件调用） */
  Panels.refresh = function () { Panels.update(); };

  /** 刷新用户管理列表（个人资料保存后同步；面板未打开时静默跳过） */
  Panels.refreshUsers = function () {
    if (activePane === 'config' && document.getElementById('cfUsers')) renderCfUsers();
  };

  global.Panels = Panels;
})(window);
