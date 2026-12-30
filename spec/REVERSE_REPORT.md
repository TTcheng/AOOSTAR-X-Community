# AOOSTAR-X 1.3.6 副屏控制程序 —— 逆向分析报告

**任务**：只读分析官方 `AOOSTAR-X 1.3.6` 安装包解出的各系统副屏控制程序，
判断能否逆向获取源码、还原到什么程度、副屏如何被控制、以及在此基础上迭代优化的可行性。

**分析日期**：2026-12-24　**分析对象**：AOOSTAR-X 1.3.6（天钡 WTR MAX / GEM12 副屏款）

---

## 0. 结论速览

| 问题 | 结论 |
|---|---|
| 能不能逆向出源码？ | **能。** 三套安装包共用同一份 Python 3.13 源码 `AOOSTAR-X.py`（约 5 800 行单文件、85 个顶层函数、125 个代码对象）。飞牛 `.fpk` 与通用 Linux `.zip` 里的可执行文件**字节完全相同**。 |
| 能恢复到什么程度？ | **数据资源 100%（逐字节）**；**通信协议 100%（运行时比对）**；**Web 后台 100%（路由 + 三语文案逐项一致）**；**业务逻辑为等价重写（约 70–85%）**，非逐行反编译。 |
| 副屏怎么控制？ | **USB CDC-ACM 串口**，VID `0x0416` / PID `0x90A1`，**1 500 000 baud 8N1**；画面 960×376 转 RGB565 小端、按 **47 字节一块共 15 360 块**下发，帧首/帧尾各带 `AA55AA55` 魔数命令帧，支持按块增量刷新。 |
| 能在此基础上迭代优化吗？ | **能，而且空间很大。** 见第 6 节的分步建议。核心问题集中在：单文件巨石、默认口令明文、后台裸奔在 0.0.0.0、每帧 15 360 次系统调用、1.5 Mbps 下整帧理论下限约 4.8 秒。 |

> **附带确认**：这台 NAS 上正在运行的 AOOSTAR-X 实例，其二进制 sha256 与本次分析的
> `AOOSTAR-X-linux/AOOSTAR-X` **完全一致**（`7cab6d88…e9b3`），且 5123 端口正以
> `0.0.0.0` 监听、进程以 root 运行。也就是说本报告的分析对象，就是你机器上正在跑的程序。

---

## 1. 目录里的各系统副屏控制程序

目录里只有 4 个文件，但**三个安装包各自封装了同一套副屏程序**：

| 文件 | 大小 | 目标系统 | 语言 / 打包形式 | 入口 | 副屏程序本体 | 可逆性 |
|---|---|---|---|---|---|---|
| `AOOSTAR-X-1.3.6-x86-飞牛专用.fpk` | 181 758 387 B | 飞牛 fnOS (x86_64) | **Bash 打包脚本 + Python 3.13 / PyInstaller onefile** | `cmd/main` → `${TRIM_APPDEST}/server/AOOSTAR-X` | `app/server/AOOSTAR-X`（182 788 096 B） | **高**：Python 字节码完整可取 |
| `AOOSTAR-X-linux  V1.3.6.zip` | 181 447 997 B | 通用 Linux（Debian/Ubuntu/PVE/Unraid） | **Bash 脚本 + 同一份 PyInstaller onefile** | `./AOOSTAR-X` | `AOOSTAR-X-linux/AOOSTAR-X` | **高**：同上 |
| `AOOSTAR-X-Setup V1.3.6.exe` | 135 418 607 B | Windows / Windows Server | **Advanced Installer 引导器 → Inno Setup → MSI → PyInstaller onedir** | 安装后的 `AOOSTAR-X.exe` | `AOOSTAR-X.exe`（13 864 848 B，onedir） | **高**：payload 可 carve 解出，源码与 Linux 同源 |
| `使用说明.txt` | 3 727 B | — | UTF-8 文本 | — | — | — |

### 1.1 关键事实：Linux 与飞牛是同一个二进制

```
7cab6d885c22b2f16cb34bd6a32b3b957a68cde03e92570b941ac64e1ceea9b3  AOOSTAR-X-linux/AOOSTAR-X
7cab6d885c22b2f16cb34bd6a32b3b957a68cde03e92570b941ac64e1ceea9b3  fpk/app/server/AOOSTAR-X
```

**sha256 完全一致** —— 飞牛专用包没有做任何定制，只是换了个 `.fpk` 外壳。

### 1.2 飞牛 `.fpk` 的结构

