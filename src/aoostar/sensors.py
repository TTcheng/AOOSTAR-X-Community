"""系统指标采集（浮点指标 + 存储设备温度/占用 + 网速）。

所有采集函数缺依赖或读不到时返回 None，不让刷新链路挂掉。
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from collections import namedtuple
from pathlib import Path
from typing import Any, Dict, List, Optional

# ------------------------------------------------------------------ 基础工具

_Counter = namedtuple("_Counter", "bytes_recv bytes_sent")


def bytes_to_speed(n: float, interval: float = 1) -> str:
    """字节速率 → 1000 进制自适应单位。"""
    units = ("B/s", "KB/s", "MB/s", "GB/s")
    try:
        speed = float(n) / (interval or 1)
    except (TypeError, ValueError):
        return str(n)
    unit_index = 0
    while speed >= 1000 and unit_index < len(units) - 1:
        speed /= 1000
        unit_index += 1
    return ("%.0f %s" if speed >= 100 else "%.1f %s") % (speed, units[unit_index])


def format_bytes(n: float) -> str:
    """字节数 → GB/TB/PB。"""
    try:
        if isinstance(n, str):
            n = float(n)
        gb = int(n) / 1073741824
    except (TypeError, ValueError):
        return str(n)
    if gb / 1024 / 1024 >= 1:
        return "%.1f PB" % (gb / 1024 / 1024)
    if gb / 1024 >= 1:
        return "%.1f TB" % (gb / 1024)
    return "%.1f GB" % gb


# ------------------------------------------------------------------ CPU / 内存

def get_cpu_percent() -> Optional[float]:
    try:
        import psutil

        return float(psutil.cpu_percent(interval=0.2))
    except Exception:
        pass
    return _cpu_percent_proc()


def _cpu_percent_proc() -> Optional[float]:
    """无 psutil 时的 /proc/stat 兜底。"""
    try:
        def _ticks() -> Optional[tuple]:
            with open("/proc/stat", encoding="utf-8") as fh:
                for line in fh:
                    if line.startswith("cpu "):
                        parts = [int(x) for x in line.split()[1:]]
                        idle = parts[3] + (parts[4] if len(parts) > 4 else 0)
                        return sum(parts), idle
            return None

        first = _ticks()
        if first is None:
            return None
        time.sleep(0.2)
        second = _ticks()
        if second is None:
            return None
        total_delta = second[0] - first[0]
        if total_delta <= 0:
            return None
        idle_delta = second[1] - first[1]
        return max(0.0, min(100.0, (1.0 - idle_delta / total_delta) * 100.0))
    except Exception:
        return None


def get_memory_usage() -> Optional[float]:
    try:
        import psutil

        return float(psutil.virtual_memory().percent)
    except Exception:
        pass
    return _memory_usage_proc()


def _memory_usage_proc() -> Optional[float]:
    """无 psutil 时的 /proc/meminfo 兜底。"""
    try:
        info: Dict[str, int] = {}
        with open("/proc/meminfo", encoding="utf-8") as fh:
            for line in fh:
                key, _, rest = line.partition(":")
                parts = rest.split()
                if parts:
                    info[key.strip()] = int(parts[0])
        total = info.get("MemTotal")
        if not total:
            return None
        available = info.get("MemAvailable")
        if available is None:
            available = (info.get("MemFree", 0) + info.get("Cached", 0)
                         + info.get("Buffers", 0))
        return max(0.0, min(100.0, (total - available) / total * 100.0))
    except Exception:
        return None


def _valid_temp(value: Optional[float]) -> Optional[float]:
    """过滤明显无效的读数（未就绪的 drivetemp 会给 0）。"""
    if value is None:
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if num <= 0 or num >= 200:
        return None
    return num


def _hwmon_chips() -> List[Dict[str, Any]]:
    """扫描 /sys/class/hwmon，返回各芯片的名称、设备路径与温度读数。"""
    base = Path("/sys/class/hwmon")
    chips: List[Dict[str, Any]] = []
    if not base.exists():
        return chips
    for chip_dir in sorted(base.glob("hwmon*")):
        try:
            name = (chip_dir / "name").read_text().strip()
        except Exception:
            name = ""
        try:
            device = os.path.realpath(chip_dir / "device")
        except Exception:
            device = ""
        temps: List[Dict[str, Any]] = []
        for temp in sorted(chip_dir.glob("temp*_input")):
            try:
                value = float(temp.read_text().strip()) / 1000.0
            except Exception:
                continue
            label = ""
            label_file = temp.with_name(temp.name.replace("_input", "_label"))
            if label_file.exists():
                try:
                    label = label_file.read_text().strip()
                except Exception:
                    pass
            temps.append({"name": temp.name, "label": label, "value": value})
        if temps:
            chips.append({"name": name, "device": device, "temps": temps})
    return chips


CPU_CHIP_NAMES = ("coretemp", "k10temp", "zenpower", "cpu_thermal", "acpitz")


def get_cpu_temperature() -> Optional[float]:
    """CPU 温度：hwmon 的 coretemp/k10temp 等，优先 Package/Tdie。"""
    for chip in _hwmon_chips():
        if chip["name"].lower() not in CPU_CHIP_NAMES:
            continue
        for entry in chip["temps"]:
            label = entry["label"].lower()
            if "package" in label or label in ("tdie", "tctl") or not label:
                value = _valid_temp(entry["value"])
                if value is not None:
                    return value
    return None


def get_motherboard_temperature() -> Optional[float]:
    """主板温度：hwmon 的 SuperIO 芯片（nct/it87 等），无标签时退回 temp1。"""
    board_chip_keys = ("nct", "it87", "it86", "it8", "f718", "w836",
                       "asus", "gigabyte", "msi", "asrock")
    board_label_keys = ("systin", "system", "motherboard", "mainboard", "board")
    for chip in _hwmon_chips():
        if not any(key in chip["name"].lower() for key in board_chip_keys):
            continue
        for entry in chip["temps"]:
            label = entry["label"].lower()
            if any(key in label for key in board_label_keys):
                value = _valid_temp(entry["value"])
                if value is not None:
                    return value
        for entry in chip["temps"]:
            if entry["name"] == "temp1_input":
                value = _valid_temp(entry["value"])
                if value is not None:
                    return value
    return None


def get_memory_temperature() -> Optional[float]:
    """内存温度：SPD5118 之类的 hwmon 芯片。"""
    for chip in _hwmon_chips():
        chip_name = chip["name"].lower()
        if "spd" not in chip_name and "dimm" not in chip_name:
            continue
        for entry in chip["temps"]:
            value = _valid_temp(entry["value"])
            if value is not None:
                return value
    return None


# ------------------------------------------------------------------ GPU

def _intel_gpu_value(pattern: str) -> Optional[float]:
    for exe in ("intel_gpu_top", "intel_gpu_top22"):
        path = Path(__file__).resolve().parent.parent / "intel" / exe
        if not path.exists():
            continue
        try:
            out = subprocess.run([str(path), "-J"], capture_output=True,
                                 timeout=5).stdout.decode(errors="replace")
        except Exception:
            continue
        m = re.search(pattern, out)
        if m:
            return float(m.group(1))
    return None


def get_gpu_temperature() -> Optional[float]:
    """GPU 温度：Intel 用 intel_gpu_top，AMD/NVIDIA 用 hwmon。"""
    value = _intel_gpu_value(r'"gpu-temp"\s*:\s*"?(\d+)')
    if value is not None:
        return value
    for chip in _hwmon_chips():
        if chip["name"].lower() not in ("amdgpu", "radeon", "nouveau", "i915"):
            continue
        for entry in chip["temps"]:
            value = _valid_temp(entry["value"])
            if value is not None:
                return value
    return None


def get_gpu_core() -> Optional[float]:
    """GPU 核心占用率。"""
    value = _intel_gpu_value(r'"Render3D"\s*:\s*"?(\d+)')
    if value is not None:
        return value
    drm = Path("/sys/class/drm")
    if drm.exists():
        for busy in sorted(drm.glob("card*/device/gpu_busy_percent")):
            try:
                return float(busy.read_text().strip())
            except Exception:
                continue
    return None


# ------------------------------------------------------------------ 存储

def get_disk_usage_percent(path: str = "/") -> float:
    try:
        st = os.statvfs(path)
        total = st.f_blocks * st.f_frsize
        used = (st.f_blocks - st.f_bfree) * st.f_frsize
        return (used / total * 100.0) if total else 0.0
    except Exception:
        return 0.0


def get_hdd_devices() -> List[str]:
    """列出机械硬盘：/sys/block 下 sdX 且 rotational=1，排除 USB/可移动设备。"""
    out: List[str] = []
    base = Path("/sys/block")
    if not base.exists():
        return out
    for dev in sorted(base.iterdir(), key=lambda p: p.name):
        name = dev.name
        if not re.match(r"^sd[a-z]+$", name):
            continue
        try:
            if (dev / "queue" / "rotational").read_text().strip() != "1":
                continue
        except Exception:
            continue
        try:
            if (dev / "removable").read_text().strip() == "1":
                continue
        except Exception:
            pass
        try:
            if "/usb" in os.path.realpath(dev / "device"):
                continue
        except Exception:
            pass
        out.append(name)
    return out


def get_nvme_devices() -> List[str]:
    """列出 NVMe 设备（/sys/block/nvmeXnY）。"""
    base = Path("/sys/block")
    if not base.exists():
        return []
    return [dev.name for dev in sorted(base.iterdir(), key=lambda p: p.name)
            if re.match(r"^nvme\d+n\d+$", dev.name)]


def get_smartctl_bin() -> Optional[str]:
    """找 smartctl：打包内 bin/linux，其次系统路径。"""
    here = Path(__file__).resolve()
    for bundled in (
        here.parent.parent / "bin" / "linux" / "smartctl",
        here.parent.parent.parent / "resources" / "bin" / "linux" / "smartctl",
    ):
        if bundled.exists() and os.access(bundled, os.X_OK):
            return str(bundled)
    found = shutil.which("smartctl")
    if found:
        return found
    for path in (Path("/usr/sbin/smartctl"), Path("/usr/local/sbin/smartctl"),
                 Path("/sbin/smartctl")):
        if path.exists() and os.access(path, os.X_OK):
            return str(path)
    return None


def _smartctl_attribute_text(device: str) -> str:
    exe = get_smartctl_bin()
    if not exe:
        return ""
    try:
        proc = subprocess.run([exe, "-A", "/dev/" + device],
                              capture_output=True, timeout=10)
    except Exception:
        return ""
    return (proc.stdout or b"").decode(errors="replace")


def _parse_hdd_smartctl(text: str) -> Optional[float]:
    """解析 ATA 硬盘温度：取属性 194 / 190 的 RAW_VALUE。"""
    for attr in ("194", "190"):
        m = re.search(r"^\s*%s\s+\S+.*?\s-\s+(\d+)" % attr, text, re.MULTILINE)
        if m:
            return float(m.group(1))
    m = re.search(
        r"Temperature_Celsius\s+\S+\s+\S+\s+\S+\s+\S+\s+\S+\s+\S+\s+-\s+(\d+)", text)
    if m:
        return float(m.group(1))
    return None


def _parse_ssd_smartctl(text: str) -> Optional[float]:
    """解析 NVMe / SATA SSD 温度。"""
    for pattern in (
        r"^\s*Temperature:\s*(\d+(?:\.\d+)?)\s*C",
        r"^\s*Temperature Sensor 1:\s*(\d+(?:\.\d+)?)\s*C",
        r"Composite:\s*\+?(\d+(?:\.\d+)?)",
    ):
        m = re.search(pattern, text, re.MULTILINE)
        if m:
            return float(m.group(1))
    return _parse_hdd_smartctl(text)


def _hwmon_disk_temperature(device: str) -> Optional[float]:
    """按设备 realpath 匹配 hwmon 芯片（nvme / drivetemp），优先 Composite。"""
    try:
        target = os.path.realpath(Path("/sys/block") / device / "device")
    except Exception:
        return None
    if not target:
        return None
    for chip in _hwmon_chips():
        if chip["device"] != target:
            continue
        for entry in chip["temps"]:
            if entry["label"].lower() == "composite":
                value = _valid_temp(entry["value"])
                if value is not None:
                    return value
        for entry in chip["temps"]:
            value = _valid_temp(entry["value"])
            if value is not None:
                return value
    return None


def get_hdd_disk_temperature(device: str) -> Optional[float]:
    temp = _hwmon_disk_temperature(device)
    if temp is not None:
        return temp
    return _parse_hdd_smartctl(_smartctl_attribute_text(device))


def get_ssd_disk_temperature(device: str) -> Optional[float]:
    temp = _hwmon_disk_temperature(device)
    if temp is not None:
        return temp
    return _parse_ssd_smartctl(_smartctl_attribute_text(device))


def collect_storage() -> Dict[str, List[Dict[str, Any]]]:
    """返回 {hdd: [...], ssd: [...]}，每项含 temperature / used。"""
    used = get_disk_usage_percent("/")

    def _items(devices: List[str], reader) -> List[Dict[str, Any]]:
        return [{"device": dev, "temperature": reader(dev), "used": used, "size": 0}
                for dev in devices]

    return {"hdd": _items(get_hdd_devices(), get_hdd_disk_temperature),
            "ssd": _items(get_nvme_devices(), get_ssd_disk_temperature)}


# ------------------------------------------------------------------ 网络

class NetworkMonitor:
    """按网卡累计收发字节，算出速率。"""

    def __init__(self) -> None:
        self._last: Dict[str, tuple] = {}
        self._last_time = time.time()

    def sample(self) -> Dict[str, float]:
        now = time.time()
        elapsed = max(1e-3, now - self._last_time)
        down = up = 0.0
        for nic, counter in self._counters().items():
            prev = self._last.get(nic)
            if prev:
                down += max(0.0, counter.bytes_recv - prev[0])
                up += max(0.0, counter.bytes_sent - prev[1])
            self._last[nic] = (counter.bytes_recv, counter.bytes_sent)
        self._last_time = now
        return {"net_download_speed": down / elapsed, "net_upload_speed": up / elapsed}

    def _counters(self) -> Dict[str, Any]:
        """网卡累计收发字节；优先 psutil，没有则读 /proc/net/dev。"""
        try:
            import psutil

            return psutil.net_io_counters(pernic=True)
        except Exception:
            pass
        out: Dict[str, Any] = {}
        try:
            with open("/proc/net/dev", encoding="utf-8") as fh:
                for line in fh:
                    if ":" not in line:
                        continue
                    nic, _, rest = line.partition(":")
                    nic = nic.strip()
                    fields = rest.split()
                    if not nic or nic == "lo" or len(fields) < 9:
                        continue
                    out[nic] = _Counter(int(fields[0]), int(fields[8]))
        except Exception:
            return {}
        return out


def get_net_ip_address() -> Optional[str]:
    """取默认出口 IP（UDP connect 探测，不真正发包）。"""
    import socket

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(1.0)
            s.connect(("223.5.5.5", 80))
            return s.getsockname()[0]
    except Exception:
        return None


# ------------------------------------------------------------------ 汇总

class SensorCollector:
    """按 label 汇总所有指标，返回可直接喂给渲染器的字典。"""

    def __init__(self, config: Dict[str, Any]) -> None:
        self.config: Dict[str, Any] = {}
        self.net = NetworkMonitor()
        self._disk_cache: Dict[str, Any] = {}
        self._disk_time = 0.0
        self._disk_interval = 300.0
        self.update_config(config)

    def update_config(self, config: Dict[str, Any]) -> None:
        """更新配置但保留网速差分基线与磁盘温度缓存。"""
        self.config = config or {}
        setup = self.config.get("setup") or {}
        try:
            interval = float(setup.get("diskUpdate", 300))
        except (TypeError, ValueError):
            interval = 300.0
        self._disk_interval = interval if interval > 0 else 300.0

    def collect(self) -> Dict[str, Any]:
        from datetime import datetime

        values: Dict[str, Any] = {
            "cpu_percent": get_cpu_percent(),
            "memory_usage": get_memory_usage(),
            "cpu_temperature": get_cpu_temperature(),
            "motherboard_temperature": get_motherboard_temperature(),
            "memory_Temperature": get_memory_temperature(),
            "gpu_temperature": get_gpu_temperature(),
            "gpu_core": get_gpu_core(),
            "net_ip_address": get_net_ip_address(),
            "DATE_m_d_h_m_2": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        values.update(self.net.sample())
        storage = self._storage()
        for kind in ("hdd", "ssd"):
            for i, disk in enumerate(storage[kind]):
                values["storage_%s[%d]['temperature']" % (kind, i)] = disk.get("temperature")
                values["storage_%s[%d]['used']" % (kind, i)] = disk.get("used")
        return values

    def _storage(self) -> Dict[str, Any]:
        now = time.time()
        if self._disk_cache and now - self._disk_time < self._disk_interval:
            return self._disk_cache
        self._disk_cache = collect_storage()
        self._disk_time = now
        return self._disk_cache
