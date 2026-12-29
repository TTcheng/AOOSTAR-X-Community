// 设计稿外壳：把每页的片段包进 PC / 手机两套页面骨架，并内联图标雪碧。
// 用法：node design/src/build.mjs
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, '..');
const SRC = path.join(ROOT, 'src');
const FRAG = path.join(SRC, 'pages');
const OUT = path.join(ROOT, 'pages');

const read = (p) => fs.readFileSync(p, 'utf8');
const tokens = read(path.join(SRC, 'tokens.css'));
const ui = read(path.join(SRC, 'ui.css'));
const icons = read(path.join(SRC, 'icons.svg'));

const NAV = [
  { id: 'overview', name: '概览', icon: 'i-home' },
  { id: 'library', name: '面板库', icon: 'i-grid' },
  { id: 'editor', name: '面板编辑', icon: 'i-layers' },
  { id: 'settings', name: '设置', icon: 'i-sliders' },
];
const ic = (id, cls = '') => `<svg class="ic ${cls}"><use href="#${id}"/></svg>`;

function head(title, w, h) {
  return `<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${title}</title>
<style>
${tokens}
${ui}
html,body{width:${w}px;height:${h}px;overflow:hidden}
</style>
</head>
<body>
${icons}
`;
}

/** PC 骨架：左侧导航 + 右侧主区。frag 是 .main 里的全部内容。 */
function pcPage({ title, active, frag, w = 1440, h = 900, cls = '' }) {
  const nav = NAV.map((n) => `<a class="${n.id === active ? 'on' : ''}">${ic(n.icon)}<span>${n.name}</span></a>`).join('\n      ');
  return `${head(title, w, h)}<div class="shell ${cls}">
  <aside class="side">
    <div class="brand">
      <div class="logo">X</div>
      <div class="nm">副屏控制台<small>AOOSTAR-X-Community 0.2.4</small></div>
    </div>
    <nav class="nav">
      ${nav}
    </nav>
    <div class="foot">
      <div class="who">admin<small>已登录 · 30 分钟后自动退出</small></div>
      ${ic('i-logout')}
    </div>
  </aside>
  <main class="main">
${frag}
  </main>
</div>
</body>
</html>
`;
}

/** 手机骨架：顶栏 + 内容 + 底部标签栏。frag 是 .m-shell 里除标签栏以外的内容。 */
function mPage({ title, active, frag, w = 390, h = 844, tab = true }) {
  const tabs = NAV.map((n) => `<a class="${n.id === active ? 'on' : ''}">${ic(n.icon)}<span>${n.name}</span></a>`).join('\n    ');
  return `${head(title, w, h)}<div class="m-shell">
${frag}
${tab ? `  <nav class="m-tab">\n    ${tabs}\n  </nav>` : ''}
</div>
</body>
</html>
`;
}

const PAGES = [
  { out: 'pc-login.html', kind: 'raw', title: '登录 · PC', frag: 'pc-login.html', w: 1440, h: 900 },
  { out: 'pc-overview.html', kind: 'pc', title: '概览 · PC', frag: 'pc-overview.html', active: 'overview' },
  { out: 'pc-library.html', kind: 'pc', title: '面板库 · PC', frag: 'pc-library.html', active: 'library' },
  { out: 'pc-editor.html', kind: 'pc', title: '面板编辑 · PC', frag: 'pc-editor.html', active: 'editor' },
  { out: 'pc-settings.html', kind: 'pc', title: '设置 · PC', frag: 'pc-settings.html', active: 'settings' },
  { out: 'm-login.html', kind: 'm', title: '登录 · 手机', frag: 'm-login.html', active: '', tab: false },
  { out: 'm-overview.html', kind: 'm', title: '概览 · 手机', frag: 'm-overview.html', active: 'overview' },
  { out: 'm-library.html', kind: 'm', title: '面板库 · 手机', frag: 'm-library.html', active: 'library' },
  { out: 'm-editor.html', kind: 'm', title: '面板编辑 · 手机', frag: 'm-editor.html', active: 'editor', tab: false },
  { out: 'm-settings.html', kind: 'm', title: '设置 · 手机', frag: 'm-settings.html', active: 'settings' },
  { out: 'tokens.html', kind: 'raw', title: '设计令牌与组件总表', frag: 'tokens.html', w: 1440, h: 3800 },
];

fs.mkdirSync(OUT, { recursive: true });
for (const p of PAGES) {
  const frag = read(path.join(FRAG, p.frag));
  let html;
  if (p.kind === 'pc') html = pcPage({ ...p, frag });
  else if (p.kind === 'm') html = mPage({ ...p, frag });
  else html = `${head(p.title, p.w, p.h)}${frag}\n</body>\n</html>\n`;
  fs.writeFileSync(path.join(OUT, p.out), html);
  console.log('已生成', path.join('design/pages', p.out));
}