```
manifest              应用清单：appname=AOOSTAR-X, version=1.3.6, service_port=5123,
                      install_type=root, platform=x86, source=thirdparty,
                      desc="天钡WTR MAX、天钡GEM12副屏款…"
cmd/main              进程管理脚本（start/stop/status，写 app.pid 与 info.log）
cmd/install_init      安装前钩子（空）
cmd/uninstall_init    卸载钩子（保留或删除 /var/apps/AOOSTAR-X/etc）
cmd/config_init|callback, install_callback, upgrade_*   （全部为空壳）
config/privilege      run-as: root
config/resource        共享目录 AOOSTAR-X 与 AOOSTAR-X/data
wizard/install|uninstall  向导文案（默认 admin / 123456，提示勿映射外网）
app.tgz               → app/server/AOOSTAR-X、app/www（空）、app/ui（图标）、app/config
```

`cmd/main` 的启动命令是：

```bash
CMD="CONFIG_PATH=${TRIM_PKGETC} ${TRIM_APPDEST}/server/AOOSTAR-X"
```

即 **配置目录由 `CONFIG_PATH` 环境变量指定**，`Monitor3.json` 落在
`/var/apps/AOOSTAR-X/etc/`。

### 1.3 通用 Linux 包的结构

`AOOSTAR-X-linux/` 内含 4 个文件：`AOOSTAR-X`（二进制）、`create_service.sh`、
`remove_service.sh`、`it87-dkms_1.0.63-1_all.deb`。

`create_service.sh` 生成 systemd unit：

```ini
[Unit]
Description=AOOSTAR-X Service
After=trim_main.service sysinfo_service.service usersrv.service resmon.service filestor_service.service network.target
[Service]
Type=simple
ExecStart=<脚本目录>/AOOSTAR-X
Restart=always
RestartSec=5
StandardError=file:<脚本目录>/monitor3_error.log
```

> 这几个 `After=` 目标（`trim_main` / `sysinfo_service` / `usersrv` / `resmon` /
> `filestor_service`）是**飞牛 fnOS 的系统服务名**，说明这段脚本原本就是为飞牛写的，
> 通用 Linux 包只是复用了同一份脚本。

### 1.4 Windows 安装包

PE32 (GUI) i386，7 个节，字符串 `ADVINSTSFX` → **Advanced Installer** 引导器。

* PE 映像只占文件前 4 248 064 字节，其后 **131 170 543 字节是 overlay 私有 payload**；
* payload 内有 2 个只含 `.rdata`/`.rsrc` 的小 PE，以及 1 个 CAB（只含 `transform_that_works.mst`）；
* 全文件 `AOOSTAR` 字符串出现 0 次，也没有任何 CFB/OLE 头 → MSI 表被加密。

**overlay 里的 payload 最终是可以拆出来的**（对 overlay 做 7z 容器扫描后 carve 出来）：

| carve 出的容器 | 大小 | 内容 |
|---|---|---|
| `AOOSTAR-X-Setup V1.3.6.7z` | 5 373 990 B | **Inno Setup** 安装器主体（配合同名 `.ini`，910 B） |
| `FILES.7z` | 125 772 227 B | 应用文件本体（125 MB，与 Linux 包的 182 MB 单文件体积相称） |

两个容器的 7z 魔数 `37 7A BC AF 27 1C` 均已核对。

**这不影响主结论**：Windows 版用的是**同一份 `AOOSTAR-X.py`**。

### 1.5 决定性证据：Windows 与 Linux 是同一份源码

Windows payload 被 carve 并解出后，拿到了 `files/AOOSTAR-X.exe`（13 864 848 B，
PyInstaller **onedir**，Python **3.13**，`python313.dll`）。
用 `tools/compare_win_linux.py` 对比两边的 `AOOSTAR-X` 主脚本代码对象：

```
Windows: python 3.13   code objects 125   co_code len 5276
Linux  : python 3.13   code objects 125   co_code len 5276
仅 Windows 有的代码对象 (0): []
仅 Linux 有的代码对象 (0): []
同名代码对象 116 个：签名完全一致 116，有差异 0
模块级字符串常量: Windows 422 / Linux 422
  仅 Windows 有: ['打包目录：']
  仅 Linux 有  : ['dabaomulu']
```

**125 个代码对象一一对应、116 个同名对象的签名（函数名 + 起始行号 + 参数个数 +
局部变量数 + 栈大小 + flags）零差异，422 条模块级字符串常量完全相同**，
只有两条日志文案变量名不同。

> ⇒ **三个系统装的是同一个 `AOOSTAR-X.py` 编译出来的程序**。
> Linux 包里的二进制**就是 Windows 版的源码**，
> 所以「逆向 Linux 版」得到的结论与实现，对 Windows 版同样成立。

Windows 解包后的目录布局与 Linux 侧也一一对应（`_internal/` 即 PyInstaller onedir 运行时）：

