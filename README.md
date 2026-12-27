# AOOSTAR-X-Community —— 副屏控制程序（工程化重建版 / 社区版）

天钡 **WTR MAX / GEM12** 副屏控制程序的可维护源码工程。

本工程是 **AOOSTAR-X 1.3.6 官方安装包只读逆向分析**之后的产物：
协议、资源、文案、路由表按字节/逐项还原，业务逻辑用等价实现重写，
并在此基础上补齐了工程化所需的构建、打包、验证与降级能力。

> **这是社区重建版，不是官方包。** 官方 AOOSTAR-X 1.3.6 由天钡发布、
> 由开发者证书签名；本工程是第三方根据公开安装包逆向重建的等价实现，
> 协议与画面格式与官方版兼容，但**没有官方授权与签名**。
> 为了能与官方插件**同时安装、互不干扰**，社区版在身份与端口上全面区分：
> 见下方「与官方版的关系与差异」。

* 上游逆向产物：[/vol4/1000/nvme/Workspace/AOOSTAR-X-restored](../AOOSTAR-X-restored/)
* 官方安装包（只读参考）：[/vol4/1000/nvme/Workspace/AOOSTAR-X-1.3.6](../AOOSTAR-X-1.3.6/)
* 本工程版本：**0.1.0**（自研版本序列的起点；协议与画面格式与官方 1.3.6 完全兼容。0.0.2 修正了副屏画面的字体与排版，0.1.0 改名 AOOSTAR-X-Community 并把默认端口后移到 5124）

### 版本策略

本项目**不使用官方的 1.x 版本序列**，改用自研序列，从 **0.1.0** 开始编号：

| 版本 | 含义 |
|---|---|
| `0.1.x` | 社区版早期发布（0.1.0 为首个正式版） |
| `0.x.y` | 开发迭代版本（y 为补丁号） |
| `1.0.0` | 留给出「与官方行为完全对齐、且已在真实设备上长期验证」的稳定版 |

版本号的唯一来源是仓库根的 [`VERSION`](VERSION) 文件。`src/aoostar/__init__.py` 的
`__version__`、`pyproject.toml` 的 `version`、fpk `manifest` 的 `version`、
三个产物的文件名与文档都跟随它；`src/verify.py` 有一条断言专门检查
包内 `__version__` 与 `VERSION` 文件一致，防止两处漂移。

---

## 0. 与官方版的关系与差异

社区版与官方 AOOSTAR-X 1.3.6 **协议、画面格式、12 条 Web 路由、三语文案完全一致**，
可以替换官方版使用。但下列身份信息刻意与官方版区分开，
这样两个插件可以**同时装在同一台 fnOS 上**，互不抢端口、互不覆盖配置：

| 项 | 官方 1.3.6 | 社区版 0.1.0 |
|---|---|---|
| fnOS 应用名（appname） | `AOOSTAR-X` | `AOOSTAR-X-Community` |
| fnOS 桌面显示名 | AOOSTAR X | AOOSTAR X Community |
| 安装目录 | `/var/apps/AOOSTAR-X/` | `/var/apps/AOOSTAR-X-Community/` |
| 负载目录 | `@appcenter/AOOSTAR-X/` | `@appcenter/AOOSTAR-X-Community/` |
| 后台端口 | **5123** | **5124** |
| systemd 服务名 | `aoostar-x.service` | `aoostar-x-community.service` |
| 系统配置目录 | `/etc/aoostar-x/` | `/etc/aoostar-x-community/` |
| 用户配置目录 | `~/.config/AOOSTAR-X/` | `~/.config/AOOSTAR-X-Community/` |
| 运行日志目录 | `<配置目录>/logs/` | `<配置目录>/aoostar-x-community-logs/` |
| Linux 包启动脚本 | `AOOSTAR-X` | `AOOSTAR-X-Community` |
| 产物文件名 | `AOOSTAR-X-1.3.6-x86-飞牛专用.fpk` | `AOOSTAR-X-Community-0.1.0-x86-飞牛专用.fpk` |

