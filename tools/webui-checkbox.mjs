#!/usr/bin/env node
/**
 * 验证复选框是否真的可以点击：
 * 用 CDP 真实派发鼠标事件点 label / 方块区域，看 input.checked 是否变化。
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

const BASE = process.env.BASE || 'http://127.0.0.1:15198';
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

// 登录
const r = await fetch(BASE+'/',{method:'POST',redirect:'manual',
  headers:{'Content-Type':'application/x-www-form-urlencoded'},
  body:new URLSearchParams({username:'admin',password:'123456'})});
const pair = (r.headers.get('set-cookie')||'').split(';')[0];
await send(ws,'Network.setCookie',{name:pair.slice(0,pair.indexOf('=')),value:pair.slice(pair.indexOf('=')+1),domain:new URL(BASE).hostname,path:'/'},sessionId);

await send(ws,'Emulation.setDeviceMetricsOverride',
  { width: W, height: 844, deviceScaleFactor: 1, mobile: true }, sessionId);
await send(ws,'Emulation.setTouchEmulationEnabled',{enabled:true,maxTouchPoints:5},sessionId);
await send(ws,'Page.navigate',{url:BASE+'/config'},sessionId);
await sleep(2200);

const before = (await send(ws,'Runtime.evaluate',{
  expression: `(() => {
    const out = {};
    for (const id of ['offDisplay','controlParams','controlDiskTemp','customPanel']) {
      const el = document.getElementById(id);
      if (!el) { out[id] = 'missing'; continue; }
      const lab = el.closest('label');
      const labRect = lab ? lab.getBoundingClientRect() : null;
      out[id] = {
        checked: el.checked,
        // 复选框是否能被命中测试到
        hit: (() => {
          const r = el.getBoundingClientRect();
          const at = document.elementFromPoint(r.left + r.width/2, r.top + r.height/2);
          return at ? at.tagName + '#' + (at.id||'') : null;
        })(),
        labelHit: labRect ? (() => {
          const at = document.elementFromPoint(labRect.left + 16, labRect.top + labRect.height/2);
          return at ? at.tagName + '#' + (at.id||'') + '.' + (at.className||'').toString().slice(0,30) : null;
        })() : null,
        labelRect: labRect ? {x: Math.round(labRect.left), y: Math.round(labRect.top), w: Math.round(labRect.width), h: Math.round(labRect.height)} : null,
      };
    }
    return out;
  })()`, returnByValue: true }, sessionId)).result.value;
console.log('点击前:', JSON.stringify(before, null, 2));

// 真实点击 label 左侧的方块区域
const pos = (await send(ws,'Runtime.evaluate',{
  expression: `(() => { const r = document.getElementById('customPanel').getBoundingClientRect();
    return {x: Math.round(r.left + r.width/2), y: Math.round(r.top + r.height/2)}; })()`,
  returnByValue: true }, sessionId)).result.value;
const target = before['offDisplay'];
if (target && pos) {
  const cx = pos.x;
  const cy = pos.y;
  console.log(`\n在 (${cx}, ${cy}) 派发鼠标点击`);
  for (const type of ['mousePressed','mouseReleased']) {
    await send(ws,'Input.dispatchMouseEvent',{
      type, x: cx, y: cy, button:'left', clickCount:1 }, sessionId);
  }
  await sleep(500);
  const after = (await send(ws,'Runtime.evaluate',{
    expression: `(() => {
      const el = document.getElementById('customPanel');
      // input 现在是 label 的兄弟（不再嵌套），按 for 找回 label
      const lab = document.querySelector('label[for="customPanel"]');
      const cs = lab ? getComputedStyle(lab, '::after') : {content:'none', width:'auto', backgroundColor:''};
      return {
        checked: el.checked,
        // 绿色小方块是 :checked + label::after 画的，检查它是否真的出现
        afterContent: cs.content,
        afterWidth: cs.width,
        afterBg: cs.backgroundColor,
      };
    })()`, returnByValue: true }, sessionId)).result.value;
  console.log('点击后:', JSON.stringify(after));
  console.log('   视觉: 选中方块 =', after.afterContent !== 'none' && after.afterWidth !== 'auto' ? '出现' : '未出现');
  console.log(after.checked !== before['customPanel'].checked ? '✅ 触摸可切换' : '❌ 触摸切换失败');
}

await send(ws,'Browser.close').catch(()=>{});
proc.kill(); ws.close();
