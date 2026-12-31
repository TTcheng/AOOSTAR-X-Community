// 把 SVG 图标渲染成透明 PNG 母版，并出一张多尺寸/多底色对比板。
// 用法：node design/src/render_icon.mjs <outDir> <name[~标题]=svgPath[::小尺寸svgPath]> [...]
//   例：node design/src/render_icon.mjs design/shots icon~应用图标=design/src/icon.svg::design/src/icon-small.svg
//   产物：<outDir>/<name>-256.png（完整版母版）、<name>-small-256.png（小尺寸版母版）、icon-board.png
//   给了 ::小尺寸svgPath 时，对比板里 ≤32px 一律用小尺寸版。
// 依赖：无头 Chromium（Playwright 缓存），CDP 直连，不依赖 puppeteer。
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { pathToFileURL } from 'node:url';

function findChrome() {
  if (process.env.CHROME && fs.existsSync(process.env.CHROME)) return process.env.CHROME;
  const base = path.join(os.homedir(), '.cache/ms-playwright');
  if (fs.existsSync(base)) {
    for (const d of fs.readdirSync(base).sort().reverse()) {
      if (!d.startsWith('chromium')) continue;
      for (const rel of ['chrome-linux64/chrome', 'chrome-linux/chrome']) {
        const p = path.join(base, d, rel);
        if (fs.existsSync(p)) return p;
      }
    }
  }
  return null;
}
const CHROME = findChrome();
if (!CHROME) { console.error('找不到 Chrome/Chromium'); process.exit(1); }

const [outDir, ...specs] = process.argv.slice(2);
if (!outDir || !specs.length) { console.error('用法：render_icon.mjs <outDir> <name[~标题]=svg[::smallSvg]> ...'); process.exit(1); }
const icons = specs.map((s) => {
  const i = s.indexOf('=');
  const [head, ...rest] = s.slice(0, i).split('~');
  const [svg, small] = s.slice(i + 1).split('::');
  return { name: head, label: rest.join('~') || head, svg, small };
});
fs.mkdirSync(outDir, { recursive: true });

let id = 0;
const pend = new Map();
function send(ws, method, params = {}, sid) {
  const i = ++id;
  const p = { id: i, method, params };
  if (sid) p.sessionId = sid;
  return new Promise((res, rej) => { pend.set(i, { res, rej }); ws.send(JSON.stringify(p)); });
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'aox-icon-'));
const proc = spawn(CHROME, ['--headless=new', '--remote-debugging-port=0', `--user-data-dir=${dir}`,
  '--no-first-run', '--disable-gpu', '--hide-scrollbars', '--allow-file-access-from-files', 'about:blank'],
  { stdio: ['ignore', 'pipe', 'pipe'] });
const wsUrl = await new Promise((res) => {
  let b = '';
  const on = (d) => { b += d; const m = b.match(/DevTools listening on (ws:\/\/\S+)/); if (m) res(m[1]); };
  proc.stderr.on('data', on); proc.stdout.on('data', on);
});
const ws = new WebSocket(wsUrl);
await new Promise((r, j) => { ws.onopen = r; ws.onerror = j; });
ws.onmessage = (ev) => {
  const m = JSON.parse(ev.data);
  if (m.id && pend.has(m.id)) { const { res, rej } = pend.get(m.id); pend.delete(m.id); m.error ? rej(new Error(JSON.stringify(m.error))) : res(m.result); }
};
const t = (await send(ws, 'Target.getTargets')).targetInfos.find((x) => x.type === 'page');
const { sessionId } = await send(ws, 'Target.attachToTarget', { targetId: t.targetId, flatten: true });
for (const m of ['Page.enable', 'Runtime.enable']) await send(ws, m, {}, sessionId);

