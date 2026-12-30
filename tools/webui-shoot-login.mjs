#!/usr/bin/env node
/** 截登录页（需要未登录状态，所以不走登录流程）。
 *   BASE=http://127.0.0.1:5410 node tools/webui-shoot-login.mjs
 */
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawn } from 'node:child_process';

const BASE = process.env.BASE || 'http://127.0.0.1:5410';
const OUT = process.env.OUT || path.resolve('.webui-check');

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

let id = 0;
const pend = new Map();
const send = (ws, m, p = {}, sid) => {
  const i = ++id;
  const msg = { id: i, method: m, params: p };
  if (sid) msg.sessionId = sid;
  return new Promise((res, rej) => { pend.set(i, { res, rej }); ws.send(JSON.stringify(msg)); });
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'aox-login-'));
const proc = spawn(CHROME, ['--headless=new', '--remote-debugging-port=0',
  `--user-data-dir=${dir}`, '--no-first-run', '--disable-gpu', '--hide-scrollbars', 'about:blank'],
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
  if (!m.id || !pend.has(m.id)) return;
  const { res, rej } = pend.get(m.id);
  pend.delete(m.id);
  m.error ? rej(new Error(JSON.stringify(m.error))) : res(m.result);
};

const t = (await send(ws, 'Target.getTargets')).targetInfos.find((x) => x.type === 'page');
const { sessionId } = await send(ws, 'Target.attachToTarget', { targetId: t.targetId, flatten: true });
for (const m of ['Page.enable', 'Runtime.enable', 'Network.enable']) await send(ws, m, {}, sessionId);
await send(ws, 'Network.setCacheDisabled', { cacheDisabled: true }, sessionId);

fs.mkdirSync(OUT, { recursive: true });
for (const [label, w, h, mobile] of [['desktop', 1440, 900, false], ['mobile', 390, 844, true]]) {
  await send(ws, 'Emulation.setDeviceMetricsOverride',
    { width: w, height: h, deviceScaleFactor: 1, mobile }, sessionId);
  await send(ws, 'Page.navigate', { url: BASE + '/' }, sessionId);
  await sleep(1800);
  // 报一下示意图元素的实际尺寸与被裁比例，图是 960×376
  const probe = await send(ws, 'Runtime.evaluate', {
    expression: `(() => {
      const img = document.querySelector('.aox-device img');
      if (!img) return JSON.stringify({ found: false });
      const b = img.getBoundingClientRect();
      return JSON.stringify({
        found: true, natural: [img.naturalWidth, img.naturalHeight],
        box: [Math.round(b.width), Math.round(b.height)],
        complete: img.complete, fit: getComputedStyle(img).objectFit,
        ratioScreen: +(b.width / b.height).toFixed(2),
        ratioImage: +(img.naturalWidth / Math.max(1, img.naturalHeight)).toFixed(2),
      });
    })()`,
    returnByValue: true,
  }, sessionId);
  console.log(label + ' ' + probe.result.value);
  const shot = await send(ws, 'Page.captureScreenshot', { format: 'png' }, sessionId);
  const out = path.join(OUT, `${label}-${w}-login.png`);
  fs.writeFileSync(out, Buffer.from(shot.data, 'base64'));
  console.log(out);
}

await send(ws, 'Browser.close').catch(() => {});
proc.kill();
ws.close();
fs.rmSync(dir, { recursive: true, force: true });