需要改回 5123 或旧目录时：设 `AOOSTAR_WEB_PORT=5123` 即可切回端口；
配置目录用 `CONFIG_PATH` 指定。

---

## 1. 它控制什么

副屏是 **USB CDC-ACM 串口**设备（VID `0x0416` / PID `0x90A1`，1500000 baud 8N1），
画面固定 **960×376**、RGB565 小端，按 **47 字节/块** 共 **15 360 块**下发，
帧首 `AA55AA550500000004000F2F00040B00`、帧尾 `AA55AA5506000000`。
后台管理界面固定在 **5124** 端口（官方版是 5123）。

协议细节见 [`spec/PROTOCOL.md`](spec/PROTOCOL.md)（或还原包内的 `PROTOCOL.md`）。

---

## 2. 目录结构

```
AOOSTAR-X-Community/
├── README.md              本文件
├── CHANGELOG.md           更新日志
├── VERSION                版本号（0.1.0）
├── Makefile               构建入口（make verify / linux / fnos / src / dist / check）
├── build.sh               一条命令构建三种包（等价于 make dist）
├── pyproject.toml         Python 包元数据（pip 安装时用）
├── requirements.txt       运行依赖清单
│
├── src/
│   ├── main.py            服务入口（也支持 --version / --render 离线自检）
│   ├── verify.py          实现验证（协议 / 渲染 / 帧 / 路由 / 字体 / 身份与端口）
│   └── aoostar/
│       ├── protocol.py    串口协议（字节级精确）
│       ├── config.py      Monitor3.json 读写 + 资源路径解析 + 端口/目录名常量
│       ├── sensors.py     CPU/内存/GPU/硬盘/网络/HA 采集（psutil 可选 + /proc 兜底）
│       ├── render.py      960×376 面板合成（按官方原程序排版规则重写）
│       ├── web.py         Flask 后台（12 条路由与官方一致）
│       ├── miniweb.py     零依赖 Web 运行时（Flask/Jinja2 子集，stdlib only）
│       ├── serialio.py    零依赖串口实现（termios2 BOTHER 1.5 Mbps，pyserial 可选）
│       ├── sample.py      离线渲染用的示例指标
│       ├── app.py         主循环（连接 → 采集 → 渲染 → 推帧）
│       └── i18n.py        三语文案表（104 键 × 3 语言）
│
├── resources/             随包资源（与官方包逐字节一致）
│   ├── Monitor3_linux.json / Monitor3_win.json
│   ├── static/web/*.html  后台三张 Jinja 模板
│   ├── static/{css,js,images}/
│   ├── sys_img/           4 套主题底图 + 进度条
│   └── fonts/             字体（Noto Sans CJK SC Bold + DejaVu 兜底）
│
├── packaging/
│   ├── linux/             Linux 包的启动脚本、systemd 脚本、README.txt
│   └── fnos/              fnOS 插件素材：manifest 模板、cmd/、config/、wizard/、ui/、ICON
│
├── tools/
│   ├── build_linux.py     构建 Linux 通用包
│   ├── build_fpk.py       构建飞牛 .fpk
│   ├── build_src.py       打包工程源码（dist/*-src.tar.gz）
│   ├── check_packages.py  产物结构完整性校验（三个包一起查）
│   ├── check_render.py    产物包内离线渲染 vs 工程样张哈希比对
│   ├── make_vendor.py     收集离线依赖到 vendor/
│   ├── pyi_extract.py     逆向工具（PyInstaller CArchive 提取器）
│   ├── pyz_to_pyc.py / make_python_home.py / py313run.c
│   └── analyze_code.py / showfn.py / extract_*.py
│
├── spec/                  逆向证据（协议常量、路由表、三语文案、代码对象清单）
│                          + reference_render.json（原程序真实落笔位置基准）
├── evidence/              验证产物（渲染样张 PNG）
└── dist/                  构建产物（不入库，见 §11）
```

> Python **import 包名仍叫 `aoostar`**（`from aoostar import ...`），
> 刻意不改：它是官方还原工程的模块命名空间，`spec/` 里的逆向证据
> （`spec/REVERSE_REPORT.md` 等）按这个路径引用。发行名与命令行入口
> 已是社区版：`pip` 包名 `aoostar-x-community`，命令 `aoostar-x-community`。

