/* 离线演示数据源功能测试：驱动 OFFLINE.stream 产生真实帧，校验航迹/报警/接口路由。
   用途：在沙箱无法访问本地 HTTP 的情况下，验证前端「后端不可达自动降级」这条链路。 */
const path = require('path');
const { buildContext, loadScripts } = require('./dom_stub');

const root = path.resolve(__dirname, '..');
const { ctx, sandbox } = buildContext();

/* 捕获 offline.js 注册的定时器回调，手动驱动 tick */
const captured = {};
sandbox.setInterval = (fn, ms) => { captured.fn = fn; captured.ms = ms; return 1; };
sandbox.clearInterval = () => {};
sandbox.setTimeout = (fn) => { try { fn(); } catch (e) {} return 0; };

const errors = loadScripts(ctx, root, ['tactical.js', 'offline.js', 'api.js', 'panels.js', 'app.js']);
if (errors.length) {
  errors.forEach(e => console.log('[FAIL] ' + e.f + ': ' + e.message));
  process.exit(1);
}

const OFFLINE = ctx.OFFLINE;
let failed = 0;
const ok = (cond, label, extra) => {
  if (!cond) failed++;
  console.log('  ' + (cond ? '[OK]   ' : '[FAIL] ') + label + (extra !== undefined ? '  ' + extra : ''));
};

console.log('===== 离线数据源功能测试 =====');

/* --- 1. REST 路由 --- */
const dev = OFFLINE.handle('/api/devices');
const regions = dev && dev.regions || [];
const radars = regions.flatMap(r => r.radars || []);
ok(regions.length > 0, 'GET /api/devices 返回区域', regions.length + ' 个区域');
ok(radars.length > 0, '设备树含雷达', radars.length + ' 部'); 
const stats = OFFLINE.handle('/api/stats');
ok(stats && stats.stats && stats.stats.sessionCount > 0, 'GET /api/stats', JSON.stringify(stats.stats && {
  sessionCount: stats.stats.sessionCount, totalTrackRows: stats.stats.totalTrackRows,
}));
const sess = OFFLINE.handle('/api/playback/sessions');
ok(sess && Array.isArray(sess.sessions) && sess.sessions.length > 0, 'GET /api/playback/sessions', (sess.sessions || []).length + ' 个录制');
const hist = OFFLINE.handle('/api/playback/data?session=' + encodeURIComponent((sess.sessions[0] || {}).name || '') + '&limit=20');
ok(hist && Array.isArray(hist.points) && hist.points.length > 0, 'GET /api/playback/data 历史轨迹', hist.points.length + ' 点');
const al = OFFLINE.handle('/api/alarms?limit=10');
ok(al && Array.isArray(al.alarms) && al.alarms.length > 0, 'GET /api/alarms', al.alarms.length + ' 条');

/* --- 2. 登录鉴权 --- */
const lgOk = OFFLINE.handlePost('/api/login', { username: 'admin', password: 'Qwe1234' });
ok(lgOk && lgOk.ok === true && lgOk.token, 'POST /api/login 正确凭据', 'token=' + lgOk.token);
const lgBad = OFFLINE.handlePost('/api/login', { username: 'admin', password: 'wrong' });
ok(lgBad && lgBad.ok === false, 'POST /api/login 错误凭据被拒', lgBad.error);

/* --- 3. 驱动实时帧 --- */
const frames = [];
OFFLINE.stream({
  onOpen() {}, onHello() {},
  onFrame(f) { frames.push(f); },
});
ok(typeof captured.fn === 'function', 'OFFLINE.stream 已注册定时器', captured.ms + 'ms');
for (let i = 0; i < 40; i++) captured.fn();

ok(frames.length > 0, '产生实时帧', frames.length + ' 帧');
const last = frames[frames.length - 1] || {};
ok(Array.isArray(last.tracks) && last.tracks.length > 0, '帧内航迹非空', (last.tracks || []).length + ' 条');
ok(Array.isArray(last.alarms), '帧内含 alarms 数组');
ok(Array.isArray(last.spectrum), '帧内含 spectrum 数组');
if (last.tracks && last.tracks[0]) {
  const t = last.tracks[0];
  ok(typeof t.id !== 'undefined' && typeof t.distance === 'number',
     '航迹字段完整', 'id=' + t.id + ' 类型=' + t.type + ' 距离=' + Math.round(t.distance) + 'm 方位=' + t.azimuth + '°');
}
/* 报警应随时间累积 */
const totalAlarms = OFFLINE.handle('/api/alarms?limit=9999');
ok(totalAlarms && totalAlarms.total > 0, '报警累积计数', totalAlarms.total + ' 条');

console.log('==============================');
console.log(failed === 0 ? '结果：全部通过 ✓' : '结果：' + failed + ' 项失败 ✗');
process.exit(failed === 0 ? 0 : 1);
