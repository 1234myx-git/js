/* 前端加载期冒烟测试：用最小 DOM 桩在 Node 中求值全部前端脚本，
   捕获顶层语法/引用错误（静态检查无法覆盖的部分）。 */
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const root = path.resolve(__dirname, '..');

/* ---- 极简 DOM 桩：任意属性访问都返回「可调用」的桩对象 ---- */
function makeStub() {
  const fn = function () { return makeStub(); };
  Object.assign(fn, {
    style: {}, dataset: {}, classList: { add() {}, remove() {}, toggle() {}, contains() { return false; } },
    children: [], childNodes: [],
    appendChild(c) { return c; }, removeChild(c) { return c; }, remove() {},
    setAttribute() {}, getAttribute() { return null; }, removeAttribute() {},
    addEventListener() {}, removeEventListener() {}, dispatchEvent() {},
    insertBefore(c) { return c; }, replaceChild(c) { return c; },
    // CanvasGradient 类对象：addColorStop 可调用
    addColorStop() {}, setLineDash() {}, measureText: () => ({ width: 10 }),
    getContext() { return makeStub(); },
    getBoundingClientRect() { return { left: 0, top: 0, width: 1280, height: 720, right: 1280, bottom: 720 }; },
    focus() {}, blur() {}, click() {}, select() {},
    querySelector() { return makeStub(); }, querySelectorAll() { return []; },
    closest() { return makeStub(); }, contains() { return false; },
    getElementsByClassName() { return []; }, getElementsByTagName() { return []; },
    scrollIntoView() {}, setSelectionRange() {},
    innerHTML: '', textContent: '', value: '', checked: false, disabled: false,
    offsetWidth: 1280, offsetHeight: 720, clientWidth: 1280, clientHeight: 720,
    width: 1280, height: 720,
  });
  return new Proxy(fn, {
    get(t, k) {
      if (typeof k === 'symbol') return undefined;
      if (k in t) return t[k];
      return makeStub();
    },
    set(t, k, v) { t[k] = v; return true; },
    apply() { return makeStub(); },
    construct() { return makeStub(); },
  });
}
const ctxStub = makeStub();

const elStub = makeStub();

const documentStub = {
  readyState: 'complete',
  documentElement: makeStub(),
  body: makeStub(),
  head: makeStub(),
  createElement() { return makeStub(); },
  createElementNS() { return makeStub(); },
  createTextNode() { return makeStub(); },
  createDocumentFragment() { return makeStub(); },
  getElementById() { return elStub; },
  querySelector() { return elStub; },
  querySelectorAll() { return []; },
  getElementsByClassName() { return []; },
  getElementsByTagName() { return []; },
  addEventListener() {}, removeEventListener() {},
  cookie: '',
};

const sandbox = {
  console,
  document: documentStub,
  navigator: { userAgent: 'node', platform: 'win32', language: 'zh-CN' },
  location: { href: 'http://127.0.0.1:8080/', origin: 'http://127.0.0.1:8080', protocol: 'http:', host: '127.0.0.1:8080', search: '', hash: '' },
  localStorage: (() => { const m = {}; return { getItem: k => (k in m ? m[k] : null), setItem: (k, v) => (m[k] = String(v)), removeItem: k => delete m[k], clear() { for (const k in m) delete m[k]; } }; })(),
  sessionStorage: (() => { const m = {}; return { getItem: k => (k in m ? m[k] : null), setItem: (k, v) => (m[k] = String(v)), removeItem: k => delete m[k] }; })(),
  performance: { now: () => Date.now() },
  requestAnimationFrame: () => 0,
  cancelAnimationFrame: () => {},
  setTimeout: () => 0, clearTimeout() {}, setInterval: () => 0, clearInterval() {},
  fetch: () => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({}), text: () => Promise.resolve('') }),
  EventSource: function () { this.addEventListener = () => {}; this.close = () => {}; this.readyState = 0; },
  Image: function () { this.src = ''; },
  Path2D: function () {},
  Blob: function () {}, URL: { createObjectURL: () => 'blob:', revokeObjectURL() {} },
  alert() {}, confirm: () => true, prompt: () => null,
  atob: s => Buffer.from(s, 'base64').toString('binary'),
  btoa: s => Buffer.from(s, 'binary').toString('base64'),
  getComputedStyle: () => ({ getPropertyValue: () => '' }),
  matchMedia: () => ({ matches: false, addEventListener() {}, addListener() {} }),
  AudioContext: function () { return { createOscillator: makeStub, createGain: makeStub, destination: makeStub, currentTime: 0 }; },
  devicePixelRatio: 1,
  innerWidth: 1600, innerHeight: 900,
  addEventListener() {}, removeEventListener() {},
};
sandbox.window = sandbox;
sandbox.self = sandbox;
sandbox.globalThis = sandbox;

const ctx = vm.createContext(sandbox);

const files = ['tactical.js', 'offline.js', 'api.js', 'panels.js', 'app.js'];
let failed = 0;
console.log('===== 前端加载期冒烟测试 =====');
for (const f of files) {
  const p = path.join(root, 'static/js', f);
  const code = fs.readFileSync(p, 'utf8');
  try {
    vm.runInContext(code, ctx, { filename: f });
    console.log('  [OK]   ' + f);
  } catch (e) {
    failed++;
    console.log('  [FAIL] ' + f + '  ->  ' + e.message);
    console.log('         ' + String(e.stack).split('\n').slice(1, 3).join('\n         '));
  }
}
console.log('----- 全局导出 -----');
['TacticalView', 'OFFLINE', 'API', 'Panels'].forEach(g => {
  const ok = ctx[g] !== undefined;
  if (!ok) failed++;
  console.log('  ' + (ok ? '[OK]   ' : '[FAIL] ') + g + (ok ? '' : ' 未导出'));
});
if (ctx.Panels && typeof ctx.Panels.render === 'function') console.log('  [OK]   Panels.render 可用');
if (ctx.API && typeof ctx.API.req === 'function') console.log('  [OK]   API.req 可用');
if (ctx.OFFLINE && typeof ctx.OFFLINE.handle === 'function') console.log('  [OK]   OFFLINE.handle 可用');
if (ctx.TacticalView) {
  try {
    const inst = new ctx.TacticalView(elStub, { onSelect() {} });
    console.log('  [OK]   new TacticalView() 实例化成功');
  } catch (e) { failed++; console.log('  [FAIL] TacticalView 实例化: ' + e.message); }
}
console.log('=============================');
console.log(failed === 0 ? '结果：全部通过 ✓' : '结果：' + failed + ' 项失败 ✗');
process.exit(failed === 0 ? 0 : 1);
