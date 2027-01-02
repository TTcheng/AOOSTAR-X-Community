"""AOOSTAR-X-Community 副屏串口协议（逆向还原自官方 AOOSTAR-X.py，字节级精确）。

证据来源：AOOSTAR-X.py（PyInstaller 打包的 Python 3.13 字节码）中
`main()` 的反汇编，常量与调用序列逐条对应，见 evidence/。

链路参数（AOOSTAR-X.py:4242）
    serial.Serial(port, 1500000, timeout=1, write_timeout=1, bytesize=8, stopbits=1)
    → 1500000 baud，8 数据位，1 停止位，无校验，1 秒超时

设备识别（AOOSTAR-X.py:4211-4212）
    vid = 1046 (0x0416), pid = 37025 (0x90A1)
    通过 serial.tools.list_ports.comports() 按 vid/pid 匹配设备节点。

帧结构
    帧起始头  AA 55 AA 55 | 05 00 00 00 | 04 00 0F 2F | 00 04 0B 00   (16 字节)
    帧结束头  AA 55 AA 55 | 06 00 00 00                              (8 字节)
    数据块    AA 55 AA 55 | 08 00 00 00 | <4 字节 LE 序号> | <≤47 字节负载>
    开机/唤醒 AA 55 AA 55 | 0A 00 00 00                              (8 字节)
    关机/休眠 AA 55 AA 55 | 0B 00 00 00                              (8 字节)

    帧起始头描述符中最后 4 字节 `00 04 0B 00` 为小端 uint32 = 721920，
    正好等于整帧 RGB565 负载长度 960 × 376 × 2。
"""

from __future__ import annotations

import struct
from typing import Iterable, Iterator, List, Sequence

# ---------------------------------------------------------------- 基本常量

MAGIC = b"\xaa\x55\xaa\x55"

CMD_FRAME_START = 0x05
CMD_FRAME_END = 0x06
CMD_DATA_BLOCK = 0x08
#: 屏点亮 / 熄灭。**注意：0x0A 是熄灭、0x0B 才是点亮** —— 与直觉相反，
#: 也与 `spec/` 里早期逆向时的猜测相反。
#:
#: 真机实测（2026-12-31）：官方版配置 `offDisplay=True` 时下发 `0x0B`，
#: 屏幕**亮着正常显示**；社区版按「0x0A=开屏」下发 `0x0A`，屏幕**全黑**。
#: 把同一个端口、同一帧画面改用 `0x0B` 下发，屏幕立刻恢复 —— 语义确证。
#:
#: 逆向报告当时把这对命令标成「0x0A 开屏 / 0x0B 关屏」，还认为
#: 「命令本身是对的，只是日志文案反了」（见 spec/REVERSE_REPORT.md 第 16 条）。
#: 那个判断是错的：命令本身就反了，日志文案反而是对的。
#: 排查时注意：屏黑、但串口一切正常、帧也在推，就是这对命令反了。
CMD_DISPLAY_ON = 0x0B
CMD_DISPLAY_OFF = 0x0A

#: 屏幕逻辑分辨率（固件写死，非配置项）
SCREEN_WIDTH = 960
SCREEN_HEIGHT = 376

#: 单个 RGB565 数据块的负载长度，来自 AOOSTAR-X.py 的常量 47
CHUNK_SIZE = 47

#: 整帧负载字节数：960 * 376 * 2
FRAME_PAYLOAD_BYTES = SCREEN_WIDTH * SCREEN_HEIGHT * 2

#: 整帧拆成的块数：721920 / 47 == 15360
FRAME_BLOCK_COUNT = FRAME_PAYLOAD_BYTES // CHUNK_SIZE

#: 每块前面的 4 字节序号 = 块下标 × CHUNK_SIZE（小端）
BLOCK_INDEX_BYTES = 4

#: USB 设备标识
USB_VID = 1046
USB_PID = 37025

#: 串口参数
BAUDRATE = 1500000
TIMEOUT = 1
WRITE_TIMEOUT = 1
BYTESIZE = 8
STOPBITS = 1


def _frame(cmd: int) -> bytes:
    """构造 8 字节命令帧：MAGIC + cmd + 3 字节保留。"""
    return MAGIC + bytes((cmd, 0, 0, 0))


