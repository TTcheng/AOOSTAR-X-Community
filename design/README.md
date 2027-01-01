# 副屏后台 Web UI 设计稿

> **状态：已实现（0.3.0）。** 本目录是设计阶段的产出，实际代码在
> `resources/static/{css/aox.css, js/aox.js, images/icons.svg}` 与
> `resources/static/web/*.html`。设计稿保留下来作为改动依据与后续迭代参考；
> 重新出图仍然可用下面的命令。

AOOSTAR-X-Community 后台管理界面的全新设计，设计阶段只出图；0.3.0 起已按此实现。
方向：**暗色硬件控制台** —— 石墨底、1px 细线卡片、单一青绿强调色，数值用等宽字。
彻底去掉了旧版的「带 LOGO 与描边框的背景图卡片」和 3px 荧光绿描边。

## 设计图

| 页面 | PC（1440 × 900） | 手机（390 × 844） |
|---|---|---|
| 登录 | [pc-login.png](shots/pc-login.png) | [m-login.png](shots/m-login.png) |
| 概览 | [pc-overview.png](shots/pc-overview.png) | [m-overview.png](shots/m-overview.png) |
| 面板库 | [pc-library.png](shots/pc-library.png) | [m-library.png](shots/m-library.png) |
| 面板编辑 | [pc-editor.png](shots/pc-editor.png) | [m-editor.png](shots/m-editor.png) |
| 设置 | [pc-settings.png](shots/pc-settings.png) | [m-settings.png](shots/m-settings.png) |

另有一张总表：[tokens.png](shots/tokens.png)（1440 × 3800）—— 颜色、字号、间距、圆角、58 个图标、
全部组件、PC 与手机的分工、取舍说明、需要补的后端接口。

## 与现有界面的关系

现有三页（登录 / 配置 / 自定义面板）在这里被重新组织为五个入口：

- **概览**：副屏当前画面、轮换进度、系统指标、常用开关。原「配置页」的开关项按含义归位，
  不再和下拉框硬凑成一行。
- **面板库**：原「自定义面板」编辑器里的父面板列表，独立成页，做成卡片网格，可排序、启用、导入导出。
- **面板编辑**：原编辑器的画布 + 元素列表 + 属性面板，PC 保留三栏，手机把属性收进底部抽屉。
- **设置**：其余低频项（电源模式、Home Assistant、账号安全、备份重置）。
- **登录**：去掉背景图卡片，PC 左品牌右表单，手机上品牌在上表单在下。

## 面板预览图是真的

`assets/panels/` 里的 11 张 960 × 376 画面由项目自己的 `src/aoostar/render.py` 渲染：
8 张系统面板直接取 `resources/Monitor3_linux.json` 的 `diy` 段，3 张自定义面板是为设计稿新写的示例数据
（`src/make_assets.py`）。所以设计稿里的预览就是副屏真实会显示的样子，不是示意图。

## 重新出图

```bash
python3 design/src/make_assets.py     # 重新生成面板素材（改了示例数据后才需要）
node design/src/build.mjs             # 片段 + 骨架 → design/pages/*.html
node design/src/shoot.mjs             # 全部页面 → design/shots/*.png（@2x）
node design/src/shoot.mjs pc-overview # 只出一张
SCALE=1 node design/src/shoot.mjs     # 出 1x 图
```

依赖：Python 3 + Pillow（项目已有）、Node 22+（用内置 WebSocket 直连 CDP，不需要 puppeteer）、
Playwright 缓存里的 Chromium（`~/.cache/ms-playwright/chromium-*/chrome-linux64/chrome`，可用 `CHROME` 环境变量指定别的）。

## 应用图标

图标不再只有位图：源文件是 `src/icon.svg`（完整版，≥48px）与 `src/icon-small.svg`
（简化版，≤32px，只留白屏，屏内不画细节）。改图标只改这两个 SVG，然后：

```bash
node design/src/render_icon.mjs design/shots \
  'icon~应用图标=design/src/icon.svg::design/src/icon-small.svg'   # 256 透明底母版 + 对比板
python3 design/src/make_icons.py                                     # 落正式文件
```

`make_icons.py` 的产物：`packaging/fnos/ICON.PNG`（64）、`ICON_256.PNG`、
`ui/images/icon_64.png`、`ui/images/icon_256.png`，以及
`resources/static/images/icon.ico`（16/24/32/48/64/72/80/96/128 共 9 档，32bpp，各档都是 PNG）。
64 与 256 两对文件始终逐字节相同。

方向：亮青绿底（`#4ceeb4 → #1fb47c`）+ 白屏，屏内一个环形进度 + 两条读数（第二条琥珀 `#ffb454` 点缀），
不用字母 X —— 旧版红底白 X 近乎复刻官方标，而商店介绍里已声明「非官方社区版」。
没有外圈描边：亮青绿块本身在飞牛桌面的深色背景上就是轮廓。

进度环的渐变**沿弧线**从起点（12 点）到头部（9 点）由浅到深（`#5ff0c0 → #129f8f`），头部最实，
第一条读数同向（左浅右深）。SVG 没有锥形渐变，实现方式是把 270° 弧切成 9 段、每段沿弦向线性渐变、
相邻两段在接缝处同色；圆头垫在弧段下面。要改渐变方向就改 `icon.svg` 里 ring1…ring9 的色值顺序。

历次草图留在 `design/sketches/`（已入 git），只留 24 个完整版 SVG，渲染图与小尺寸版都不存：命名按轮次
`d`（青绿底白屏）→ `e`（加色）→ `f`（换屏内图形）→ `g`（加渐变）→ `h`（沿弧线渐变）→ `i`（深墨 / 蓝）。
最终采用的是 **h1**（与 `packaging/fnos/ICON_256.PNG` 逐像素相同）。
`g1x` 是 G1 修正弧线后的参照版；暖色两轮（`j` `k`）试过后弃用，已删。
草图的小尺寸版原本每个变体都配了一份，但屏内图形怎么变小尺寸版都一样（24 个文件只有 9 种内容），
没有保留价值，已删；重看草图时小尺寸档统一借用 `src/icon-small.svg`：

```bash
node design/src/render_icon.mjs design/shots 'h1~h1=design/sketches/h1.svg::design/src/icon-small.svg'
```

当前图标的多尺寸对比板见 `design/shots/icon-board.png`。

## 目录

```text
design/
├── shots/      设计图（PNG，交付物）
├── pages/      可直接在浏览器打开的 HTML（由 build.mjs 生成，勿手改）
├── src/
│   ├── tokens.css          设计令牌：颜色 / 间距 / 圆角 / 字号 / 字体
│   ├── ui.css              组件样式
│   ├── icons.svg           58 个内联图标
│   ├── icon.svg            应用图标（完整版）
│   ├── icon-small.svg      应用图标（≤32px 简化版）
│   ├── pages/*.html        每页的内容片段（改设计改这里）
│   ├── build.mjs           把片段包进 PC / 手机骨架
│   ├── shoot.mjs           无头 Chromium 截图
│   ├── render_icon.mjs     SVG 图标 → 256 母版 + 多尺寸/多底色对比板
│   ├── make_icons.py       母版 → 各档 PNG 与 icon.ico
│   └── make_assets.py      用项目渲染器生成面板预览素材
└── assets/panels/          面板预览图 + boxes.json（元素包围盒）+ pics/（自定义面板贴图）
```