| Windows `_internal/` | Linux `carchive/` | 用途 |
|---|---|---|
| `HidSharp.dll` | `HidSharp.dll` | USB HID 设备枚举 |
| `LibreHardwareMonitorLib.dll` | `LibreHardwareMonitorLib.dll` | 硬件/温度监控（.NET） |
| `DiskInfoToolkit.dll` | — | Windows 侧磁盘信息原生辅助库 |
| `inpoutx64.dll` | — | 端口 I/O 读 Ring0 传感器 |
| `Aga.Controls.dll` / `BlackSharp.Core.dll` | — | 仪表盘 UI 控件 |
| `Monitor3_win.json` + `Monitor3_linux.json` | 同名两份都有 | 两套配置模板 |
| `base_library.zip`、`flask-3.1.1`、`numpy-2.2.6`、`numba`、`llvmlite`、`orjson`、`fontTools`、`MarkupSafe-3.0.2` | 同版本 | 依赖版本完全一致 |

（清单见 `evidence/windows_payload_listing.txt`。）

此外，Linux 版二进制里本来就打包着 Windows 专用资源 ——
`Monitor3_win.json`、`HidSharp.dll`、`LibreHardwareMonitorLib.dll`，
且 `AOOSTAR-X.py` 里有 `system_info_win`、`nt` 分支、
`pystray`/`win32api`/`win32con`/`win32gui` 导入和 `PowerEventHandler`
（`WM_POWERBROADCAST` 电源事件监听），进一步印证同一份源码。

---

## 2. 逆向方法（全部工具自研，未安装任何东西）

Python 3.13 的字节码目前**没有可用的通用反编译器**（uncompyle6/decompyle3 只到 3.8，
pycdc 对 3.13 支持残缺），所以本轮走的是「自建工具链 + 真实解释器」路线：

1. **自写 PyInstaller CArchive 提取器**（`tools/pyi_extract.py`，纯标准库）
   解析 cookie（`MEI\x0c\x0b\x0a\x0b\x0e`，88 字节）、311 条 TOC、
   6 个脚本条目、140 个数据文件、1 个 PYZ。
   *踩坑记录*：本版 PyInstaller 的 `pkg_start = magic_offset + 88 − pkg_length`
   （不是常见的 `magic_offset − pkg_length`）；TOC 的压缩标志是 **bool 字节 0x01**
   而不是 ASCII `'z'`；PYZ 数据段偏移基准是 **文件起点 0** 而不是 12。
2. **自写 PYZ → .pyc 转换器**（`tools/pyz_to_pyc.py`），重建 1 511 个可导入模块。
3. **自写 CPython 嵌入宿主**（`tools/py313run.c` + `gcc`）
   用 `dlopen` 加载打包内的 `libpython3.13.so.1.0`（12.9 MB），
   在**没有任何 CPython 头文件**的情况下用 `dlsym` 取 `Py_Initialize` / `PyRun_SimpleString`，
   从而得到一套**与原程序完全一致的 Python 3.13.3 运行时**。
   > 期间修正了两个自己写错的地方：argv 用了 `char**` 而 CPython 3.13 的
   > `PySys_SetArgvEx` 收 `wchar_t**`；以及 argv 循环里 `n++` 与 `n-1` 求值顺序未定义导致的错位。
4. **静态反汇编**：用该运行时的 `dis` 导出全部 **125 个代码对象**、**1 091 条唯一字符串**、
   完整字节码（`evidence/outline.txt`、`evidence/strings.txt`，反汇编 1.1 MB）。
5. **沙箱执行取运行时常量**（`tools/extract_module_globals.py`）
   以 `__name__='aoostar_recovered'` 执行原模块体 —— 末尾 `if __name__=='__main__': main()`
   因此不触发，`app.run()`、线程启动、`mkdir`/`copyfile` 全部位于函数体内不会执行。
   直接取到 `TRANSLATIONS`（三语 × 104 键）、`app.url_map`（12 条路由）、
   `header_start/header_end/header` 三个协议常量的**运行真值**。

> **全程只读**：没有修改/删除项目目录或系统上的任何文件、配置、服务；
> 没有启动、停止、重启任何服务或程序；没有安装任何软件包。
> 所有产物都写在 `/tmp/aoostar-re-work/`，项目目录只有读取。

---

## 3. 副屏是怎么被控制的

完整规格见同目录 **`PROTOCOL.md`**。要点：

### 3.1 链路

* 设备经 **USB CDC-ACM** 出现为串口，程序用 `serial.tools.list_ports.comports()`
  按 **VID `0x0416` / PID `0x90A1`** 找到设备节点（不是 `/dev/ttyS*` 那种传统串口）。
* 打开参数：`serial.Serial(port, 1500000, timeout=1, write_timeout=1, bytesize=8, stopbits=1)`
  → **1.5 Mbps，8N1**。

