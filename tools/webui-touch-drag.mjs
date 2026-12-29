#!/usr/bin/env node
/**
 * 触摸拖拽功能验证：在模拟触摸环境下按 CDP 的 Input.dispatchTouchEvent
 * 拖动画布上的元素，看 childData 的坐标是否真的变了。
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
const W = Number(process.env.W || 390);

if (!CHROME) {
  console.error('找不到 Chrome/Chromium，请用 CHROME=/path/to/chrome 指定');
  process.exit(1);
}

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
for (const m of ['Page.enable','Runtime.enable','Network.enable','DOM.enable']) {
  await send(ws, m, {}, sessionId);
}

const r = await fetch(BASE+'/',{method:'POST',redirect:'manual',
  headers:{'Content-Type':'application/x-www-form-urlencoded'},
  body:new URLSearchParams({username:'admin',password:'123456'})});
const pair = (r.headers.get('set-cookie')||'').split(';')[0];
await send(ws,'Network.setCookie',{name:pair.slice(0,pair.indexOf('=')),value:pair.slice(pair.indexOf('=')+1),domain:new URL(BASE).hostname,path:'/'},sessionId);

await send(ws,'Emulation.setDeviceMetricsOverride',{width:W,height:844,deviceScaleFactor:1,mobile:true},sessionId);
await send(ws,'Emulation.setTouchEmulationEnabled',{enabled:true,maxTouchPoints:5},sessionId);
await send(ws,'Page.navigate',{url:BASE+'/custom_panel'},sessionId);
await sleep(2500);

// 选中第一个父面板 -> 让预览元素出现
const sel = await send(ws,'Runtime.evaluate',{
  expression: `(() => {
    const first = document.querySelector('#parentPanelList .parent-item');
    if (!first) return 'no-parent';
    first.click();
    return 'clicked';
  })()`, returnByValue: true }, sessionId);
console.log('选中父面板:', sel.result.value);
await sleep(1200);

// 取画布缩放比与第一个预览元素的位置
const info = await send(ws,'Runtime.evaluate',{
  expression: `(() => {
    const it = document.querySelector('.preview-item');
    if (!it) return { err: 'no-preview-item' };
    const rc = it.getBoundingClientRect();
    return {
      scale: window.__previewScale,
      cx: Math.round(rc.left + rc.width/2),
      cy: Math.round(rc.top + rc.height/2),
      left: it.style.left, top: it.style.top,
      id: it.id,
      childDataX: (() => {
        const p = document.querySelector('[data-id="' + selectedParentId + '"]');
        const cid = it.id.replace('preview-','');
        const c = p.childData.sensor.find(s => s.id === cid);
        return c ? c.x : null;
      })(),
    };
  })()`, returnByValue: true }, sessionId);
const before = info.result.value;
console.log('拖拽前:', JSON.stringify(before));
if (before.err) { console.log('无法继续'); proc.kill(); ws.close(); process.exit(1); }

// 用触摸事件拖动 60 屏幕像素
const startX = before.cx, startY = before.cy;
await send(ws,'Input.dispatchTouchEvent',{type:'touchStart',
  touchPoints:[{x:startX, y:startY, id:1}]},sessionId);
for (let i = 1; i <= 6; i++) {
  await send(ws,'Input.dispatchTouchEvent',{type:'touchMove',
    touchPoints:[{x:startX + i*10, y:startY + i*3, id:1}]},sessionId);
  await sleep(40);
}
await send(ws,'Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]},sessionId);
await sleep(600);

const after = (await send(ws,'Runtime.evaluate',{
  expression: `(() => {
    const it = document.querySelector('.preview-item');
    const p = document.querySelector('[data-id="' + selectedParentId + '"]');
    const cid = it.id.replace('preview-','');
    const c = p.childData.sensor.find(s => s.id === cid);
    return { left: it.style.left, top: it.style.top, childDataX: c ? c.x : null,
             childDataY: c ? c.y : null };
  })()`, returnByValue: true }, sessionId)).result.value;
console.log('拖拽后:', JSON.stringify(after));

const deltaX = after.childDataX - before.childDataX;
const screenMoved = 60;
const expectedCanvas = screenMoved / before.scale;
console.log(`\n屏幕位移 ${screenMoved}px, 缩放比 ${before.scale.toFixed(3)}`);
console.log(`画布坐标变化 ${deltaX.toFixed(2)}px（理论值 ${expectedCanvas.toFixed(2)}px）`);

const ok = !isNaN(deltaX) && deltaX > 0 && Math.abs(deltaX - expectedCanvas) < 3;
console.log(ok ? '\n✅ 触摸拖拽生效，且坐标按缩放比换算正确'
               : '\n❌ 触摸拖拽未生效或坐标换算不对');

await send(ws,'Browser.close').catch(()=>{});
proc.kill(); ws.close();
process.exitCode = ok ? 0 : 1;
