# AOOSTAR-X-Community

[![CI](https://github.com/TTcheng/AOOSTAR-X-Community/actions/workflows/ci.yml/badge.svg)](https://github.com/TTcheng/AOOSTAR-X-Community/actions/workflows/ci.yml)
[![CodeQL](https://github.com/TTcheng/AOOSTAR-X-Community/actions/workflows/codeql.yml/badge.svg)](https://github.com/TTcheng/AOOSTAR-X-Community/actions/workflows/codeql.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.9%2B-blue.svg)](pyproject.toml)
![Platform](https://img.shields.io/badge/platform-fnOS%20%7C%20Linux-lightgrey)

天钡 **WTR MAX / GEM12** 副屏控制程序（社区重建版，v**0.3.4**）。

<p align="center">
  <img src="packaging/fnos/store/screenshots/desktop/01-overview.png" alt="后台概览" />
</p>

> 下面是真实运行界面。更多截图（桌面 / 手机各三张）见下方
> [后台界面](#后台界面) 一节。

> **非官方包。** 本工程基于官方 AOOSTAR-X 1.3.6 安装包的只读逆向分析重建：
> 协议、资源、文案与路由表逐项还原，业务逻辑等价重写，并补齐构建、打包与验证能力。
> 未获官方授权与签名。为与官方版并存，应用标识与默认端口已与官方区分。
>
> 与天钡官方**没有任何隶属关系**，官方不提供本工程的支持；
> 「AOOSTAR」等名称仅用于说明所兼容的硬件。授权细则见
> [`LICENSE`](LICENSE)（代码，MIT）与 [`THIRD-PARTY-NOTICES.md`](THIRD-PARTY-NOTICES.md)（素材）。

协议与画面格式与官方 1.3.6 兼容，细节见 [`spec/PROTOCOL.md`](spec/PROTOCOL.md)。
版本号以仓库根 [`VERSION`](VERSION) 为唯一来源，`make verify` 会断言包内
`__version__` 与它一致；`pyproject.toml` 的 `version` 与 `src/aoostar/__init__.py`
的 `__version__` 都需手工同步（改完跑 `make verify` 确认）。

---

## 项目状态

| | |
|---|---|
| 维护状态 | 业余维护，**Beta**——行为已被真机验证，但 API 与内部结构仍可能调整 |
| 已验证硬件 | WTR MAX（fnOS）、GEM12 |
| 已验证系统 | fnOS（插件 / systemd）、Debian 系 Linux |
| 测试方式 | `make verify`（145 项断言，不需要硬件；Flask / 内置 miniweb 两套后端各跑一遍）+ `make check`（112 项包结构，无 `vendor/` 时 108）+ `make check-render`（逐字节比对） |
| 发布节奏 | 功能攒够 + 真机验证过才发版，没有固定周期 |
| 接受 PR | 是（先读 [`CONTRIBUTING.md`](CONTRIBUTING.md)） |

> 没有副屏也能参与：渲染、Web 后台、i18n、打包与文档都**不需要真机**，
> `python3 src/main.py --render` 会把画面直接出成 PNG。

---

## 与官方版的差异

| 项 | 官方 1.3.6 | 社区版 0.3.4 |
|---|---|---|
| 应用名 | `AOOSTAR-X` | `AOOSTAR-X-Community` |
| 后台端口 | 5123 | **5124**（Linux 包）；飞牛插件**不占端口**，走统一网关 |
| 安装目录 | `/var/apps/AOOSTAR-X/` | `/var/apps/AOOSTAR-X-Community/` |
| 负载目录 | `/usr/local/apps/@appcenter/AOOSTAR-X/` | `/usr/local/apps/@appcenter/AOOSTAR-X-Community/` |
| systemd 服务 | `aoostar-x.service` | `aoostar-x-community.service` |
| 配置目录 | `/etc/aoostar-x/`、`~/.config/AOOSTAR-X/` | `/etc/aoostar-x-community/`、`~/.config/AOOSTAR-X-Community/` |
| 源码形态 | PyInstaller onefile（182.8 MB ≈ 174 MiB） | 模块化 Python 源码 + 启动脚本（26.0 MB ≈ 24.8 MiB） |
| 运行时 | 内嵌 CPython 3.13 + 三方库 | 系统 Python 3.9+，缺失依赖自动走内置兜底 |
| 字体 | 内嵌 31 个字体文件（含 HarmonyOS Sans SC 六个字重，合计 119 MB） | Noto Sans CJK SC Bold + DejaVu 兜底；官方那套字体未获再分发授权，故不收录 |

两个版本可在同一台 fnOS 上同时安装，互不抢端口、互不覆盖配置。
飞牛插件经**飞牛统一网关**访问（`/app/AOOSTAR-X-Community/`），不监听任何 TCP 端口；
Linux 包仍在 5124 监听，需要改端口时设 `AOOSTAR_WEB_PORT`。配置目录用 `CONFIG_PATH` 指定。

配置目录随部署方式不同：**Linux 包 / systemd** 用 `/etc/aoostar-x-community/`，
**fnOS 插件**用 `/usr/local/apps/@appconf/AOOSTAR-X-Community/`（由 `cmd/main` 传入）。

## 它控制什么

副屏是 USB CDC-ACM 串口设备（VID `0x0416` / PID `0x90A1`，1500000 baud 8N1），
画面固定 **960×376**、RGB565 小端，按 **47 字节/块** 共 **15 360 块**下发。
后台管理界面提供 22 条 Web 路由与三语文案：飞牛插件由统一网关代理（应用目录下的 Unix Socket），Linux 包监听 **5124** 端口。

## 后台界面

五个入口，PC 与手机共用同一套模板（`<=860px` 自动折叠为顶栏 + 底部标签栏）：

| 入口 | 做什么 |
|---|---|
| **概览** `/overview` | 副屏当前画面（每 5 秒刷新）、轮换进度、CPU/内存/网速、常用开关、主题一键切换 |
| **面板库** `/library` | 卡片网格管理全部面板：加入轮换、排序、启用、复制、删除、导入导出 |
| **面板编辑** `/custom_panel` | 960×376 画布拖拽，三栏（元素 / 画布 / 属性），手机上画布排到最前 |
| **设置** `/config` | 屏幕与轮换、数据采集、电源模式、账号安全、备份与重置、关于 |
| **登录** `/` | 左品牌区 + 右表单，不再用背景图卡片；**经飞牛网关打开时自动跳过** |

### 桌面端

**概览** —— 实时同步副屏画面，轮换进度与系统指标一处尽收眼底：

![桌面 · 概览](packaging/fnos/store/screenshots/desktop/01-overview.png)

**面板库** —— 卡片式管理，拖动排序、一键启用、复制、导入导出：

![桌面 · 面板库](packaging/fnos/store/screenshots/desktop/02-library.png)

**设置** —— 电源模式、账号安全、备份与重置集中在一处：

![桌面 · 设置](packaging/fnos/store/screenshots/desktop/03-settings.png)

### 手机端

同一套模板在窄屏下收起为顶栏 + 底部标签栏，触控目标 ≥44×44，
输入框字号 ≥16px（iOS 聚焦不放大）：

<p align="center">
  <img src="packaging/fnos/store/screenshots/mobile/01-overview.png" width="250" alt="手机 · 概览" />
  <img src="packaging/fnos/store/screenshots/mobile/02-library.png" width="250" alt="手机 · 面板库" />
  <img src="packaging/fnos/store/screenshots/mobile/03-settings.png" width="250" alt="手机 · 设置" />
</p>

### 副屏画面

副屏是 960×376 的 RGB565 屏幕。下面这张由 `python3 src/main.py --render` 离线渲染，
与真机推帧内容一致（`make check-render` 会逐字节比对包内渲染与此图）：

<p align="center">
  <img src="evidence/rendered_panel.png" width="640" alt="副屏画面样张" />
</p>

从飞牛桌面进入（`/app/AOOSTAR-X-Community/`）时**免登录**：网关已校验 NAS 登录态并
注入 `X-Trim-*` 身份头，后台按这个身份直接放行。Linux 包直连 `5124` 端口仍是
「本应用账号 + 密码」登录，那里伪造同名头不会生效。细节见下方「免登录」一节。

界面样式集中在 `resources/static/css/aox.css`（设计令牌 + 组件），图标是 58 个
内联 SVG（`resources/static/images/icons.svg`），没有外部 CDN 依赖。

状态接口：`GET /api/status`（连接状态 / 轮换位次 / 指标）、`GET /api/panel.png`
（实时渲染的当前画面）。原有 12 条路由一条没删。

设计稿（含取舍说明与令牌总表）在 [`design/`](design/README.md)。

## 目录结构

```text
.
├── Makefile / build.sh     构建入口（见下方「构建」）
├── VERSION                 版本号
├── src/
│   ├── main.py             服务入口（支持 --version / --render 离线自检）
│   ├── verify.py           实现验证
│   └── aoostar/            protocol / config / sensors / render / web / miniweb /
│                           serialio / app / i18n 等模块
├── resources/              模板 / 主题图 / 默认配置（主题图与默认配置与官方包
│                           逐字节一致；模板与样式表为 0.3.0 重写（0.3.2 为副屏显示修复，0.3.3 为网关前缀修复）；
│                           字体已替换为 Noto Sans CJK SC Bold + DejaVu）
├── packaging/              Linux 启动脚本与 fnOS 插件素材
├── tools/                  构建与校验脚本、逆向工具
├── spec/                   逆向证据（协议、路由、文案、渲染基准）
├── evidence/               渲染样张
└── dist/                   构建产物（不入库）
```

Python import 包名仍为 `aoostar`（`spec/` 中的逆向证据按此路径引用）。
发行名与命令行入口为 `aoostar-x-community`。注意：`pip install` 只装代码，
`resources/` 不在 wheel 内，需自行提供并设 `AOOSTAR_RESOURCES`；
日常使用请走 Linux 包或 fpk。

## 依赖

| 依赖 | 必需 | 缺失时的行为 |
|---|---|---|
| Pillow | 是 | 画面渲染依赖它 |
| Flask | 否 | 自动改用内置 `miniweb`（stdlib 实现） |
| psutil | 否 | 自动改用 `/proc` |
| pyserial | 否 | 自动改用内置 `serialio`（termios2 BOTHER） |

**NAS 上无需 pip、无需外网即可运行。** 装了可选依赖会自动优先使用。
字体使用 Noto Sans CJK SC Bold（SIL OFL 1.1）+ DejaVu 兜底。

在本机跑 `make verify` / `--render` / `make check-render` 之前先装一次依赖
（NAS 上不需要这步）：`pip install -r requirements.txt`。

飞牛插件以 root 运行，`~/.local` 里的 Pillow 对 root 不可见，因此
**Pillow 必须随包提供**。`vendor/` 目录会被打进 Linux 包与 fpk（源码包不含）：

```bash
make vendor          # 收集本机 Pillow 到 vendor/（不入库；psutil 需另加 --wheel-dir）
ls -d vendor/PIL vendor/pillow.libs   # 两个都必须存在：缺一个 make check 就会 FAIL
./build.sh           # 构建时自动包含 vendor/
```

`make vendor` 找不到 Pillow 时只打一行警告、退出码仍为 0，所以上面那行
`ls -d vendor/PIL vendor/pillow.libs` 是必要的自检；缺了它，包在 fnOS 上会以
`ModuleNotFoundError: No module named 'PIL'` 启动失败。

本机没有可探测的 Pillow 时，改用
`python3 tools/make_vendor.py --site-packages <site-packages 目录>`，或先用
`pip download -d wheels -r requirements.txt` 备好离线目录再
`--wheel-dir wheels`（后者才会把 psutil / Flask / pyserial 一并收进 `vendor/`）。

## 构建

```bash
make vendor          # 先收集 Pillow（见上方「依赖」；没有它 fnOS 上会启动失败）
make dist            # 三包齐全：linux + fnos + src（推荐）
./build.sh           # 只构建 linux + fnos（默认目标，不含源码包）
./build.sh linux     # 或 make linux
./build.sh fnos      # 或 make fnos
./build.sh src       # 或 make src
```

> `./build.sh` 与 `make dist` **不等价**：前者不产出源码包。
> `./build.sh all` 会在校验阶段因缺源码包而失败，请改用 `make dist && make check`
> （含验证的完整流程见下方「验证」）。

产物：

| 包 | 路径 |
|---|---|
| Linux 通用包 | `dist/AOOSTAR-X-Community-linux-0.3.4.tar.gz` |
| 飞牛 fnOS 插件包 | `dist/AOOSTAR-X-Community-0.3.4-x86-飞牛专用.fpk` |
| 工程源码包 | `dist/AOOSTAR-X-Community-project-0.3.4-src.tar.gz` |

### 发版

**制品由流水线构建，不要本地构建再手动上传。** 打 tag 即可：

```bash
git tag -a v0.3.4 -m "v0.3.4" && git push origin v0.3.4
```

`.github/workflows/release.yml` 会依次跑 `make vendor → make dist →
make check → make check-render`，全绿后把产物挂到对应 Release。
漏了 tag 或想补挂产物时，用 `workflow_dispatch` 指定已有 tag 重跑即可。
注意两种触发的差别：`push tag` 构建**那个 tag 的代码**；`workflow_dispatch`
构建**当前分支最新代码**，输入框里的 tag 只决定产物挂到哪个 Release。

三件事值得知道：

* **CI 会先 `make vendor`**。仓库里没有 `vendor/`，而飞牛插件以 root 运行、
  看不到用户 site-packages，Pillow 必须随包提供；不收集的话包在 fnOS 上会
  `ModuleNotFoundError: No module named 'PIL'`。
* **上架的 .fpk 由流水线用开发者证书签名**。`make dist` 里的 `fnos-auto`
  目标检测到证书就调 `fnpack build` 出 `dist/…-x86-fnos.fpk`（内含
  `META-INF/{checksums.json,developer.crt,signature.json}`）；没有证书时退回
  未签名包并打印 `::warning::`，那种包**不能上架**。证书来自仓库 secret：

  | Secret | 内容 |
  |---|---|
  | `FNOS_DEV_KEY` | `developer.key` 全部文本（含 `BEGIN/END` 行） |
  | `FNOS_DEV_CRT` | `developer.crt` 全部文本 |

  流水线把两者写到 `$RUNNER_TEMP`、`fnpack cert import` 导入、用完 `rm -rf`，
  私钥不落盘到工作区、不进产物。缺 secret 时构建仍会成功（方便 fork 与 PR），
  只是产物未签名。
* **Release 上的插件包叫 `…-x86-fnos.fpk`**。GitHub 会规范化资产名里的非 ASCII
  字符（`-飞牛专用.fpk` 会变成 `-.fpk`），签名包本身已是 ASCII 名；未签名包
  上传时改名兜底，且**有签名包时不上传未签名包**，免得用户下错。

本地想验证签名包（需要事先 `fnpack cert import`，或传 `--key/--crt`）：

```bash
make fnos-signed        # → dist/AOOSTAR-X-Community-<版本>-x86-fnos.fpk
make check              # 签名包会额外校验 META-INF 与 checksums
```

## 运行

Linux 通用包解压后直接运行（后台 `http://<IP>:5124`）。

下文 `<IP>` 是这台机器的局域网地址，`<NAS>` 是飞牛 NAS 地址（Web 入口按你实际的
填，默认 5667），`/path/to/...` 是该文件在你机器上的实际路径。

```bash
tar xzf dist/AOOSTAR-X-Community-linux-0.3.4.tar.gz
cd AOOSTAR-X-Community-linux-0.3.4
chmod +x AOOSTAR-X-Community

./AOOSTAR-X-Community                  # 试跑，配置写入 ~/.config/AOOSTAR-X-Community/
CONFIG_PATH="$HOME/aox-config" ./AOOSTAR-X-Community   # 自定义配置目录

sudo ./create_service.sh               # 装成 systemd 服务（脚本自带 /etc/aoostar-x-community）
sudo ./remove_service.sh               # 卸载服务，保留配置
```

`/etc/aoostar-x-community` 属 root，**非 root 直接用它当 `CONFIG_PATH` 会
`Permission denied`**；`create_service.sh` 会自己建目录并写入。

常用环境变量：

| 变量 | 作用 |
|---|---|
| `CONFIG_PATH` | 配置目录（`Monitor3.json`） |
| `AOOSTAR_RESOURCES` | 资源目录 |
| `AOOSTAR_WEB_PORT` | 后台端口，默认 5124（仅非网关模式） |
| `AOOSTAR_X_GATEWAY_SOCK` | 置为 Socket 路径时改为监听该 Unix Socket（飞牛插件用） |
| `AOOSTAR_X_GATEWAY_PREFIX` | 网关挂载前缀（无默认值；飞牛插件由 `cmd/main` 传入 `/app/AOOSTAR-X-Community`） |
| `AOOSTAR_DISABLE_SERIAL` | 置 1 只开后台、不连副屏（离线自检） |
| `AOOSTAR_PYTHON` | 指定解释器 |

### 飞牛 fnOS 插件包

从 [Release](https://github.com/TTcheng/AOOSTAR-X-Community/releases) 下载的插件包
叫 `AOOSTAR-X-Community-0.3.4-x86-fnos.fpk`；本地 `make fnos` 构建出来的是
`…-x86-飞牛专用.fpk`。两者是同一个包，只是名字不同（原因见上面「发版」）。

```bash
# 安装 / 升级。⚠️ 升级必须先 stop + uninstall 再装：
# install-fpk 对已安装的同名包会静默跳过（报 success 但文件没换）。
printf 'wizard_agree_terms=true\n' > /tmp/aox.env
sudo appcenter-cli stop      AOOSTAR-X-Community
sudo appcenter-cli uninstall AOOSTAR-X-Community   # 配置目录保留
sudo appcenter-cli install-fpk -e /tmp/aox.env \
    /path/to/AOOSTAR-X-Community-0.3.4-x86-fnos.fpk
sudo appcenter-cli start     AOOSTAR-X-Community

# 启停与状态
sudo appcenter-cli start     AOOSTAR-X-Community
sudo appcenter-cli status    AOOSTAR-X-Community   # running / stopped
sudo appcenter-cli stop      AOOSTAR-X-Community
sudo appcenter-cli uninstall AOOSTAR-X-Community   # 默认保留配置

# 连配置一起删
TRIM_UNINSTALL_DELETE=1 sudo -E appcenter-cli uninstall AOOSTAR-X-Community
```

要点：

* `install-fpk` **必须带 `-e <env 文件>`**。安装向导里 `wizard_agree_terms` 是
  必填项，缺 `-e` 会报 `Something wrong with environment variables.`。
* 从 Release 下载的是**已签名**包（流水线用开发者证书签的，含 `META-INF/`）；
  本地 `make fnos` 出的则是未签名包。fnOS 对未签名包会打印
  `Accepting package signature risk for local application` 并继续安装，
  这是系统自带流程；上架商店的包必须带签名，见上面「发版」。
* 本包**不带卸载向导**（与官方包唯一的成员差异），因此 `appcenter-cli uninstall`
  可直接使用；带卸载向导的应用会被 CLI 拒绝。
* 安装后脚本落在 `/var/apps/AOOSTAR-X-Community/`，负载落在
  `/usr/local/apps/@appcenter/AOOSTAR-X-Community/`，由 `cmd/main` 拉起，
  `CONFIG_PATH` 指向 `/usr/local/apps/@appconf/AOOSTAR-X-Community/`。
  飞牛系统自带 Python 3.11，满足运行要求；Pillow 需随包提供。

#### 访问方式：飞牛统一网关（不占端口）

与 Transmission-SeedArk、deen-music-downloader、fnspacesniffer 等插件同一套做法：

* 程序只在负载目录下创建 Unix Socket
  `/usr/local/apps/@appcenter/AOOSTAR-X-Community/AOOSTAR-X-Community.sock`，
  **不监听任何 TCP 端口**；
* `ui/config` 用 `gatewaySocket` / `gatewayPrefix` 声明这条 Socket 与挂载前缀，
  网关据此按 **`/app/AOOSTAR-X-Community/`** 转发，并校验 NAS 登录态后注入
  `X-Trim-Userid` / `X-Trim-Username` / `X-Trim-Isadmin`；
* 桌面图标直接打开 `<NAS 地址>/app/AOOSTAR-X-Community/`，不需要记端口。

因此 `manifest` 里**不再声明 `service_port` / `checkport`**——声明了应用中心会去
探测一个并不存在的端口。`cmd/main` 启动前后会清理残留 Socket、等 Socket 真正
就绪才报成功（只看 PID 存活不够，Socket 没绑上等于网关 502）。

#### 免登录：网关鉴权一次，后台不再问密码

从飞牛桌面打开本应用时**不会看到登录页**：网关已经拦下未登录的人，并在每个
请求里带上 `X-Trim-Userid` / `X-Trim-Username` / `X-Trim-Isadmin`，后台直接按
这个身份放行，侧栏和「设置 → 账号安全」显示的就是 NAS 登录用户名。

* 只在**监听 Unix Socket 时**信任这几个头。Linux 包 / systemd 直连 `5124` 端口
  时没有任何可信身份来源，仍然是「本应用账号 + 密码」登录；那里带同名头进来
  会被无视（`make verify` 有断言兜住，防止以后改成「看头就放行」）。
* 网关头缺失（绕过网关直连 Socket，或网关自己没登录）时，退回本应用的登录页，
  并提示「请从飞牛桌面打开」。
* 免登录状态下「注销」只是回到概览：真正的退出入口是飞牛桌面右上角的 NAS 注销。
  登录失败锁定、30 分钟自动退出这些只约束直连端口的登录。
* 账号密码仍然保留（改密码照常可用），因为它同时是直连端口那条路的凭据。

排障对照：

```bash
# Socket 是否在
ls -l /usr/local/apps/@appcenter/AOOSTAR-X-Community/*.sock
# 启动日志（含 socket ready / 回滚原因）
sudo tail -50 /usr/local/apps/@appdata/AOOSTAR-X-Community/info.log
# 下面两条 curl 都要 sudo：Socket 权限是 srw-rw---- root:root，
# 非 root 会直接拿到 000（curl exit 7），容易被误判成「Socket 掉了」
# 本机直连 Socket 且不带网关头：应 302 回登录页（证明「头缺失就回落」生效）
sudo curl -s -o /dev/null -w '%{http_code}\n' \
  --unix-socket /usr/local/apps/@appcenter/AOOSTAR-X-Community/AOOSTAR-X-Community.sock \
  http://localhost/app/AOOSTAR-X-Community/overview
# 模拟网关注入身份：应 200 且直接是控制台页面（证明免登录生效）
sudo curl -s -o /dev/null -w '%{http_code}\n' \
  --unix-socket /usr/local/apps/@appcenter/AOOSTAR-X-Community/AOOSTAR-X-Community.sock \
  -H 'X-Trim-Userid: 1000' -H 'X-Trim-Username: jesse' -H 'X-Trim-Isadmin: true' \
  http://localhost/app/AOOSTAR-X-Community/overview
# 经网关（需已登录 NAS，否则返回 invalid token）
curl -k https://<NAS>:5667/app/AOOSTAR-X-Community/
```

Linux 包 / systemd 不受影响，仍是 `http://<IP>:5124`。

## 验证

```bash
make verify          # 实现断言：协议 / 渲染 / 帧 / 路由 / 字体 / 身份与端口 / 串口回归
make check           # 产物结构完整性（要求三个包都已存在）+ manifest 校验
make check-render    # 包内 resources 渲染结果与样张 sha256 比对

make verify && make dist && make check && make check-render   # 完整流程
# verify 会重生成 evidence/rendered_panel.png；check-render 拿它当基准，
# 改了 resources 却没跑 verify 时会以「哈希不一致」失败
```

`make check` 会同时校验三个包，所以**先跑 `make dist`**；只跑过 `./build.sh`
（只有两个包）时它会以「源码包不存在」失败。

离线自检（不连串口、不占线上端口）：

```bash
python3 src/main.py --render /tmp/panel.png
AOOSTAR_DISABLE_SERIAL=1 AOOSTAR_WEB_PORT=15199 python3 src/main.py
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:15199/    # 200
```

`15199` 是下面「手机 / 平板访问」里几个检查脚本的默认 base，起服务时用同一个端口
就能直接跑那些脚本；换端口时给脚本加 `BASE=http://127.0.0.1:<端口>`。

运行日志写入 `<CONFIG_PATH 目录>/aoostar-x-community-logs/app.log`。

## 手机 / 平板访问

后台五个入口（登录、概览、面板库、面板编辑、设置）都已适配移动端，用手机浏览器直接打开即可：

* 卡片、表单、按钮随屏宽流式排布；
* 手机宽度（`<=860px`）下输入框字号不小于 16px，iOS Safari 聚焦时不会把页面放大；
  PC 宽度下为 13–14px；
* 触控热区不小于 44px（列表项里的 `×` 删除按钮是 28px，属已知例外）；
* 自定义面板页的画布仍是 **960×376 逻辑尺寸**（副屏的分辨率，坐标都按它存），
  显示时按容器宽度等比缩放；**拖拽元素时坐标会按缩放比换算回画布坐标**，
  所以拖到哪就存到哪，不会因为在手机上操作而产生偏移；
* 画布拖拽与列表长按排序都支持触摸（`touchstart` / `touchmove` / `touchend`），
  原先只有鼠标事件，触屏上完全拖不动。

窄屏下自定义面板页的布局是：画布优先在上，父面板列表、子面板列表依次堆叠。

想自己验证移动端效果，`tools/` 下有几个基于 Chrome DevTools Protocol 的脚本
（需要 Node 22+，建议 24——脚本用全局 `WebSocket` / `fetch`；只依赖 Node 内置模块，
需要本机有 Chrome/Chromium，用 `CHROME=/path/to/chrome` 指定）。
脚本默认用 `admin` / `123456` 登录；改过密码时 `webui-mobile-check.mjs` 加
`--user <账号> --pass <密码>`，`webui-probe.mjs` 与 `webui-touch-drag.mjs` 需临时改脚本里的账号密码。

```bash
# 先起一个只开后台的实例（端口必须与下面的 base 一致）
CONFIG_PATH=/tmp/aox-webui AOOSTAR_DISABLE_SERIAL=1 AOOSTAR_WEB_PORT=15199 \
  python3 src/main.py &

# 在多个视口下截图，并测量横向溢出 / 小热区 / 小字号输入
node tools/webui-mobile-check.mjs --base http://127.0.0.1:15199 --out /tmp/shots

# 打印关键元素几何信息
BASE=http://127.0.0.1:15199 W=375 PAGE=/custom_panel node tools/webui-probe.mjs

# 找出把布局撑宽的元素（PAGE 是位置参数，不带前导斜杠）
BASE=http://127.0.0.1:15199 W=375 node tools/webui-probe-overflow.mjs custom_panel

# 验证触摸拖拽，并检查坐标换算是否符合缩放比
# 前提：先在「面板编辑」页新建一个父面板并拖入至少一个元素，否则脚本报
# no-parent 并以 1 退出
BASE=http://127.0.0.1:15199 node tools/webui-touch-drag.mjs
```

## 已知限制

1. 后台口令明文存储与比对（沿袭官方）；
2. Web 后台自身无 TLS / CSRF：飞牛插件由统一网关转发并校验 NAS 登录态；
   Linux 包直连 `0.0.0.0:5124`，无网关保护，请勿直接暴露到公网；
3. 进程需 root：`/dev/ttyACM0` 是 `root:dialout 660`，读硬盘温度用的 `smartctl`
   也要 root。非 root 试跑需把用户加入 `dialout` 组，且硬盘温度会缺失；
4. 首帧与全屏变化时按 15 360 次 write 下发（已按块增量刷新，但未做批量写合并）。

## 参与与致谢

* 想参与？先读 [`CONTRIBUTING.md`](CONTRIBUTING.md)；行为规范见 [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md)。
* 发现安全问题请**不要**开公开 issue，走 [`SECURITY.md`](SECURITY.md) 里的私密渠道。
* 提 issue 请用模板，附版本号、部署方式、机器型号与日志；画面问题请附 `--render` 出来的 PNG。

## 许可与致谢

* 本工程代码：**MIT**，全文见 [`LICENSE`](LICENSE)。
* 第三方组件与官方素材（Bootstrap、Noto/DejaVu 字体、官方主题图与默认配置、
  逆向证据等）**不适用 MIT**，版权归各自作者，逐项来源与许可见
  [`THIRD-PARTY-NOTICES.md`](THIRD-PARTY-NOTICES.md)。
* 本工程是与天钡官方无关联的社区重建；官方程序与安装包仅作只读参考，
  未修改其中任何文件，也未随仓库分发官方二进制。
* 致谢官方 AOOSTAR-X 的作者做出这套硬件与软件；也致谢 fnOS 生态里
  Transmission-SeedArk、deen-music-downloader、fnspacesniffer 等项目，
  本工程的统一网关接法参考了它们的做法。

更新记录见 [`CHANGELOG.md`](CHANGELOG.md)。
