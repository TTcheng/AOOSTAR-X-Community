// 把 design/pages/*.html 逐张渲染成 design/shots/*.png（无头 Chromium，CDP 直连，不依赖 puppeteer）。
// 用法：node design/src/shoot.mjs [页面名 ...]   页面名不带扩展名，如 pc-overview
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { fileURLToPath, pathToFileURL } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, '..');
const PAGES = path.join(ROOT, 'pages');
const SHOTS = path.join(ROOT, 'shots');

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

// 每页的画布尺寸（与 build.mjs 保持一致）
const SIZE = {
  'pc-login': [1440, 900], 'pc-overview': [1440, 900], 'pc-library': [1440, 900],
  'pc-editor': [1440, 900], 'pc-settings': [1440, 900],
  'm-login': [390, 844], 'm-overview': [390, 844], 'm-library': [390, 844],
  'm-editor': [390, 844], 'm-settings': [390, 844],
  'tokens': [1440, 3800],
};

const only = process.argv.slice(2);
const names = (only.length ? only : Object.keys(SIZE)).filter((n) => fs.existsSync(path.join(PAGES, n + '.html')));
const scale = Number(process.env.SCALE || 2);

let id = 0;
const pend = new Map();
function send(ws, method, params = {}, sid) {
  const i = ++id;
  const p = { id: i, method, params };
  if (sid) p.sessionId = sid;
  return new Promise((res, rej) => { pend.set(i, { res, rej }); ws.send(JSON.stringify(p)); });
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'aox-shots-'));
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

fs.mkdirSync(SHOTS, { recursive: true });
for (const name of names) {
  const [w, h] = SIZE[name];
  const mobile = name.startsWith('m-');
  await send(ws, 'Emulation.setDeviceMetricsOverride',
    { width: w, height: h, deviceScaleFactor: scale, mobile }, sessionId);
  await send(ws, 'Page.navigate', { url: pathToFileURL(path.join(PAGES, name + '.html')).href }, sessionId);
  await sleep(700);
  // 字体与图片都就绪后再截
  const ok = await send(ws, 'Runtime.evaluate', {
    expression: 'Promise.all([document.fonts.ready, ...[...document.images].map(i => i.complete ? 1 : new Promise(r => { i.onload = i.onerror = r; }))]).then(() => document.fonts.size)',
    awaitPromise: true, returnByValue: true,
  }, sessionId);
  await sleep(250);
  const shot = await send(ws, 'Page.captureScreenshot',
    { format: 'png', captureBeyondViewport: false }, sessionId);
  const out = path.join(SHOTS, name + '.png');
  fs.writeFileSync(out, Buffer.from(shot.data, 'base64'));
  console.log(`${out}  ${w}x${h} @${scale}x  fonts=${ok.result.value}`);
}

await send(ws, 'Browser.close').catch(() => {});
proc.kill();
ws.close();
fs.rmSync(dir, { recursive: true, force: true });