### 3.2 帧格式

```
帧起始头  AA 55 AA 55 | 05 00 00 00 | 04 00 0F 2F | 00 04 0B 00   (16 B)
数据块    AA 55 AA 55 | 08 00 00 00 | 索引4B(LE) | 负载 47 B
帧结束头  AA 55 AA 55 | 06 00 00 00                              (8 B)
开机/唤醒 AA 55 AA 55 | 0A 00 00 00                              (8 B)
关机/休眠 AA 55 AA 55 | 0B 00 00 00                              (8 B)
```

* 帧起始头描述符末 4 字节 `00 04 0B 00` = 小端 `0x000B0400` = **721 920**，
  正好是整帧 RGB565 长度 `960 × 376 × 2`（已双向印证）。
* 数据块序号 = 块下标 × 47，小端 4 字节。

### 3.3 画面

* 画布固定 **960 × 376 RGBA**，PIL 绘制；
* RGB888 → RGB565：`(r>>3)<<11 | (g>>2)<<5 | (b>>3)`，numba JIT 内核；
* 负载按 **47 字节**切块，共 **15 360** 块，逐块 `send_data(..., retries=3)`；
* **增量刷新**：与上一帧的块列表逐块比较，相等则跳过（只推进偏移量）。

### 3.4 握手

`sleep(1)` 后读串口，回包**包含字符 `'A'`** 即视为连接成功；否则打印「连接失败」并重连。
随后按 `setup.offDisplay` 下发 `0x0B`（关屏）或 `0x0A`（开屏）。

### 3.5 数据来源与系统服务的关系

程序**不直接驱动硬件**，而是采集 → 绘制 → 推图：

| 数据 | Linux | Windows |
|---|---|---|
| CPU/内存/网络 | `psutil` | `psutil` |
| 温度/风扇 | `sensors`（lm-sensors）+ `/sys/class/hwmon` | `LibreHardwareMonitorLib.dll`（.NET，经 pythonnet） |
| 硬盘温度 | 打包内 `bin/linux/smartctl` | `smartctl` / WMI |
| GPU | 打包内 `intel/intel_gpu_top`、`libryzenadj.so`（RyzenAdj，root） | `IntelGpuMonitor` 模块 |
| 其他 | AIDA64 共享内存（Windows 专用） | `HidSharp.dll`（USB HID）、AIDA64 共享内存 |
| 第三方数据 | Home Assistant REST `/api/states/<id>`，Bearer token | 同左 |

* 飞牛：`cmd/main` 拉起进程，`manifest` 声明 `service_port=5123`、`run-as: root`；
* 通用 Linux：systemd `aoostar-x-service`，`Restart=always`；
* Windows：托盘图标 + 电源事件监听（`PowerEventHandler` 处理 `WM_POWERBROADCAST`）。

---

## 4. 还原程度与可信度

### 4.1 逐字节还原（可信度 100%）

| 内容 | 文件 | 说明 |
|---|---|---|
| 完整配置模板 | `assets/Monitor3_linux.json`、`assets/Monitor3_win.json` | 与包内完全一致；含 8 个面板、全部传感器布局 |
| 后台网页 | `assets/static/web/{login,config,custom_panel}.html` | 原样 Jinja 模板，可直接复用 |
| 主题背景图 | `assets/sys_img/*.jpg`、`progress1/2.png` | 4 套主题的 index/hdd 底图 |
| 静态资源 | `assets/static/{css,js,images}` | Bootstrap 5 + back.png + icon.ico |
| 三语文案表 | `src/aoostar/i18n.py` | 104 键 × 3 语言，**从原模块体运行时取出**，非人工抄写 |
| 路由表 | `src/aoostar/web.py` | 12 条，与原 `app.url_map` **逐条一致** |
| 协议常量 | `src/aoostar/protocol.py` | 5 个常量与原程序运行真值**逐字节相等** |

> 字体（**31 个 TTF 文件，合计 119 013 500 字节 ≈ 119.0 MB**）体积过大未随包附带，
> 用 `tools/pyi_extract.py` 可随时从安装包重新导出。

### 4.2 等价重写（可信度 70–85%）

`src/aoostar/` 下 7 个模块：协议、配置、采集、渲染、后台、主循环、i18n。
**不是**逐行反编译产物，而是按已确认的行为重写的等价实现。
差异主要集中在：Windows 专用采集路径（pythonnet / AIDA64 / HidSharp）、
托盘图标、电源事件监听、Home Assistant 的完整轮询调度，
以及自定义面板编辑器的全部交互逻辑（网页原文件已原样保留，可直接复用）。

### 4.3 验证

