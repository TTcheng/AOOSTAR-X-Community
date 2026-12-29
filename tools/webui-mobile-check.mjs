#!/usr/bin/env node
/**
 * 移动端布局检查工具：用 CDP 驱动系统里的 Chrome for Testing，
 * 在多个视口宽度下打开页面、截图，并测量横向溢出与控件是否重叠。
 *
 *   node tools/webui-mobile-check.mjs --base http://127.0.0.1:15199 --out /tmp/shots
 *
 * 只依赖 Node 24 内置的 fetch / WebSocket，不额外装包。
 */
import { spawn } from 'node:child_process';
import fs from 'node:fs';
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

const args = Object.fromEntries(
  process.argv.slice(2).reduce((acc, a, i, arr) => {
    if (a.startsWith('--')) acc.push([a.slice(2), arr[i + 1]]);
    return acc;
  }, []),
);
const BASE = args.base || 'http://127.0.0.1:15199';
const OUT = args.out || '/tmp/webui-shots';
const ONLY = args.only ? args.only.split(',') : null;
const USER = args.user || 'admin';
const PASS = args.pass || '123456';

const VIEWPORTS = [
  { name: 'mobile-375', width: 375, height: 812, mobile: true },
  { name: 'mobile-414', width: 414, height: 896, mobile: true },
  { name: 'tablet-768', width: 768, height: 1024, mobile: true },
  { name: 'desktop-1440', width: 1440, height: 900, mobile: false },
];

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
  return new Promise((resolve, reject) => {
    pending.set(id, { resolve, reject });
    ws.send(JSON.stringify(payload));
  });
}

async function connect(url) {
  const ws = new WebSocket(url);
  await new Promise((res, rej) => {
    ws.onopen = res;
    ws.onerror = (e) => rej(new Error('ws error: ' + e?.message));
  });
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.id && pending.has(msg.id)) {
      const { resolve, reject } = pending.get(msg.id);
      pending.delete(msg.id);
      if (msg.error) reject(new Error(JSON.stringify(msg.error)));
      else resolve(msg.result);
    }
  };
  return ws;
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function startChrome() {
  const userDir = fs.mkdtempSync(path.join(os.tmpdir(), 'cdp-prof-'));
  const proc = spawn(
    CHROME,
    [
      '--headless=new',
      '--remote-debugging-port=0',
      `--user-data-dir=${userDir}`,
      '--no-first-run',
      '--no-default-browser-check',
      '--disable-gpu',
      '--hide-scrollbars',
      '--force-device-scale-factor=1',
      'about:blank',
    ],
    { stdio: ['ignore', 'pipe', 'pipe'] },
  );
  return new Promise((resolve, reject) => {
    let buf = '';
    const onData = (d) => {
      buf += d.toString();
      const m = buf.match(/DevTools listening on ws:\/\/[^\s]+/);
      if (m) resolve({ proc, wsUrl: m[0].replace('DevTools listening on ', '') });
    };
    proc.stderr.on('data', onData);
    proc.stdout.on('data', onData);
    proc.on('error', reject);
    setTimeout(() => reject(new Error('chrome 启动超时')), 20000);
  });
}

/** 在页面里跑，返回布局诊断结果 */
const PROBE = `(() => {
  const vw = window.innerWidth;
  const docW = document.documentElement.scrollWidth;
  const bodyW = document.body.scrollWidth;

  // 横向溢出：找出右边界超出视口的元素（排除本身就是滚动容器的）
  const overflow = [];
  for (const el of document.querySelectorAll('body *')) {
    const rc = el.getBoundingClientRect();
    if (rc.width === 0 || rc.height === 0) continue;
    if (rc.right <= vw + 1) continue;
    const st = getComputedStyle(el);
    // 越过视口且祖先里没有 overflow-x 滚动容器的，才算真溢出
    let p = el.parentElement, clipped = false;
    while (p && p !== document.body) {
      const ps = getComputedStyle(p);
      if (ps.overflowX === 'auto' || ps.overflowX === 'scroll' || ps.overflowX === 'hidden') { clipped = true; break; }
      p = p.parentElement;
    }
    if (clipped) continue;
    overflow.push({
      tag: el.tagName.toLowerCase(),
      cls: (el.className || '').toString().slice(0, 60),
      id: el.id || '',
      right: Math.round(rc.right),
      width: Math.round(rc.width),
    });
  }

  // 手指可点性：交互控件小于 40px 的挑出来
  const small = [];
  for (const el of document.querySelectorAll('button, a.btn, input:not([type=hidden]), select, .list-group-item')) {
    const rc = el.getBoundingClientRect();
    if (rc.width === 0 || rc.height === 0) continue;
    if (rc.height < 36) small.push({
      tag: el.tagName.toLowerCase(), id: el.id || '',
      cls: (el.className||'').toString().slice(0,40),
      h: Math.round(rc.height),
    });
  }

  // iOS 会在输入框字号 < 16px 时自动放大，这里统一报出来
  const smallFont = [];
  for (const el of document.querySelectorAll('input:not([type=hidden]):not([type=checkbox]):not([type=color]), select, textarea')) {
    // 隐藏控件（比如用于触发文件选择的 input[type=file]）永远不会被聚焦，
    // 报出来只是噪声
    const rc = el.getBoundingClientRect();
    if (rc.width === 0 || rc.height === 0) continue;
    const fs = parseFloat(getComputedStyle(el).fontSize);
    if (fs < 16) smallFont.push({ id: el.id || '', fs: fs });
  }

  return {
    vw,
    scrollW: Math.max(docW, bodyW),
    hOverflow: Math.max(docW, bodyW) - vw,
    overflow: overflow.slice(0, 8),
    smallTargets: small.slice(0, 8),
    smallTargetCount: small.length,
    smallFont: smallFont.slice(0, 6),
    smallFontCount: smallFont.length,
  };
})()`;

