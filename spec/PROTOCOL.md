# AOOSTAR-X 副屏控制程序 —— 副屏通信协议规格

> 来源：AOOSTAR-X 1.3.6 打包字节码（CPython 3.13）的静态反汇编 +
> 在沙箱中执行原模块体取得的运行时常量。协议常量已逐字节比对确认。

## 1. 物理链路

| 项 | 值 | 证据位置 |
|---|---|---|
| 传输介质 | USB CDC-ACM 串口（`/dev/ttyUSB*` / `/dev/ttyACM*`） | `serial.tools.list_ports.comports()` |
| USB VID | `1046`（`0x0416`） | AOOSTAR-X.py:4211 `vid = 1046` |
| USB PID | `37025`（`0x90A1`） | AOOSTAR-X.py:4212 `pid = 37025` |
| 波特率 | `1500000` | AOOSTAR-X.py:4242 `serial.Serial(port, 1500000, ...)` |
| 数据位/停止位 | 8 / 1（8N1，无校验） | 同上 `bytesize=8, stopbits=1` |
| 读/写超时 | 1 s / 1 s | 同上 `timeout=1, write_timeout=1` |
| 端口自动发现 | 按 VID/PID 匹配 `comports()`，取 `.device` | AOOSTAR-X.py:102 `find_serial_port_by_vid_pid` |

## 2. 帧通用格式

所有帧以 4 字节魔数 `AA 55 AA 55` 开头，随后 1 字节命令码 + 3 字节保留（0）。

```
+--------+--------+--------+--------+--------+--------+--------+--------+------+
| AA     | 55     | AA     | 55     | CMD    | 00     | 00     | 00     | 数据 |
+--------+--------+--------+--------+--------+--------+--------+--------+------+
```

## 3. 命令码

| 命令码 | 名称 | 字节 | 触发时机 |
|---|---|---|---|
| `0x05` | 帧起始头 | `AA55AA550500000004000F2F00040B00`（16 字节） | 每帧画面推送前 |
| `0x08` | 数据块 | `AA55AA5508000000` + 4 字节序号 + 负载（≤47 字节） | 首帧 15360 次；之后仅下发变化的块 |
| `0x06` | 帧结束头 | `AA55AA5506000000`（8 字节） | 每帧画面推送后 |
| `0x0A` | **关机 / 休眠** | `AA55AA550A000000`（8 字节） | 连接时 `setup.offDisplay = true` |
| `0x0B` | **开机 / 唤醒** | `AA55AA550B000000`（8 字节） | 连接时（屏要开）；系统进入休眠前 |

> ⚠️ **这两个命令的语义与直觉相反，早期逆向时标反过，已由真机修正。**
> 2026-12-31 实测：官方版配置 `offDisplay=True` 时下发 `0x0B`，屏幕亮着正常显示；
> 按「0x0A=开屏」写的社区版下发 `0x0A`，屏幕全黑；同一端口同一帧改用 `0x0B`
> 后立刻恢复。所以 **`0x0B` 才是点亮、`0x0A` 是熄灭**。
> 症状识别：屏黑但串口正常、握手正常、帧计数在涨 —— 就是这对命令反了。

> 帧起始头的 8 字节描述符 `04 00 0F 2F 00 04 0B 00` 中，
> **末 4 字节 `00 04 0B 00` 为小端 uint32 = 721920**，恰等于整帧 RGB565 负载长度
> （960 × 376 × 2），此点已由常量与算式双向印证。
> 其余字段的精确语义未能仅凭静态证据定论（`0x2F` = 47 与分块长度一致）。

## 4. 画面数据格式

| 项 | 值 |
|---|---|
| 分辨率 | 960 × 376（固件写死，非配置项） |
| 像素格式 | RGB565，**小端**（`astype('<u2')`） |
| 颜色转换 | `((r >> 3) << 11) \| ((g >> 2) << 5) \| (b >> 3)`（numba 内核） |
| 整帧负载 | 721 920 字节 |
| 分块长度 | 47 字节 |
| 块数 | 15 360 |
| 块序号 | 4 字节小端 = 块下标 × 47 |

### 单个数据块

```
+--------+--------+--------+--------+--------+--------+--------+--------+\
| AA     | 55     | AA     | 55     | 08     | 00     | 00     | 00     |  帧头 8 字节
+--------+--------+--------+--------+--------+--------+--------+--------+\
| 索引 4 字节（小端 = idx*47）                                          |  +\
+-------------------------------------------------------------------+   | 负载 47 字节
|                        RGB565 像素数据 ...                          |  +/
+-------------------------------------------------------------------+
```

## 5. 一次刷屏的完整序列

```
① AA55AA550500000004000F2F00040B00        帧起始头
② AA55AA5508000000 + idx(0)  + 47B      数据块 0
③ AA55AA5508000000 + idx(1)  + 47B      数据块 1
   ... 共 15360 块，未变化的块会被跳过 ...
④ AA55AA5508000000 + idx(15359) + 47B   末块
⑤ AA55AA5506000000                     帧结束头
```

