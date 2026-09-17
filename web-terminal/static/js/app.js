/* ==========================================================================
   主应用 (App Shell)
   --------------------------------------------------------------------------
   职责：
     · 登录 / 注销（对应 LoginDialog）
     · 设备树渲染与增删（对应 DeviceTreeView）
     · SSE 实时帧订阅与分发（对应 PrjTcpClient 收包 → 各面板刷新）
     · 顶部标题栏 / 底部状态栏 状态同步（对应 MainTitleBar / MainStatusBar）
     · 主题切换、模态框、消息提示、警区绘制交互
   ========================================================================== */
(function (global) {
  'use strict';

  /* ========================================================================
     应用上下文
     ======================================================================== */
  const App = {
    devices: { regions: [] },
    system: {},
    stats: {},
    engine: {},
    sessions: [],
    frame: null,
    alarms: [],
    spectrumTargets: [],
    selectedTrack: null,
    selectedRadarId: null,
    selectedCameraId: null,
    selectedAreaId: null,
    playbackSession: null,
    areaDraw: null,
    cameraRecording: false,
    tactical: null,
    es: null,
    theme: 'dark',
    primaryRadarName: '',
    lastFrameAt: 0,
    connected: false,
    loggedIn: false,        // 只有登录后才接收数据/弹告警，退出后一律静默
    alarmPrimed: false,     // 登录后首帧的历史告警视为"已读"，避免积压刷屏
    esTimer: null,          // SSE 心跳
    pollTimer: null,        // 统计轮询
  };

  /* ========================================================================
     工具
     ======================================================================== */
  const $ = (s) => document.querySelector(s);

  /* 提示条：不拦截鼠标（pointer-events 已在 CSS 处理），最多同时 3 条，
     可点 × 关闭；同类提示自动合并计数，避免刷屏遮挡界面。 */
  const TOAST_MAX = 3;
  function toast(title, body, kind, opts) {
    if (App.alertMode === 'off' && kind !== 'error') return null;
    // 未登录（登录页 / 已退出）时不弹告警类提示，避免告警浮层压在登录页上；
    // 启动/环境类提示可带 {allowLoggedOut:true} 例外放行。
    if (!App.loggedIn && (kind === 'warn' || kind === 'error') &&
        !(opts && opts.allowLoggedOut)) return null;
    const box = $('#toasts');
    // 同一标题 + 正文在 1.2s 内重复出现 → 合并为计数，不新增节点
    const sig = title + '|' + (body || '');
    const now = Date.now();
    const dup = box.lastElementChild;
    if (dup && dup.dataset.sig === sig && now - Number(dup.dataset.at || 0) < 1500) {
      const n = Number(dup.dataset.n || 1) + 1;
      dup.dataset.n = n; dup.dataset.at = now;
      const c = dup.querySelector('.tn');
      if (c) c.textContent = ' ×' + n;
      clearTimeout(Number(dup.dataset.timer || 0));
      dup.dataset.timer = String(setTimeout(() => dismissToast(dup), 3400));
      return dup;
    }
    const el = document.createElement('div');
    el.className = 'toast' + (kind ? ' ' + kind : '') + (kind === 'warn' || kind === 'error' ? ' alarm' : '');
    el.dataset.sig = sig; el.dataset.at = String(now); el.dataset.n = '1';
    el.innerHTML =
      `<div class="tt">${title}<span class="tn"></span></div>` +
      (body ? `<div class="tb">${body}</div>` : '') +
      `<button class="tx" title="关闭">✕</button>`;
    box.appendChild(el);
    el.querySelector('.tx').onclick = () => dismissToast(el);
    el.dataset.timer = String(setTimeout(() => dismissToast(el),
      (kind === 'error' || kind === 'warn') ? 4500 : 3200));
    while (box.children.length > TOAST_MAX) box.firstChild.remove();
    return el;
  }
  function dismissToast(el) {
    if (!el || !el.parentNode) return;
    clearTimeout(Number(el.dataset.timer || 0));
    el.style.transition = 'opacity .25s, transform .25s';
    el.style.opacity = '0';
    el.style.transform = 'translateX(26px)';
    setTimeout(() => el.remove(), 270);
  }
  /** 清空提示层（含未触发的定时器），退出登录时必须调用 */
  function clearToasts() {
    const box = $('#toasts');
    if (!box) return;
    for (const el of Array.from(box.children)) clearTimeout(Number(el.dataset.timer || 0));
    box.innerHTML = '';
  }

  /* 告警提示策略：mode = flash(弹提示) | quiet(仅角标) | off(全部关闭)
     并且强制最小间隔，防止回放时每秒几十条告警把界面糊住。 */
  const ALARM_MIN_GAP = 5000;
  let alarmLastToast = 0, alarmHeld = 0, alarmHeldTimer = null;
  function alarmNotify(a) {
    if (!App.loggedIn || App.alertMode !== 'flash') return;
    const now = Date.now();
    if (now - alarmLastToast < ALARM_MIN_GAP) {
      alarmHeld++;                                  // 限流窗口内只计数
      if (!alarmHeldTimer) {
        alarmHeldTimer = setTimeout(() => {
          const n = alarmHeld; alarmHeld = 0; alarmHeldTimer = null;
          if (n > 0 && App.alertMode === 'flash') {
            alarmLastToast = Date.now();
            toast('告警汇总', `另有 ${n} 条目标准报警已抑制提示（可在告警面板查看）`, 'warn');
          }
        }, ALARM_MIN_GAP - (now - alarmLastToast));
      }
      return;
    }
    alarmLastToast = now;
    toast(a.level >= 4 ? '紧急告警' : '告警',
      `批号 ${a.trackId} · ${a.type} · ${a.areaName} · 距离 ${(a.distance / 1000).toFixed(2)}km`,
      a.level >= 4 ? 'error' : 'warn');
  }
  function setAlertMode(mode) {
    App.alertMode = mode;
    document.body.setAttribute('data-alert', mode);
    try { localStorage.setItem('fdad_alert', mode); } catch (e) { /* ignore */ }
    const btn = $('#alarmModeBtn');
    if (btn) {
      btn.setAttribute('data-mode', mode);
      btn.textContent = { flash: '弹出', quiet: '仅角标', off: '关闭' }[mode] || mode;
      btn.title = {
        flash: '当前：弹出提示（已限流，不影响操作）——点击切换',
        quiet: '当前：仅角标，不弹提示——点击切换',
        off: '当前：告警提示已关闭——点击切换',
      }[mode] || '';
    }
    document.querySelectorAll('#alarmModeMenu button').forEach(b =>
      b.classList.toggle('on', b.dataset.mode === mode));
    const eb = document.getElementById('alQuiet');
    if (eb) eb.checked = mode !== 'flash';
    if (mode !== 'flash' && $('#toasts')) $('#toasts').innerHTML = '';
    toast('告警提示', {
      flash: '已开启弹出提示（同批告警自动合并、5 秒内只弹一条）',
      quiet: '已切换为「仅角标」：不再弹提示，界面操作不受打扰',
      off: '已关闭告警提示：仅告警面板内可见',
    }[mode] || mode, mode === 'off' ? 'warn' : undefined);
  }
  function cycleAlertMode() {
    const order = ['flash', 'quiet', 'off'];
    setAlertMode(order[(order.indexOf(App.alertMode) + 1) % order.length]);
  }

  /* ========================================================================
     告警声音提示（Web Audio 合成，无需音频文件）
     浏览器自动播放策略：AudioContext 需要一次用户交互后才能出声，
     因此在首次点击/按键时解锁。设置持久化到 localStorage(fdad_sound)。
     ======================================================================== */
  let audioCtx = null;
  function ensureAudio() {
    if (!audioCtx) {
      const AC = global.AudioContext || global.webkitAudioContext;
      if (!AC) return null;
      try { audioCtx = new AC(); } catch (e) { return null; }
    }
    if (audioCtx.state === 'suspended') audioCtx.resume().catch(() => { /* ignore */ });
    return audioCtx;
  }
  function beep(freq, at, dur, vol, type) {
    const ctx = ensureAudio();
    if (!ctx) return;
    const t = ctx.currentTime + at;
    const osc = ctx.createOscillator(), g = ctx.createGain();
    osc.type = type || 'sine';
    osc.frequency.setValueAtTime(freq, t);
    g.gain.setValueAtTime(0.0001, t);
    g.gain.exponentialRampToValueAtTime(Math.max(0.0002, vol), t + 0.02);
    g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
    osc.connect(g); g.connect(ctx.destination);
    osc.start(t); osc.stop(t + dur + 0.06);
  }
  /** level 4 紧急三连升调 / 3 重要双音 / 2 普通单音 */
  function playAlarmSound(level) {
    if (!App.soundOn || !(App.soundVol > 0)) return;
    const v = (App.soundVol / 100) * 0.5;
    if (level >= 4) { beep(880, 0, .12, v, 'square'); beep(1175, .16, .12, v, 'square'); beep(1568, .32, .2, v, 'square'); }
    else if (level === 3) { beep(740, 0, .14, v, 'square'); beep(988, .18, .22, v, 'square'); }
    else { beep(660, 0, .16, v, 'sine'); }
  }
  function syncSoundUI() {
    const btn = $('#soundBtn');
    if (btn) {
      btn.dataset.on = App.soundOn ? '1' : '0';
      btn.textContent = App.soundOn ? '开' : '关';
      btn.title = App.soundOn
        ? '告警声音提示已开启（音量 ' + App.soundVol + '%）——点击关闭'
        : '告警声音提示已关闭——点击开启';
    }
    document.querySelectorAll('#soundWrap > svg').forEach(s => { s.style.opacity = ''; });
    const icon = document.querySelector('#soundWrap > svg use');
    if (icon) icon.setAttribute('href', App.soundOn ? '#i-sound' : '#i-mute');
    const vol = $('#soundVol'), volVal = $('#soundVolVal');
    if (vol) vol.value = App.soundVol;
    if (volVal) volVal.textContent = App.soundVol;
  }
  function setSound(on) {
    App.soundOn = !!on;
    try { localStorage.setItem('fdad_sound', JSON.stringify({ on: App.soundOn, vol: App.soundVol })); }
    catch (e) { /* ignore */ }
    syncSoundUI();
    if (App.soundOn) { playAlarmSound(2); toast('声音提示', '已开启告警提示音（音量 ' + App.soundVol + '%）'); }
    else toast('声音提示', '已关闭告警提示音');
  }
  function setSoundVol(v) {
    App.soundVol = Math.max(0, Math.min(100, Math.round(Number(v) || 0)));
    try { localStorage.setItem('fdad_sound', JSON.stringify({ on: App.soundOn, vol: App.soundVol })); }
    catch (e) { /* ignore */ }
    syncSoundUI();
  }
  function initSound() {
    let cfg = {};
    try { cfg = JSON.parse(localStorage.getItem('fdad_sound') || '{}') || {}; } catch (e) { /* ignore */ }
    App.soundOn = !!cfg.on;
    App.soundVol = (cfg.vol == null ? 60 : Math.max(0, Math.min(100, Number(cfg.vol) || 0)));
    syncSoundUI();
    const btn = $('#soundBtn');
    if (btn) btn.onclick = () => setSound(!App.soundOn);
    document.querySelectorAll('#soundMenu button[data-act]').forEach(b => {
      b.onclick = (e) => { e.stopPropagation(); setSound(b.dataset.act === 'on'); };
    });
    const vol = $('#soundVol');
    if (vol) vol.oninput = () => setSoundVol(vol.value);
    // 首次用户交互解锁 AudioContext（浏览器自动播放策略）
    const unlock = () => {
      ensureAudio();
      global.removeEventListener('pointerdown', unlock);
      global.removeEventListener('keydown', unlock);
    };
    global.addEventListener('pointerdown', unlock);
    global.addEventListener('keydown', unlock);
  }

  /* ========================================================================
     告警弹窗显隐已并入「告警提示」（2026-09-16 合并需求）：
     旧「弹窗 隐藏」= 新「仅角标」模式，不再单独设状态项。
     ======================================================================== */

  /* ========================================================================
     左面板 收起 / 展开：扩大态势显示范围（右侧面板已改为浮层，不再收起）
     快捷键：[ 收左 / \ 复位；状态持久化，重启后保持
     ======================================================================== */
  function setPaneVis(side, show) {
    if (side !== 'left') return;
    document.body.classList.toggle('hide-left', !show);
    try { localStorage.setItem('fdad_pane_' + side, show ? '1' : '0'); } catch (e) { /* ignore */ }
    syncPaneHandles();
    setTimeout(() => { if (App.tactical) App.tactical.resize(); }, 250);
  }
  function syncPaneHandles() {
    const l = document.body.classList.contains('hide-left');
    const hl = $('#hdLeft');
    if (hl) hl.title = (l ? '展开' : '收起') + '左侧设备树（快捷键 [）';
  }
  function initPaneVis() {
    let l = '1';
    try { l = localStorage.getItem('fdad_pane_left') || '1'; } catch (e) { /* ignore */ }
    document.body.classList.toggle('hide-left', l === '0');
    const hl = $('#hdLeft');
    if (hl) hl.onclick = () => setPaneVis('left', document.body.classList.contains('hide-left'));
    global.addEventListener('keydown', (e) => {
      if (e.ctrlKey || e.altKey || e.metaKey) return;
      const t = e.target;
      if (t && /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName)) return;
      if (e.key === '[') setPaneVis('left', document.body.classList.contains('hide-left'));
      else if (e.key === '\\') setPaneVis('left', true);
    });
    syncPaneHandles();
  }

  /* ========================================================================
     前端版本戳：服务端在 /api/stats 里带 static 目录的构建号，
     与页面 meta 不一致时提示刷新 —— 避免"改了代码但大屏一直开着的旧页面不生效"。
     ======================================================================== */
  const PAGE_BUILD = (function () {
    const m = document.querySelector('meta[name="fdad-build"]');
    return m ? m.getAttribute('content') : '';
  })();
  function checkBuild(build) {
    if (!build || !PAGE_BUILD || build === PAGE_BUILD || App.buildWarned) return;
    App.buildWarned = true;
    const u = $('#sbUpdate');
    if (u) {
      u.classList.remove('hidden');
      u.onclick = () => global.location.reload();
    }
    toast('系统更新', '检测到前端有新版本，请刷新页面加载（右下角「⟳ 有新版本」）', 'warn',
      { allowLoggedOut: true });
  }
  function initAlert() {
    const mq = global.matchMedia && global.matchMedia('(prefers-reduced-motion: reduce)');
    App.noMotion = !!(mq && mq.matches);
    document.body.classList.toggle('no-motion', App.noMotion);
    if (mq) {
      const on = (e) => { App.noMotion = e.matches; document.body.classList.toggle('no-motion', e.matches); };
      if (mq.addEventListener) mq.addEventListener('change', on);
      else if (mq.addListener) mq.addListener(on);
    }
    let mode = 'flash';
    try { mode = localStorage.getItem('fdad_alert') || 'flash'; } catch (e) { /* ignore */ }
    // 旧版「弹窗 已隐藏」迁移：等价于「仅角标」模式（2026-09-16 合并）
    try {
      if (localStorage.getItem('fdad_toastvis') === 'hidden') {
        if (mode === 'flash') mode = 'quiet';
        localStorage.removeItem('fdad_toastvis');
      }
    } catch (e) { /* ignore */ }
    App.alertMode = mode;
    document.body.setAttribute('data-alert', mode);
    const btn = $('#alarmModeBtn');
    if (btn) {
      btn.onclick = (e) => { e.stopPropagation(); cycleAlertMode(); };
      btn.setAttribute('data-mode', mode);
      btn.textContent = { flash: '弹出', quiet: '仅角标', off: '关闭' }[mode] || mode;
    }
    document.querySelectorAll('#alarmModeMenu button').forEach(b => {
      b.onclick = () => setAlertMode(b.dataset.mode);
      b.classList.toggle('on', b.dataset.mode === mode);
    });
  }

  let modalCur = null;
  function modal(cfg) {
    closeModal();
    const mask = document.createElement('div');
    mask.className = 'modal-mask';
    const btns = (cfg.buttons || [{ text: '关闭' }]).map((b, i) =>
      `<button class="btn ${b.cls || ''}" data-i="${i}">${b.text}</button>`).join('');
    mask.innerHTML = `<div class="modal${cfg.wide ? ' wide' : ''}">
      <div class="modal-h">
        <svg viewBox="0 0 24 24"><use href="#${cfg.icon || 'i-info'}"/></svg>
        <span>${cfg.title || ''}</span><span class="grow"></span>
        <button class="icon-btn" data-close="1" style="width:24px;height:24px">
          <svg viewBox="0 0 24 24" style="width:13px;height:13px"><use href="#i-close"/></svg></button>
      </div>
      <div class="modal-b">${cfg.body || ''}</div>
      ${btns ? `<div class="modal-f">${btns}</div>` : ''}
    </div>`;
    document.getElementById('modalRoot').appendChild(mask);
    modalCur = mask;
    mask.addEventListener('click', (e) => { if (e.target === mask) closeModal(); });
    mask.querySelector('[data-close]').onclick = closeModal;
    mask.querySelectorAll('.modal-f .btn').forEach(btn => {
      btn.onclick = () => {
        const b = (cfg.buttons || [])[Number(btn.dataset.i)];
        if (!b) return;
        if (b.onClick) { if (b.onClick() === false) return; }
        if (b.close !== false) closeModal();
      };
    });
    return mask;
  }
  function closeModal() { if (modalCur) { modalCur.remove(); modalCur = null; } }

  /* ========================================================================
     主题
     ======================================================================== */
  function setTheme(t) {
    App.theme = t;
    document.documentElement.setAttribute('data-theme', t);
    if (App.tactical) App.tactical.setTheme(t);
    try { localStorage.setItem('fdad_theme', t); } catch (e) { /* ignore */ }
    document.querySelectorAll('#cfTheme button').forEach(b =>
      b.classList.toggle('on', b.dataset.t === t));
  }
  function cycleTheme() {
    const order = ['dark', 'color', 'light'];
    const i = order.indexOf(App.theme);
    const t = order[(i + 1) % order.length];
    setTheme(t);
    toast('界面主题', { dark: '深色（默认）', color: '多色', light: '亮色' }[t]);
  }

  /* ========================================================================
     登录
     ======================================================================== */
  function bindLogin() {
    $('#loginForm').addEventListener('submit', (e) => {
      e.preventDefault();
      const u = $('#lgUser').value.trim();
      const p = $('#lgPass').value;
      const err = $('#lgErr');
      err.textContent = '';
      if (!u) { err.textContent = '用户名为空！'; return; }
      if (!p) { err.textContent = '密码为空！'; return; }
      const btn = $('.btn-login');
      btn.textContent = '登录中…';
      btn.disabled = true;
      global.API.login(u, p).then(r => {
        btn.textContent = '登  录';
        btn.disabled = false;
        if (!r.ok) { err.textContent = r.error || '登录失败'; return; }
        try {
          if ($('#lgRemember').checked) localStorage.setItem('fdad_user', JSON.stringify({ u, p }));
          else localStorage.removeItem('fdad_user');
          // 会话 token 必须落盘：否则浏览器刷新后又回到登录页（详见 restoreSession）
          if (r.token) localStorage.setItem('fdad_token', r.token);
        } catch (e2) { /* ignore */ }
        App.sessionToken = r.token || null;
        App.curUser = r.user;
        $('#curUser').textContent = r.user;
        $('#lgVer').textContent = 'version: ' + (r.version || 'v3.0.11');
        enterApp();
      }).catch(e2 => {
        btn.textContent = '登  录';
        btn.disabled = false;
        err.textContent = '无法连接服务：' + e2.message;
      });
    });
    // 密码 显示 / 隐藏
    const pw = $('#lgPass'), pwBtn = $('#pwToggle');
    if (pw && pwBtn) {
      pwBtn.onclick = () => {
        const show = pw.type === 'password';
        pw.type = show ? 'text' : 'password';
        const box = pwBtn.closest('.login-input');
        if (box) box.classList.toggle('showing', show);
        pwBtn.setAttribute('aria-label', show ? '隐藏密码' : '显示密码');
        pw.focus();
        try { pw.setSelectionRange(pw.value.length, pw.value.length); } catch (e) { /* ignore */ }
      };
    }
    try {
      const saved = JSON.parse(localStorage.getItem('fdad_user') || 'null');
      if (saved) { $('#lgUser').value = saved.u; $('#lgPass').value = saved.p; $('#lgRemember').checked = true; }
    } catch (e) { /* ignore */ }
  }

  function enterApp() {
    App.loggedIn = true;
    $('#login').style.display = 'none';
    $('#app').classList.add('on');
    setTimeout(() => {
      if (App.tactical) {
        App.tactical.resize();
        if (!App.kioskRange) autoFrame();   // 大屏指定了固定量程时不做自适应
      }
    }, 80);
    boot();
    applyKioskParams();
  }

  /** 刷新 / 重开浏览器后恢复会话：本地存有 token 且服务端会话仍有效 → 直接进主界面，
      不再退回登录页（大屏 ?autologin=1 场景除外，由其自身流程处理）。
      关键点：只有在"服务端明确答复会话失效"时才清除本地 token；
      后端不可达（离线降级）时一律保留，避免一次临时断网就丢掉登录态。 */
  function restoreSession() {
    let token = null, q = null;
    try {
      token = localStorage.getItem('fdad_token');
      q = new URLSearchParams(global.location.search);
    } catch (e) { return false; }
    if (!token || (q && q.get('autologin') === '1')) return false;
    // 离线演示数据源：token 固定为 'offline'，后端本来就不可达 → 直接进主界面
    if (token === 'offline' && global.API.MODE && global.API.MODE.offline) {
      App.sessionToken = token;
      App.curUser = (global.OFFLINE && global.OFFLINE.userData && global.OFFLINE.userData.username) || 'admin';
      $('#curUser').textContent = App.curUser;
      enterApp();
      return true;
    }
    global.API.sessionCheck(token).then(r => {
      if (r && r.ok) {
        $('#curUser').textContent = r.user || 'admin';
        App.curUser = r.user || 'admin';
        App.sessionToken = token;
        enterApp();
        toast('会话', '登录状态已恢复（' + (r.user || 'admin') + '）');
        return;
      }
      // 服务端明确判定失效（且不是离线降级）→ 清掉本地 token，避免反复无效请求
      if (r && r.ok === false && !(global.API.MODE && global.API.MODE.offline)) {
        try { localStorage.removeItem('fdad_token'); } catch (e2) { /* ignore */ }
      }
    }).catch(() => { /* 服务不可达 → 保留 token，留在登录页 */ });
    return true;
  }

  /* 大屏 / 演示模式：?autologin=1&view=geo&panel=alarmInfo
     指挥中心大屏常开场景无需人工输入账号密码；也可用于自动化截图。 */
  function applyKioskParams() {
    let q;
    try { q = new URLSearchParams(global.location.search); } catch (e) { return; }
    const view = q.get('view');
    if (view && /^(PPI|GEO)$/i.test(view)) {
      const b = document.querySelector('#segMode button[data-mode="' + view.toUpperCase() + '"]');
      if (b) b.click();
    }
    const panel = q.get('panel');
    if (panel) setTimeout(() => openPanel(panel), 120);
    if (q.get('tiles') === '0') App.tactical.opts.showTiles = false;
    // 大屏可固定初始量程（米）：?range=20000
    const rng = Number(q.get('range'));
    if (rng > 0 && isFinite(rng)) {
      App.tactical.opts.range = rng;
      App.kioskRange = rng;
      syncRangeButtons(rng);            // 同步量程按钮高亮
      updateMapMeta();
    }
  }

  function kioskAutoLogin() {
    let q;
    try { q = new URLSearchParams(global.location.search); } catch (e) { return false; }
    if (q.get('autologin') !== '1') return false;
    const sys = App.system || {};
    const ud = sys.userData || {};
    $('#lgUser').value = q.get('user') || ud.username || 'admin';
    $('#lgPass').value = q.get('pass') || ud.password || '';
    $('#lgRemember').checked = false;
    setTimeout(() => { const f = $('#loginForm'); if (f) f.requestSubmit ? f.requestSubmit() : f.dispatchEvent(new Event('submit')); }, 150);
    return true;
  }

  /** 退出登录：必须把"运行态"清干净，否则告警提示/角标会残留在登录页上。
      顺序：先置静默标记 → 停流 → 清浮层 → 复位告警 → 清态势/面板 → 切界面 */
  function logout() {
    App.loggedIn = false;                       // 之后的帧、告警、提示一律忽略
    try { localStorage.removeItem('fdad_token'); } catch (e) { /* ignore */ }
    stopStream();                               // 断开 SSE + 心跳 + 轮询
    closeModal();                               // 关掉所有弹窗
    clearToasts();                              // 清掉全部提示（含未触发的定时器）
    resetAlarmRuntime();                        // 清告警数据 / 未读角标 / 限流计时器
    if (App.tactical) App.tactical.clearTracks();   // 清掉态势图残留航迹
    App.selectedTrack = null;
    App.frame = null;
    if (global.Panels) {
      if (global.Panels.clear) global.Panels.clear();
      else if (global.Panels.render) global.Panels.render('targetInfo');
    }
    hideDock();
    hideDetail();
    $('#app').classList.remove('on');
    $('#login').style.display = 'flex';
    $('#lgPass').value = '';
    // 最后再提示一次（此时 loggedIn=false，告警类提示已被拦截，只剩这条普通提示）
    toast('系统', '已退出登录');
  }

  /* ========================================================================
     设备树 DeviceTreeView
     ======================================================================== */
  const COLLAPSE = {};

  function renderTree() {
    const host = $('#sideBody');
    const regions = App.devices.regions || [];
    if (!regions.length) {
      host.innerHTML = '<div style="padding:18px;color:var(--fg-3);font-size:12px;text-align:center">暂无区域，请点击下方「添加区域」</div>';
      return;
    }
    host.innerHTML = regions.map(reg => {
      const collapsed = !!COLLAPSE[reg.id];
      const rdOn = (reg.radars || []).filter(r => r.online).length;
      const items = [
        ...(reg.radars || []).map(r => leaf('radar', r, 'i-radar', r.online, (r.model || '').replace('BWR-', ''), r.source === 'demo')),
        ...(reg.cameras || []).map(c => leaf('camera', c, 'i-camera', c.online, '', c.source === 'demo')),
        ...(reg.alarmAreas || []).map(a => leaf('alarmArea', a, 'i-shield', false, (a.points || []).length + '点', false)),
        ...(reg.spectrums || []).map(s => leaf('spectrum', s, 'i-spectrum', s.online, '', s.source === 'demo')),
      ].join('');
      return `<div class="tree-region">
        <div class="tree-node ${collapsed ? 'collapsed' : ''}" data-region="${reg.id}">
          <svg class="caret" viewBox="0 0 24 24"><use href="#i-down"/></svg>
          <svg class="ico" viewBox="0 0 24 24" style="color:var(--accent)"><use href="#i-map"/></svg>
          <span class="nm">${reg.name}</span>
          <span class="tag">${(reg.radars || []).length}雷达/${rdOn}在线</span>
        </div>
        <div class="tree-children ${collapsed ? 'hide' : ''}" data-region-body="${reg.id}">${items}</div>
      </div>`;
    }).join('');

    host.querySelectorAll('[data-region]').forEach(n => {
      n.onclick = () => {
        const id = n.dataset.region;
        COLLAPSE[id] = !COLLAPSE[id];
        n.classList.toggle('collapsed', !!COLLAPSE[id]);
        const body = host.querySelector(`[data-region-body="${id}"]`);
        if (body) body.classList.toggle('hide', !!COLLAPSE[id]);
      };
      n.oncontextmenu = (e) => { e.preventDefault(); regionMenu(n.dataset.region); };
    });

    host.querySelectorAll('[data-kind]').forEach(n => {
      n.onclick = () => {
        const kind = n.dataset.kind, id = n.dataset.id;
        if (kind === 'radar') { App.selectedRadarId = id; openPanel('radars'); }
        else if (kind === 'camera') { App.selectedCameraId = id; openPanel('cameras'); }
        else if (kind === 'alarmArea') { App.selectedAreaId = id; openPanel('alarmArea'); }
        else if (kind === 'spectrum') { openPanel('spectrum'); }
      };
      n.oncontextmenu = (e) => { e.preventDefault(); deviceMenu(n.dataset.kind, n.dataset.id); };
    });
  }

  function leaf(kind, item, icon, online, tag, demo) {
    const sel = (kind === 'radar' && App.selectedRadarId === item.id) ||
      (kind === 'camera' && App.selectedCameraId === item.id) ||
      (kind === 'alarmArea' && App.selectedAreaId === item.id);
    return `<div class="tree-node tree-child ${sel ? 'sel' : ''}" data-kind="${kind}" data-id="${item.id}">
      <svg class="ico" viewBox="0 0 24 24"><use href="#${icon}"/></svg>
      <span class="nm">${item.name}</span>
      ${demo ? '<span class="tag demo">演示</span>' : ''}
      ${tag ? `<span class="tag">${tag}</span>` : ''}
      <span class="st ${online ? 'on' : ''}"></span>
    </div>`;
  }

  function regionMenu(regionId) {
    const reg = App.devices.regions.find(r => r.id === regionId) || {};
    modal({
      title: '区域设置', icon: 'i-map',
      body: `<div class="field"><label>区域名称</label>
          <input class="inp" id="mRegionName" value="${reg.name || ''}"></div>
        <div style="font-size:11.5px;color:var(--fg-3)">删除区域将同时删除区域内所有设备。</div>`,
      buttons: [
        { text: '取消' },
        {
          text: '删除区域', cls: 'danger', close: false, onClick: () => {
            if (!confirm('删除区域并删除区域内所有设备？')) return false;
            global.API.mutate({ op: 'delete', kind: 'region', regionId })
              .then(() => { closeModal(); toast('区域', '区域已删除'); reloadDevices(); });
            return false;
          }
        },
        {
          text: '保存', cls: 'primary', close: false, onClick: () => {
            const name = document.getElementById('mRegionName').value.trim();
            if (!name) { toast('警告', '区域未设置，请选择区域后重试！', 'warn'); return false; }
            global.API.mutate({ op: 'update', kind: 'region', regionId, name })
              .then(r => {
                if (!r.ok) { toast('警告', r.error, 'warn'); return; }
                closeModal(); toast('区域', '区域已更新'); reloadDevices();
              });
            return false;
          }
        },
      ],
    });
  }

  function deviceMenu(kind, id) {
    const label = { radar: '雷达', camera: '光电', alarmArea: '警区', spectrum: '侦测设备' }[kind] || kind;
    if (kind === 'radar') { App.selectedRadarId = id; openPanel('radars'); }
    else if (kind === 'camera') { App.selectedCameraId = id; openPanel('cameras'); }
    else if (kind === 'alarmArea') { App.selectedAreaId = id; openPanel('alarmArea'); }
    else openPanel('spectrum');
    setTimeout(() => {
      modal({
        title: label + '操作', icon: 'i-settings',
        body: `<div style="font-size:12.5px;color:var(--fg-2);line-height:1.9">
            对象：<b style="color:var(--accent)">${findName(kind, id)}</b><br>
            在右侧面板中可查看详情、修改配置或删除该设备。</div>`,
        buttons: [
          { text: '删除' + label, cls: 'danger', onClick: () => doDelete(kind, id) },
          { text: '查看详情', cls: 'primary' },
        ],
      });
    }, 30);
  }

  function findName(kind, id) {
    for (const r of (App.devices.regions || [])) {
      const all = [...(r.radars || []), ...(r.cameras || []), ...(r.alarmAreas || []), ...(r.spectrums || [])];
      const f = all.find(x => x.id === id);
      if (f) return f.name;
    }
    return id;
  }

  function regionIdOf(id) {
    for (const r of (App.devices.regions || [])) {
      const all = [...(r.radars || []), ...(r.cameras || []), ...(r.alarmAreas || []), ...(r.spectrums || [])];
      if (all.some(x => x.id === id)) return r.id;
    }
    return (App.devices.regions[0] || {}).id;
  }

  const DEL_LABEL = { radar: '删除雷达？', camera: '删除光电？', alarmArea: '删除警区？', spectrum: '移除侦测设备？' };
  function doDelete(kind, id) {
    if (!confirm(DEL_LABEL[kind] || '确认删除？')) return;
    global.API.mutate({ op: 'delete', kind, regionId: regionIdOf(id), itemId: id })
      .then(() => { toast('设备管理', '已删除'); reloadDevices(); })
      .catch(e => toast('错误', e.message, 'error'));
  }

  /* ========================================================================
     添加设备（简化表单）
     ======================================================================== */
  function addDevice(kind) {
    const reg = App.devices.regions[0];
    if (!reg) { toast('警告', '区域未设置，请选择区域后重试！', 'warn'); return; }
    const c = App.tactical.opts.center;
    const forms = {
      region: `<div class="field"><label>区域名称 *</label><input class="inp" id="adName" placeholder="例如：塔城地区"></div>`,
      radar: `<div class="field"><label>雷达名称 *</label><input class="inp" id="adName"></div>
        <div class="field-row">
          <div class="field"><label>雷达型号</label><select class="inp" id="adModel">${
            ((App.system.radarOption || {}).models || ['BWR-T20']).map(m => `<option>${m}</option>`).join('')}</select></div>
          <div class="field"><label>探测威力(m)</label><input class="inp mono" id="adRange" value="12000"></div>
        </div>
        <div class="field-row">
          <div class="field"><label>纬度</label><input class="inp mono" id="adLat" value="${c.lat.toFixed(6)}"></div>
          <div class="field"><label>经度</label><input class="inp mono" id="adLon" value="${c.lon.toFixed(6)}"></div>
        </div>
        <div class="field-row">
          <div class="field"><label>IP</label><input class="inp mono" id="adIp" value="192.168.8.100"></div>
          <div class="field"><label>端口</label><input class="inp mono" id="adPort" value="5001"></div>
        </div>`,
      camera: `<div class="field"><label>光电名称 *</label><input class="inp" id="adName"></div>
        <div class="field-row">
          <div class="field"><label>纬度</label><input class="inp mono" id="adLat" value="${c.lat.toFixed(6)}"></div>
          <div class="field"><label>经度</label><input class="inp mono" id="adLon" value="${c.lon.toFixed(6)}"></div>
        </div>
        <div class="field-row">
          <div class="field"><label>IP</label><input class="inp mono" id="adIp" value="192.168.8.150"></div>
          <div class="field"><label>端口</label><input class="inp mono" id="adPort" value="8000"></div>
        </div>`,
      alarmArea: `<div class="field"><label>警区名称 *</label><input class="inp" id="adName"></div>
        <div class="field-row">
          <div class="field"><label>纬度</label><input class="inp mono" id="adLat" value="${c.lat.toFixed(6)}"></div>
          <div class="field"><label>经度</label><input class="inp mono" id="adLon" value="${c.lon.toFixed(6)}"></div>
        </div>
        <div class="field-row">
          <div class="field"><label>半边长(m)</label><input class="inp mono" id="adSize" value="2000"></div>
          <div class="field"><label>类型</label><select class="inp" id="adType">
            <option value="SHIELD">屏蔽区</option><option value="SEA">海面区域</option></select></div>
        </div>
        <div style="font-size:11.5px;color:var(--fg-3)">将生成一个以中心点为中心的正方形警区，后续可在「警区列表」中查看。</div>`,
      spectrum: `<div class="field"><label>侦测名称 *</label><input class="inp" id="adName"></div>
        <div class="field-row">
          <div class="field"><label>纬度</label><input class="inp mono" id="adLat" value="${c.lat.toFixed(6)}"></div>
          <div class="field"><label>经度</label><input class="inp mono" id="adLon" value="${c.lon.toFixed(6)}"></div>
        </div>
        <div class="field-row">
          <div class="field"><label>IP</label><input class="inp mono" id="adIp" value="127.0.0.1"></div>
          <div class="field"><label>TCP 端口</label><input class="inp mono" id="adPort" value="6667"></div>
        </div>`,
    };
    const titles = { region: '添加区域', radar: '添加雷达', camera: '添加光电', alarmArea: '添加警区', spectrum: '添加侦测设备' };
    modal({
      title: titles[kind], icon: 'i-plus',
      body: forms[kind],
      buttons: [
        { text: '取消' },
        {
          text: '确定', cls: 'primary', close: false, onClick: () => {
            const name = (document.getElementById('adName').value || '').trim();
            const lb = { region: '区域', radar: '雷达名称', camera: '光电名称', alarmArea: '警区名称', spectrum: '侦测名称' }[kind];
            if (!name) { toast('警告', (kind === 'region' ? '区域未设置，请选择区域后重试！' : lb + '未设置！'), 'warn'); return false; }
            const g = (id) => { const e = document.getElementById(id); return e ? e.value.trim() : ''; };
            let item = { name };
            if (kind === 'radar') {
              item.model = g('adModel');
              item.detection_range = Number(g('adRange')) || 12000;
              item.azimuth_coverage = 360;
              item.sn = 'sn' + Date.now().toString().slice(-6);
              item.coord = { lat: Number(g('adLat')), lon: Number(g('adLon')), azi: 0 };
              item.nwk = { ip: g('adIp'), port: Number(g('adPort')) || 5001, proto: 'TCP', conv: 0 };
              item.hardware = {
                freq: 2, cfar: 1, speed: 0, rcs: 0, workingMode: 1,
                scanRangeLow: 0, scanRangeHigh: 360, angleRangeLow: 0, angleRangeHigh: 360,
                heightRangeLow: -1000, heightRangeHigh: 10000,
                speedRangeLow: 0, speedRangeHigh: 1000, rcsRangeLow: 0, rcsRangeHigh: 10000,
              };
              item.display = { tail: 60, site: 0, aocLow: 0, aocHigh: 360, pitchWaveLevel: 1, typeFiltering: 0 };
            } else if (kind === 'camera') {
              const lat = Number(g('adLat')), lon = Number(g('adLon'));
              item.coord = { lat, lon, alt: 10 };
              item.radarId = (reg.radars[0] || {}).id || null;
              item.trackMode = 1;
              item.calibrated = false;
              item.ptz = { pan: 0, tilt: 0, zoom: 1, focus: 30, iris: 50 };
              item.fov = { horizontal: 12, vertical: 6.8, ccdWidth: 6.4, ccdHeight: 3.6, minFocus: 6 };
              item.nwk = { ip: g('adIp'), port: Number(g('adPort')) || 8000, proto: 'TCP' };
            } else if (kind === 'alarmArea') {
              const lat = Number(g('adLat')), lon = Number(g('adLon')), s = Number(g('adSize')) || 2000;
              const dLat = s / 111320, dLon = s / (111320 * Math.cos(lat * Math.PI / 180));
              item.type = g('adType');
              item.color = item.type === 'SEA' ? '#2fa8d8' : '#ff3b30';
              item.enable = true;
              item.points = [
                { lat: lat + dLat, lon: lon - dLon },
                { lat: lat + dLat, lon: lon + dLon },
                { lat: lat - dLat, lon: lon + dLon },
                { lat: lat - dLat, lon: lon - dLon },
              ];
            } else if (kind === 'spectrum') {
              item.coord = { lat: Number(g('adLat')), lon: Number(g('adLon')), alt: 8 };
              item.nwk = { ip: g('adIp'), port: Number(g('adPort')) || 6667 };
              item.jammer = false;
              item.band = [300, 6000];
              item.deviceType = 'Drone IFF Base Station';
            }
            const body = kind === 'region'
              ? { op: 'add', kind: 'region', name }
              : { op: 'add', kind, regionId: reg.id, item };
            global.API.mutate(body).then(r => {
              if (!r.ok) { toast('警告', r.error, 'warn'); return; }
              closeModal();
              toast('设备管理', lb + '添加成功：' + name);
              reloadDevices();
            }).catch(e => toast('错误', e.message, 'error'));
            return false;
          }
        },
      ],
    });
  }

  /* ========================================================================
     面板切换
     ======================================================================== */
  /** 退出登录并停止后台服务（/api/system/shutdown 优雅停机） */
  function stopServiceAndLogout() {
    try { global.API.post('/api/system/shutdown', {}).catch(() => {}); } catch (e) { /* ignore */ }
    setTimeout(() => {
      logout();
      toast('服务', '后台服务已停止。重新启动请双击 web-terminal 目录下的 启动服务.bat', 'warn');
    }, 600);
  }

  function openPanel(pane) {
    App.currentPane = pane;
    global.Panels.render(pane);
    document.querySelectorAll('#tbNav .nav-btn').forEach(b =>
      b.classList.toggle('on', b.dataset.panel === pane));
    renderSide(pane);
    // 浮层功能面板：点顶部菜单单独显示
    const dock = $('#dockPanel');
    if (dock) {
      dock.classList.add('on');
      const t = $('#dockTitle');
      if (t && SIDE_TITLES[pane]) t.textContent = SIDE_TITLES[pane];
      setTimeout(() => { if (App.tactical) App.tactical.resize(); }, 60);
    }
  }

  /** 关闭浮层功能面板（✕ 按钮 / 再次点击同一顶部菜单） */
  function hideDock() {
    const dock = $('#dockPanel');
    if (dock) dock.classList.remove('on');
    document.querySelectorAll('#tbNav .nav-btn').forEach(b => b.classList.remove('on'));
    App.currentPane = null;
    setTimeout(() => { if (App.tactical) App.tactical.resize(); }, 60);
  }

  /* ========================================================================
     左侧信息栏：跟随顶部菜单显示对应信息（不再固定显示设备分类树）
     ======================================================================== */
  const SIDE_TITLES = {
    targetInfo: '目标信息', alarmInfo: '报警信息', radars: '雷达列表',
    cameras: '光电列表', alarmArea: '警区列表', deviceMgr: '设备管理',
    spectrum: '侦测反制', playback: '数据回放', config: '系统设置',
  };
  function detRangeOf(rd) {
    const v = rd && (rd.detectionRange != null ? rd.detectionRange : rd.detection_range);
    return (v != null && isFinite(v)) ? v : null;
  }
  let sideSig = '';
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, c => (
      { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }
  function renderSide(pane, force) {
    const body = $('#sideBody');
    if (!body) return;
    pane = pane || App.currentPane || 'targetInfo';
    const title = $('#sideTitle');
    if (title && SIDE_TITLES[pane]) title.textContent = SIDE_TITLES[pane];

    let html = '', sig = pane;
    if (pane === 'radars') {
      // 单击选中显示设备基本信息（平台监听/链路参数已迁至「设备管理」菜单，2026-09-16 需求）
      const rads = (App.devices.regions || []).flatMap(r => r.radars || []);
      if (!rads.some(x => x.id === App.selectedRadarId)) {
        App.selectedRadarId = rads.length ? rads[0].id : null;
      }
      const rows = rads.map(rd => {
        const sel = rd.id === App.selectedRadarId;
        let h = `<div class="side-row${sel ? ' sel' : ''}" data-rid="${esc(rd.id)}">` +
          `<i class="dot" style="background:${rd.online ? '#35e08a' : '#5a6b80'}"></i>` +
          `<span class="txt">${esc(rd.name)} <small style="opacity:.6">${esc((rd.nwk && rd.nwk.ip) || '')}</small></span>` +
          `<b>${rd.online ? '在线' : '离线'}</b></div>`;
        if (sel) {
          const det = detRangeOf(rd);
          h += `<div class="side-kv"><span>型号</span><b>${esc(rd.model || '-')}</b></div>` +
            `<div class="side-kv"><span>探测威力</span><b>${det != null ? (det / 1000).toFixed(1) + ' km' : '-'}</b></div>` +
            `<div class="side-kv"><span>中心指向</span><b>${((rd.coord && rd.coord.azi) || 0).toFixed(1)}°</b></div>` +
            `<div class="side-kv"><span>坐标</span><b>${rd.coord ? rd.coord.lat.toFixed(4) + ', ' + rd.coord.lon.toFixed(4) : '-'}</b></div>` +
            `<div class="side-kv"><span>IP:端口</span><b>${esc((rd.nwk && rd.nwk.ip) || '-')}:${esc((rd.nwk && rd.nwk.port) || '-')}</b></div>`;
        }
        return h;
      }).join('');
      html = rows;
      sig += '|rdev|' + rads.map(x => (x.online ? 1 : 0) + (x.id === App.selectedRadarId ? '*' : '')).join('') ;
      if (sig === sideSig && !force) return;
      sideSig = sig;
      if (body) body.innerHTML = html;
      const tg = $('#sideTag'); if (tg) tg.textContent = '';
      return;
    }

    if (pane === 'deviceMgr') {
      // 左栏设备分类统计（雷达/光电/侦测/警区计数）已按 2026-09-16 需求删除；
      // 设备以列表显示在右侧「设备管理」面板内
      html = '<div class="side-empty" style="margin-top:6px">设备列表与平台监听在右侧「设备管理」面板</div>';
      sig += '|mgr';
      if (sig === sideSig && !force) return;
      sideSig = sig;
      body.innerHTML = html;
      return;
    }

    if (pane === 'targetInfo') {
      // 该区块已按需求删除：左栏不再显示 批号/累计点统计 与 目标类型计数
      html = '';
      sig += '|ti';
    } else if (pane === 'alarmInfo') {
      const list = (App.alarms || []).slice(0, 12);
      const lv = [0, 0, 0, 0, 0];
      (App.alarms || []).forEach(a => { lv[a.level >= 4 ? 4 : a.level] = (lv[a.level >= 4 ? 4 : a.level] || 0) + 1; });
      html = `<div class="side-stat"><div class="ss"><b>${(App.alarms || []).length}</b><span>告警总数</span></div>` +
             `<div class="ss"><b class="warn">${lv[4] + lv[3]}</b><span>紧急/重要</span></div></div>` +
             (list.length ? list.map(a =>
               `<div class="side-row"><i class="dot" style="background:${a.level >= 4 ? '#ff4257' : '#ffb020'}"></i>` +
               `<span class="txt">${esc(new Date(a.startTs).toLocaleTimeString('zh-CN', { hour12: false }))} 批${esc(a.trackId)} ${esc(a.type)}</span></div>`).join('')
               : '<div class="side-empty">暂无报警</div>');
      sig += '|' + (App.alarms || []).length;
    } else if (pane === 'cameras') {
      const cams = (App.devices.regions || []).flatMap(r => r.cameras || []);
      html = cams.map(c => `<div class="side-row" data-id="${esc(c.id)}">` +
        `<i class="dot" style="background:${c.online ? '#35e08a' : '#5a6b80'}"></i>` +
        `<span class="txt">${esc(c.name)}</span><b>${c.recording ? '● 录制' : (c.online ? '在线' : '离线')}</b></div>`).join('') ||
        '<div class="side-empty">暂无光电设备</div>';
      sig += '|' + cams.length;
    } else if (pane === 'alarmArea') {
      const areas = (App.devices.regions || []).flatMap(r => r.alarmAreas || []);
      html = areas.map(a => {
        const off = a.enable === false;
        return `<div class="side-row" data-id="${esc(a.id)}"${off ? ' style="opacity:.45"' : ''}>` +
          `<i class="dot" style="background:${off ? '#5a6b80' : esc(a.color || '#ff3b30')}"></i>` +
          `<span class="txt">${esc(a.name)}</span><b>${off ? '停用' : ((a.points || []).length + '点')}</b></div>`;
      }).join('') ||
        '<div class="side-empty">暂无警区，可点下方「添加警区」</div>';
      sig += '|' + areas.map(a => a.enable === false ? 0 : 1).join('');
    } else if (pane === 'spectrum') {
      const st = (App.spectrumTargets || []).slice(0, 14);
      html = st.map(s => `<div class="side-row"><i class="dot" style="background:#ffb454"></i>` +
        `<span class="txt">${esc(s.freqMHz || s.freq || '-')} MHz</span><b>${esc(s.threat || '-')}</b></div>`).join('') ||
        '<div class="side-empty">暂无侦测目标</div>';
      sig += '|' + st.length;
    } else if (pane === 'playback') {
      const ss = App.sessions || [];
      html = ss.map(s => `<div class="side-row"><i class="dot" style="background:#39a0ed"></i>` +
        `<span class="txt">${esc(s.name)}</span><b>${esc(String(s.rows || '-'))}点</b></div>`).join('') ||
        '<div class="side-empty">暂无录制会话</div>';
      sig += '|' + ss.length;
    } else if (pane === 'config') {
      const lic = App.license || {};
      html = `<div class="side-kv"><span>版本</span><b>${esc(App.system.version || 'v3.0.11')}</b></div>` +
             `<div class="side-kv"><span>授权状态</span><b>${esc(lic.editionName || (lic.activated ? '已注册' : '试用中'))}</b></div>` +
             `<div class="side-kv"><span>登录账户</span><b>${esc(App.curUser || '-')}</b></div>` +
             `<div class="side-kv"><span>运行模式</span><b>${global.API.offline ? '离线演示' : '在线'}</b></div>`;
      sig += '|' + (lic.activated ? '1' : '0');
    }
    if (!force && sig === sideSig) return;
    sideSig = sig;
    body.innerHTML = html;
  }

  // 左侧列表行单击选定：事件委托一次性绑定在 #sideBody 上（body 不随行重建替换），
  // 行节点因状态变化被重建时监听不丢 —— 单击即生效，不再需要点两次
  function bindSideDelegation() {
    const body = $('#sideBody');
    if (!body || body.__sideDelegated) return;
    body.__sideDelegated = true;
    body.addEventListener('click', (ev) => {
      const row = ev.target.closest('.side-row[data-rid], .side-row[data-id]');
      if (!row) return;
      if (row.dataset.rid) {
        App.selectedRadarId = row.dataset.rid;
        renderSide('radars', true);
        return;
      }
      if (App.currentPane === 'cameras' && row.dataset.id) {
        App.selectedCameraId = row.dataset.id;
        openPanel('cameras');
      } else if (App.currentPane === 'alarmArea' && row.dataset.id) {
        App.selectedAreaId = row.dataset.id;
        openPanel('alarmArea');
      }
    });
  }

  function bindNav() {
    document.querySelectorAll('#tbNav .nav-btn').forEach(btn => {
      btn.onclick = () => {
        // 点击顶部菜单：打开对应面板；再次点击同一菜单则关闭浮层
        if (btn.dataset.panel === App.currentPane &&
            $('#dockPanel') && $('#dockPanel').classList.contains('on')) {
          hideDock();
        } else {
          openPanel(btn.dataset.panel);
        }
        markAlarmRead();
      };
    });
  }

  /* 角标：以"回放时间轴"为准统计未读（原实现拿墙上时钟比回放时间戳，
     恒不等，导致角标一直亮着）。并且只在数值变化时改 DOM，避免每帧重排。 */
  let alarmReadTs = 0;
  let badgeLast = -1;
  function markAlarmRead() {
    alarmReadTs = App.alarms.reduce((m, a) => Math.max(m, a.startTs || 0), 0);
    const b = $('#alarmBadge');
    if (b) { b.classList.add('hidden'); b.classList.remove('pulse'); }
    badgeLast = -1;
  }
  function updateAlarmBadge() {
    const b = $('#alarmBadge');
    if (!b) return;
    const n = App.alarms.filter(a => (a.startTs || 0) > alarmReadTs && a.level >= 2).length;
    App.alarmUnread = n;
    if (n === badgeLast) return;                 // 数值未变 → 不触碰 DOM
    badgeLast = n;
    if (n > 0 && global.Panels.active !== 'alarmInfo') {
      b.textContent = n > 99 ? '99+' : n;
      b.classList.remove('hidden');
      b.classList.toggle('pulse', App.alertMode === 'flash' && !App.noMotion);
    } else {
      b.classList.add('hidden');
      b.classList.remove('pulse');
    }
  }

  /** 复位告警运行态：限流计数、待发的"抑制汇总"定时器、未读时间轴、角标
      退出登录必须调用，否则退出后仍会冒出告警提示或残留未读角标 */
  function resetAlarmRuntime() {
    alarmLastToast = 0;
    alarmHeld = 0;
    if (alarmHeldTimer) { clearTimeout(alarmHeldTimer); alarmHeldTimer = null; }
    alarmReadTs = 0;
    badgeLast = -1;
    lastAlarmTop = 0;
    App.alarmUnread = 0;
    App.alarms = [];
    App.alarmPrimed = false;
    const b = $('#alarmBadge');
    if (b) { b.textContent = '0'; b.classList.add('hidden'); b.classList.remove('pulse'); }
  }

  /* ========================================================================
     实时数据流
     ======================================================================== */
  function startStream() {
    if (App.es) return;
    App.es = global.API.stream({
      onOpen: () => { App.connected = true; $('#sbNet').textContent = '已连接'; $('#ledNet').classList.add('on'); },
      onError: () => { App.connected = false; $('#sbNet').textContent = '重连中…'; $('#ledNet').classList.remove('on'); },
      onHello: (msg) => {
        if (!App.loggedIn) return;
        App.connected = true;
        if (msg.engine) { App.engine = msg.engine; App.playbackSession = msg.engine.session; }
        if (msg.stats) App.stats = msg.stats;
        if (msg.frame) onFrame(msg.frame);
        syncStatus();
      },
      onFrame: (f) => { if (App.loggedIn) onFrame(f); },
    });
    // 心跳检测（定时器要留引用，退出登录时清掉，否则重新登录会越积越多）
    if (App.esTimer) clearInterval(App.esTimer);
    App.esTimer = setInterval(() => {
      if (!App.loggedIn) return;
      if (Date.now() - App.lastFrameAt > 8000 && App.engine.playing) {
        $('#ledNet').classList.remove('on');
        $('#sbNet').textContent = '静默';
      } else if (App.connected) {
        $('#ledNet').classList.add('on');
        $('#sbNet').textContent = '已连接';
      }
    }, 3000);
  }

  /** 断开实时流与相关定时器（退出登录 / 重新登录前调用） */
  function stopStream() {
    if (App.es) { try { App.es.close(); } catch (e) { /* ignore */ } App.es = null; }
    if (App.esTimer) { clearInterval(App.esTimer); App.esTimer = null; }
    if (App.pollTimer) { clearInterval(App.pollTimer); App.pollTimer = null; }
    App.connected = false;
  }

  let lastAlarmTop = 0;
  let statTick = 0;

  function onFrame(f) {
    if (!f || !App.loggedIn) return;
    App.frame = f;
    App.lastFrameAt = Date.now();
    statTick++;

    // 态势图
    App.tactical.pushFrame(f);
    repositionDetail();      // 目标信息卡跟随目标移动（拖动地图时不分层）

    // 报警
    const backlog = !App.alarmPrimed;      // 登录后第一帧：历史告警是回放积压，不算"新告警"
    if (f.alarms && f.alarms.length) {
      for (const a of f.alarms) {
        const i = App.alarms.findIndex(x => x.alarmId === a.alarmId);
        if (i >= 0) App.alarms[i] = a; else App.alarms.unshift(a);
        if (!backlog && a.level >= 3 && a.startTs !== lastAlarmTop) {
          lastAlarmTop = a.startTs;
          alarmNotify(a);
          playAlarmSound(a.level);   // 声音提示与弹窗方式解耦：仅角标/关闭弹窗时仍可有声
        }
      }
      App.alarms = App.alarms.slice(0, 1200);
      if (backlog) {
        // 历史积压直接标记为已读：角标从 0 开始，只统计登录后新到的告警
        alarmReadTs = App.alarms.reduce((m, x) => Math.max(m, x.startTs || 0), 0);
        badgeLast = -1;
      }
    }
    if (backlog) App.alarmPrimed = true;
    // 频谱
    if (f.spectrum && f.spectrum.length) {
      App.spectrumTargets = f.spectrum.concat(App.spectrumTargets).slice(0, 400);
    }

    // 选中目标跟随更新
    if (App.selectedTrack) {
      const t = f.tracks.find(x => x.id === App.selectedTrack.id);
      if (t) App.selectedTrack = Object.assign({}, t, { radarName: f.radarName });
      else App.selectedTrack = null;
    }

    // 面板刷新（限流）
    if (statTick % 3 === 0) global.Panels.update();
    syncStatus();
    updateAlarmBadge();
  }

  /* ========================================================================
     顶部 / 底部状态同步
     ======================================================================== */
  function syncStatus() {
    const st = App.stats || {};
    const f = App.frame;
    const radars = (App.devices.regions || []).flatMap(r => r.radars || []);
    const cams = (App.devices.regions || []).flatMap(r => r.cameras || []);
    const rdOn = radars.filter(r => r.online).length;
    const cmOn = cams.filter(c => c.online).length;

    $('#rdOnline').textContent = rdOn;
    $('#rdTotal').textContent = radars.length;
    $('#cmOnline').textContent = cmOn;
    $('#cmTotal').textContent = cams.length;
    $('#rdDot').classList.toggle('off', rdOn === 0);
    $('#cmDot').classList.toggle('off', cmOn === 0);

    // 雷达/相机数量已在左侧「设备信息」显示，状态栏不再重复（sbRdOn/sbCmOn 等已删除）

    $('#sbFrame').textContent = f ? f.frameNum : 0;
    $('#sbTracks').textContent = f ? f.tracks.length : 0;
    $('#sbRows').textContent = st.totalTrackRows || 0;
    // 倍速为下拉选框：同步选中项（值以引擎为准，避免前后端不一致）
    const sel = $('#sbSpeed');
    if (sel) {
      const v = String(App.engine && App.engine.speed != null ? App.engine.speed : 2);
      if (Array.prototype.some.call(sel.options, o => o.value === v)) sel.value = v;
    }
    // 左侧信息栏跟随数据刷新（内部有签名去重，数据没变不会动 DOM；
    // 雷达列表页签走设备树，只在设备数据变化时重绘）
    if (App.currentPane !== 'radars') renderSide(App.currentPane);
  }

  function startClock() {
    const upd = () => {
      const d = new Date();
      const p = n => String(n).padStart(2, '0');
      $('#clockT').textContent = `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
      $('#clockD').textContent = `${d.getFullYear()}/${p(d.getMonth() + 1)}/${p(d.getDate())} 周${'日一二三四五六'[d.getDay()]}`;
      document.querySelectorAll('.vcell .vtime').forEach(e => {
        e.textContent = `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
      });
    };
    upd();
    setInterval(upd, 1000);
  }

  /* ========================================================================
     数据加载
     ======================================================================== */
  /* 登录后设备运行状态校验（2026-09-16 需求：先校验设备运行状态，再匹配平台显示状态）
     流程：登录成功 → 对每台雷达下发 GETREG(0x41) 读 WORKING_MODE(0x401) →
     雷达回复经 radarlink 解析回写设备参数 → 前端经 /api/stats·radarLink 轮询回流 →
     matchDeviceStatus 将 扫描控制按钮/扫描线/目标显示 与设备实际状态对齐。 */
  function verifyDeviceStatus() {
    if (global.API.offline) return;             // 离线演示：设备状态本地模拟，无需校验
    const rs = (App.devices.regions || []).flatMap(r => r.radars || []);
    if (!rs.length) return;
    toast('设备校验', '正在校验设备运行状态…');
    for (const rd of rs) {
      global.API.post('/api/radar/command', { radarId: rd.id, action: 'getreg' })
        .catch(() => { /* 校验失败不打扰用户，链路状态栏仍有指示 */ });
    }
  }

  /* 校验结果 → 匹配平台显示：radarLink 上报的 workingMode 与设备参数不一致时
     以设备实际状态为准回写，并同步扫描控制按钮、扫描线（待机冻结）、目标显示（待机清空）。 */
  function matchDeviceStatus(link) {
    if (!link || !link.radars || !App.loggedIn) return;
    let changed = false;
    for (const lr of link.radars) {
      if (lr.workingMode == null) continue;     // 尚未完成校验
      const rd = (App.devices.regions || []).flatMap(r => r.radars || [])
        .find(x => x.id === lr.id);
      if (!rd) continue;
      const hw = rd.hardware || (rd.hardware = {});
      const wm = Number(lr.workingMode) ? 1 : 0;
      if (Number(hw.workingMode) !== wm || (lr.scanRate && Number(hw.scanRate) !== Number(lr.scanRate))) {
        hw.workingMode = wm;
        if (lr.scanRate) hw.scanRate = Number(lr.scanRate);
        changed = true;
        toast('设备校验', rd.name + ' 运行状态已同步：' +
          (wm ? ('周扫 ' + (hw.scanRate || 2) + 's') : '待机'));
      }
    }
    if (changed) {
      if (App.currentPane === 'radars') global.Panels.render('radars');
      // 态势图按设备实际状态匹配：待机 → 扫描线停转 + 目标清空（pushFrame 守卫自动拒收后续帧）
      if (App.tactical && !App.tactical._sweepOn()) App.tactical.clearTracks();
      sideSig = '';
      renderSide(App.currentPane, true);
    }
  }

  function reloadDevices() {
    global.API.get('/api/radarlink').then(r => {
      App.radarLink = r.link || null;
      matchDeviceStatus(App.radarLink);
      sideSig = '';
      renderSide(App.currentPane, true);
    }).catch(() => {});
    return global.API.devices().then(r => {
      App.devices = { regions: r.regions || [] };
      applyDevices();
      renderTree();
      sideSig = '';                    // 设备数据变化 → 强制重绘左侧信息栏
      renderSide(App.currentPane, true);
      global.Panels.update();
    }).catch(e => toast('错误', '加载设备失败：' + e.message, 'error'));
  }

  function reloadSystem() {
    return global.API.systemConfig().then(r => {
      App.system = r.system || {};
      const map = App.system.map || {};
      document.querySelectorAll('#segMap button').forEach(b =>
        b.classList.toggle('on', String(map.type || '').indexOf(b.dataset.map) === 0));
      // 目标驻留时长：对齐原 CS 程序 radarOption.trackDuration（秒）
      const ro = App.system.radarOption || {};
      if (App.tactical && Number(ro.trackDuration) > 0)
        App.tactical.opts.trackDuration = Number(ro.trackDuration);
      global.Panels.update();
    });
  }

  function applyDevices() {
    const regions = App.devices.regions || [];
    const radars = regions.flatMap(r => r.radars || []);
    const cams = regions.flatMap(r => r.cameras || []);
    const areas = regions.flatMap(r => r.alarmAreas || []);
    App.tactical.setDevices({ radars, cameras: cams, alarmAreas: areas });
    // 主雷达决定态势图原点
    const primary = radars.find(r => r.source === 'config') || radars[0];
    if (primary && primary.coord) {
      App.tactical.opts.center = { lat: primary.coord.lat, lon: primary.coord.lon };
      App.primaryRadarName = primary.name;
    }
    const c = App.tactical.opts.center;
    if (!App.selectedRadarId && primary) App.selectedRadarId = primary.id;
    if (!App.selectedCameraId && cams[0]) App.selectedCameraId = cams[0].id;
    if (!App.selectedAreaId && areas[0]) App.selectedAreaId = areas[0].id;
    syncDevFilter();
  }

  /** 选中具体设备后，主界面中心自动移动到设备坐标位置（警区取顶点均值） */
  function centerOnDevice(v) {
    if (!v || v === 'all' || v === 'none' || v.indexOf(':') < 0) return;
    const kind = v.slice(0, v.indexOf(':'));
    const id = v.slice(v.indexOf(':') + 1);
    let dev = null;
    for (const r of (App.devices.regions || [])) {
      const pool = kind === 'radar' ? r.radars : kind === 'camera' ? r.cameras :
        kind === 'spectrum' ? r.spectrums : kind === 'area' ? r.alarmAreas : null;
      dev = pool ? pool.find(x => x.id === id) : null;
      if (dev) break;
    }
    if (!dev) return;
    let lat, lon;
    if (kind === 'area' && Array.isArray(dev.points) && dev.points.length) {
      lat = dev.points.reduce((s, p) => s + (p.lat || 0), 0) / dev.points.length;
      lon = dev.points.reduce((s, p) => s + (p.lon || 0), 0) / dev.points.length;
    } else if (dev.coord && dev.coord.lat != null) {
      lat = dev.coord.lat; lon = dev.coord.lon;
    } else {
      return;
    }
    App.tactical.opts.center = { lat, lon };
    App.tactical._panPx = { x: 0, y: 0 };          // 复位拖动偏移，设备真正落到画面中心
    if (App.tactical.draw) App.tactical.draw();
    updateMapMeta();
    toast('视野', '已居中至 ' + (dev.name || id));
  }

  /** 设备显示下拉：全部 / 不显示 / 具体某台设备（选中后只显示它的图标与名称） */  function syncDevFilter() {
    const sel = $('#devFilter');
    if (!sel) return;
    const cur = sel.value || 'all';
    while (sel.options.length > 2) sel.remove(2);       // 保留"全部设备/不显示设备"
    const add = (val, label) => {
      const o = document.createElement('option');
      o.value = val; o.textContent = label;
      sel.appendChild(o);
    };
    const regions = App.devices.regions || [];
    for (const r of regions) for (const d of r.radars || []) add('radar:' + d.id, '雷达 · ' + (d.name || d.id));
    for (const r of regions) for (const d of r.cameras || []) add('camera:' + d.id, '光电 · ' + (d.name || d.id));
    for (const r of regions) for (const d of r.spectrums || []) add('spectrum:' + d.id, '侦测 · ' + (d.name || d.id));
    for (const r of regions) for (const d of r.alarmAreas || []) add('area:' + d.id, '警区 · ' + (d.name || d.id));
    let found = false;
    for (const o of sel.options) if (o.value === cur) { found = true; break; }
    sel.value = found ? cur : 'all';
  }

  /** 自动量程：让所有目标落在视野内 */
  function autoFrame() {
    // 不再 clearTracks：轨迹点存的是原始数据坐标（经纬度/距离方位），
    // 投影在绘制时完成 —— 保留自目标出现起的完整轨迹（2026-09-16 需求）
    const r = App.tactical.autoRange();
    // 量程档位卡已按 2026-09-16 反馈移除；元素不存在时 querySelectorAll 返回空集合，安全
    document.querySelectorAll('#segRange button').forEach(b =>
      b.classList.toggle('on', Number(b.dataset.range) === r));
    return r;
  }

  // 浏览器 bfcache 恢复（前进/后退、会话恢复）不重新加载页面 → 重拉一次设备，
  // 避免警区启停等状态在恢复的页面上显示陈旧值（2026-09-16 加固）
  window.addEventListener('pageshow', (e) => {
    if (e.persisted && App.loggedIn && global.API && !global.API.offline) reloadDevices();
  });

  function applyAreaDraft() {
    const d = App.devices.__draft;
    const base = (App.devices.regions || []).flatMap(r => r.alarmAreas || []);
    App.tactical.setDevices({
      radars: (App.devices.regions || []).flatMap(r => r.radars || []),
      cameras: (App.devices.regions || []).flatMap(r => r.cameras || []),
      alarmAreas: d ? base.concat([d]) : base,
    });
  }

  /* ========================================================================
     态势图交互绑定
     ======================================================================== */
  function bindViewport() {
    const cv = document.getElementById('tactical');
    App.tactical = new global.TacticalView(cv, {
      onHover: (t, m) => {
        const ddd = document.getElementById('miDDD');
        const dms = document.getElementById('miDMS');
        const dist = document.getElementById('miDist');
        const azi = document.getElementById('miAzi');
        if (!m) {
          ddd.textContent = '-- , --'; dms.textContent = '--'; dist.textContent = '-'; azi.textContent = '-';
          hideDetail();
          return;
        }
        ddd.textContent = m.lat.toFixed(6) + ' , ' + m.lon.toFixed(6);
        const a = global.TACTICAL.dms(m.lat, true);
        const b = global.TACTICAL.dms(m.lon, false);
        dms.textContent = `${a.str} , ${b.str}`;
        dist.textContent = m.dist.toFixed(1);
        azi.textContent = m.azi.toFixed(2);
        // 详细信息只在点击目标后显示（悬停不弹）
      },
      onSelect: (t) => {
        if (t) selectTrack(t);
        else {   // 点击空白处：取消选中并收起详情卡
          App.selectedTrack = null;
          if (App.tactical) App.tactical.opts.selected = null;
          hideDetail();
          global.Panels.update();
        }
      },
    });
    window.addEventListener('resize', () => App.tactical.resize());

    // 滚轮缩放：把量程变化同步到"量程"按钮态与状态提示
    App.tactical.onZoom = (range) => {
      syncRangeButtons(range);
      updateMapMeta();
    };

    // 模式
    document.querySelectorAll('#segMode button').forEach(b => {
      b.onclick = () => {
        document.querySelectorAll('#segMode button').forEach(x => x.classList.remove('on'));
        b.classList.add('on');
        App.tactical.setMode(b.dataset.mode);
        document.getElementById('geoCard').style.display = b.dataset.mode === 'GEO' ? '' : 'none';
        $('#vpTitle').textContent = 'TACTICAL SITUATION DISPLAY · ' + b.dataset.mode;
        if (b.dataset.mode === 'GEO') loadMapConfig();
        autoFrame();
      };
    });
    // 量程
    document.querySelectorAll('#segRange button').forEach(b => {
      b.onclick = () => {
        document.querySelectorAll('#segRange button').forEach(x => x.classList.remove('on'));
        b.classList.add('on');
        App.tactical.opts.range = Number(b.dataset.range);
        updateMapMeta();
      };
    });
    // 底图切换
    document.querySelectorAll('#segMap button').forEach(b => {
      b.onclick = () => {
        document.querySelectorAll('#segMap button').forEach(x => x.classList.remove('on'));
        b.classList.add('on');
        const id = b.dataset.map;
        App.tactical.setMapSource(id);
        const spec = App.tactical.mapSources[id] || {};
        toast('地图底图', '已切换为：' + b.textContent +
          (spec.online ? '（在线，不可达时自动降级）' : '（离线）'));
        updateMapMeta();
        global.API.saveSystemConfig({ map: { type: id, source: id } }).catch(() => { /* ignore */ });
      };
    });
    // 缩放按钮
    if ($('#btnZoomIn')) $('#btnZoomIn').onclick = () => { App.tactical.zoomBy(1 / 1.4); updateMapMeta(); };
    if ($('#btnZoomOut')) $('#btnZoomOut').onclick = () => { App.tactical.zoomBy(1.4); updateMapMeta(); };
    if ($('#btnZoomFit')) $('#btnZoomFit').onclick = () => { autoFrame(); toast('地图', '视野已复位'); };

    // 设备显示下拉：选择后只显示对应设备图标，且主界面中心自动移动到设备坐标
    const devSel = $('#devFilter');
    if (devSel) devSel.onchange = () => {
      App.tactical.opts.deviceFilter = devSel.value;
      centerOnDevice(devSel.value);
    };

    // 图层
    document.querySelectorAll('[data-layer]').forEach(cb => {
      cb.onchange = () => { App.tactical.opts[cb.dataset.layer] = cb.checked; };
    });
    // 操作按钮
    $('#btnAutoRange').onclick = () => { autoFrame(); toast('显示', '量程已自适应至 ' + global.TACTICAL.fmtDist(App.tactical.opts.range)); };
    $('#btnPin').onclick = () => {
      const m = App.tactical.mouse;
      if (!m) { toast('提示', '请将鼠标移到态势图上'); return; }
      App.tactical.addPin(m.lat, m.lon);
      toast('地图标记', `已创建地图标记 ${m.lat.toFixed(5)}, ${m.lon.toFixed(5)}`);
    };
    $('#btnClearPin').onclick = () => { App.tactical.clearPins(); toast('地图标记', '已清除地图标记'); };
  }

  /** 拉取底图配置并注入渲染器 */
  function loadMapConfig() {
    return global.API.mapConfig().then(r => {
      const cfg = r.map || {};
      App.tactical.setMapSources(cfg);
      App.mapCfg = cfg;
      // 按后端返回的默认源点亮对应按钮
      document.querySelectorAll('#segMap button').forEach(x =>
        x.classList.toggle('on', x.dataset.map === App.tactical.opts.mapSource));
      updateMapMeta();
      return cfg;
    }).catch(() => { /* 后端不可达则用内置矢量底图 */ });
  }

  // 2026-09-16：曾实施「刷新页面恢复全部 UI 状态」快照/恢复，因刷新后雷达
  // 待机状态会错误变为启动状态，按用户要求整批回退，恢复刷新前行为。

  function updateMapMeta() {
    // 左侧地图元信息行已删除（2026-09-16 需求）：量程改为「缩放比例」显示在
    // 主界面右下角缩放控件上方 —— 1px 对应的实际距离 + 1:N 屏幕比例尺（96dpi 折算）。
    // 原信息行各项含义（如需保留某项请告知）：
    //   底图源(卫星/混合…) · 量程(视野比例距离) · 在线/离线(瓦片来源) · 中心经纬度 · 1px(米/像素占位)
    const el = $('#vpScale');
    if (!el) return;
    const t = App.tactical;
    if (!t) return;
    const scale = t._scalePPI ? t._scalePPI() : 0;      // px / m
    if (!scale || !isFinite(scale)) { el.textContent = '-'; return; }
    const mpp = 1 / scale;                               // m / px
    const ratio = Math.round(mpp / 0.000264583);         // 96dpi：1px = 0.2646mm
    el.textContent = '1px≈' + global.TACTICAL.fmtDist(mpp) + ' · 1:' +
      ratio.toLocaleString('en-US');
  }

  function syncRangeButtons(range) {
    const btns = document.querySelectorAll('#segRange button');
    if (!btns.length) return;
    let best = null, bd = Infinity;
    btns.forEach(b => {
      const d = Math.abs(Number(b.dataset.range) - range);
      if (d < bd) { bd = d; best = b; }
    });
    btns.forEach(b => b.classList.toggle('on', b === best));
  }

  function selectTrack(t) {
    if (!t) return;
    App.selectedTrack = Object.assign({}, t, { radarName: App.frame ? App.frame.radarName : '' });
    App.tactical.opts.selected = t.id;
    global.Panels.update();
    showDetail(t, null);
  }

  let detailTimer = null;
  function showDetail(t, m) {
    const pop = document.getElementById('detailPop');
    const cv = document.getElementById('tactical');
    const rect = cv.getBoundingClientRect();
    let x, y;
    if (m) { x = m.x + 16; y = m.y + 14; }
    else {
      const xy = App.tactical.opts.mode === 'PPI'
        ? App.tactical.toScreen(0, 0, t.distance, t.azimuth)
        : App.tactical.toScreen(t.lat, t.lon, 0, 0);
      x = xy[0] + 16; y = xy[1] + 14;
    }
    if (x + 250 > rect.width) x = rect.width - 258;
    if (y + 170 > rect.height) y = Math.max(6, rect.height - 178);

    const style = global.TACTICAL.TYPE_STYLE[t.typeIdx] || global.TACTICAL.TYPE_STYLE[0];
    pop.innerHTML = `<div class="dp-h">
        <span style="width:8px;height:8px;background:${style.color};transform:rotate(45deg);display:inline-block"></span>
        批号 ${t.id}
      </div>
      <dl class="kv" style="grid-template-columns:74px 1fr;font-size:11px;gap:3px 6px">
        <dt>类型</dt><dd>${t.type}</dd>
        <dt>距离</dt><dd class="hi">${t.distance.toFixed(1)} m</dd>
        <dt>方位</dt><dd>${t.azimuth.toFixed(2)}°</dd>
        <dt>俯仰</dt><dd>${t.pitch.toFixed(3)}°</dd>
        <dt>高度</dt><dd>${t.height.toFixed(1)} m</dd>
        <dt>速度</dt><dd>${t.speed.toFixed(2)} m/s</dd>
        <dt>速度方向</dt><dd>${t.speedDir.toFixed(1)}°</dd>
        <dt>SNR / RCS</dt><dd>${t.snr.toFixed(1)} / ${t.rcs.toFixed(3)}</dd>
        <dt>经纬度</dt><dd>${t.lat.toFixed(5)}, ${t.lon.toFixed(5)}</dd>
      </dl>`;
    pop.style.left = x + 'px';
    pop.style.top = y + 'px';
    pop.classList.remove('hidden');
    clearTimeout(detailTimer);
  }
  function hideDetail() {
    clearTimeout(detailTimer);
    const pop = document.getElementById('detailPop');
    if (!pop) return;
    detailTimer = setTimeout(() => pop.classList.add('hidden'), 900);
  }

  /** 目标信息卡跟随目标：每帧按目标最新屏幕位置校正（拖动/缩放不分层） */
  function repositionDetail() {
    const pop = document.getElementById('detailPop');
    if (!pop || pop.classList.contains('hidden') || !App.selectedTrack || !App.tactical) return;
    const e = App.tactical.tracks.get(App.selectedTrack.id);
    if (!e || !e.cur) { hideDetail(); return; }     // 目标已消失 → 收卡
    const t = e.cur;
    const cv = document.getElementById('tactical');
    const rect = cv.getBoundingClientRect();
    const xy = App.tactical.opts.mode === 'PPI'
      ? App.tactical.toScreen(0, 0, t.distance, t.azimuth)
      : App.tactical.toScreen(t.lat, t.lon, 0, 0);
    let x = xy[0] + 16, y = xy[1] + 14;
    if (x + 250 > rect.width) x = rect.width - 258;
    if (y + 170 > rect.height) y = Math.max(6, rect.height - 178);
    pop.style.left = x + 'px';
    pop.style.top = y + 'px';
  }

  /* ========================================================================
     登录用户个人资料（点击右上角用户名打开）
     —— 修改密码 / 头像 / 联系电话 / 单位 / 部门 / 职务
        与「系统设置 → 用户管理」共用同一用户库（users.py save_user 同步规则）
     ======================================================================== */
  function presetAvatar(char, hue) {
    const cv = document.createElement('canvas');
    cv.width = 96; cv.height = 96;
    const c = cv.getContext('2d');
    c.fillStyle = 'hsl(' + hue + ',55%,42%)';
    c.fillRect(0, 0, 96, 96);
    c.fillStyle = '#fff';
    c.font = '44px sans-serif';
    c.textAlign = 'center';
    c.textBaseline = 'middle';
    c.fillText(char || '?', 48, 52);
    return cv.toDataURL('image/png');
  }
  function updateTopbarUser(u) {
    const box = document.querySelector('.tb-user');
    if (!box) return;
    const img = box.querySelector('img');
    const svg = box.querySelector('svg');
    if (u && u.avatar && img) {
      img.src = u.avatar;
      img.classList.remove('hidden');
      if (svg) svg.style.display = 'none';
    } else if (img && svg) {
      img.classList.add('hidden');
      img.removeAttribute('src');
      svg.style.display = '';
    }
  }
  function openProfile() {
    const tk = App.sessionToken;
    if (!tk) { toast('提示', '会话已过期，请重新登录', 'warn'); return; }
    global.API.post('/api/user/profile', { token: tk }).then(r => {
      if (!r || !r.ok) { toast('错误', (r && r.error) || '获取个人资料失败', 'error'); return; }
      renderProfileModal(r.user || {});
    }).catch(e => toast('错误', '无法连接服务：' + e.message, 'error'));
  }
  function renderProfileModal(u) {
    let avatar = u.avatar || '';
    modal({
      title: '个人资料 · ' + (u.name || App.curUser || ''), icon: 'i-user', wide: false,
      body: `
        <div class="pf-avatar-row">
          <img class="pf-avatar" id="pfAvatarImg" ${avatar ? 'src="' + avatar + '"' : ''} alt="">
          <svg viewBox="0 0 24 24" id="pfAvatarIco" ${avatar ? 'style="display:none"' : ''}><use href="#i-user"/></svg>
          <div class="pf-avatars" id="pfAvatars"></div>
          <label class="btn" style="position:relative;overflow:hidden">
            上传图片<input type="file" id="pfAvatarFile" accept="image/*" style="position:absolute;inset:0;opacity:0;cursor:pointer">
          </label>
        </div>
        <div class="field"><label>登录账户</label><input class="inp" id="pfName" value="${esc(u.name || '')}" readonly></div>
        <div class="field"><label>姓名</label><input class="inp" id="pfRealName" value="${esc(u.realName || '')}" placeholder="真实姓名"></div>
        <div class="field"><label>联系电话</label><input class="inp" id="pfPhone" value="${esc(u.phone || '')}" placeholder="手机 / 座机号"></div>
        <div class="field"><label>单位</label><input class="inp" id="pfUnit" value="${esc(u.unit || '')}" placeholder="所属单位"></div>
        <div class="field"><label>部门</label><input class="inp" id="pfDept" value="${esc(u.dept || '')}" placeholder="所在部门"></div>
        <div class="field"><label>职务</label><input class="inp" id="pfTitle" value="${esc(u.title || '')}" placeholder="职务 / 岗位"></div>
        <div class="pf-pwd-h">修改密码（不需要修改时请留空）</div>
        <div class="field"><label>旧密码</label><input class="inp" type="password" id="pfOld" autocomplete="current-password"></div>
        <div class="field"><label>新密码（至少 6 位）</label><input class="inp" type="password" id="pfNew" autocomplete="new-password"></div>
        <div class="field"><label>确认新密码</label><input class="inp" type="password" id="pfNew2" autocomplete="new-password"></div>`,
      buttons: [
        { text: '保存资料', cls: 'primary', close: false, onClick: () => saveProfile(u.name || App.curUser) },
        { text: '保存并关闭', cls: '', close: true, onClick: () => saveProfile(u.name || App.curUser) },
        { text: '关闭', close: true },
      ],
    });
    // ---- 头像：预置色块 + 本地图片上传（压缩到 96x96 dataURL） ----
    const pf = (id) => document.getElementById(id);
    const applyAvatar = (v) => {
      avatar = v || '';
      const img = pf('pfAvatarImg'), ico = pf('pfAvatarIco');
      if (avatar) { img.src = avatar; img.style.display = ''; ico.style.display = 'none'; }
      else { img.removeAttribute('src'); img.style.display = 'none'; ico.style.display = ''; }
      document.querySelectorAll('#pfAvatars .pf-av').forEach(a =>
        a.classList.toggle('sel', a.dataset.av === avatar));
    };
    const presetBox = pf('pfAvatars');
    if (presetBox) {
      const hues = [158, 205, 262, 12, 40, 330];
      presetBox.innerHTML = hues.map((h, i) =>
        `<img class="pf-av" data-av="" data-hue="${h}" data-i="${i}" alt="">`).join('');
      presetBox.querySelectorAll('.pf-av').forEach(el => {
        el.src = presetAvatar((u.name || App.curUser || '用').slice(0, 1).toUpperCase(), Number(el.dataset.hue));
        el.onclick = () => applyAvatar(el.src);
      });
    }
    applyAvatar(avatar);
    const fileInput = pf('pfAvatarFile');
    if (fileInput) fileInput.onchange = () => {
      const f = fileInput.files && fileInput.files[0];
      if (!f) return;
      const rd = new FileReader();
      rd.onload = () => {
        const im = new Image();
        im.onload = () => {
          const cv = document.createElement('canvas');
          cv.width = 96; cv.height = 96;
          const c = cv.getContext('2d');
          const s = Math.min(im.width, im.height);
          c.drawImage(im, (im.width - s) / 2, (im.height - s) / 2, s, s, 0, 0, 96, 96);
          applyAvatar(cv.toDataURL('image/jpeg', 0.82));
        };
        im.src = rd.result;
      };
      rd.readAsDataURL(f);
    };
  }
  function saveProfile(name) {
    const tk = App.sessionToken;
    const g = (id) => { const el = document.getElementById(id); return el ? el.value : ''; };
    const oldP = g('pfOld'), newP = g('pfNew'), newP2 = g('pfNew2');
    const profile = {
      realName: g('pfRealName').trim(),
      phone: g('pfPhone').trim(),
      unit: g('pfUnit').trim(),
      dept: g('pfDept').trim(),
      title: g('pfTitle').trim(),
      avatar: (function () {
        const img = document.getElementById('pfAvatarImg');
        return (img && img.src && img.src.indexOf('data:') === 0) ? img.src : '';
      })(),
    };
    // 资料保存（与用户管理共用 save_user 规则）
    const p1 = global.API.post('/api/user/profile', { token: tk, profile });
    let p2 = Promise.resolve({ ok: true });
    if (oldP || newP || newP2) {
      if (!oldP) { toast('提示', '请输入旧密码', 'warn'); return false; }
      if (newP.length < 6) { toast('提示', '新密码长度至少 6 位', 'warn'); return false; }
      if (newP !== newP2) { toast('提示', '两次输入的新密码不一致', 'warn'); return false; }
      p2 = global.API.post('/api/account/password', { token: tk, oldPassword: oldP, newPassword: newP });
    }
    Promise.all([p1, p2]).then(rs => {
      const fail = rs.find(r => !r || !r.ok);
      if (fail) { toast('错误', fail.error || '保存失败', 'error'); return; }
      toast('个人资料', '用户 ' + name + ' 的资料已保存');
      updateTopbarUser(profile);
      App.profile = profile;
      // 用户管理页若已打开则同步刷新
      if (global.Panels && global.Panels.refreshUsers) global.Panels.refreshUsers();
    }).catch(e => toast('错误', '无法连接服务：' + e.message, 'error'));
    return true;
  }

  /* ========================================================================
     启动
     ======================================================================== */
  function bindChrome() {
    const tbUser = document.querySelector('.tb-user');
    if (tbUser) {
      tbUser.title = '点击配置个人资料（修改密码 / 头像 / 联系电话 / 单位 / 部门 / 职务）';
      tbUser.style.cursor = 'pointer';
      tbUser.onclick = () => openProfile();
    }
    $('#btnLogout').onclick = () => {
      modal({
        title: '退出登录', icon: 'i-power', wide: false,
        body: `<div style="font-size:12.5px;line-height:1.8">
                 退出后将返回登录页。<br>
                 如不再使用本终端，可选择<b>「退出并停止服务」</b>同时关闭后台进程；
                 重新启动请双击 web-terminal 目录下的 <b>启动服务.bat</b>。
               </div>`,
        buttons: [
          { text: '取消', close: true },
          { text: '仅退出登录', cls: 'primary', close: true, onClick: () => logout() },
          { text: '退出并停止服务', close: true, onClick: () => stopServiceAndLogout() },
        ],
      });
    };
    $('#btnTheme').onclick = cycleTheme;
    $('#btnHelp').onclick = () => modal({
      title: '关于 · 无人机全域反制中枢', icon: 'i-radar', wide: false,
      body: `<dl class="kv" style="grid-template-columns:112px 1fr">
          <dt>软件名称</dt><dd>无人机全域反制中枢</dd>
          <dt>英文名称</dt><dd>Full-Domain Anti-Drone System</dd>
          <dt>版本</dt><dd>${(App.system.version || 'v3.0.11')} · B/S 终端</dd>
          <dt>架构</dt><dd>Browser / Server（浏览器 + HTTP/SSE 服务）</dd>
          <dt>原始形态</dt><dd>FDAD-DCT Qt5 桌面终端</dd>
          <dt>数据来源</dt><dd>trackLogT 原始航迹录制 + device_config.json</dd>
          <dt>录制会话</dt><dd>${(App.stats.sessionCount || 0)} 个</dd>
          <dt>航迹点总数</dt><dd>${(App.stats.totalTrackRows || 0)}</dd>
          <dt>接口</dt><dd>REST + SSE 实时推流</dd>
        </dl>
        <div style="margin-top:12px;font-size:11.5px;color:var(--fg-3);line-height:1.8">
          本系统依据原 Qt 程序的界面结构、配置模型与数据格式重建为 B/S 架构：
          浏览器负责态势渲染与人机交互，服务端负责数据解析、警区判定与实时推流。<br>
          视频画面为模拟码流（原程序经由 HVideoSDK / IrcNetSDK 接入真实光电设备）。
        </div>`,
      buttons: [{ text: '知道了', cls: 'primary' }],
    });

    // 侧栏底部按钮（添加区域/雷达/光电/警区 + 绘制警区 + 添加侦测）
    document.querySelectorAll('#sideFoot button').forEach(b => {
      b.onclick = () => {
        const act = b.dataset.act;
        if (act === 'addRegion') addDevice('region');
        else if (act === 'addRadar') addDevice('radar');
        else if (act === 'addCamera') addDevice('camera');
        else if (act === 'addAlarmArea') addDevice('alarmArea');
        else if (act === 'addSpectrum') addDevice('spectrum');
        else if (act === 'drawAlarmArea') { openPanel('alarmArea'); toast('警区', '请在「警区绘制」中点击「开始绘制」后在图上取点'); }
      };
    });
  }

  function boot() {
    global.Panels.init(App);
    App.toast = toast;
    App.modal = modal;
    App.closeModal = closeModal;
    App.reloadDevices = reloadDevices;
    App.reloadSystem = reloadSystem;
    App.selectTrack = selectTrack;
    App.applyAreaDraft = applyAreaDraft;
    App.setTheme = setTheme;
    App.setAlertMode = setAlertMode;
    App.setSound = setSound;
    App.playAlarmSound = playAlarmSound;
    App.logout = logout;              // 供大屏/自动化调用
    App.clearToasts = clearToasts;
    App.loadMapConfig = loadMapConfig;
    App.updateMapMeta = updateMapMeta;
    App.primaryRadarName = '';

    // 先绑定视口（Panels 依赖 App.tactical）
    Promise.all([reloadDevices(), reloadSystem(), global.API.stats().then(r => { App.stats = r.stats; App.engine = r.engine; checkBuild(r.build); matchDeviceStatus(r.radarLink); }),
                 global.API.mapConfig().then(r => { App.tactical.setMapSources(r.map || {}); App.mapCfg = r.map; }).catch(() => { /* ignore */ })])
      .then(() => {
        // 默认不弹出右侧浮层面板；点顶部菜单后再显示（App.currentPane 先备好内容）
        App.currentPane = 'targetInfo';
        global.Panels.render('targetInfo');
        renderSide('targetInfo');
        startStream();
        updateMapMeta();
        // 最新帧（SSE 首包若延迟，立即补一帧）
        global.API.latestFrame().then(r => { if (r.frame && !App.frame) onFrame(r.frame); }).catch(() => { /* ignore */ });
        // 默认 GEO 地理模式（2026-09-16 需求）：同步底图源按钮高亮与缩放比例显示
        loadMapConfig();
        // 登录后先校验设备运行状态（GETREG WORKING_MODE），回复回流后 matchDeviceStatus 匹配显示
        verifyDeviceStatus();
        if (App.pollTimer) clearInterval(App.pollTimer);   // 防止反复登录叠加定时器
        App.pollTimer = setInterval(() => {
          if (!App.loggedIn) return;
          global.API.stats().then(r => { App.stats = r.stats; App.engine = r.engine; checkBuild(r.build); matchDeviceStatus(r.radarLink); syncStatus(); }).catch(() => { /* ignore */ });
        }, 5000);
      })
      .catch(e => toast('错误', '初始化失败：' + e.message, 'error'));
  }

  /* ========================================================================
     入口
     ======================================================================== */
  document.addEventListener('DOMContentLoaded', () => {
    try {
      const t = localStorage.getItem('fdad_theme');
      if (t) setTheme(t); else setTheme('dark');
    } catch (e) { setTheme('dark'); }
    bindLogin();
    bindViewport();
    bindNav();
    bindSideDelegation();
    initAlert();
    initSound();
    initPaneVis();
    const dc = $('#dockClose');
    if (dc) dc.onclick = hideDock;
    // 状态栏「倍速」：下拉选框（原点击循环切换改为显式选择）
    const sp = $('#sbSpeed');
    if (sp) {
      sp.onchange = () => {
        const next = Number(sp.value) || 1;
        const prev = Number((App.engine && App.engine.speed) || 1);
        // 乐观更新：先改本地，再等后端确认校正（失败回滚并提示，不静默吞错）
        if (App.engine) App.engine.speed = next;
        global.API.playbackControl({ action: 'speed', speed: next }).then(r => {
          if (r && r.engine) {
            App.engine = r.engine;
            const v = String(r.engine.speed != null ? r.engine.speed : next);
            if (Array.prototype.some.call(sp.options, o => o.value === v)) sp.value = v;
          }
          toast('回放', '数据倍速已切换为 ' + sp.options[sp.selectedIndex].text);
        }).catch(e => {
          sp.value = String(prev);
          if (App.engine) App.engine.speed = prev;
          toast('回放', '倍速切换失败：' + (e && e.message ? e.message : e), 'warn');
        });
      };
    }
    bindChrome();
    startClock();
    // 后端不可达 → 自动切换离线演示数据源
    window.addEventListener('fdad-offline', () => {
      toast('运行模式', '未检测到后端服务，已切换至离线演示数据源（内置航迹模拟）', 'warn',
        { allowLoggedOut: true });
      // 状态栏「网络」指示当前走的是离线演示数据源
      // （原「录制会话」项已按需求从状态栏删除）
      const led = $('#ledNet'), net = $('#sbNet');
      if (led) led.classList.remove('on');
      if (net) net.textContent = '离线演示';
    });
    // 预取统计数据供登录页/关于页显示
    global.API.stats().then(r => { App.stats = r.stats || {}; }).catch(() => { /* ignore */ });
    global.API.systemConfig().then(r => {
      App.system = r.system || {};
      const title = (App.system.window && App.system.window.title) || '无人机全域反制中枢';
      document.getElementById('loginTitle').textContent = title;
      $('#lgVer').textContent = 'version: ' + (App.system.version || 'v3.0.11');
      if (!kioskAutoLogin()) restoreSession();   // 刷新后自动恢复登录状态
    }).catch(() => { if (!kioskAutoLogin()) restoreSession(); });
  });

  global.FDAD = App;
})(window);
