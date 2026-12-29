#!/usr/bin/env node
/**
 * 检查 /config 页的卡片内容是否溢出背景图的框线。
 *
 * back.png 实测坐标（1500×1200）：
 *   内框上横线 93.3%–94.3%
 *   内框下横线 96.0%–96.9%
 *   左右竖框线 ~4.3% / 95.5%
 * 卡片内容必须落在 [内框内]，否则就是「表单超出框线」。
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

const r = await fetch(BASE+'/',{method:'POST',redirect:'manual',
  headers:{'Content-Type':'application/x-www-form-urlencoded'},
  body:new URLSearchParams({username:'admin',password:'123456'})});
const pair = (r.headers.get('set-cookie')||'').split(';')[0];
await send(ws,'Network.setCookie',{name:pair.slice(0,pos(pair)),value:pair.slice(pos(pair)+1),domain:new URL(BASE).hostname,path:'/'},sessionId);
function pos(p){ return p.indexOf('='); }

await send(ws,'Emulation.setDeviceMetricsOverride',
  { width: W, height: 844, deviceScaleFactor: 1, mobile: true }, sessionId);
await send(ws,'Page.navigate',{url:BASE+'/config'},sessionId);
await sleep(2200);

const expr = `(() => {
  const card = document.querySelector('.config-card');
  if (!card) return { err: 'no-card' };
  const cr = card.getBoundingClientRect();
  const rel = (el) => {
    const b = el.getBoundingClientRect();
    return {
      topPct:    +(((b.top    - cr.top) / cr.height) * 100).toFixed(1),
      bottomPct: +(((b.bottom - cr.top) / cr.height) * 100).toFixed(1),
      leftPct:   +(((b.left   - cr.left) / cr.width)  * 100).toFixed(1),
      rightPct:  +(((b.right  - cr.left) / cr.width)  * 100).toFixed(1),
      h: Math.round(b.height), w: Math.round(b.width),
    };
  };
  const out = { path: location.pathname, cardW: Math.round(cr.width), cardH: Math.round(cr.height) };
  out.card = { w: Math.round(cr.width), h: Math.round(cr.height) };
  const body = card.querySelector('.card-body');
  if (body) out.body = rel(body);
  const rows = [...card.querySelectorAll('.setting-row')];
  out.rows = rows.map(rel);
  const submit = card.querySelector('.submit-bar button, button[type=submit]');
  if (submit) out.submit = rel(submit);
  // 第一个 checkbox 的方块位置，检查是否压在左框线上
  const cb = card.querySelector('.form-check-input');
  if (cb) out.checkbox = rel(cb);
  out.scrollH = card.scrollHeight;
  out.overflowY = card.scrollHeight - Math.round(cr.height);
  return out;
})()`;

const v = (await send(ws,'Runtime.evaluate',{expression:expr,returnByValue:true},sessionId)).result.value;
console.log('视口', W, JSON.stringify(v, null, 2));

if (!v.err) {
  console.log('\n--- 对照 back.png 框线（93.3%~94.3% / 96.0%~96.9% / 左右 4.3%·95.5%）---');
  const lowest = Math.max(...v.rows.map(r => r.bottomPct), v.submit ? v.submit.bottomPct : 0);
  console.log(`内容最低点 ${lowest}%  ` + (lowest < 93.3 ? '✓ 未触及上横线' : '✗ 越过上横线'));
  if (v.overflowY > 1) console.log(`✗ 卡片内容溢出 ${v.overflowY}px`);
  else console.log('✓ 卡片内容未溢出');
  const cbLeft = v.checkbox ? v.checkbox.leftPct : null;
  if (cbLeft !== null) console.log(`复选框左缘 ${cbLeft}%  ` + (cbLeft > 4.3 ? '✓ 在左框线内' : '✗ 压到左框线'));
}

await send(ws,'Browser.close').catch(()=>{});
proc.kill(); ws.close();