#: 帧起始头。描述符沿用原程序字节，未作任何改动。
FRAME_START = MAGIC + bytes((CMD_FRAME_START, 0, 0, 0)) + bytes((0x04, 0x00, 0x0F, 0x2F)) + struct.pack(
    "<I", FRAME_PAYLOAD_BYTES
)

#: 帧结束头
FRAME_END = _frame(CMD_FRAME_END)

#: 开机 / 唤醒
DISPLAY_ON = _frame(CMD_DISPLAY_ON)

#: 关机 / 休眠
DISPLAY_OFF = _frame(CMD_DISPLAY_OFF)

#: 数据块头（不含序号与负载）
DATA_BLOCK_HEADER = _frame(CMD_DATA_BLOCK)


def block_index(index: int) -> bytes:
    """第 index 块的小端 4 字节序号，等于 index * CHUNK_SIZE。"""
    return struct.pack("<I", index * CHUNK_SIZE)


def data_block(index: int, payload: bytes) -> bytes:
    """构造一个数据块：头 + 4 字节序号 + 负载。"""
    return DATA_BLOCK_HEADER + block_index(index) + payload


def build_index_table(count: int = FRAME_BLOCK_COUNT) -> List[bytes]:
    """预生成块序号表，与原程序的 index_bytes_list 等价。"""
    return [struct.pack("<I", i * CHUNK_SIZE) for i in range(count)]


# ---------------------------------------------------------------- RGB565


def rgb888_to_rgb565(r: int, g: int, b: int) -> int:
    """单像素 RGB888 → RGB565（与原程序 numba 内核的位运算一致）。

    原程序: (r >> 3) << 11 | (g >> 2) << 5 | (b >> 3)
    """
    return ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)