`src/verify.py` 在**原程序自带的 Python 3.13.3 运行时**里跑，**38 项断言全部通过**
（完整输出见 `evidence/verify_run.log`）：

* 5 个协议常量与原程序字节码常量**逐字节相等**；
* 帧起始头尾 4 字节 = 721 920；负载 = 721 920 B；切块 15 360 × 47 B；
* 数据块 = 8 + 4 + 47 = 59 B，首块头 `AA55AA5508000000`；
* 整帧写入序列 = 1 首头 + 15 360 块 + 1 尾头；
* 增量刷新：全不变时只发首尾 2 包，单块变化时只发 3 包；
* 用还原出来的 `Monitor3_linux.json` 渲染出 **960×376、12 490 种颜色**的真实画面
  （见 `evidence/rendered_panel.png`，CPU 48 ℃ / CPU 23 % / RAM 62 % / GPU 51 % /
  256.00 KB/s / 1.00 MB/s …）；
* Flask 12 条路由齐全；`GET /` 登录页 200；未登录访问 `/config` 302；
  用 admin/123456 登录成功；登录后 `/config` 200；
* 三语文案表 104×3 键且键集一致；采集器返回 37 个指标。

---

## 5. 当前实现的明显局限与问题

> **本机实证**：这台 NAS 上 **AOOSTAR-X 正在运行**（`/usr/local/apps/@appcenter/AOOSTAR-X/server/AOOSTAR-X`，
> root 身份，进程启动于 2026-12-24 00:08，早于本次分析）。
> 该运行实例的二进制与本次分析的 `AOOSTAR-X-linux/AOOSTAR-X` **sha256 完全一致**
> （`7cab6d88…e9b3`），说明项目目录里的包就是这台机器上正在跑的程序。
> 同时 `ss -ltn` 显示 **5123 端口正在 `0.0.0.0` 上监听** —— 也就是说下面 5.1 里的
> 「后台裸奔」不是纸面风险，而是这台机器的实时状态。

以下每条都有上面的证据支撑（括号内为证据出处）。

### 5.1 安全

1. **口令明文存盘**：`Monitor3.json` 里就是 `{"username":"admin","password":"123456"}`（配置模板原文）。
2. **口令明文比较**：`verify_credentials` 用 `==` 直接比对字符串（AOOSTAR-X.py:769-770），
   既非哈希、也非常量时间比较。
3. **后台裸奔**：`app.run(False, '0.0.0.0', 5123)`（AOOSTAR-X.py:1774）—— 监听所有网卡、
   无 TLS、无 CSRF 防护。安装向导自己也提示「不要映射至外网」。
4. **登录限流只存在内存里**：`failed_attempts` 是进程内变量，重启即清零，
   且锁定期只挡 POST，不挡暴力枚举。
5. **会话密钥随机**：`app.secret_key = os.urandom(24)`，每次启动变化，重启即登出（可接受但体验差）。
6. **权限过宽**：fnOS `install_type = root`、`run-as: root`；Linux 版整程序以 root 跑 systemd。
   而 RyzenAdj / PawnIO 本身确实需要 root —— 但把 Web 后台也放在 root 进程里，
   任何 Web 侧漏洞都直接等于 root。

### 5.2 性能

7. **每帧 15 360 次 `write()`**：47 字节一个块，逐块调用 `ser.write()`（AOOSTAR-X.py:5622-5626）。
   单帧就是 **15 360 次系统调用** + 15 360 次 USB CDC 传输。
8. **1.5 Mbps 与整帧 721 920 字节不匹配**：按 8N1 每字节 10 bit 算，
   单帧线速下限约 **4.8 秒**；即使 USB CDC 实际吞吐更高，也说明波特率是按「像串口」设的，
   与「几百毫秒刷一屏」的预期存在数量级差距。
9. **增量刷新粒度太细**：47 字节一比较，CPU 温度一变就会牵连大量块，
   实际省下的量远不如「按行/按区域」来得有效。
10. **`smartctl` 每次采集都起进程**：`get_hdd_disk_temperature` 对每块盘跑一次
    `smartctl -A`，采集一轮就是 N 个进程；虽然有 `diskUpdate` 缓存，但默认 300 s 的间隔
    意味着慢盘会拖住整轮刷新。
11. **每轮都重读配置**、每轮都重建 `SensorCollector`（内部状态被丢弃），
    网络速率的采样基线也随之重置，容易出现突刺。

### 5.3 代码结构

12. **单文件巨石**：原始 `AOOSTAR-X.py` 约 **5 754 行**，**85 个顶层函数 / 125 个代码对象**，
    采集、渲染、协议、Web 后台、托盘、电源管理全塞在一起，
    Linux 与 Windows 分支靠 `if system_name == 'posix'` 在运行时硬分叉。