**增量刷新**：原程序保存上一帧的块列表 `aa`，逐块比较，
相等则跳过（只推进字节偏移），不等才实际下发。
注意比较粒度是 47 字节，不是像素或整行。

## 6. 连接握手

1. 枚举串口，按 VID/PID 找到设备节点。
2. `serial.Serial(port, 1500000, timeout=1, write_timeout=1, bytesize=8, stopbits=1)`。
3. `sleep(1)` 后 `ser.read(ser.in_waiting)`：
   - 回包中**包含字符 `'A'`** → 打印「成功连接」；
   - 否则打印「连接失败」，关闭串口，等待 1 s 后重试。
4. 随后按 `setup.offDisplay` 下发 `0x0A`（关屏）或 `0x0B`（开屏）。

> 本工程（社区版）在读不到 `'A'` 时会补发一帧开/关屏命令作探测再读一次
> （见 `src/aoostar/protocol.py` 的 `handshake`）；官方原程序只读不写。
> 该探测帧不属于 §5 的刷屏序列，抓包比对时会多出这一帧。
>
> 握手靠一个魔法字符 `'A'`，没有 CRC / 校验和 / 序号应答，
> 无法确认设备型号与固件版本，也无法区分「旧固件」和「新固件」。

## 7. 与系统服务的交互（官方 1.3.6 的部署方式，非本工程）

> 本节描述的是**官方 1.3.6 安装包**的部署形态（5123 端口、`aoostar-x-service.service`、
> Windows 托盘）。本工程（社区版 0.3.0）的部署方式不同：Linux 包监听 5124、systemd
> 服务名 `aoostar-x-community.service`、飞牛插件走统一网关的 Unix Socket 且不占任何
> TCP 端口，详见仓库根 `README.md`。

| 平台 | 交互方式 |
|---|---|
| 飞牛 fnOS | `.fpk` 包：`cmd/main` 用 `CONFIG_PATH=${TRIM_PKGETC} ${TRIM_APPDEST}/server/AOOSTAR-X` 拉起进程，写 `app.pid` / `info.log`；`manifest` 声明 `service_port = 5123`、`install_type = root` |
| 通用 Linux | `create_service.sh` 生成 `/etc/systemd/system/aoostar-x-service.service`（`After=trim_main.service sysinfo_service.service usersrv.service resmon.service filestor_service.service`，`Restart=always`），`remove_service.sh` 卸载 |
| Windows | Advanced Installer 安装包，带托盘图标（pystray/win32）与电源事件监听（`WM_POWERBROADCAST`）；后台同样是 5123 端口的 Flask |

副屏程序本身**不与内核驱动直接交互**：
温度/风扇等数据由 lm-sensors（`sensors` Python 包）、`smartctl`（打包内 `bin/linux/smartctl`）、
`intel/intel_gpu_top`、`libryzenadj.so`、Windows 侧 `LibreHardwareMonitorLib.dll` /
`HidSharp.dll` / AIDA64 共享内存采集，再由程序绘制成图片推给副屏。

## 8. 配置与刷新节奏（`Monitor3.json` → `setup`）

| 键 | 默认 | 含义 |
|---|---|---|
| `type` | `1` | 机型（1=WTR MAX / 2=GEM12），设置页显示用 |
| `controlParams` | `true` | 是否允许改监控参数 |
| `controlDiskTemp` | `true` | 是否监控硬盘温度 |
| `offDisplay` | `true` | 连接时是否下发 `0x0A` 关屏 |
| `switchTime` | `"30"` | 面板轮换间隔（秒） |
| `diskUpdate` | `300` | 硬盘温度轮询周期（秒），避免频繁唤醒硬盘 |
| `customPanel` | `false` | 使用 `custom_panels.json` 里的自定义面板 |
| `language` | `0` | 0=中文 1=English 2=日本語 |
| `theme` | `0` | 0 默认 / 1 赛博朋克 / 2 星际穿越 / 3 卡通像素 |
| `operationMode` | `0` | 0 平衡 / 1 性能 / 2 节能 / 3-5 = 30W/20W/10W |
| `ha_url` / `ha_token` | 空 | Home Assistant 数据源 |
| `refresh` | `1` | 刷新标记 |

## 9. 传感器标签词表

```
cpu_percent   cpu_temperature   gpu_core   gpu_temperature
memory_usage  memory_Temperature   motherboard_temperature
net_download_speed   net_upload_speed   net_ip_address   DATE_m_d_h_m_2
storage_hdd[N]['temperature']   storage_hdd[N]['used']
storage_ssd[N]['temperature']   storage_ssd[N]['used']
```

带 `['...']` 的标签由正则 `^([\w-]+)\['([^']+)'\]$` 解析出 (数据源, 子项)。
