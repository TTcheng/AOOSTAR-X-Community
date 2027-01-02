# AOOSTAR-X-Community

[![CI](https://github.com/TTcheng/AOOSTAR-X-Community/actions/workflows/ci.yml/badge.svg)](https://github.com/TTcheng/AOOSTAR-X-Community/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
![Python](https://img.shields.io/badge/python-3.9%2B-blue.svg)

天钡 **WTR MAX / GEM12** 副屏控制程序（社区重建版，v**0.3.4**）。

![后台概览](packaging/fnos/store/screenshots/desktop/01-overview.png)

> **非官方包。** 本工程基于官方 AOOSTAR-X 1.3.6 安装包的只读逆向分析重建，
> 协议、资源、文案与路由表逐项还原，业务逻辑等价重写，并补齐构建、打包与验证能力。
> 未获官方授权与签名，与天钡官方无隶属关系；为与官方版并存，应用标识与访问方式已与官方区分。
> 授权细则见 [`LICENSE`](LICENSE)（代码，MIT）与
> [`THIRD-PARTY-NOTICES.md`](THIRD-PARTY-NOTICES.md)（素材）。

协议与画面格式与官方 1.3.6 兼容，细节见 [`spec/PROTOCOL.md`](spec/PROTOCOL.md)。
版本号以仓库根 [`VERSION`](VERSION) 为唯一来源，`make verify` 会校验一致性。

## 功能

为天钡 WTR MAX / GEM12 副屏款打造的控制台，在手机或电脑上随时查看、调整那块小屏显示的一切。
提供 PC / 手机自适应的 Web 界面（概览、面板库、面板编辑、设置、登录五个入口）。
设计稿见 [`design/`](design/README.md)。

副屏是 USB CDC-ACM 串口设备（VID `0x0416` / PID `0x90A1`，1500000 baud 8N1），
画面固定 **960×376**、RGB565 小端，按 47 字节/块共 15 360 块下发。

更多截图（桌面 / 手机）见 `packaging/fnos/store/screenshots/`；
副屏离线渲染样张见 `evidence/rendered_panel.png`。

## 与官方版的差异

| 项 | 官方 1.3.6 | 社区版 0.3.4 |
|---|---|---|
| 应用名 | `AOOSTAR-X` | `AOOSTAR-X-Community` |
| 访问方式 | 端口 5123 | Linux 包 5124；飞牛插件不占端口，走统一网关 |
| 安装 / 负载目录 | `/var/apps/AOOSTAR-X/` | `/var/apps/AOOSTAR-X-Community/` |
| systemd 服务 | `aoostar-x.service` | `aoostar-x-community.service` |
| 配置目录 | `/etc/aoostar-x/`、`~/.config/AOOSTAR-X/` | `/etc/aoostar-x-community/`、`~/.config/AOOSTAR-X-Community/` |
| 源码 / 运行时 | PyInstaller onefile + 内嵌 CPython 3.13 | 模块化源码 + 系统 Python 3.9+（缺失依赖自动兜底） |
| 字体 | 内嵌 HarmonyOS Sans SC （119 MB） | Noto Sans CJK SC Bold + DejaVu 兜底 |

两版可在同一台 fnOS 并存，互不抢端口、互不覆盖配置。
配置目录随部署方式：Linux 包 / systemd 用 `/etc/aoostar-x-community/`，
fnOS 插件用 `/usr/local/apps/@appconf/AOOSTAR-X-Community/`。
端口用 `AOOSTAR_WEB_PORT` 修改，配置目录用 `CONFIG_PATH` 指定。

## 目录结构

```text
.
├── Makefile / build.sh     构建入口
├── VERSION                 版本号
├── src/
│   ├── main.py             服务入口（支持 --version / --render 离线自检）
│   ├── verify.py           实现验证
│   └── aoostar/            protocol / config / sensors / render / web / miniweb /
│                           serialio / app / i18n 等模块
├── resources/              模板、样式、主题图、字体、默认配置
├── packaging/              Linux 启动脚本与 fnOS 插件素材
├── tools/                  构建与校验脚本、逆向工具
├── spec/                   逆向证据（协议、路由、文案、渲染基准）
├── evidence/               渲染样张
└── dist/                   构建产物（不入库）
```

## 依赖

| 依赖 | 必需 | 缺失时 |
|---|---|---|
| Pillow | 是 | 无法渲染画面 |
| Flask | 否 | 自动改用内置 `miniweb`（stdlib 实现） |
| psutil | 否 | 自动改用 `/proc` |
| pyserial | 否 | 自动改用内置 `serialio`（termios2 BOTHER） |

**NAS 上无需 pip、无需外网即可运行。** 本机开发前先执行 `pip install -r requirements.txt`。

飞牛插件以 root 运行，`~/.local` 中的 Pillow 对其不可见，因此 **Pillow 必须随包提供**：
`vendor/` 会被打进 Linux 包与 fpk（源码包不含），用于离线携带依赖。

```bash
make vendor          # 收集 Pillow 到 vendor/（不入库）
ls -d vendor/PIL vendor/pillow.libs   # 缺一个 make check 就会失败
```

`make vendor` 找不到 Pillow 时只警告、退出码仍为 0，务必自检；否则包在 fnOS 上会报
`ModuleNotFoundError: No module named 'PIL'`。也可用
`python3 tools/make_vendor.py --site-packages <目录>` 或 `--wheel-dir wheels`
（后者会同时收集 psutil / Flask / pyserial）。

## 构建与发版

```bash
make vendor          # 先准备 Pillow（否则 fnOS 上会启动失败）
make dist            # 三包齐全：linux + fnos + src（推荐）
./build.sh           # 只构建 linux + fnos（默认目标，不含源码包）
./build.sh linux     # 或 make linux
./build.sh fnos      # 或 make fnos
./build.sh src       # 或 make src
```

产物：

| 包 | 路径 |
|---|---|
| Linux 通用包 | `dist/AOOSTAR-X-Community-linux-0.3.4.tar.gz` |
| 飞牛 fnOS 插件包 | `dist/AOOSTAR-X-Community-0.3.4-x86-fnos.fpk` |
| 工程源码包 | `dist/AOOSTAR-X-Community-project-0.3.4-src.tar.gz` |

**发版由 CI 完成**：打 tag 推送即可。流水线用仓库 secret（`FNOS_DEV_KEY` / `FNOS_DEV_CRT`）签名；
缺 secret 时产物未签名，不能上架。本地签名验证用 `make fnos-signed`。

## 运行

### Linux 通用包
解压后直接运行（后台 `http://<IP>:5124`）：

```bash
tar xzf dist/AOOSTAR-X-Community-linux-0.3.4.tar.gz
cd AOOSTAR-X-Community-linux-0.3.4
chmod +x AOOSTAR-X-Community
./AOOSTAR-X-Community                                  # 配置写入 ~/.config/AOOSTAR-X-Community/
sudo ./create_service.sh                               # 装成 systemd 服务；remove_service.sh 卸载
```


常用环境变量：

| 变量 | 作用 |
|---|---|
| `CONFIG_PATH` | 配置目录（`Monitor3.json`） |
| `AOOSTAR_RESOURCES` | 资源目录 |
| `AOOSTAR_WEB_PORT` | 后台端口，默认 5124（仅非网关模式） |
| `AOOSTAR_X_GATEWAY_SOCK` | 置为 Socket 路径时监听该 Unix Socket（飞牛插件用） |
| `AOOSTAR_X_GATEWAY_PREFIX` | 网关挂载前缀（飞牛插件由 `cmd/main` 传入） |
| `AOOSTAR_DISABLE_SERIAL` | 置 1 只开后台、不连副屏（离线自检） |
| `AOOSTAR_PYTHON` | 指定解释器 |

### 飞牛 fnOS 插件包
从 [Release](https://github.com/TTcheng/AOOSTAR-X-Community/releases)下载插件包或本地构建

```bash
printf 'wizard_agree_terms=true\n' > /tmp/aox.env
sudo appcenter-cli stop      AOOSTAR-X-Community
sudo appcenter-cli uninstall AOOSTAR-X-Community        # 配置目录保留
sudo appcenter-cli install-fpk -e /tmp/aox.env /path/to/AOOSTAR-X-Community-0.3.4-x86-fnos.fpk
sudo appcenter-cli start     AOOSTAR-X-Community
```

* 升级必须先 `stop` + `uninstall` 再装，直接`install-fpk` 对同名已装包会静默跳过。
  安装向导必填 `wizard_agree_terms=true`，缺 `-e` 会报
  `Something wrong with environment variables.`。
* 插件使用**飞牛统一网关**：只在负载目录创建 Unix Socket，不监听 TCP 端口，
  `manifest` 不含 `service_port`；桌面从 `/app/AOOSTAR-X-Community/` 访问。
  网关校验 NAS 登录态并注入 `X-Trim-*` 头，因此从桌面打开**免登录**。
* 插件不带卸载向导（`appcenter-cli uninstall` 可直接用）。

## 验证

```bash
make verify          # 实现断言：协议 / 渲染 / 帧 / 路由 / 字体 / 身份与端口 / 串口回归
make check           # 产物结构完整性（需先 make dist 产出三个包）
make check-render    # 包内 resources 渲染结果与样张 sha256 比对
make verify && make dist && make check && make check-render   # 完整流程
```

`make verify` 会重生成 `evidence/rendered_panel.png`，`check-render` 以此为基准。

离线自检（不连串口、不占线上端口）：

```bash
python3 src/main.py --render /tmp/panel.png
AOOSTAR_DISABLE_SERIAL=1 AOOSTAR_WEB_PORT=15199 python3 src/main.py
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:15199/    # 200
```

运行日志写在 `<CONFIG_PATH 目录>/aoostar-x-community-logs/app.log`。

## 已知限制

1. 后台口令明文存储与比对（沿袭官方）；
2. Web 后台无 TLS / CSRF：飞牛插件由统一网关保护；Linux 包直连 `0.0.0.0:5124`，
   请勿暴露到公网；
3. 进程需 root（访问 `/dev/ttyACM0` 与 `smartctl` ）；非 root 试跑需加入
   `dialout` 组且硬盘温度缺失；
4. 首帧与全屏变化时按 15 360 次 write 下发（已按块增量刷新，但未做批量写合并）。

## 参与与许可

* 参与前请读 [`CONTRIBUTING.md`](CONTRIBUTING.md) 与 [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md)；
  安全问题走 [`SECURITY.md`](SECURITY.md) 的私密渠道；提 issue 请附版本号、部署方式、
  机器型号与日志，画面问题附 `--render` 的 PNG。
* 代码以 **MIT** 许可发布；第三方组件与官方素材不适用 MIT，见
  [`THIRD-PARTY-NOTICES.md`](THIRD-PARTY-NOTICES.md)。
* 致谢官方 AOOSTAR-X 作者

更新记录见 [`CHANGELOG.md`](CHANGELOG.md)。