---

## 3. 运行依赖：必需 1 个，可选 3 个

| 依赖 | 是否必需 | 缺失时的行为 |
|---|---|---|
| **Pillow** | 必需 | 画面渲染依赖它 |
| Flask | 可选 | 自动改用内置 `miniweb`（stdlib 实现的 Flask/Jinja 子集） |
| psutil | 可选 | 自动改用 `/proc` 读取 CPU / 内存 / 网卡 |
| pyserial | 可选 | 自动改用内置 `serialio`（termios2 + BOTHER，1.5 Mbps） |

也就是说：**NAS 上没有 pip、没有外网也能跑**。装了 Flask / psutil / pyserial 后
自动优先使用官方实现，行为与官方版一致。

字体：官方包内嵌的 HarmonyOS 字体（约 119 MB）没有再分发授权，
本工程改用 **Noto Sans CJK SC Bold**（SIL OFL 1.1，约 19 MB），
并做字体名映射（`HarmonyOS_Sans_SC*` → Noto CJK SC Bold），保证中文、
数字、英文、`℃` 都能正常渲染。

> ⚠️ **不要用 Droid Sans Fallback 单独顶替**：它的字形表里**没有拉丁字母和数字**，
> 所有 ASCII 字符都会渲染成空心方框（豆腐块），副屏上数字/英文会整片消失。
> 本工程早期版本就踩过这个坑（见 `CHANGELOG.md` 0.0.2 段，原编号 1.4.1）。

### 把依赖打进包里（vendor/）

飞牛插件以 root 运行，`~/.local` 里的 Pillow 对 root 不可见，因此
**Pillow 必须随包提供**。构建脚本会自动把项目里的 `vendor/` 目录打进两个包：

```bash
make vendor          # 生成 vendor/（Pillow 从本机 site-packages 收集，
                     #  psutil 等可从 --wheel-dir 指定的本地 wheel 解包）
make linux           # 构建时自动包含 vendor/
make fnos
```

`vendor/` 里的内容不入库（见 `.gitignore`），在有外网的机器上可以这样准备：

```bash
pip download -d wheels Pillow psutil pyserial
python3 tools/make_vendor.py --wheel-dir wheels
```

没有 `vendor/` 时构建照常成功，但包会依赖系统已安装的 Pillow。

---

## 4. 构建

```bash
cd /vol4/1000/nvme/Workspace/AOOSTAR-X-Community

# 全部（Linux 包 + fnOS fpk + 源码包）
./build.sh
# 等价
make dist

# 只构建其中一种
./build.sh linux      # 或 make linux
./build.sh fnos       # 或 make fnos
./build.sh src        # 或 make src

# 验证实现 + 校验产物结构
make verify
make check
make check-render

# 一条龙：验证 → 构建 → 校验
./build.sh all
```

产物：

| 包 | 路径 | 大小 |
|---|---|---|
| Linux 通用包 | `dist/AOOSTAR-X-Community-linux-0.1.0.tar.gz` | ~25 MiB |
| 飞牛 fnOS 插件包 | `dist/AOOSTAR-X-Community-0.1.0-x86-飞牛专用.fpk` | ~25 MiB |
| 工程源码包 | `dist/AOOSTAR-X-Community-project-0.1.0-src.tar.gz` | ~19 MiB |

可选：把离线下载好的第三方依赖一起打进包

```bash
VENDOR=/path/to/vendor ./build.sh          # vendor/ 目录会被复制进包
```

---

## 5. Linux 通用包

```
AOOSTAR-X-Community-linux-0.1.0/
├── AOOSTAR-X-Community 启动脚本（设置 AOOSTAR_RESOURCES / PYTHONPATH 后 exec python3）
├── app/                 main.py + aoostar/ 包
├── resources/           模板 / 主题图 / 字体 / 默认配置
├── vendor/              可选：离线依赖
├── requirements.txt / install_deps.sh
├── create_service.sh    安装 systemd 服务
├── remove_service.sh    卸载 systemd 服务
└── README.txt
```

