#!/usr/bin/env node
/**
 * 打印关键元素的几何信息，用来判断响应式是否真的生效。
 */
import fs from 'node:fs';
import { spawn } from 'node:child_process';
import os from 'node:os';
import path from 'node:path';

/** 找 Chrome/Chromium：优先 CHROME 环境变量，其次常见安装位置 */
function findChrome() {
  const fromEnv = process.env.CHROME;
  if (fromEnv && fs.existsSync(fromEnv)) return fromEnv;
  const candidates = [
    path.join(os.homedir(), '.cache/ms-playwright'),
  ];
  for (const base of candidates) {
    if (!fs.existsSync(base)) continue;
    for (const d of fs.readdirSync(base).sort().reverse()) {
      if (!d.startsWith('chromium')) continue;
      for (const rel of ['chrome-linux64/chrome', 'chrome-linux/chrome']) {
        const p = path.join(base, d, rel);
        if (fs.existsSync(p)) return p;
      }
    }
  }
  for (const p of ['/usr/bin/google-chrome', '/usr/bin/chromium',
                   '/usr/bin/chromium-browser',
                   '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome']) {
    if (fs.existsSync(p)) return p;
  }
  return null;
}

const CHROME = findChrome();
const BASE = process.env.BASE || 'http://127.0.0.1:15199';
const W = Number(process.env.W || 375);
const PAGE = process.env.PAGE || '/custom_panel';

if (!CHROME) {
  console.error('找不到 Chrome/Chromium，请用 CHROME=/path/to/chrome 指定');
  process.exit(1);
}

let msgId = 0;
const pending = new Map();
function send(ws, method, params = {}, sessionId) {
  const id = ++msgId;
  const payload = { id, method, params };
  if (sessionId) payload.sessionId = sessionId;
  return new Promise((res, rej) => {
    pending.set(id, { res, rej });
    ws.send(JSON.stringify(payload));
  });
}
async function connect(url) {
  const ws = new WebSocket(url);
  await new Promise((r, j) => { ws.onopen = r; ws.onerror = j; });
  ws.onmessage = (ev) => {
    const m = JSON.parse(ev.data);
    if (m.id && pending.has(m.id)) {
      const { res, rej } = pending.get(m.id); pending.delete(m.id);
      m.error ? rej(new Error(JSON.stringify(m.error))) : res(m.result);
    }
  };
  return ws;
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const { execSync } = await import('node:child_process');
const userDir = execSync('mktemp -d').toString().trim();
const proc = spawn(CHROME, ['--headless=new','--remote-debugging-port=0',
  `--user-data-dir=${userDir}`,'--no-first-run','--no-default-browser-check',
  '--disable-gpu','--force-device-scale-factor=1','about:blank'],
  { stdio: ['ignore','pipe','pipe'] });
const wsUrl = await new Promise((res, rej) => {
  let buf = '';
  const on = (d) => { buf += d; const m = buf.match(/DevTools listening on (ws:\/\/\S+)/); if (m) res(m[1]); };
  proc.stderr.on('data', on); proc.stdout.on('data', on);
  setTimeout(() => rej(new Error('timeout')), 20000);
});

const ws = await connect(wsUrl);
const t = (await send(ws, 'Target.getTargets')).targetInfos.find(x => x.type === 'page');
const { sessionId } = await send(ws, 'Target.attachToTarget', { targetId: t.targetId, flatten: true });
await send(ws, 'Page.enable', {}, sessionId);
await send(ws, 'Runtime.enable', {}, sessionId);

// 登录
const r = await fetch(BASE + '/', { method: 'POST', redirect: 'manual',
  headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
  body: new URLSearchParams({ username: 'admin', password: '123456' }) });
const pair = (r.headers.get('set-cookie') || '').split(';')[0];
await send(ws, 'Network.enable', {}, sessionId);
await send(ws, 'Network.setCookie', {
  name: pair.slice(0, pair.indexOf('=')), value: pair.slice(pair.indexOf('=') + 1),
  domain: new URL(BASE).hostname, path: '/',
}, sessionId);

const MOBILE = process.env.MOBILE !== '0';
await send(ws, 'Emulation.setDeviceMetricsOverride',
  { width: W, height: 812, deviceScaleFactor: 1, mobile: MOBILE }, sessionId);
if (MOBILE) {
  await send(ws, 'Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 5 }, sessionId);
}
await send(ws, 'Page.navigate', { url: BASE + PAGE }, sessionId);
await sleep(2000);

const expr = `(() => {
  const out = {};
  const pick = (sel) => {
    const el = document.querySelector(sel);
    if (!el) return null;
    const rc = el.getBoundingClientRect();
    return { x: Math.round(rc.x), y: Math.round(rc.y),
             w: Math.round(rc.width), h: Math.round(rc.height),
             scrollW: el.scrollWidth, scrollH: el.scrollHeight };
  };
  out.pathname = location.pathname;
  out.title = document.title;
  out.innerW = window.innerWidth;
  out.docScrollW = document.documentElement.scrollWidth;
  out.bodyChildren = document.body.children.length;
  out.htmlLen = document.documentElement.outerHTML.length;
  for (const sel of ['.config-card','#childSettingsPanel','#styleSettingsForm',
                     '.card-body','#parentPanelList','#childPanelList',
                     '#previewPanel','#previewContent','nav','.navbar']) {
    out[sel] = pick(sel);
  }
  const cnt = (sel) => document.querySelectorAll(sel).length;
  out.counts = {
    'form-group': cnt('.form-group'),
    'visible-form-group': [...document.querySelectorAll('.form-group')]
        .filter(e => getComputedStyle(e).display !== 'none').length,
    'list-group-item': cnt('.list-group-item'),
    'preview-item': cnt('.preview-item'),
    'btn': cnt('button, a.btn'),
  };
  return out;
})()`;

const res = await send(ws, 'Runtime.evaluate', { expression: expr, returnByValue: true }, sessionId);
console.log(JSON.stringify(res.result.value, null, 2));

await send(ws, 'Browser.close').catch(() => {});
proc.kill(); ws.close();
