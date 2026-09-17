/* 共享的极简 DOM 桩 + 沙箱上下文构造器（供 load_test / offline_test 复用） */
const fs = require('fs');
const path = require('path');
const vm = require('vm');

function makeStub() {
  const fn = function () { return makeStub(); };
  Object.assign(fn, {
    style: {}, dataset: {}, classList: { add() {}, remove() {}, toggle() {}, contains() { return false; } },
    children: [], childNodes: [],
    appendChild(c) { return c; }, removeChild(c) { return c; }, remove() {},
    setAttribute() {}, getAttribute() { return null; }, removeAttribute() {},
    addEventListener() {}, removeEventListener() {}, dispatchEvent() {},
    insertBefore(c) { return c; }, replaceChild(c) { return c; },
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

function makeStorage() {
  const m = {};
  return {
    getItem: k => (k in m ? m[k] : null),
    setItem: (k, v) => { m[k] = String(v); },
    removeItem: k => { delete m[k]; },
    clear() { for (const k in m) delete m[k]; },
  };
}

/** 构造一个承载前端脚本的运行上下文 */
function buildContext() {
  const elStub = makeStub();
  const documentStub = {
    readyState: 'complete',
    documentElement: makeStub(), body: makeStub(), head: makeStub(),
    createElement() { return makeStub(); },
    createElementNS() { return makeStub(); },
    createTextNode() { return makeStub(); },
    createDocumentFragment() { return makeStub(); },
    getElementById() { return elStub; },
    querySelector() { return elStub; },
    querySelectorAll() { return []; },
    getElementsByClassName() { return []; },
    getElementsByTagName() { return []; },
    addEventListener() {}, removeEventListener() {}, cookie: '',
  };
  const sandbox = {
    console, document: documentStub,
    navigator: { userAgent: 'node', platform: 'win32', language: 'zh-CN' },
    location: { href: 'http://127.0.0.1:8080/', origin: 'http://127.0.0.1:8080', protocol: 'http:', host: '127.0.0.1:8080', search: '', hash: '' },
    localStorage: makeStorage(), sessionStorage: makeStorage(),
    performance: { now: () => Date.now() },
    requestAnimationFrame: () => 0, cancelAnimationFrame() {},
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
    devicePixelRatio: 1, innerWidth: 1600, innerHeight: 900,
    addEventListener() {}, removeEventListener() {},
  };
  sandbox.window = sandbox;
  sandbox.self = sandbox;
  sandbox.globalThis = sandbox;
  return { ctx: vm.createContext(sandbox), sandbox, elStub };
}

/** 在给定上下文中按序加载前端脚本 */
function loadScripts(ctx, root, files) {
  const errors = [];
  for (const f of files) {
    const code = fs.readFileSync(path.join(root, 'static/js', f), 'utf8');
    try { vm.runInContext(code, ctx, { filename: f }); }
    catch (e) { errors.push({ f, message: e.message, stack: String(e.stack) }); }
  }
  return errors;
}

module.exports = { makeStub, makeStorage, buildContext, loadScripts };