// 1) 每个 SVG 一张 256×256 透明底母版
const loaded = {};
async function shoot(svg, file) {
  const page = path.join(dir, `${path.basename(file, '.png')}.html`);
  fs.writeFileSync(page, `<!doctype html><meta charset="utf-8"><style>html,body{margin:0;background:transparent}svg{display:block}</style>${svg}`);
  await send(ws, 'Emulation.setDeviceMetricsOverride', { width: 256, height: 256, deviceScaleFactor: 1, mobile: false }, sessionId);
  await send(ws, 'Emulation.setDefaultBackgroundColorOverride', { color: { r: 0, g: 0, b: 0, a: 0 } }, sessionId);
  await send(ws, 'Page.navigate', { url: pathToFileURL(page).href }, sessionId);
  await sleep(400);
  const shot = await send(ws, 'Page.captureScreenshot', { format: 'png', omitBackground: true }, sessionId);
  const out = path.join(outDir, file);
  fs.writeFileSync(out, Buffer.from(shot.data, 'base64'));
  console.log(out);
}
for (const ic of icons) {
  const svg = fs.readFileSync(ic.svg, 'utf8');
  loaded[ic.name] = svg;
  await shoot(svg, `${ic.name}-256.png`);
  if (ic.small) {
    const small = fs.readFileSync(ic.small, 'utf8');
    loaded[ic.name + '@small'] = small;
    await shoot(small, `${ic.name}-small-256.png`);
  }
}

// 2) 对比板：每个图标 256/64/32/16，浅底 + 深底（飞牛桌面是深色）
const sizes = [256, 64, 32, 16];
const bgs = [['浅底', '#e9eef0'], ['深底', '#111518']];
const cell = (svg, px) => `<div style="width:${px}px;height:${px}px">${svg.replace(/width="256" height="256"/, `width="${px}" height="${px}"`)}</div>`;
const pick = (ic, px) => (px <= 32 && loaded[ic.name + '@small']) || loaded[ic.name];
let board = `<!doctype html><meta charset="utf-8"><style>
  body{margin:0;padding:28px;background:#e9eef0;font:13px/1.4 "Noto Sans CJK SC",sans-serif;color:#0b0e10}
  .grid{display:grid;grid-template-columns:repeat(${icons.length},1fr);gap:28px}
  .col h3{margin:0 0 10px;font-size:15px}
  .band{padding:18px;border-radius:14px;margin-bottom:14px}
  .row{display:flex;align-items:flex-end;gap:16px;flex-wrap:wrap}
  .cap{font-size:11px;opacity:.6;margin-top:6px}
</style><div class="grid">`;
for (const ic of icons) {
  board += `<div class="col"><h3>${ic.label}</h3>`;
  for (const [label, bg] of bgs) {
    const dark = bg === '#111518';
    board += `<div class="band" style="background:${bg};color:${dark ? '#e9eef0' : '#0b0e10'}"><div class="cap">${label}</div><div class="row">`;
    for (const px of sizes) board += `<div>${cell(pick(ic, px), px)}<div class="cap">${px}</div></div>`;
    board += `</div></div>`;
  }
  board += `</div>`;
}
board += `</div>`;
const boardPage = path.join(dir, 'board.html');
fs.writeFileSync(boardPage, board);
const W = 28 * 2 + icons.length * 300 + (icons.length - 1) * 28;
await send(ws, 'Emulation.setDefaultBackgroundColorOverride', { color: { r: 233, g: 238, b: 240, a: 1 } }, sessionId);
await send(ws, 'Emulation.setDeviceMetricsOverride', { width: W, height: 900, deviceScaleFactor: 2, mobile: false }, sessionId);
await send(ws, 'Page.navigate', { url: pathToFileURL(boardPage).href }, sessionId);
await sleep(500);
const h = await send(ws, 'Runtime.evaluate', { expression: 'document.documentElement.scrollHeight', returnByValue: true }, sessionId);
await send(ws, 'Emulation.setDeviceMetricsOverride', { width: W, height: h.result.value, deviceScaleFactor: 2, mobile: false }, sessionId);
await sleep(200);
const shot = await send(ws, 'Page.captureScreenshot', { format: 'png', captureBeyondViewport: true }, sessionId);
const boardOut = path.join(outDir, 'icon-board.png');
fs.writeFileSync(boardOut, Buffer.from(shot.data, 'base64'));
console.log(boardOut);

await send(ws, 'Browser.close').catch(() => {});
proc.kill();
ws.close();
fs.rmSync(dir, { recursive: true, force: true });
