#!/usr/bin/env node
/**
 * 背景图边缘完整性检查
 * ------------------------------------------------------------
 * back.png 的 LOGO 与左右绿色边框都贴着图片边缘（LOGO 从 x=2.5% 起，
 * 竖框线在 x=4.3% / 95.5%）。如果卡片用 cover 之类会裁切的铺法，
 * 这些元素就会被切掉。
 *
 * 这里把卡片背景区截图下来，检查原图最左/最右侧的内容是否在
 * 页面渲染结果里依然存在（按列统计绿色像素）。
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

// 用 canvas 把卡片背景区（去掉内部表单）渲染出来，逐列找绿色像素
const expr = `(async () => {
  const card = document.querySelector('.login-card, .config-card');
  if (!card) return { err: 'no-card' };

  const url = getComputedStyle(card).backgroundImage.match(/url\\("?([^")]+)"?\\)/)?.[1];
  if (!url) return { err: 'no-bg' };

  const img = await new Promise((res, rej) => {
    const i = new Image();
    i.onload = () => res(i);
    i.onerror = rej;
    i.src = url;
  });

  // 只看顶部 30%：LOGO 与顶部框线都在这一带，避开中间的表单控件
  const bandH = Math.floor(img.height * 0.30);
  const c = document.createElement('canvas');
  c.width = img.width; c.height = bandH;
  const ctx = c.getContext('2d');
  ctx.drawImage(img, 0, 0, img.width, bandH, 0, 0, img.width, bandH);
  const d = ctx.getImageData(0, 0, img.width, bandH).data;

  // 绿色像素：g 明显高于 r、b
  const isGreen = (r, g, b) => g > 90 && g > r + 40 && g > b + 40;
  const colGreen = new Array(img.width).fill(0);
  const rowGreen = new Array(bandH).fill(0);
  for (let y = 0; y < bandH; y++) {
    for (let x = 0; x < img.width; x++) {
      const o = (y * img.width + x) * 4;
      if (isGreen(d[o], d[o+1], d[o+2])) { colGreen[x]++; rowGreen[y]++; }
    }
  }
  const firstGreenCol = colGreen.findIndex(v => v > 0);
  const lastGreenCol = colGreen.length - 1 - [...colGreen].reverse().findIndex(v => v > 0);
  const firstGreenRow = rowGreen.findIndex(v => v > 0);
  const lastGreenRow = rowGreen.length - 1 - [...rowGreen].reverse().findIndex(v => v > 0);

  const cs = getComputedStyle(card);
  const rc = card.getBoundingClientRect();
  return {
    imgW: img.width, imgH: img.height, bandH,
    // 原图里绿色内容的水平范围（占比）
    greenLeftPct:  +(firstGreenCol / img.width * 100).toFixed(1),
    greenRightPct: +((lastGreenCol + 1) / img.width * 100).toFixed(1),
    greenTopPct:   +(firstGreenRow / bandH * 100).toFixed(1),
    greenBottomPct:+((lastGreenRow + 1) / bandH * 100).toFixed(1),
    bgSize: cs.backgroundSize,
    cardW: Math.round(rc.width), cardH: Math.round(rc.height),
  };
})()`;

const out = await send(ws,'Runtime.evaluate',
  { expression: expr, returnByValue: true, awaitPromise: true }, sessionId);
console.log(JSON.stringify(out.result.value, null, 2));

await send(ws,'Browser.close').catch(()=>{});
proc.kill(); ws.close();
