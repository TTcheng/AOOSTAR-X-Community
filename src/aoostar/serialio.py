"""串口后端：有 pyserial 用 pyserial，没有就用标准库 termios 自己实现。

原程序用 ``pyserial``（``serial.Serial(port, 1500000, ...)``）。飞牛插件与
通用 Linux 包经常落在没有 pip 环境的机器上，因此这里提供一个等价的、
只用标准库的 POSIX 串口实现：

* 速率 1 500 000 bps 通过 ``termios2``（``TCGETS2`` / ``TCSETS2`` + ``BOTHER``）
  设置 —— 标准 ``termios`` 常量只到 921600，高速档必须走 ``BOTHER``；
* 8 数据位、1 停止位、无校验（``CS8``、``CLOCAL``、``CREAD``、raw 模式）；
* 只实现副屏程序需要的 ``write`` / ``read`` / ``in_waiting`` / ``close``。
"""

from __future__ import annotations

import fcntl
import os
import struct
import termios
from typing import List, Optional

#: termios2 ioctl 号（x86_64 / 通用 Linux）
TCGETS2 = 0x802C542A
TCSETS2 = 0x402C542B

#: 任意波特率标记
BOTHER = 0o010000

#: 波特率位域
CBAUD = 0o010017


def _cc_int(value) -> int:
    """把 ``tcgetattr`` 给的 cc 元素（int 或单字节 bytes）统一成 int。"""
    if isinstance(value, int):
        return value
    if isinstance(value, (bytes, bytearray)):
        return value[0] if value else 0
    return int(value)


def termios2_pack(iflag: int, oflag: int, cflag: int, lflag: int,
                  cc, speed: int) -> bytes:
    """按 ``struct termios2`` 的真实布局打包（Linux asm-generic，x86_64 共 44 字节）。

    布局::

        0  c_iflag   4  c_oflag   8  c_cflag   12 c_lflag
        16 c_line    17 c_cc[19]  36 c_ispeed  40 c_ospeed

    之前把波特率写在偏移 12（那是 c_lflag），内核直接忽略 → 实际波特率
    停在 B38400，和原程序的 1 500 000 不一致。
    """
    buf = bytearray(44)
    buf[0:4] = struct.pack("i", iflag)
    buf[4:8] = struct.pack("i", oflag)
    buf[8:12] = struct.pack("i", (cflag & ~CBAUD) | BOTHER)
    buf[12:16] = struct.pack("i", lflag)
    # buf[16] = c_line（legacy termios 里也是这一格，N_TTY 下填 0）
    for i in range(min(19, len(cc))):
        buf[17 + i] = _cc_int(cc[i])
    buf[36:40] = struct.pack("i", speed)
    buf[40:44] = struct.pack("i", speed)
    return bytes(buf)


