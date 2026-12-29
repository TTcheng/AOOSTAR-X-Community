#!/usr/bin/env node
/** 截取指定页面并写入指定文件（用于肉眼核对背景图边缘是否被裁） */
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
const W = Number(process.env.W || 375);
const H = Number(process.env.H || 844);
const PAGE = process.env.PAGE || '/';
const OUT = process.env.OUT || '/tmp/shot.png';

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
  { width: W, height: H, deviceScaleFactor: 2, mobile: true }, sessionId);
await send(ws,'Emulation.setTouchEmulationEnabled',{enabled:true,maxTouchPoints:5},sessionId);
// 非登录页需要先登录
if (PAGE !== '/') {
  const rr = await fetch(BASE+'/',{method:'POST',redirect:'manual',
    headers:{'Content-Type':'application/x-www-form-urlencoded'},
    body:new URLSearchParams({username:'admin',password:'123456'})});
  const pr = (rr.headers.get('set-cookie')||'').split(';')[0];
  const eq = pr.indexOf('=');
  if (eq > 0) await send(ws,'Network.setCookie',{name:pr.slice(0,eq),value:pr.slice(eq+1),domain:new URL(BASE).hostname,path:'/'},sessionId);
}
await send(ws,'Page.navigate',{url:BASE+PAGE},sessionId);
await sleep(2200);

const shot = await send(ws,'Page.captureScreenshot',{format:'png', captureBeyondViewport:false},sessionId);
fs.writeFileSync(OUT, Buffer.from(shot.data,'base64'));
console.log(`已截图 ${OUT}  (${W}x${H} @2x, ${PAGE})`);

await send(ws,'Browser.close').catch(()=>{});
proc.kill(); ws.close();