async function main() {
  fs.mkdirSync(OUT, { recursive: true });
  const { proc, wsUrl } = await startChrome();
  const ws = await connect(wsUrl);

  const targets = (await send(ws, 'Target.getTargets')).targetInfos;
  const page = targets.find((t) => t.type === 'page');
  const { sessionId } = await send(ws, 'Target.attachToTarget', {
    targetId: page.targetId,
    flatten: true,
  });

  await send(ws, 'Page.enable', {}, sessionId);
  await send(ws, 'Runtime.enable', {}, sessionId);

  const results = [];
  let loggedIn = false;
  for (const vp of VIEWPORTS) {
    if (ONLY && !ONLY.includes(vp.name)) continue;
    await send(ws, 'Emulation.setDeviceMetricsOverride', {
      width: vp.width,
      height: vp.height,
      deviceScaleFactor: 1,
      mobile: vp.mobile,
    }, sessionId);
    if (vp.mobile) {
      await send(ws, 'Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 5 }, sessionId);
    } else {
      await send(ws, 'Emulation.setTouchEmulationEnabled', { enabled: false }, sessionId);
    }

    for (const pagePath of ['/', '/config', '/custom_panel']) {
      const url = BASE + pagePath;
      // 先登录一次，否则 /config 与 /custom_panel 会 302 回登录页，
      // 三个页面测出来一模一样，等于什么都没测。
      // 这里直接灌 Cookie：页面里 form.submit() 与后续 navigate 抢时序，
      // 经常在会话建立前就被下一次跳转打断。
      if (!loggedIn) {
        const res = await fetch(BASE + '/', {
          method: 'POST',
          headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
          body: new URLSearchParams({ username: USER, password: PASS }),
          redirect: 'manual',
        });
        const raw = res.headers.get('set-cookie') || '';
        const pair = raw.split(';')[0];
        const eq = pair.indexOf('=');
        if (eq < 0) throw new Error('登录失败，没拿到 Set-Cookie');
        await send(ws, 'Network.enable', {}, sessionId);
        await send(ws, 'Network.setCookie', {
          name: pair.slice(0, eq),
          value: pair.slice(eq + 1),
          domain: new URL(BASE).hostname,
          path: '/',
        }, sessionId);
        loggedIn = true;
      }
      await send(ws, 'Page.navigate', { url }, sessionId);
      await sleep(1200);

      const pathname = await send(ws, 'Runtime.evaluate', {
        expression: 'location.pathname', returnByValue: true,
      }, sessionId);
      const landed = pathname.result.value;
      if (pagePath !== '/' && landed === '/') {
        throw new Error(`未登录：访问 ${pagePath} 被重定向回登录页`);
      }

      const probe = await send(ws, 'Runtime.evaluate', {
        expression: PROBE,
        returnByValue: true,
        awaitPromise: false,
      }, sessionId);

      const shot = await send(ws, 'Page.captureScreenshot', {
        format: 'png',
        captureBeyondViewport: false,
      }, sessionId);

      const safe = pagePath === '/' ? 'login' : pagePath.replace(/\//g, '');
      const file = path.join(OUT, `${vp.name}-${safe}.png`);
      fs.writeFileSync(file, Buffer.from(shot.data, 'base64'));
      const r = { viewport: vp.name, path: pagePath, file, ...probe.result.value };
      results.push(r);
      console.log(
        `${vp.name.padEnd(13)} ${pagePath.padEnd(14)} ` +
        `横向溢出=${String(r.hOverflow).padStart(4)}px  ` +
        `溢出元素=${r.overflow.length}  ` +
        `小触控=${r.smallTargetCount}  ` +
        `小字号输入=${r.smallFontCount}`,
      );
    }
  }

  fs.writeFileSync(path.join(OUT, 'report.json'), JSON.stringify(results, null, 2));
  await send(ws, 'Browser.close').catch(() => {});
  proc.kill();
  ws.close();

  const bad = results.filter((r) => r.hOverflow > 1 || r.overflow.length > 0);
  console.log(`\n报告: ${path.join(OUT, 'report.json')}`);
  if (bad.length) {
    console.log(`\n有横向溢出的页面 ${bad.length} 个：`);
    for (const b of bad) {
      console.log(`  ${b.viewport} ${b.path}  溢出 ${b.hOverflow}px`);
      for (const o of b.overflow.slice(0, 3)) {
        console.log(`      <${o.tag} id="${o.id}" class="${o.cls}"> 右边到 ${o.right}px`);
      }
    }
    process.exitCode = 2;
  } else {
    console.log('\n所有视口均无横向溢出');
  }
}

main().catch((e) => {
  console.error('检查失败:', e);
  process.exitCode = 1;
});
