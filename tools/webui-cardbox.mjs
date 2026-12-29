#!/usr/bin/env node
/** 量登录/配置卡片的实际尺寸与背景图裁切幅度 */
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
  for (const p of ['/usr/bin/google-chrome', '/usr/bin/chromium']) {
    if (fs.existsSync(p)) return p;
  }
  return null;
}
const CHROME = findChrome();
if (!CHROME) { console.error('找不到 Chrome，用 CHROME= 指定'); process.exit(1); }

const BASE = process.env.BASE || 'http://127.0.0.1:15198';
const W = Number(process.env.W || 375);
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
await send(ws,'Page.enable',{},sessionId);
await send(ws,'Runtime.enable',{},sessionId);
await send(ws,'Network.enable',{},sessionId);

if (PAGE !== '/') {
  const r = await fetch(BASE+'/',{method:'POST',redirect:'manual',
    headers:{'Content-Type':'application/x-www-form-urlencoded'},
    body:new URLSearchParams({username:'admin',password:'123456'})});
  const pair = (r.headers.get('set-cookie')||'').split(';')[0];
  await send(ws,'Network.setCookie',{name:pair.slice(0,pad(pair.indexOf('='))),value:pair.slice(pair.indexOf('=')+1),domain:new URL(BASE).hostname,path:'/'},sessionId);
}
function pad(n){ return n; }

await send(ws,'Emulation.setDeviceMetricsOverride',{width:W,height:844,deviceScaleFactor:1,mobile:true},sessionId);
await send(ws,'Page.navigate',{url:BASE+PAGE},sessionId);
await sleep(2000);

const expr = `(() => {
  const card = document.querySelector('.login-card, .config-card');
  if (!card) return { err: 'no-card' };
  const rc = card.getBoundingClientRect();
  const cs = getComputedStyle(card);
  // back.png 是 1500x1200，cover 下的实际缩放
  const iw = 1500, ih = 1200;
  const scale = Math.max(rc.width / iw, rc.height / ih);
  const shownW = iw * scale, shownH = ih * scale;
  return {
    cardW: Math.round(rc.width), cardH: Math.round(rc.height),
    aspect: +(rc.width / rc.height).toFixed(3),
    bgSize: cs.backgroundSize, bgPos: cs.backgroundPosition,
    coverScale: +scale.toFixed(4),
    scaledW: Math.round(shownW), scaledH: Math.round(shownH),
    croppedX: Math.round(Math.max(0, shownW - rc.width)),
    croppedY: Math.round(Math.max(0, shownH - rc.height)),
    contentH: card.scrollHeight,
    overflowsY: card.scrollHeight > Math.ceil(rc.height) + 1,
  };
})()`;

const out = await send(ws,'Runtime.evaluate',{expression:expr,returnByValue:true},sessionId);
console.log(`视口 ${W}px  ${PAGE}`);
console.log(JSON.stringify(out.result.value, null, 2));

await send(ws,'Browser.close').catch(()=>{});
proc.kill(); ws.close();