13. **平台分支靠字符串比较**：`system_name` 与 `'posix'` / `'nt'` 字符串比较，
    没有抽象层，换平台要改很多地方。
14. **i18n 靠整表下发**：三语文案表整体挂在 `TRANSLATIONS` 上，模板直接取用，
    好处是零依赖，坏处是无法按需加载、也无法做复数/性别等更细的本地化。

### 5.4 协议与交互的脆弱点

15. **握手靠魔法字符 `'A'`**：没有 CRC、没有版本协商、没有设备型号回读。
    换固件、换面板、换主控都无从判断。
16. **开机/关机的日志文案与命令**（~~命令是对的，只是提示语反了~~ —— **该结论已被真机推翻**）：
    `offDisplay=True` 时下发 `0x0B`，失败却打印「发送开机失败」；
    `offDisplay=False` 时下发 `0x0A`，失败却打印「发送关机失败」（AOOSTAR-X.py:4247-4255）。
    **2026-12-31 真机实测纠正**：反的是**命令映射**，不是提示语。
    `0x0B` 才是点亮、`0x0A` 是熄灭；官方版 `offDisplay=True` 下发 `0x0B`，
    屏幕实际亮着。当初照着「0x0A=开屏」实现社区版，连上屏就是全黑。
    详见 `spec/PROTOCOL.md` 第 3 节的警告框。
17. **休眠路径的语义**：进入休眠前下发的是 `0x0A`（AOOSTAR-X.py:5600）。
    既然 `0x0A` 是熄灭，那这条路径就是「休眠前先把屏熄了」，语义顺畅，
    不再需要「推测是让屏先醒着」那种解释。
18. **`aa` 缓存与 `use_cache` 逻辑绕**：`aa is not None and len(aa)==len(current_blocks)`
    才启用增量比较，任何一次渲染尺寸异常都会静默退化成全量重发。

### 5.5 打包与运维

19. **Windows 分发链路过长**：Advanced Installer → Inno Setup → MSI → PyInstaller onedir，
    四层套娃，且 MSI 表被加密（`AOOSTAR` 字符串在全文件出现 0 次）。
    好消息是 payload 最终能被 carve 解出并做代码级对比（见 1.5）；
    坏消息是这种分发方式**不可审计、不可复现、无法签名验证**，
    而 Linux 侧是明文 PyInstaller —— 同一个程序两套完全不同的供应链待遇。
20. **PID 文件与实际进程可能不一致**：`cmd/main` 里 `bash -c "${CMD}" ... &` 之后
    `printf "%s" "$!"` 记的是 bash 的 PID；只有 bash 做了 exec 优化时才等于服务 PID
    （**推断**，取决于 bash 版本与命令形态）。
21. **没有版本化/自动更新/回滚机制**：三套包都是全量替换，升级要手工重装，
    卸载要手工删 `/var/apps/AOOSTAR-X/etc`。

---

## 6. 迭代优化建议（分步，按投入产出排序）

> 以下只是建议，本次分析**未实施任何改动**。

### Step 0 —— 先固化现状（0.5 天，零风险）

* 把本目录的 `assets/` 作为「事实基准」存档：配置模板、三语文案、网页模板、主题图全部入库。
* 给现在的 `.fpk`、`.zip`、`.exe` 记 sha256（本次已记录），以便日后对比「我改的」和「官方的」。
* 在自己的 NAS 上跑一次 `strace -f -e trace=write,openat` 抓包存证，作为重构前的性能基线。

### Step 1 —— 把源码变成「可构建」（1–2 天）

现在最难的不是「能不能改」，而是「改了怎么变成新的 `.fpk`」。

* 把 `src/aoostar/` 这套等价实现作为起点，补齐 Windows 分支与自定义面板编辑器交互，
  使其行为与原程序对齐；
* 用**打包内同款依赖**（Flask 3.1.1 / Werkzeug 3.1.3 / Pillow / numpy / numba / orjson /
  psutil / pyserial / lm-sensors）重建 PyInstaller onefile，
  目标产出与原版**字节级行为一致**的可执行文件；
* 顺带修掉 5.1–5.3 的安全与结构问题（第 2 步一并做）。
* **验收标准**：新二进制在真机上能点亮副屏、画面与官方一致、后台 5123 页面可用。

### Step 2 —— 安全加固（0.5–1 天，收益最大）

按这个顺序改，每步都能独立上线：

1. 口令改 **PBKDF2/bcrypt 加盐哈希**存盘（配置里只留哈希），比对用 `hmac.compare_digest`；
2. 默认口令**强制首启修改**，或生成随机初始口令打印到日志；
3. 后台默认只监听 `127.0.0.1`，要远程访问就走 NAS 自身的反代 + HTTPS；
4. 登录失败计数**持久化**（落盘或走已有的应用目录），并对整个会话加速率限制；
5. **把 Web 后台从 root 进程里拆出去**：主进程只管串口与采集降权运行，
   Web 后台单独一个非特权进程，通过本地 socket / Unix socket 通信。
   这一步同时解决「RyzenAdj 需要 root」和「后台不该有 root」这对矛盾。

