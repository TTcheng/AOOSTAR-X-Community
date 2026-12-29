#!/usr/bin/env node
/** 给真实运行中的服务拍照（PC 1440×900 / 手机 390×844），用于肉眼核对布局。
 *
 *   BASE=http://127.0.0.1:5399 node tools/webui-shoot.mjs [页面名 ...]
 *
 * 与 design/src/shoot.mjs 的区别：那个截的是设计稿静态 HTML，
 * 这个走真服务 + 真登录态，能拍到只有运行期才有的内容（状态接口、实时画面）。
 */
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawn } from 'node:child_process';

const BASE = process.env.BASE || 'http://127.0.0.1:5399';
const OUT = process.env.OUT || path.resolve('.webui-check');
const USER = process.env.AOX_USER || 'admin';
const PASS = process.env.AOX_PASS || '123456';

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

const PAGES = ['overview', 'library', 'config', 'custom_panel'];
const only = process.argv.slice(2);
const wanted = only.length ? only : PAGES;

const SIZES = {
  desktop: [1440, 900, false],
  mobile: [390, 844, true],
};

let id = 0;
const pend = new Map();
function send(ws, method, params = {}, sid) {
  const i = ++id;
  const p = { id: i, method, params };
  if (sid) p.sessionId = sid;
  return new Promise((res, rej) => { pend.set(i, { res, rej }); ws.send(JSON.stringify(p)); });
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'aox-check-'));
const proc = spawn(CHROME, ['--headless=new', '--remote-debugging-port=0', `--user-data-dir=${dir}`,
  '--no-first-run', '--disable-gpu', '--hide-scrollbars', 'about:blank'],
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

// 先拿登录 cookie：服务端是签名会话，用一次真实 POST 换
const lr = await fetch(BASE + '/', {
  method: 'POST', redirect: 'manual',
  headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
  body: new URLSearchParams({ username: USER, password: PASS }),
});
const rawCookie = (lr.headers.get('set-cookie') || '').split(';')[0];
if (!rawCookie.includes('=')) { console.error('登录失败，拿不到会话 cookie'); process.exit(1); }
const eq = rawCookie.indexOf('=');
const cookieName = rawCookie.slice(0, eq);
const cookieValue = rawCookie.slice(eq + 1);

const t = (await send(ws, 'Target.getTargets')).targetInfos.find((x) => x.type === 'page');
const { sessionId } = await send(ws, 'Target.attachToTarget', { targetId: t.targetId, flatten: true });
for (const m of ['Page.enable', 'Runtime.enable', 'Network.enable']) await send(ws, m, {}, sessionId);
// 文件改完立刻重截时不能吃缓存，否则拍到的还是上一版样式表
await send(ws, 'Network.setCacheDisabled', { cacheDisabled: true }, sessionId);

fs.mkdirSync(OUT, { recursive: true });
for (const [label, [w, h, mobile]] of Object.entries(SIZES)) {
  await send(ws, 'Emulation.setDeviceMetricsOverride',
    { width: w, height: h, deviceScaleFactor: Number(process.env.SCALE || 1), mobile }, sessionId);
  if (mobile) await send(ws, 'Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 5 }, sessionId);
  await send(ws, 'Network.setCookie', {
    name: cookieName, value: cookieValue, domain: new URL(BASE).hostname, path: '/',
  }, sessionId);

  for (const page of wanted) {
    await send(ws, 'Page.navigate', { url: BASE + '/' + page }, sessionId);
    await sleep(1600);
    // 等两帧，确保异步渲染（图片、字体、数据填充）都落到画布上再截
    await send(ws, 'Runtime.evaluate', {
      expression: 'new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))',
      awaitPromise: true,
    }, sessionId);
    await sleep(400);
    const probe = await send(ws, 'Runtime.evaluate', {
      expression: `(() => {
        const de = document.documentElement;
        const bad = [...document.querySelectorAll('body *')]
          .filter(e => { const r = e.getBoundingClientRect();
            return r.width > 0 && (r.right > innerWidth + 1 || r.left < -1); })
          .slice(0, 5)
          .map(e => (e.tagName + '.' + String(e.className || '').slice(0, 36))
            .replace(/SVGAnimatedString/g, 'svg'));
        return JSON.stringify({ sw: de.scrollWidth, iw: innerWidth, bad });
      })()`,
      returnByValue: true,
    }, sessionId);
    const info = JSON.parse(probe.result.value);
    const overflow = info.sw > info.iw + 1 ? `OVERFLOW ${info.sw}>${info.iw}` : 'no-overflow-x';
    const bad = info.bad.length ? ' | ' + info.bad.join(' ; ') : '';
    const shot = await send(ws, 'Page.captureScreenshot',
      { format: 'png', captureBeyondViewport: false }, sessionId);
    const out = path.join(OUT, `${label}-${w}-${page}.png`);
    fs.writeFileSync(out, Buffer.from(shot.data, 'base64'));
    console.log(`${out}  ${w}x${h}  ${overflow}${bad}`);
  }
}

await send(ws, 'Browser.close').catch(() => {});
proc.kill();
ws.close();
fs.rmSync(dir, { recursive: true, force: true });