class PosixSerial:
    """最小可用的 POSIX 串口对象（接口对齐 pyserial 的常用部分）。"""

    def __init__(self, port: str, baudrate: int = 1500000, timeout: float = 1.0,
                 write_timeout: float = 1.0, bytesize: int = 8, stopbits: int = 1) -> None:
        self.port = port
        self.baudrate = baudrate
        self.timeout = timeout
        self.write_timeout = write_timeout
        self.bytesize = bytesize
        self.stopbits = stopbits
        self._fd: Optional[int] = None
        self._buffer = b""

    # -- 打开 / 配置 ----------------------------------------------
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
        # raw 模式
        iflag &= ~(termios.IGNBRK | termios.BRKINT | termios.PARMRK | termios.ISTRIP
                   | termios.INLCR | termios.IGNCR | termios.ICRNL | termios.IXON)
        oflag &= ~termios.OPOST
        lflag &= ~(termios.ECHO | termios.ECHONL | termios.ICANON | termios.ISIG
                   | termios.IEXTEN)
        cflag &= ~(termios.CSIZE | termios.PARENB | termios.CSTOPB | termios.CRTSCTS)
        cflag |= termios.CS8 | termios.CLOCAL | termios.CREAD
        cc[termios.VMIN] = 0
        cc[termios.VTIME] = 0
        # raw 模式先落盘：标准 termios 常量最高只到 921600，先用 B38400 占位
        cflag &= ~CBAUD
        cflag |= termios.B38400
        termios.tcsetattr(fd, termios.TCSANOW,
                          [iflag, oflag, cflag, lflag, ispeed, ospeed, cc])
        # 再用 termios2 的 BOTHER 设定真正的目标波特率（1 500 000）
        self._set_speed(fd, iflag, oflag, cflag, lflag, cc)

    def _set_speed(self, fd: int, iflag: int, oflag: int, cflag: int,
                   lflag: int, cc) -> None:
        """用 termios2 的 BOTHER 设置任意波特率（默认 1 500 000）。"""
        fcntl.ioctl(fd, TCSETS2,
                    termios2_pack(iflag, oflag, cflag, lflag, cc, self.baudrate))

    @staticmethod
    def get_speed(fd: int) -> int:
        """读回当前波特率（调试 / 自检用）。"""
        raw = fcntl.ioctl(fd, TCGETS2, bytes(44))
        return struct.unpack("i", raw[36:40])[0]

    # -- 读写 -------------------------------------------------------
    def write(self, data: bytes) -> int:
        """把数据写完才返回；写不动时等设备腾出缓冲区。

        串口 fd 是 ``O_NONBLOCK`` 打开的（打开瞬间读不到 'A' 回包时不能卡住），
        但 USB CDC-ACM 的 tty 写缓冲区很浅：连续推帧时缓冲区写满，内核会直接
        抛 ``EAGAIN``（BlockingIOError）。直接把它抛给上层会让每一帧都判失败
        （真机部署时表现为日志刷「发送失败: [Errno 11] Resource temporarily
        unavailable」，副屏一直不显示）。

        所以这里按 pyserial 阻塞写的语义处理：``EAGAIN`` 时用 ``select`` 等
        fd 可写，最长等到 ``write_timeout``；超时才返回已写字节数。
        """
        if self._fd is None:
            raise OSError("串口未打开")
        import select
        import time as _time

        deadline = _time.monotonic() + max(0.1, float(self.write_timeout))
        total = 0
        view = memoryview(data)
        while total < len(view):
            try:
                written = os.write(self._fd, view[total:])
            except BlockingIOError:
                written = 0          # 缓冲区满，等设备读
            except InterruptedError:
                continue
            if written > 0:
                total += written
                continue
            remaining = deadline - _time.monotonic()
            if remaining <= 0:
                break
            try:
                _, ready, _ = select.select([], [self._fd], [], remaining)
            except (OSError, ValueError):
                break
            if not ready:
                break               # 等超时：返回已写字节数，由上层判失败
        return total

    @property
    def in_waiting(self) -> int:
        if self._fd is None:
            return 0
        try:
            return self._drain_available()
        except Exception:
            return 0

    def _drain_available(self) -> int:
        import select

        if self._fd is None:
            return 0
        try:
            ready, _, _ = select.select([self._fd], [], [], 0)
            if not ready:
                return 0
            data = os.read(self._fd, 4096)
            self._buffer += data
            return len(data)
        except Exception:
            return 0

    def read(self, size: int = 1) -> bytes:
        import select

        if self._fd is None:
            return b""
        if self._buffer:
            out, self._buffer = self._buffer[:size], self._buffer[size:]
            return out
        try:
            ready, _, _ = select.select([self._fd], [], [], self.timeout)
        except Exception:
            return b""
        if not ready:
            return b""
        try:
            return os.read(self._fd, max(1, size))
        except Exception:
            return b""

    def flush(self) -> None:
        if self._fd is None:
            return
        try:
            termios.tcflush(self._fd, termios.TCIOFLUSH)
        except Exception:
            pass

    def close(self) -> None:
        if self._fd is not None:
            try:
                os.close(self._fd)
            except Exception:
                pass
            self._fd = None

    @property
    def is_open(self) -> bool:
        return self._fd is not None

    def __del__(self) -> None:
        # 上层万一忘记 close（异常路径直接丢引用），也别把 fd 泄漏到进程结束
        try:
            self.close()
        except Exception:
            pass


def _usb_ids(device_dir: str) -> Optional[tuple]:
    """从 sysfs 设备目录上溯，取出 (vid, pid)。

    ``/sys/class/tty/ttyACM0/device`` 指向的是 **USB 接口** 目录
    （形如 ``.../3-1/3-1.1/3-1.1:1.0``），接口目录里**没有** ``idVendor``；
    VID/PID 在它的上一级 **USB 设备** 目录（``.../3-1/3-1.1``）里。

    副屏接在 USB Hub 后面时层级会变成 ``hub/device/interface``，
    所以必须逐级上溯，直到找到同时含 ``idVendor`` 与 ``idProduct`` 的目录。
    只认直连会读到 Hub 的 VID/PID（1a40:0101）而不是副屏的（0416:90a1），
    结果就是「找不到副屏设备」。
    """
    cur = device_dir
    for _ in range(6):           # 接口 → 设备 → hub → 控制器，够用了
        vid_file = os.path.join(cur, "idVendor")
        pid_file = os.path.join(cur, "idProduct")
        if os.path.isfile(vid_file) and os.path.isfile(pid_file):
            try:
                with open(vid_file, "r", encoding="utf-8") as fh:
                    vid = int(fh.read().strip(), 16)
                with open(pid_file, "r", encoding="utf-8") as fh:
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
    """通过 sysfs 按 VID/PID 找串口设备节点（不依赖 pyserial）。

    副屏是 USB CDC-ACM（VID ``0x0416`` / PID ``0x90A1``）。
    VID/PID 的读取要上溯到 USB 设备层（见 :func:`_usb_ids`）。
    """
    if not os.path.isdir(base):
        return None
    try:
        entries = sorted(os.listdir(base))
    except OSError:
        return None
    for name in entries:
        device = os.path.join(base, name, "device")
        try:
            real = os.path.realpath(device)
        except OSError:
            continue
        if not real or not os.path.isdir(real):
            continue
        ids = _usb_ids(real)
        if ids is None:
            continue
        if ids == (vid, pid):
            return "/dev/" + name
    return None


def list_candidate_ports() -> List[str]:
    """列出系统上可能的副屏串口（调试用）。"""
    out: List[str] = []
    base = "/sys/class/tty"
    try:
        for name in sorted(os.listdir(base)):
            if name.startswith("ttyACM") or name.startswith("ttyUSB"):
                out.append("/dev/" + name)
    except OSError:
        pass
    return out