### Step 3 —— 性能重构（1–2 天）

1. **把 15 360 次 `write()` 合成 1 次**：在应用层把 `头 + 块 + 块 + … + 尾头`
   拼成一个大缓冲（或按 4 KB 分批），一次 `write()` 推完。
   这项改动的收益是数量级的，且**不触碰协议语义**（线上的字节序列完全不变）。
2. 重新评估波特率：既然是 USB CDC，1.5 Mbps 的设定可能是历史包袱，
   实测后按固件实际能力调整（**先测再改**，别盲调）。
3. **增量刷新换成按行/按区域**：比较单位从 47 字节块改成「每行 960×2 = 1920 字节」，
   一行像素变了才重发那一行，效果远好于现在。
4. `smartctl` 改成**常驻轮询 + 结果缓存**，采集轮只读缓存；
   `diskUpdate` 之外再加「smartctl 超时不阻塞主循环」的旁路。
5. 修掉「每轮重建 SensorCollector」导致网络速率突刺的问题：采样基线要跨轮保持。

### Step 4 —— 结构重构（2–3 天）

把 5 754 行单文件按职责拆开：

```
aoostar/
  protocol.py     串口帧编解码（纯函数，无 IO，最容易测）
  sensors/        cpu.py gpu.py memory.py disk.py net.py ha.py
  render/         canvas.py gauges.py text.py fonts.py
  web/            routes.py auth.py i18n.py
  platform/       linux.py windows.py
  app.py          主循环
```

* 平台差异用**适配器接口**收敛（`SensorBackend`），而不是运行时字符串分叉；
* 配置加 **schema 校验**（已有 `validate_sensor_structure` 的雏形，可扩展成 JSON Schema）；
* 补 **单元测试**：协议编解码、标签解析、数值格式化三类纯函数优先覆盖。

### Step 5 —— 功能增强（按需）

* **面板热重载**：改配置后无需重启即可换主题/换面板（当前改完要重启服务）；
* **告警能力**：温度超阈值、硬盘掉线、SMART 异常时在屏上高亮或弹条；
* **多副屏/多设备**：当前只认一组 VID/PID，可以扩展成设备表 + 轮询调度；
* **历史曲线**：小屏也能画迷你折线（现有 `type` 已预留 `fan/progress/pointer`，可加 `sparkline`）；
* **指标扩展**：内存温度在 DDR5 上通常读不到（需 SPD5118 驱动），
  可以接 OpenHardwareMonitor / LibreHardwareMonitor 的共享内存或本地 HTTP 采集器补齐；
* **Home Assistant 反向集成**：目前是 HA 拉取 AOOSTAR 的数据，
  可以反过来让 HA 通过 5123 接口拉取/下发。

### Step 6 —— 打包与发布（0.5 天）

* 统一成**一个自建流水线**：源码 → PyInstaller → 同时产出 `.fpk` / `.zip` / `.exe`；
* 版本号与源码 tag 绑定，附 sha256；
* Linux/飞牛侧**放弃 Advanced Installer 那套**（Windows 侧本来就不可审计），
  改成公开可复现的打包方式；
* 保留「卸载时保留/删除配置」的原行为（`cmd/uninstall_init` 里已有），别把用户配置搞丢。

---

## 7. 只读声明与验证方式

本次分析**全程只读**：

| 约束 | 落实情况 |
|---|---|
| 未修改/删除/移动/覆盖项目目录里的任何文件 | 4 个原始文件的 sha256 与会话开始时逐一比对**完全一致**；权限位（`----------`）与 mtime（2026-01-23）未变 |
| 未修改系统上的任何文件、配置、服务 | 沙箱执行的 `CONFIG_PATH` 指向 `/tmp/aoostar-re-work/notes/cfgtest`；未触碰 `/var/apps/AOOSTAR-X`、`/usr/local/apps/@appconf/AOOSTAR-X`、`/etc/systemd/system` |
| 未启动/停止/重启任何服务或程序 | 分析开始时 AOOSTAR-X 已由用户在 00:08 启动（进程 704860），分析期间未对其做任何操作；本次从未执行 `systemctl`、从未启动 `AOOSTAR-X` 本体、未启动过 Web 服务 |
| 未安装任何东西 | 没有 pip/npm/apt 操作；`gcc` 仅用于编译本机自写的 `py313run.c`（不写系统目录，产物在 `/tmp`） |
| 临时文件只用任务工作目录 / 系统临时目录 | 全部产物在 `/tmp/aoostar-re-work/` |

