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

## 目录

```text
design/
├── shots/      设计图（PNG，交付物）
├── pages/      可直接在浏览器打开的 HTML（由 build.mjs 生成，勿手改）
├── src/
│   ├── tokens.css          设计令牌：颜色 / 间距 / 圆角 / 字号 / 字体
│   ├── ui.css              组件样式
│   ├── icons.svg           58 个内联图标
│   ├── pages/*.html        每页的内容片段（改设计改这里）
│   ├── build.mjs           把片段包进 PC / 手机骨架
│   ├── shoot.mjs           无头 Chromium 截图
│   └── make_assets.py      用项目渲染器生成面板预览素材
└── assets/panels/          面板预览图 + boxes.json（元素包围盒）+ pics/（自定义面板贴图）
```
