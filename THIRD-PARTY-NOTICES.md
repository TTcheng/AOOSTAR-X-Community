# 第三方组件与素材声明

本工程（AOOSTAR-X-Community）的**源代码**以 [MIT](LICENSE) 许可发布。

> **注意：MIT 只覆盖本工程自行编写的代码**（`src/`、`tools/`、`packaging/` 下的脚本、
> 构建配置与文档）。仓库中的第三方组件与来自官方安装包的素材**不适用 MIT**，
> 版权与许可见下文。分发本工程时请连同本文件一起分发。

---

## 一、来自官方 AOOSTAR-X 安装包的素材

下列文件从官方 **AOOSTAR-X 1.3.6** 安装包中提取，版权归**天钡（AOOSTAR）/ 原作者**所有。
本工程仅以「与官方硬件和固件保持兼容」为目的收录与引用，**未获官方授权，也未声明任何所有权**。

| 路径 | 内容 | 说明 |
|---|---|---|
| `resources/sys_img/` | 副屏默认主题图（HDD / 温度进度条等） | 官方包内位图，逐字节一致 |
| `resources/Monitor3_linux.json`、`resources/Monitor3_win.json` | 面板布局默认配置 | 官方包内默认值 |
| `resources/static/web/*.html` 的文案与结构 | 后台管理界面三语文案、页面骨架 | 业务逻辑已重写，文案与结构还原 |
| `resources/static/images/` | 图标与背景图 | 官方包内素材 |
| `packaging/fnos/ui/images/`、`packaging/fnos/ICON*.PNG` | 飞牛插件图标 | 官方包内素材 |
| `packaging/fnos/wizard/` | 安装向导文案 | 官方包内文案 |
| `spec/strings.txt` | 官方程序内的字符串表（逆向证据） | 仅用于验证还原度 |
| `spec/reference_*.json` | 官方程序的渲染/数据基准（逆向证据） | 仅用于验证还原度 |

> 如果你是权利人，认为某项素材不应被收录，请开 issue 说明具体路径，
> 我们会在确认后立即移除或改为「构建时由用户自备」。

## 二、前端库

### Bootstrap 5.3.5
* 路径：`resources/static/css/bootstrap*.css`、`resources/static/js/bootstrap.bundle.min.js`
* 许可：MIT — https://github.com/twbs/bootstrap/blob/main/LICENSE
* 版权：Copyright 2011-2025 The Bootstrap Authors

## 三、字体

### Noto Sans CJK SC Bold
* 路径：`resources/fonts/NotoSansCJK-Bold.ttc`
* 许可：SIL Open Font License 1.1 — 全文见 `resources/fonts/LICENSE-NotoSansCJK.txt`
* 版权：Copyright 2014-2021 Adobe (http://www.adobe.com/), with Reserved Font Name 'Source'

### DejaVu Sans / DejaVu Sans Bold
* 路径：`resources/fonts/DejaVuSans.ttf`、`resources/fonts/DejaVuSans-Bold.ttf`
* 许可：Bitstream Vera Fonts Copyright / Public Domain — 全文见 `resources/fonts/LICENSE-DejaVu.txt`
* 版权：Copyright (c) 2003 by Bitstream, Inc.

### 关于官方包内的 HarmonyOS Sans
官方安装包内嵌约 119 MB 的 HarmonyOS Sans SC 字体，但该字体**没有允许再分发的授权**，
因此本工程**不收录**，改用上面的 Noto Sans CJK SC Bold + DejaVu 兜底。

## 四、运行时依赖（不随仓库分发）

通过 `pip install` / `requirements.txt` 安装，遵循各自的许可：

| 依赖 | 许可 | 用途 |
|---|---|---|
| [Pillow](https://python-pillow.org/) | HPND / PIL License | 画面渲染（必需） |
| [Flask](https://flask.palletsprojects.com/) | BSD-3-Clause | 后台 Web（可选，缺省用内置 miniweb） |
| [psutil](https://github.com/giampaolo/psutil) | BSD-3-Clause | 指标采集（可选，缺省读 /proc） |
| [pyserial](https://github.com/pyserial/pyserial) | BSD-3-Clause | 串口（可选，缺省用内置 serialio） |

## 五、商标

「AOOSTAR」「天钡」「WTR MAX」「GEM12」「fnOS」「飞牛」等名称与标识是其各自权利人的商标。
本工程是**非官方**的社区项目，与天钡官方无隶属关系，也不代表官方立场；
名称仅用于说明本工程所兼容的硬件与系统。