运行：

```bash
tar xzf dist/AOOSTAR-X-Community-linux-0.1.0.tar.gz
cd AOOSTAR-X-Community-linux-0.1.0
chmod +x AOOSTAR-X-Community
CONFIG_PATH=/etc/aoostar-x-community ./AOOSTAR-X-Community   # 后台: http://<IP>:5124
```

装成 systemd 服务（需 root）：`sudo ./create_service.sh`；卸载：`sudo ./remove_service.sh`。

环境变量：

| 变量 | 作用 |
|---|---|
| `CONFIG_PATH` | 配置目录（`Monitor3.json`） |
| `AOOSTAR_RESOURCES` | 资源目录（模板 / 主题图 / 字体） |
| `AOOSTAR_WEB_PORT` | 后台端口，默认 **5124**；设 `5123` 可改回官方端口 |
| `AOOSTAR_DISABLE_SERIAL` | 置 1 则只开后台、不连副屏（离线自检用） |
| `AOOSTAR_PYTHON` | 指定解释器（例如 venv 里的 python） |

---

## 6. 飞牛 fnOS 插件包（.fpk）

包结构与官方 1.3.6 fpk 逐项对齐（按 `/var/apps/AOOSTAR-X-Community/` 安装后的实际目录核对）：

```
AOOSTAR-X-Community-0.1.0-x86-飞牛专用.fpk     (tar.gz)
├── app.tgz              应用负载
│   ├── server/          程序本体（AOOSTAR-X-Community 启动脚本 + app/ + resources/）
│   ├── ui/              桌面图标（config + images/）
│   ├── www/             占位目录（官方包同样为空）
│   └── config/          privilege / resource
├── manifest             appname/version/service_port/install_type/checksum…
├── cmd/                 main + install/uninstall/config/upgrade 的 init/callback
├── config/              privilege（run-as: root）+ resource（共享目录声明）
├── wizard/              安装 / 卸载向导文案
├── ICON.PNG / ICON_256.PNG
```

安装后：脚本与清单落到 `/var/apps/AOOSTAR-X-Community/`，负载落到
`/usr/local/apps/@appcenter/AOOSTAR-X-Community/`，服务由 `cmd/main` 拉起
（`CONFIG_PATH=${TRIM_PKGETC} ${TRIM_APPDEST}/server/AOOSTAR-X-Community`）。

> ⚠️ **本工程没有把新 fpk 安装到这台 NAS**：官方插件（AOOSTAR-X）正在运行，
> 本工程生成的 fpk 未签名，且是否安装、何时安装由用户决定。
> 社区版 appname 与端口都与官方版不同，安装后两者可以并存。

**签名**：官方 fpk 由天钡用开发者证书签名。本工程生成的 fpk **未签名**
（等同于 fnOS 官方 `fnpack build --nosign` 的调试包）。若飞牛要求签名，
需要用户自备开发者证书后用 `fnpack cert import -key developer.key -crt developer.crt`
导入，再由 `fnpack build` 重新打包；本工程未内置任何证书。

**运行前提**：插件由 `cmd/main` 以 root 拉起 `server/AOOSTAR-X-Community`，
启动脚本会依次尝试 `python3` / `/usr/bin/python3` / `/usr/local/bin/python3`。
飞牛系统自带 Python 3.11，满足要求；Pillow 需要随包提供（见下一节）或系统已安装。

---

## 7. 验证

```bash
make verify          # 或 python3 src/verify.py
```

* **38 项逆向断言**（来自还原包，逐条保留）：协议常量、帧结构、RGB565 长度、
  切块数量、增量刷新、渲染尺寸与 PNG 输出、12 条 Flask 路由、登录页 / 配置页
  渲染、登录跳转、三语文案表、采集器。
