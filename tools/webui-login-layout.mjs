#!/usr/bin/env node
/**
 * 量登录卡片里每个控件相对卡片的位置（换算成原图 back.png 的百分比坐标），
 * 用来判断控件有没有压到背景图里的装饰线。
 *
 * back.png 的关键纵坐标（实测）：
 *   内框上横线  y ≈ 93.3% .. 94.3%
 *   内框下横线  y ≈ 96.0% .. 96.9%
 *   外框底部角标 ~ 99%
 */
import fs from 'node:fs';
import { spawn } from 'node:child_process';
import os from 'node:os';
import path from 'node:path';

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
if (!CHROME) { console.error('找不到 Chrome'); process.exit(1); }

const BASE = process.env.BASE || 'http://127.0.0.1:15199';
const W = Number(process.env.W || 390);
const PAGE = process.env.PAGE || '/';

let id = 0; const pend = new Map();
function send(ws, method, params = {}, sid) {
  const i = ++id; const p = { id: i, method, params };
  if (sid) p.sessionId = sid;
  return new Promise((res, rej) => { pend.set(i, { res, rej }); ws.send(JSON.stringify(p)); });
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const { execSync } = await import('node:child_process');
const dir = execSync('mktemp -d').toString().trim();
const proc = spawn(CHROME, ['--headless=new','--remote-debugging-port=0',
  `--user-data-dir=${dir}`,'--no-first-run','--disable-gpu','--force-device-scale-factor=1','about:blank'],
  { stdio:['ignore','pipe','pipe'] });
const wsUrl = await new Promise((res) => { let b=''; const on=(d)=>{b+=d;const m=b.match(/DevTools listening on (ws:\/\/\S+)/);if(m)res(m[1]);}; proc.stderr.on('data',on); proc.stdout.on('data',on); });

const ws = new WebSocket(wsUrl);
await new Promise((r, j) => { ws.onopen = r; ws.onerror = j; });
ws.onmessage = (ev) => { const m = JSON.parse(ev.data); if (m.id && pend.has(m.id)) { const {res,rej}=pend.get(m.id); pend.delete(m.id); m.error?rej(new Error(JSON.stringify(m.error))):res(m.result);} };

const t = (await send(ws,'Target.getTargets')).targetInfos.find(x=>x.type==='page');
const { sessionId } = await send(ws,'Target.attachToTarget',{targetId:t.targetId,flatten:true});
for (const m of ['Page.enable','Runtime.enable','Network.enable']) await send(ws,m,{},sessionId);

await send(ws,'Emulation.setDeviceMetricsOverride',
  { width: W, height: 844, deviceScaleFactor: 1, mobile: true }, sessionId);
await send(ws,'Page.navigate',{url:BASE+PAGE},sessionId);
await sleep(2000);

const expr = `(() => {
  const card = document.querySelector('.login-card, .config-card');
  if (!card) return { err: 'no-card' };
  const cr = card.getBoundingClientRect();
  const rel = (el) => {
    const r = el.getBoundingClientRect();
    return {
      topPct:    +(((r.top    - cr.top) / cr.height) * 100).toFixed(2),
      bottomPct: +(((r.bottom - cr.top) / cr.height) * 100).toFixed(2),
      leftPct:   +(((r.left   - cr.left) / cr.width)  * 100).toFixed(2),
      rightPct:  +(((r.right  - cr.left) / cr.width)  * 100).toFixed(2),
      h: Math.round(r.height), w: Math.round(r.width),
    };
  };
  const out = { cardW: Math.round(cr.width), cardH: Math.round(cr.height) };
  const h3 = card.querySelector('.card-header h3, .card-header');
  if (h3) out.header = rel(h3);
  const u = document.getElementById('username');
  const p = document.getElementById('password');
  const b = card.querySelector('.btn-login, button[type=submit]');
  if (u) out.username = rel(u);
  if (p) out.password = rel(p);
  if (b) out.button = rel(b);
  out.contentBottomPct = +(((card.scrollHeight) / cr.height) * 100).toFixed(2);
  return out;
})()`;

const out = await send(ws,'Runtime.evaluate',{expression:expr,returnByValue:true},sessionId);
const v = out.result.value;
console.log('视口', W, 'px');
console.log(JSON.stringify(v, null, 2));

if (v.button) {
  console.log('\n--- 判定（背景图内框上横线 93.3%~94.3%，下横线 96.0%~96.9%）---');
  console.log(`登录按钮纵向 ${v.button.topPct}% .. ${v.button.bottomPct}%`);
  const hitsTop = v.button.bottomPct > 93.3 && v.button.topPct < 94.3;
  const hitsBottom = v.button.bottomPct > 96.0 && v.button.topPct < 96.9;
  console.log(hitsTop ? '  ✗ 压到内框上横线' : '  ✓ 避开内框上横线');
  console.log(hitsBottom ? '  ✗ 压到内框下横线' : '  ✓ 避开内框下横线');
}

await send(ws,'Browser.close').catch(()=>{});
proc.kill(); ws.close();
