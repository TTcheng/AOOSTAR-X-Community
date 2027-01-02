"""串口后端：有 pyserial 用 pyserial，没有就用标准库 termios 实现。

1500000 bps 超出标准 termios 常量上限，需通过 termios2 的 BOTHER 设置。
"""

from __future__ import annotations

import fcntl
import os
import select
import struct
import termios
import time
from typing import Optional, Tuple

TCGETS2 = 0x802C542A
TCSETS2 = 0x402C542B
BOTHER = 0o010000
CBAUD = 0o010017


def _cc_int(value) -> int:
    if isinstance(value, int):
        return value
    if isinstance(value, (bytes, bytearray)):
        return value[0] if value else 0
    return int(value)


def termios2_pack(iflag: int, oflag: int, cflag: int, lflag: int,
                  cc, speed: int) -> bytes:
    """按 Linux struct termios2 布局（44 字节）打包。"""
    buf = bytearray(44)
    buf[0:4] = struct.pack("i", iflag)
    buf[4:8] = struct.pack("i", oflag)
    buf[8:12] = struct.pack("i", (cflag & ~CBAUD) | BOTHER)
    buf[12:16] = struct.pack("i", lflag)
    for i in range(min(19, len(cc))):
        buf[17 + i] = _cc_int(cc[i])
    buf[36:40] = struct.pack("i", speed)
    buf[40:44] = struct.pack("i", speed)
    return bytes(buf)


class PosixSerial:
    """最小 POSIX 串口对象（接口对齐 pyserial 常用部分）。"""

    def __init__(self, port: str, baudrate: int = 1500000, timeout: float = 1.0,
                 write_timeout: float = 1.0, bytesize: int = 8, stopbits: int = 1) -> None:
        self.port = port
        self.baudrate = baudrate
        self.timeout = timeout
        self.write_timeout = write_timeout
        self._fd: Optional[int] = None
        self._buffer = b""

    def open(self) -> None:
        fd = os.open(self.port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            self._configure(fd)
        except Exception:
            os.close(fd)
            raise
        self._fd = fd

    def _configure(self, fd: int) -> None:
        iflag, oflag, cflag, lflag, ispeed, ospeed, cc = termios.tcgetattr(fd)
        iflag &= ~(termios.IGNBRK | termios.BRKINT | termios.PARMRK | termios.ISTRIP
                   | termios.INLCR | termios.IGNCR | termios.ICRNL | termios.IXON)
        oflag &= ~termios.OPOST
        lflag &= ~(termios.ECHO | termios.ECHONL | termios.ICANON | termios.ISIG
                   | termios.IEXTEN)
        cflag &= ~(termios.CSIZE | termios.PARENB | termios.CSTOPB | termios.CRTSCTS)
        cflag |= termios.CS8 | termios.CLOCAL | termios.CREAD
        cc[termios.VMIN] = 0
        cc[termios.VTIME] = 0
        cflag = (cflag & ~CBAUD) | termios.B38400
        termios.tcsetattr(fd, termios.TCSANOW,
                          [iflag, oflag, cflag, lflag, ispeed, ospeed, cc])
        fcntl.ioctl(fd, TCSETS2,
                    termios2_pack(iflag, oflag, cflag, lflag, cc, self.baudrate))

    @staticmethod
    def get_speed(fd: int) -> int:
        raw = fcntl.ioctl(fd, TCGETS2, bytes(44))
        return struct.unpack("i", raw[36:40])[0]

    def write(self, data: bytes) -> int:
        """写完才返回；缓冲区满时 select 等待设备可写（最多 write_timeout）。"""
        if self._fd is None:
            raise OSError("串口未打开")
        deadline = time.monotonic() + max(0.1, float(self.write_timeout))
        total = 0
        view = memoryview(data)
        while total < len(view):
            try:
                written = os.write(self._fd, view[total:])
            except BlockingIOError:
                written = 0
            except InterruptedError:
                continue
            if written > 0:
                total += written
                continue
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                _, ready, _ = select.select([], [self._fd], [], remaining)
            except (OSError, ValueError):
                break
            if not ready:
                break
        return total

    @property
    def in_waiting(self) -> int:
        if self._fd is None:
            return 0
        try:
            ready, _, _ = select.select([self._fd], [], [], 0)
            if not ready:
                return 0
            data = os.read(self._fd, 4096)
        except (OSError, ValueError):
            return 0
        self._buffer += data
        return len(data)

    def read(self, size: int = 1) -> bytes:
        if self._fd is None:
            return b""
        if self._buffer:
            out, self._buffer = self._buffer[:size], self._buffer[size:]
            return out
        try:
            ready, _, _ = select.select([self._fd], [], [], self.timeout)
            if ready:
                return os.read(self._fd, max(1, size))
        except (OSError, ValueError):
            pass
        return b""

    def close(self) -> None:
        if self._fd is not None:
            try:
                os.close(self._fd)
            except OSError:
                pass
            self._fd = None

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass


def _usb_ids(device_dir: str) -> Optional[Tuple[int, int]]:
    """从 sysfs 上溯，取出 (vid, pid)；USB Hub 后面要多上溯几级。"""
    cur = device_dir
    for _ in range(6):
        vid_file = os.path.join(cur, "idVendor")
        pid_file = os.path.join(cur, "idProduct")
        if os.path.isfile(vid_file) and os.path.isfile(pid_file):
            try:
                with open(vid_file, encoding="utf-8") as fh:
                    vid = int(fh.read().strip(), 16)
                with open(pid_file, encoding="utf-8") as fh:
                    pid = int(fh.read().strip(), 16)
            except (OSError, ValueError):
                return None
            return vid, pid
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return None


def find_tty_by_vid_pid(vid: int, pid: int, base: str = "/sys/class/tty") -> Optional[str]:
    """通过 sysfs 按 VID/PID 找串口设备节点。"""
    try:
        entries = sorted(os.listdir(base))
    except OSError:
        return None
    for name in entries:
        real = os.path.realpath(os.path.join(base, name, "device"))
        if not real or not os.path.isdir(real):
            continue
        if _usb_ids(real) == (vid, pid):
            return "/dev/" + name
    return None
