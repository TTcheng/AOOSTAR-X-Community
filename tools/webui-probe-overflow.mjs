#!/usr/bin/env node
/** 一次性排查工具：找出某个页面里横向超出视口的元素。
 *
 *   BASE=http://127.0.0.1:5399 node tools/webui-probe-overflow.mjs custom_panel
 *
 * 复用 webui-shoot.mjs 的登录方式，不截图，只打印溢出的元素与其宽度/右边界。
 */
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawn } from 'node:child_process';

const BASE = process.env.BASE || 'http://127.0.0.1:5399';
const W = Number(process.env.W || 1440);
const H = Number(process.env.H || 900);
const PAGE = process.argv[2] || 'overview';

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
function send(ws, method, params = {}, sid) {
  const i = ++id;
  const msg = { id: i, method, params };
  if (sid) msg.sessionId = sid;
  return new Promise((res, rej) => {
    pend.set(i, { res, rej });
    ws.send(JSON.stringify(msg));
  });
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const lr = await fetch(BASE + '/', {
  method: 'POST', redirect: 'manual',
  headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
  body: new URLSearchParams({ username: process.env.AOX_USER || 'admin',
                              password: process.env.AOX_PASS || '123456' }),
});
const raw = (lr.headers.get('set-cookie') || '').split(';')[0];
const eq = raw.indexOf('=');
if (eq < 0) { console.error('登录失败'); process.exit(1); }

const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'aox-probe-'));
const proc = spawn(CHROME, ['--headless=new', '--remote-debugging-port=0',
  `--user-data-dir=${dir}`, '--no-first-run', '--disable-gpu', 'about:blank'],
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
  if (!m.id || !pend.has(m.id)) return;      // 事件（无 id）直接忽略
  const { res, rej } = pend.get(m.id);
  pend.delete(m.id);
  m.error ? rej(new Error(JSON.stringify(m.error))) : res(m.result);
};

const t = (await send(ws, 'Target.getTargets')).targetInfos.find((x) => x.type === 'page');
const { sessionId } = await send(ws, 'Target.attachToTarget', { targetId: t.targetId, flatten: true });
for (const m of ['Page.enable', 'Runtime.enable', 'Network.enable']) await send(ws, m, {}, sessionId);
await send(ws, 'Emulation.setDeviceMetricsOverride',
  { width: W, height: H, deviceScaleFactor: 1, mobile: W <= 860 }, sessionId);
await send(ws, 'Network.setCookie',
  { name: raw.slice(0, eq), value: raw.slice(eq + 1), domain: new URL(BASE).hostname, path: '/' },
  sessionId);
await send(ws, 'Page.navigate', { url: BASE + '/' + PAGE }, sessionId);
await sleep(1800);

const r = await send(ws, 'Runtime.evaluate', {
  expression: `(() => {
    const out = [];
    for (const e of document.querySelectorAll('body *')) {
      const b = e.getBoundingClientRect();
      if (b.width > 0 && (b.right > innerWidth + 1 || b.left < -1)) {
        const cs = getComputedStyle(e);
        out.push([e.tagName, String(e.className || '').slice(0, 44),
                  Math.round(b.left), Math.round(b.right),
                  Math.round(b.width), cs.display, cs.overflowX]);
      }
    }
    return JSON.stringify({ sw: document.documentElement.scrollWidth,
                            iw: innerWidth, items: out.slice(0, 14) });
  })()`,
  returnByValue: true,
}, sessionId);

const info = JSON.parse(r.result.value);
console.log(`page=${PAGE} ${W}x${H} scrollWidth=${info.sw} innerWidth=${info.iw}`);
for (const row of info.items) console.log('  ' + row.join('  '));

await send(ws, 'Browser.close').catch(() => {});
proc.kill();
ws.close();
fs.rmSync(dir, { recursive: true, force: true });