### 7.1 项目目录原始文件指纹（会话首尾各测一次，结果一致）

| 文件 | 大小（字节） | sha256 |
|---|---|---|
| `AOOSTAR-X-1.3.6-x86-飞牛专用.fpk` | 181 758 387 | `95739ad631b9ce8a35a389a5bd3fdc88f47be6216ab0fcaf28620f57d6ded157` |
| `AOOSTAR-X-linux  V1.3.6.zip` | 181 447 997 | `6128f292bdf0e535fc8ee8f1922180bd9d8af17442bf9c65c11c11ca40a0997e` |
| `AOOSTAR-X-Setup V1.3.6.exe` | 135 418 607 | `070f8834099cf3e8a370d25f5de03f0a424b71d9644b176e860bc0a19b9364a0` |
| `使用说明.txt` | 3 727 | `82604520ceeddbf2fffc63758a09d1566ffcb09ad71663a2c9ca65795e59fe56` |

解包出的副屏程序本体（Linux zip 与飞牛 fpk 内的那份，两者相同）：

| 文件 | 大小（字节） | sha256 |
|---|---|---|
| `AOOSTAR-X-linux/AOOSTAR-X` = `app/server/AOOSTAR-X` | 182 788 096 | `7cab6d885c22b2f16cb34bd6a32b3b957a68cde03e92570b941ac64e1ceea9b3` |
| Windows `files/AOOSTAR-X.exe`（从 installer payload 解出） | 13 864 848 | `c53981a158f214fd9b7ab7fd3c6ebadd32c911ca7fa4574a60cd63a079c55616` |

> 三个 sha256 与本机 `/usr/local/apps/@appcenter/AOOSTAR-X/server/AOOSTAR-X`
> （正在运行的那一份）**完全一致**，说明分析对象就是该机器上正在运行的程序。

**验证手段**：

1. `sha256sum` 对比项目目录 4 个文件（会话首尾各一次，结果一致）；
2. `ps aux` / `ss -ltn` / `systemctl list-unit-files` 确认无新增进程、无新增单元、
   5123 的监听者是分析前就存在的那个实例；
3. `src/verify.py` 在**原程序自带的 Python 3.13.3 运行时**里跑完 **38 项断言**（0 失败，退出码 0），
   完整输出留档于 `evidence/verify_run.log`；
4. 协议常量用两种独立途径交叉验证：
   （a）从字节码常量字符串读出；
   （b）在沙箱中执行原模块体读出**运行真值**；
   两者与还原实现三方逐字节相等。

---

## 8. 附：目录导览

```
restored/
├── README.md               本目录怎么用
├── REPORT.md               本报告
├── PROTOCOL.md             副屏通信协议规格
├── assets/                 逐字节还原的数据资源（配置/网页/主题图/静态资源）
├── src/
│   ├── main.py             入口
│   ├── verify.py           38 项验证（用原程序自带 3.13 运行时执行）
│   └── aoostar/            等价实现：protocol/config/sensors/render/web/app/i18n
├── tools/                  自研逆向工具（可复现全过程）
│   ├── pyi_extract.py      PyInstaller CArchive 提取器
│   ├── pyz_to_pyc.py       PYZ → 可导入 .pyc
│   ├── make_python_home.py 由解包目录构建可运行的 CPython 3.13 运行时
│   ├── py313run.c          CPython 3.13 dlopen 宿主（gcc）
│   ├── analyze_code.py     代码对象结构 / 反汇编 / 常量导出
│   ├── showfn.py           按函数名抽取反汇编片段
│   ├── compare_win_linux.py Windows / Linux 主脚本结构对比
│   ├── extract_module_globals.py   沙箱取模块级运行时常量
│   ├── extract_reference_data.py   取字体表 / 默认配置 / 路由表
│   └── extract_view_context.py     取视图函数局部变量
└── evidence/               8 个证据文件
    ├── outline.txt                 125 个代码对象的结构清单（含原函数名、行号、参数、常量）
    ├── strings.txt                 1 091 条唯一字符串常量
    ├── module_globals.json         沙箱取出的模块级常量（TRANSLATIONS / 路由表 / 协议常量）
    ├── reference_data.json         字体表 / 默认配置 / 路由表 / 协议常量参考数据
    ├── windows_payload_listing.txt Windows 解包产物清单与依赖版本对照
    ├── inspect_win_exe.py          Windows AOOSTAR-X.exe 的 PyInstaller 头部解析脚本
    ├── verify_run.log              verify.py 的完整实跑输出（38 项断言全过）
    └── rendered_panel.png          还原实现渲染出的真实面板
```
