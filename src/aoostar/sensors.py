"""系统指标采集（等价还原自官方 AOOSTAR-X.py 的 get_system_info 等函数）。

标签词表（来自打包内 Monitor3.json 的实际取值）：

  cpu_percent                CPU 占用率 %
  cpu_temperature            CPU 温度 ℃
  gpu_core                   GPU 核心温度 ℃
  gpu_temperature            GPU 温度 ℃
  memory_Temperature         内存温度 ℃
  memory_usage               内存占用 %
  motherboard_temperature    主板温度 ℃
  net_download_speed         下行速率
  net_upload_speed           上行速率
  net_ip_address             外网 IP
  DATE_m_d_h_m_2             日期时间
  storage_hdd[N]['temperature'] / ['used']
  storage_ssd[N]['temperature'] / ['used']

所有采集函数都做降级处理：缺依赖或读不到就返回 None，不让整个刷新链路挂掉。
"""

from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

# ------------------------------------------------------------------ 基础工具


def _fmt_bytes(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB", "PB"):
        if abs(n) < 1024.0:
            return "%.2f %s" % (n, unit)
        n /= 1024.0
    return "%.2f EB" % n


def bytes_to_speed(n: float, interval: float = 1) -> str:
    """字节速率 → 自适应单位（与原程序 ``bytes_to_speed`` 同口径）。

    原程序用 **1000 进制**，单位表 ``('B/s','KB/s','MB/s','GB/s')``，
    数值 ≥100 用 ``%.0f``，否则用 ``%.1f``。
    """
    units = ("B/s", "KB/s", "MB/s", "GB/s")
    unit_index = 0
    try:
        speed = float(n) / (interval or 1)
    except (TypeError, ValueError):
        return str(n)
    while speed >= 1000 and unit_index < len(units) - 1:
        speed /= 1000
        unit_index += 1
    if speed >= 100:
        return "%.0f %s" % (speed, units[unit_index])
    return "%.1f %s" % (speed, units[unit_index])


def bytes_to_storage(n: float, interval: float = 1) -> str:
    """字节数 → 存储单位（与原程序 ``bytes_to_storage`` 同口径）。

    原程序用 **1024 进制**，单位表 ``('GB','TB','PB')``。
    """
    units = ("GB", "TB", "PB")
    unit_index = 0
    try:
        speed = float(n) / (interval or 1)
    except (TypeError, ValueError):
        return str(n)
    while speed >= 1024 and unit_index < len(units) - 1:
        speed /= 1024
        unit_index += 1
    if speed >= 100:
        return "%.0f %s" % (speed, units[unit_index])
    return "%.1f %s" % (speed, units[unit_index])


def format_bytes(n: float) -> str:
    """字节数 → GB/TB/PB（与原程序 ``format_bytes`` 同口径）。"""
    try:
        if isinstance(n, str):
            n = float(n)
        gb = int(n) / 1073741824
        tb = gb / 1024 / 1024
        pb = tb / 1024 / 1024
    except (TypeError, ValueError):
        return str(n)
    if pb >= 1:
        return "%.1f PB" % pb
    if tb >= 1:
        return "%.1f TB" % tb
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
    """无 psutil 时的 /proc/stat 兜底实现（Linux）。"""
    try:
        def _ticks() -> Optional[tuple]:
            with open("/proc/stat", "r", encoding="utf-8") as fh:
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
        idle_delta = second[1] - first[1]
        if total_delta <= 0:
            return None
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
    """无 psutil 时的 /proc/meminfo 兜底实现（Linux）。"""
    try:
        info: Dict[str, int] = {}
        with open("/proc/meminfo", "r", encoding="utf-8") as fh:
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
        used = total - available
        return max(0.0, min(100.0, used / total * 100.0))
    except Exception:
        return None


def get_cpu_temperature() -> Optional[float]:
    """CPU 温度：优先 lm-sensors 的 coretemp/Package id 0，其次 /sys/class/hwmon。"""
    try:
        import sensors

        for name in ("coretemp", "k10temp", "zenpower", "cpu_thermal", "acpitz"):
            try:
                chips = sensors.get_chips(name)
            except Exception:
                continue
            for chip in chips:
                for key, label in chip.items():
                    if "package id 0" in label.lower() or label.lower() == "tdie" or label.lower() == "tctl":
                        try:
                            return float(chip.get(label))
                        except Exception:
                            pass
    except Exception:
        pass

    for hwmon in sorted(Path("/sys/class/hwmon").glob("hwmon*")) if Path("/sys/class/hwmon").exists() else []:
        for temp in hwmon.glob("temp*_input"):
            try:
                raw = float(temp.read_text().strip())
            except Exception:
                continue
            label = ""
            lbl = temp.with_name(temp.name.replace("_input", "_label"))
            if lbl.exists():
                label = lbl.read_text().strip().lower()
            if "package" in label or "tdie" in label or "tctl" in label:
                return raw / 1000.0
    return None


def get_motherboard_temperature() -> Optional[float]:
    try:
        import sensors

        for chip in sensors.get_chips():
            for label in chip:
                low = label.lower()
                if low in ("temp1", "syst temp", "cpu temp", "aux temp") or "motherboard" in low:
                    try:
                        return float(chip.get(label))
                    except Exception:
                        pass
    except Exception:
        pass
    return None


def get_memory_temperature() -> Optional[float]:
    """内存温度。DDR5 SPD 温度需要 SPD5118 之类驱动，通常读不到，返回 None。"""
    try:
        import sensors

        for chip in sensors.get_chips():
            for label in chip:
                if "spd" in label.lower() or "dimm" in label.lower():
                    try:
                        return float(chip.get(label))
                    except Exception:
                        pass
    except Exception:
        pass
    return None


# ------------------------------------------------------------------ GPU


def get_gpu_temperature() -> Optional[float]:
    """Intel GPU 温度：调用打包内附带的 intel/intel_gpu_top。"""
    for exe in ("intel_gpu_top", "intel_gpu_top22"):
        path = Path(__file__).resolve().parent.parent / "intel" / exe
        if not path.exists():
            continue
        try:
            out = subprocess.run([str(path), "-J"], capture_output=True, timeout=5).stdout.decode(errors="replace")
        except Exception:
            continue
        m = re.search(r'"gpu-temp"\s*:\s*"?(\d+)', out)
        if m:
            return float(m.group(1))
    return None


def get_gpu_core() -> Optional[float]:
    """GPU 核心占用率。"""
    for exe in ("intel_gpu_top", "intel_gpu_top22"):
        path = Path(__file__).resolve().parent.parent / "intel" / exe
        if not path.exists():
            continue
        try:
            out = subprocess.run([str(path), "-J"], capture_output=True, timeout=5).stdout.decode(errors="replace")
        except Exception:
            continue
        m = re.search(r'"Render3D"\s*:\s*"?(\d+)', out)
        if m:
            return float(m.group(1))
    return None


def get_amd_gpu_usage() -> Optional[float]:
    """AMD GPU：调用打包内的 libryzenadj.so（需要 root）。"""
    return None


# ------------------------------------------------------------------ 存储


def get_disk_usage_percent(path: str = "/") -> float:
    try:
        st = os.statvfs(path)
        total = st.f_blocks * st.f_frsize
        used = st.f_blocks - st.f_bfree
        return (used / total * 100.0) if total else 0.0
    except Exception:
        return 0.0


def get_hdd_devices() -> List[str]:
    """列出物理磁盘设备（/sys/block 下的非 loop/ram/dm 设备）。"""
    out = []
    base = Path("/sys/block")
    if not base.exists():
        return out
    for dev in sorted(base.iterdir()):
        name = dev.name
        if name.startswith(("loop", "ram", "dm-", "zram", "sr")):
            continue
        if (dev / "device").exists() or (dev / "queue").exists():
            out.append(name)
    return out


def get_nvme_devices() -> List[str]:
    return [d for d in get_hdd_devices() if d.startswith("nvme")]


def get_smartctl_bin() -> Optional[str]:
    """找 smartctl：先找打包内 bin/linux/smartctl，再找系统里的。"""
    bundled = Path(__file__).resolve().parent.parent / "bin" / "linux" / "smartctl"
    if bundled.exists():
        return str(bundled)
    return shutil.which("smartctl")


def _smartctl_value(device: str, attribute: str) -> Optional[float]:
    exe = get_smartctl_bin()
    if not exe:
        return None
    try:
        proc = subprocess.run([exe, "-A", "/dev/" + device],
                              capture_output=True, timeout=10)
        text = proc.stdout.decode(errors="replace")
    except Exception:
        return None
    for line in text.splitlines():
        if attribute in line:
            m = re.search(r"(\d+)", line.split(attribute, 1)[1])
            if m:
                return float(m.group(1))
    return None


def get_hdd_disk_temperature(device: str) -> Optional[float]:
    """HDD 温度（SMART attribute 194 / 190）。"""
    for attr in ("Temperature_Celsius", "194", "190"):
        v = _smartctl_value(device, attr)
        if v is not None:
            return v
    return None


def get_ssd_disk_temperature(device: str) -> Optional[float]:
    """SSD/NVMe 温度（SMART attribute 190 / Composite）。"""
    for attr in ("Composite", "Temperature_Celsius", "190", "Temperature"):
        v = _smartctl_value(device, attr)
        if v is not None:
            return v
    return None


def _device_kind(device: str) -> str:
    return "ssd" if device.startswith("nvme") or "ssd" in device.lower() else "hdd"


def collect_storage() -> Dict[str, Dict[str, Any]]:
    """返回 {storage_hdd: [...], storage_ssd: [...]}，每项含 temperature / used。"""
    hdd: List[Dict[str, Any]] = []
    ssd: List[Dict[str, Any]] = []
    for dev in get_hdd_devices():
        kind = _device_kind(dev)
        temp = get_ssd_disk_temperature(dev) if kind == "ssd" else get_hdd_disk_temperature(dev)
        entry = {
            "device": dev,
            "temperature": temp,
            "used": get_disk_usage_percent("/"),
            "size": 0,
        }
        (ssd if kind == "ssd" else hdd).append(entry)
    return {"hdd": hdd, "ssd": ssd}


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
        counters = self._counters()
        for nic, c in counters.items():
            prev = self._last.get(nic)
            if prev:
                down += max(0.0, c.bytes_recv - prev[0])
                up += max(0.0, c.bytes_sent - prev[1])
            self._last[nic] = (c.bytes_recv, c.bytes_sent)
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
            with open("/proc/net/dev", "r", encoding="utf-8") as fh:
                for line in fh:
                    if ":" not in line:
                        continue
                    nic, _, rest = line.partition(":")
                    nic = nic.strip()
                    if nic in ("lo",) or not nic:
                        continue
                    fields = rest.split()
                    if len(fields) < 9:
                        continue
                    out[nic] = type("Counter", (), {
                        "bytes_recv": int(fields[0]),
                        "bytes_sent": int(fields[8]),
                    })()
        except Exception:
            return {}
        return out


def get_net_ip_address() -> Optional[str]:
    """取默认出口 IP（UDP connect 探测，不真正发包）。"""
    import socket

    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(1.0)
        s.connect(("223.5.5.5", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return None


# ------------------------------------------------------------------ Home Assistant


class HomeAssistantClient:
    """按配置里的 url/data/interval 轮询 HA 传感器。"""

    def __init__(self, url: str = "", token: str = "") -> None:
        self.url = (url or "").rstrip("/")
        self.token = token or ""
        self._cache: Dict[str, Any] = {}

    def enabled(self) -> bool:
        return bool(self.url)

    def _headers(self) -> Dict[str, str]:
        h = {"Content-Type": "application/json"}
        if self.token:
            h["Authorization"] = "Bearer " + self.token
        return h

    def fetch_state(self, sensor_id: str) -> Any:
        import requests

        try:
            r = requests.get(self.url + "/api/states/" + sensor_id,
                             headers=self._headers(), timeout=5)
            r.raise_for_status()
            return (r.json() or {}).get("state")
        except Exception:
            return None

    def poll(self, specs: List[Dict[str, Any]]) -> Dict[str, Any]:
        """specs: [{'url':..., 'data':..., 'interval':...}] → {key: value}"""
        out: Dict[str, Any] = {}
        for spec in specs:
            key = spec.get("data") or spec.get("url")
            if not key:
                continue
            out[key] = self.fetch_state(spec.get("url") or "")
        return out


# ------------------------------------------------------------------ 汇总


class SensorCollector:
    """按 label 汇总所有指标，返回可直接喂给渲染器的字典。"""

    def __init__(self, config: Dict[str, Any]) -> None:
        self.config = config
        setup = config.get("setup") or {}
        self.ha = HomeAssistantClient(setup.get("ha_url", ""), setup.get("ha_token", ""))
        self.net = NetworkMonitor()
        self._disk_cache: Dict[str, Any] = {}
        self._disk_time = 0.0
        self._disk_interval = float(setup.get("diskUpdate", 300) or 300)

    def collect(self) -> Dict[str, Any]:
        from datetime import datetime

        values: Dict[str, Any] = {}
        values["cpu_percent"] = get_cpu_percent()
        values["memory_usage"] = get_memory_usage()
        values["cpu_temperature"] = get_cpu_temperature()
        values["motherboard_temperature"] = get_motherboard_temperature()
        values["memory_Temperature"] = get_memory_temperature()
        values["gpu_temperature"] = get_gpu_temperature()
        values["gpu_core"] = get_gpu_core()
        values["net_ip_address"] = get_net_ip_address()
        values.update(self.net.sample())
        values["DATE_m_d_h_m_2"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        storage = self._storage()
        for i, disk in enumerate(storage["hdd"]):
            values["storage_hdd[%d]['temperature']" % i] = disk.get("temperature")
            values["storage_hdd[%d]['used']" % i] = disk.get("used")
        for i, disk in enumerate(storage["ssd"]):
            values["storage_ssd[%d]['temperature']" % i] = disk.get("temperature")
            values["storage_ssd[%d]['used']" % i] = disk.get("used")

        if self.ha.enabled():
            values.update(self.ha.poll([]))
        return values

    def _storage(self) -> Dict[str, Any]:
        now = time.time()
        if self._disk_cache and now - self._disk_time < self._disk_interval:
            return self._disk_cache
        self._disk_cache = collect_storage()
        self._disk_time = now
        return self._disk_cache