* **工程化断言**：资源根目录绝对化、`resource_path()` 返回绝对路径、
  模板目录可定位、Web 后端可用、字体可解析、**字体字形覆盖（数字/拉丁/符号/中文
  不得是 .notdef 豆腐块）**、数字与拉丁字形彼此不同（排除"所有字符都渲染成同一个
  空心方框"）、中文可渲染、**文字按配置锚点对齐（水平/垂直均居中）**、
  **绘制类型按 `mode` 分派（文本元素数量正确）**、**每段文字区域都有实际墨迹**、
  **进度条按 `mode=3` 绘制成图片而不是文字**、**与原程序真实落笔位置逐项一致**、
  **日期文本格式与原程序一致**。
* **社区版身份与端口护栏**（0.1.0 新增）：默认端口是 5124、Web 后端默认端口一致、
  配置目录名与日志目录名与官方版区分、包内版本号与 `VERSION` 文件一致。

全部断言通过。

本次修复的已知缺陷：还原包 README 第 4 步把 `AOOSTAR_CARCHIVE` 写成相对路径时，
Flask 会按 `app.root_path` 解析模板目录，导致登录页/配置页三项失败。
现在 `config.resource_path()` 一律返回绝对路径，并新增 `AOOSTAR_RESOURCES`
用于打包场景；`AOOSTAR_CARCHIVE` 仍兼容但也走绝对化。

### 画面以「原程序」为基准

排版规则不是照着旧还原实现抄的，而是用**官方 1.3.6 程序自己跑出来的真实帧**
校准的：把官方包里的 PyInstaller 运行时解出来（`tools/pyi_extract.py` +
`tools/make_python_home.py` + `tools/py313run.c`），离线跑起原程序并拦截
`draw.text` 调用，得到每一段文字的真实落笔位置，存进
[`spec/reference_render.json`](spec/reference_render.json)。

据此修正了三处与原程序不一致的地方：

1. **文字按锚点居中**：原程序的水平对齐是
   `left → x`、`right → x + width − w`、其它 → `x + (width − w) / 2`，
   垂直一律 `y + (height − h) / 2`；配置里 `width/height` 通常是 0，
   此时就是「以 (x, y) 为中心居中」。旧还原实现因为 `and w` 的判空，
   把所有文字都退回成了左对齐 + 顶对齐 —— 这就是旧样张"布局乱"的真正原因。
2. **绘制类型看 `mode` 不看 `type`**：`mode` 才是 1=文本 2=扇形 3=进度条 4=指针，
   `type` 是数据源类型（1=整机指标 2=存储指标）。旧实现用 `type` 分派，
   把进度条画成了文字。
3. **图层合成与背景缩放**：原程序把每个元素画在独立透明图层上，
   再按墨迹包围盒裁剪合成；背景图只在尺寸不是 960×376 时才用 LANCZOS 缩放
   （旧实现每次都重采样，背景会发虚）。

产物结构校验：

```bash
make check           # 或 python3 tools/check_packages.py
```

会解包**三个**产物（Linux tar.gz / fpk / 源码包），逐项核对 manifest 字段、
cmd/config/wizard、ICON、app.tgz 内容、`manifest.checksum` 与 `app.tgz` 的 md5
是否一致，以及**包内权限位**（目录可进入、文件可读、启动脚本与 cmd 钩子必须带
可执行位——NAS 挂载点会把新文件强制成 000 模式，不归一化的话解压出来根本跑不了）。

产物**包内渲染**一致性校验：

```bash
make check-render    # 或 python3 tools/check_render.py
```

把两个包解开，用**包内自带的** resources 渲染一张样张，
与 `evidence/rendered_panel.png` 比 sha256 —— 这一项专门用来防
"工程里渲染正常、打包后字体没带上"这类问题。

### 离线自检（不连串口、不碰 5123/5124）

```bash
# 渲染样张（不连串口）
python3 src/main.py --render /tmp/panel.png

# 只开后台（不连串口），换端口避免与线上服务冲突
AOOSTAR_DISABLE_SERIAL=1 AOOSTAR_WEB_PORT=15124 python3 src/main.py
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:15124/        # 200
```