def image_to_rgb565(image) -> bytes:
    """PIL 图像 → 小端 RGB565 字节流。

    与原程序 convert_image_to_rgb565() 等价：先转 RGB，再用 numpy/numba
    内核做位运算，最后 astype('<u2').tobytes()。这里用纯 Python 等价实现，
    便于在没有 numpy/numba 的环境下工作；性能敏感场景请换回 numba 版本。
    """
    if image.mode != "RGB":
        image = image.convert("RGB")
    # 用 tobytes() 而不是已弃用的 getdata()（Pillow 14 将移除 Image.getdata）
    raw = image.tobytes()
    out = bytearray((len(raw) // 3) * 2)
    j = 0
    for i in range(0, len(raw), 3):
        r = raw[i]
        g = raw[i + 1]
        b = raw[i + 2]
        v = ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)
        out[j] = v & 0xFF
        out[j + 1] = (v >> 8) & 0xFF
        j += 2
    return bytes(out)


def iter_blocks(payload: bytes, chunk_size: int = CHUNK_SIZE) -> Iterator[bytes]:
    """把整帧负载切成 chunk_size 大小的块。"""
    for i in range(0, len(payload), chunk_size):
        yield payload[i: i + chunk_size]


# ---------------------------------------------------------------- 发送层


def iter_frame_packets(
    payload: bytes,
    previous: Sequence[bytes] | None = None,
    changed_only: bool = False,
    include_headers: bool = True,
) -> Iterator[bytes]:
    """产出一次刷屏需要写出的完整写入序列。

    与原程序 (AOOSTAR-X.py:5588-5634) 一致：

        header_start
        for idx, block in enumerate(blocks):
            if previous is not None and previous[idx] == block:
                continue                      # 未变化，跳过（增量刷新）
            yield data_block(idx, block)
        header_end

    changed_only=True 时跳过未变化的块（需要 previous 提供上一帧的块列表）；
    include_headers=False 时只产出数据块，不含首尾帧头。
    """
    blocks = list(iter_blocks(payload))
    if include_headers:
        yield FRAME_START
    for idx, block in enumerate(blocks):
        if changed_only and previous is not None \
                and idx < len(previous) and previous[idx] == block:
            continue
        yield data_block(idx, block)
    if include_headers:
        yield FRAME_END


def find_serial_port(vid: int = USB_VID, pid: int = USB_PID) -> str | None:
    """按 VID/PID 查找串口设备节点，与原程序 find_serial_port_by_vid_pid 一致。

    有 pyserial 时用 ``serial.tools.list_ports``；没有时用 sysfs 兜底
    （``/sys/class/tty/*/device/{idVendor,idProduct}``）。
    """
    try:
        from serial.tools import list_ports

        for port in list_ports.comports():
            if port.vid == vid and port.pid == pid:
                return port.device
        return None
    except ImportError:
        pass
    except Exception:
        pass
    from .serialio import find_tty_by_vid_pid

    return find_tty_by_vid_pid(vid, pid)


def open_serial(port: str | None = None):
    """打开副屏串口；port 为 None 时按 VID/PID 自动查找。

    优先用 pyserial；没有 pyserial 时退回内置的 termios 实现
    （``aoostar.serialio.PosixSerial``），保证无 pip 环境也能连副屏。
    """
    if port is None:
        port = find_serial_port()
        if port is None:
            raise RuntimeError("未找到副屏串口设备 (VID=%d PID=%d)" % (USB_VID, USB_PID))
    try:
        import serial
    except ImportError:
        from .serialio import PosixSerial

        ser = PosixSerial(
            port,
            BAUDRATE,
            timeout=TIMEOUT,
            write_timeout=WRITE_TIMEOUT,
            bytesize=BYTESIZE,
            stopbits=STOPBITS,
        )
        ser.open()
        return ser
    return serial.Serial(
        port,
        BAUDRATE,
        timeout=TIMEOUT,
        write_timeout=WRITE_TIMEOUT,
        bytesize=BYTESIZE,
        stopbits=STOPBITS,
    )


def send_data(ser, data: bytes, retries: int = 3) -> bool:
    """带重试的写入，等价于原程序 send_data()。

    写满即返回 True；重试用尽后打印诊断信息并返回 False。
    原实现捕获 serial.SerialException / OSError 后 sleep(0.05) 重试，
    全部失败时关闭端口并返回 False。
    """
    import time

    for attempt in range(retries):
        try:
            written = ser.write(data)
            if written == len(data):
                return True
            if written:
                # 部分写：已经进入串口流的前缀收不回来，重发整包会在设备端
                # 拼出重复数据导致帧解析错位 —— 直接判失败，由上层断线重连
                print("发送不完整: %d/%d 字节" % (written, len(data)))
                return False
        except Exception as exc:  # pyserial 的 SerialException / OSError / 内置实现异常
            print("发送失败: %s  数据: %s" % (exc, data.hex()))
            time.sleep(0.05)
            continue
        time.sleep(0.05)
    return False


def _read_reply(ser) -> str:
    """把设备当前能读到的回包读出来（等价于原程序 ``ser.read(ser.in_waiting)``）。"""
    try:
        data = ser.read(ser.in_waiting)
    except Exception:
        data = b""
    if not data:
        try:
            data = ser.read(1)
        except Exception:
            data = b""
    return data.decode(errors="replace")


def handshake(ser, timeout: float = 1.0, probe: bytes | None = None) -> bool:
    """握手：读取设备回包，包含 'A' 视为连接成功（原程序行为）。

    真机实测（2026-12-27，NAS 重启后复现）：副屏 **不会主动问候**，
    只有在收到主机发过去的数据之后才回一个 ``'A'``；原程序用 pyserial
    打开串口时 pyserial 自己会写数据，所以「只读就能握手」。
    自研的 termios 实现不写，机器重启后串口缓冲区是空的，于是永远握手失败
    —— 表现为进程活着、端口在听，但一帧都推不出去。

    所以这里保留「先读」的原语义，读不到时补发一帧**设备认识的命令**
    （probe，默认开屏命令）做探测，再读一次；两条路径都能拿到 ``'A'``。
    """
    import time

    time.sleep(timeout)
    decoded = _read_reply(ser)
    if "A" in decoded:
        print("成功连接:", decoded)
        return True
    if probe:
        try:
            ser.write(probe)
        except Exception:
            pass
        decoded = _read_reply(ser)
        if "A" in decoded:
            print("成功连接:", decoded)
            return True
    print("连接失败:", decoded)
    try:
        ser.close()
    except Exception:
        pass
    return False
