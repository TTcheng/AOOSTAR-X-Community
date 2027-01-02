"""副屏串口协议（逆向还原自官方 AOOSTAR-X 1.3.6，字节级精确）。

链路 1500000 8N1，设备 VID 0x0416 / PID 0x90A1。

帧结构
    帧起始头  AA 55 AA 55 | 05 00 00 00 | 04 00 0F 2F | 00 04 0B 00   (16 字节)
    帧结束头  AA 55 AA 55 | 06 00 00 00                              (8 字节)
    数据块    AA 55 AA 55 | 08 00 00 00 | <4 字节 LE 序号> | <≤47 字节负载>
    点亮/熄灭 AA 55 AA 55 | 0B / 0A + 3 字节 0                       (8 字节)
"""

from __future__ import annotations

import struct
from typing import Iterator, Sequence

MAGIC = b"\xaa\x55\xaa\x55"

CMD_FRAME_START = 0x05
CMD_FRAME_END = 0x06
CMD_DATA_BLOCK = 0x08
#: 0x0B 点亮、0x0A 熄灭（与直觉相反，真机确证）
CMD_DISPLAY_ON = 0x0B
CMD_DISPLAY_OFF = 0x0A

SCREEN_WIDTH = 960
SCREEN_HEIGHT = 376
CHUNK_SIZE = 47
FRAME_PAYLOAD_BYTES = SCREEN_WIDTH * SCREEN_HEIGHT * 2
FRAME_BLOCK_COUNT = FRAME_PAYLOAD_BYTES // CHUNK_SIZE

USB_VID = 1046
USB_PID = 37025

BAUDRATE = 1500000
TIMEOUT = 1
WRITE_TIMEOUT = 1
BYTESIZE = 8
STOPBITS = 1


def _frame(cmd: int) -> bytes:
    return MAGIC + bytes((cmd, 0, 0, 0))


FRAME_START = (_frame(CMD_FRAME_START) + bytes((0x04, 0x00, 0x0F, 0x2F))
               + struct.pack("<I", FRAME_PAYLOAD_BYTES))
FRAME_END = _frame(CMD_FRAME_END)
DISPLAY_ON = _frame(CMD_DISPLAY_ON)
DISPLAY_OFF = _frame(CMD_DISPLAY_OFF)
DATA_BLOCK_HEADER = _frame(CMD_DATA_BLOCK)


def block_index(index: int) -> bytes:
    """第 index 块的小端 4 字节序号（= index * CHUNK_SIZE）。"""
    return struct.pack("<I", index * CHUNK_SIZE)


def data_block(index: int, payload: bytes) -> bytes:
    return DATA_BLOCK_HEADER + block_index(index) + payload


def image_to_rgb565(image) -> bytes:
    """PIL 图像 → 小端 RGB565 字节流。"""
    if image.mode != "RGB":
        image = image.convert("RGB")
    raw = image.tobytes()
    out = bytearray((len(raw) // 3) * 2)
    j = 0
    for i in range(0, len(raw), 3):
        v = ((raw[i] >> 3) << 11) | ((raw[i + 1] >> 2) << 5) | (raw[i + 2] >> 3)
        out[j] = v & 0xFF
        out[j + 1] = v >> 8
        j += 2
    return bytes(out)


def iter_blocks(payload: bytes, chunk_size: int = CHUNK_SIZE) -> Iterator[bytes]:
    for i in range(0, len(payload), chunk_size):
        yield payload[i: i + chunk_size]


def iter_frame_packets(
    payload: bytes,
    previous: Sequence[bytes] | None = None,
    changed_only: bool = False,
    include_headers: bool = True,
) -> Iterator[bytes]:
    """产出一次刷屏的完整写入序列（可选只发变化块）。"""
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
    """按 VID/PID 查找串口设备节点（优先 pyserial，其次 sysfs）。"""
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
    """打开副屏串口；port 为 None 时按 VID/PID 自动查找。"""
    if port is None:
        port = find_serial_port()
        if port is None:
            raise RuntimeError("未找到副屏串口设备 (VID=%d PID=%d)" % (USB_VID, USB_PID))
    try:
        import serial
    except ImportError:
        from .serialio import PosixSerial

        ser = PosixSerial(
            port, BAUDRATE, timeout=TIMEOUT, write_timeout=WRITE_TIMEOUT,
            bytesize=BYTESIZE, stopbits=STOPBITS,
        )
        ser.open()
        return ser
    return serial.Serial(
        port, BAUDRATE, timeout=TIMEOUT, write_timeout=WRITE_TIMEOUT,
        bytesize=BYTESIZE, stopbits=STOPBITS,
    )


def send_data(ser, data: bytes, retries: int = 3) -> bool:
    """带重试的写入。部分写直接判失败（重发会在设备端拼出重复前缀）。"""
    import time

    for _ in range(retries):
        try:
            written = ser.write(data)
            if written == len(data):
                return True
            if written:
                print("发送不完整: %d/%d 字节" % (written, len(data)))
                return False
        except Exception as exc:
            print("发送失败: %s  数据: %s" % (exc, data.hex()))
        time.sleep(0.05)
    return False


def _read_reply(ser) -> str:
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
    """握手：读到 'A' 视为成功；读不到时补发一帧探测命令（真机只回应答主机数据）。"""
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