`AOOSTAR_DISABLE_SERIAL=1` 表示「只开后台、不连接副屏设备」，用于离线自检。
登录行为与官方一致：**口令错误返回 401**，口令正确才 302 跳转到 `/config`。
运行日志写在 `<CONFIG_PATH 目录>/aoostar-x-community-logs/app.log`（不是 stdout）。

---

## 8. 与官方 1.3.6 的差异

除 §0 的身份差异外，技术上的差异：

| 项 | 官方 | 本工程 |
|---|---|---|
| 源码形态 | 单文件约 5 800 行，打进 PyInstaller onefile | 11 个模块的源码工程，可读可改 |
| 打包 | PyInstaller onefile（182 MB 二进制） | 源码包 + 启动脚本（Linux 约 25 MB / fpk 约 25 MB） |
| 运行时 | 内嵌 CPython 3.13.3 + Flask/Pillow/psutil/pyserial | 系统 Python 3.9+；缺 Flask/psutil/pyserial 时走内置兜底 |
| 字体 | 内嵌 HarmonyOS（119 MB） | Noto Sans CJK SC Bold + DejaVu 兜底（OFL / Public Domain） |
| 后台鉴权 | 明文口令比对，监听 0.0.0.0:5123，无 TLS/CSRF | 同（**未做安全加固**，见下），端口 5124 |
| 协议 / 画面 | — | 与官方**字节级一致**（见 spec/ 与验证脚本） |

### 已知短板（沿袭官方版本，尚未加固）

1. 后台口令明文存储与比对；
2. Web 后台监听 `0.0.0.0:5124`，无 TLS / CSRF，限流只在内存；
3. 进程需 root（访问串口与温度传感器）；
4. 整帧仍按 15 360 次 write 下发（未做批量写优化）。

---

## 9. 逆向证据与工具

* `spec/` —— 从官方包运行时取出的协议常量、路由表、三语文案、代码对象清单；
  协议实现与文案表都是按这些证据逐项还原的。
* `tools/` —— 本次逆向自研的工具链，可完整复现分析过程
  （`pyi_extract.py` 解 PyInstaller、`pyz_to_pyc.py` 重建 PYZ、
  `make_python_home.py` 搭 CPython 3.13 运行时、`py313run.c` 宿主、
  `analyze_code.py` / `showfn.py` 反汇编等）。
* `evidence/rendered_panel.png` —— 还原实现渲染出的真实面板样张。

---

## 10. 许可与致谢

* 本工程代码：MIT。
* `resources/static/`、`resources/sys_img/`、`resources/Monitor3_*.json`、
  `packaging/fnos/` 下的图标与向导文案来自官方 AOOSTAR-X 1.3.6 安装包，
  版权归天钡 / 原作者所有，仅用于本机的兼容重建。
* `resources/fonts/NotoSansCJK-Bold.ttc`：SIL Open Font License 1.1。
* `resources/fonts/DejaVuSans*.ttf`：Bitstream Vera / Public Domain 授权。
* 官方程序与安装包：**仅作只读参考**，本工程未修改其中任何文件。

---

## 11. 版本控制（git）

本工程已初始化为独立 git 仓库（不是 fnOS 插件，不参与系统应用管理）。

```bash
cd /vol4/1000/nvme/Workspace/AOOSTAR-X-Community
git log --oneline          # 查看提交历史
git status                 # 查看工作区状态
```

* 仓库级 `user.name` / `user.email` 在 `.git/config` 里单独配置，不依赖全局配置。
* `.gitignore` 忽略：`__pycache__/`、`*.pyc`、`build/`、`vendor/`、`.venv/`、
  `*.egg-info/`、**`dist/`**`。
* **`dist/` 下的三个安装包保留在磁盘上，但不纳入版本跟踪**
  （每个 25 MB 左右的二进制包不适合进 git；需要归档时用 `make dist` 重新生成，
  或手工拷贝 `dist/` 目录）。
* `vendor/` 同理不入库（随包依赖是构建产物，`.gitignore` 里有说明）。
* `evidence/rendered_panel.png` 与 `spec/` 下的逆向证据**入库**：
  前者是渲染校验的基准哈希来源，后者是协议与排版规则的证据来源。
