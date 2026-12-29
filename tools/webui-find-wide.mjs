#!/usr/bin/env node
/** 找出把布局撑宽的元凶：按 scrollWidth 超过视口的元素逐个列出。 */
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

const r = await fetch(BASE+'/',{method:'POST',redirect:'manual',
  headers:{'Content-Type':'application/x-www-form-urlencoded'},
  body:new URLSearchParams({username:'admin',password:'123456'})});
const pair = (r.headers.get('set-cookie')||'').split(';')[0];
await send(ws,'Network.setCookie',{name:pair.slice(0,pair.indexOf('=')),value:pair.slice(pair.indexOf('=')+1),domain:new URL(BASE).hostname,path:'/'},sessionId);

await send(ws,'Emulation.setDeviceMetricsOverride',{width:W,height:812,deviceScaleFactor:1,mobile:false},sessionId);
await send(ws,'Page.navigate',{url:BASE+PAGE},sessionId);
await sleep(2500);

const expr = `(() => {
  const vw = window.innerWidth;
  const rows = [];
  const walk = (el, depth) => {
    if (depth > 14) return;
    const sw = el.scrollWidth, ow = el.offsetWidth;
    const cs = getComputedStyle(el);
    // 自身内容比自身盒子宽，且没有内部滚动，才可能是撑宽源头
    if (sw > ow + 1 && cs.overflowX === 'visible') {
      rows.push({
        tag: el.tagName.toLowerCase(),
        id: el.id || '',
        cls: (el.className||'').toString().slice(0,50),
        offsetW: ow, scrollW: sw,
        width: cs.width, minWidth: cs.minWidth, maxWidth: cs.maxWidth,
        flex: cs.flex, display: cs.display,
        depth,
      });
    }
    for (const c of el.children) walk(c, depth + 1);
  };
  walk(document.body, 0);
  return { vw, docW: document.documentElement.scrollWidth, rows: rows.slice(0, 25) };
})()`;

const out = await send(ws,'Runtime.evaluate',{expression:expr,returnByValue:true},sessionId);
const v = out.result.value;
console.log('视口', v.vw, '文档宽', v.docW, '溢出', v.docW - v.vw);
console.log('--- 内容比自己宽的可见溢出元素 ---');
for (const r of v.rows) {
  console.log(`  <${r.tag}${r.id?' #'+r.id:''}${r.cls?' .'+r.cls.replace(/ /g,'.'):''}>`);
  console.log(`      offsetW=${r.offsetW} scrollW=${r.scrollW} width=${r.width} minW=${r.minWidth} flex=${r.flex} depth=${r.depth}`);
}
await send(ws,'Browser.close').catch(()=>{});
proc.kill(); ws.close();
