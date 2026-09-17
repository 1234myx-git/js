/* 静态一致性校验：图标 ID / 元素 ID / 全局对象引用 */
const fs = require('fs');
const path = require('path');

const root = path.resolve(__dirname, '..');
const html = fs.readFileSync(path.join(root, 'static/index.html'), 'utf8');
const jsFiles = ['tactical.js', 'offline.js', 'api.js', 'panels.js', 'app.js'];
const jsParts = jsFiles.map(f => {
  const p = path.join(root, 'static/js', f);
  return { f, src: fs.readFileSync(p, 'utf8') };
});
const js = jsParts.map(x => x.src).join('\n');

let problems = 0;
const report = [];

/* ---------- 1. 图标 sprite ---------- */
const iconDefs = new Set([...html.matchAll(/<g id="(i-[a-z0-9-]+)"/g)].map(m => m[1]));
const iconRefs = new Set();
[...js.matchAll(/href="#(i-[a-z0-9-]+)"/g)].forEach(m => iconRefs.add(m[1]));
[...html.matchAll(/href="#(i-[a-z0-9-]+)"/g)].forEach(m => iconRefs.add(m[1]));
const missIcons = [...iconRefs].filter(i => !iconDefs.has(i));
report.push(`图标定义 ${iconDefs.size} 个 / 引用 ${iconRefs.size} 个 → 缺失: ${missIcons.length ? missIcons.join(', ') : '无'}`);
if (missIcons.length) problems += missIcons.length;

/* ---------- 2. 元素 ID ---------- */
const staticIds = new Set([...html.matchAll(/\sid="([^"]+)"/g)].map(m => m[1]));
const dynIds = new Set([...js.matchAll(/id="([A-Za-z][\w-]*)"/g)].map(m => m[1]));
// getElementById('x') / querySelector('#x') / $('#x')
const queried = new Set();
// 仅统计「静态字面量」id：要求闭合引号后紧跟 ')'，排除 'v' + id 之类的拼接
[...js.matchAll(/getElementById\(\s*['"]([^'"]+)['"]\s*\)/g)].forEach(m => queried.add(m[1]));
[...js.matchAll(/querySelector(?:All)?\(\s*['"]#([\w-]+)['"]\s*\)/g)].forEach(m => queried.add(m[1]));
[...js.matchAll(/\$\(\s*['"]#([\w-]+)['"]\s*\)/g)].forEach(m => queried.add(m[1]));
const missIds = [...queried].filter(i => !staticIds.has(i) && !dynIds.has(i));
report.push(`HTML 静态 id ${staticIds.size} / JS 动态 id ${dynIds.size} / 查询 ${queried.size} 个 → 缺失: ${missIds.length ? missIds.join(', ') : '无'}`);
if (missIds.length) problems += missIds.length;

/* ---------- 3. 面板 pane 键值 ---------- */
const dockPanes = new Set([...html.matchAll(/data-pane="([\w-]+)"/g)].map(m => m[1]));
const navPanels = new Set([...html.matchAll(/data-panel="([\w-]+)"/g)].map(m => m[1]));
[...js.matchAll(/^\s{4}(\w+): (\w+)Pane,/gm)].forEach(m => {
  const key = m[1];
  if (!dockPanes.has(key) && !navPanels.has(key)) {
    report.push(`面板 ${key} 在 PANES 中注册但导航/标签页无入口`);
    problems++;
  }
});
const paneKeys = new Set([...js.matchAll(/^\s{4}(\w+): \w*Pane,/gm)].map(m => m[1]));
const orphan = [...dockPanes].filter(p => !paneKeys.has(p));
if (orphan.length) { report.push(`标签页无对应实现: ${orphan.join(', ')}`); problems += orphan.length; }
const navOrphan = [...navPanels].filter(p => !paneKeys.has(p));
if (navOrphan.length) { report.push(`导航按钮无对应面板: ${navOrphan.join(', ')}`); problems += navOrphan.length; }
report.push(`导航按钮 ${navPanels.size} 个 / 标签页 ${dockPanes.size} 个 / 已注册面板 ${paneKeys.size} 个`);

/* ---------- 4. 全局导出 ---------- */
const globals = ['TacticalView', 'API', 'OFFLINE', 'Panels'];
globals.forEach(g => {
  const defined = new RegExp('global\\.' + g + '\\s*=').test(js);
  if (!defined) { report.push(`未导出全局 ${g}`); problems++; }
});
report.push(`全局导出检查: ${globals.join(', ')}`);

/* ---------- 5. CSS 变量与类 ---------- */
const css = fs.readFileSync(path.join(root, 'static/css/app.css'), 'utf8');
const cssVars = new Set([...css.matchAll(/^\s*(--[\w-]+):/gm)].map(m => m[1]));
const usedVars = new Set([...css.matchAll(/var\((--[\w-]+)/g)].map(m => m[1]));
const missVars = [...usedVars].filter(v => !cssVars.has(v));
report.push(`CSS 变量 ${cssVars.size} 个 / 引用 ${usedVars.size} 个 → 未定义: ${missVars.length ? missVars.join(', ') : '无'}`);
if (missVars.length) problems += missVars.length;

/* ---------- 输出 ---------- */
console.log('========== 静态一致性校验 ==========');
report.forEach(r => console.log(' · ' + r));
console.log('===================================');
console.log(problems === 0 ? '结果：全部通过 ✓' : `结果：发现 ${problems} 处问题 ✗`);
process.exit(problems === 0 ? 0 : 1);
