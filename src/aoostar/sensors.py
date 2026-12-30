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


def _valid_temp(value: Optional[float]) -> Optional[float]:
    """过滤明显无效的读数（未就绪的 drivetemp 会给出 0，负值/离谱高温同理）。"""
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
    """扫描 /sys/class/hwmon，返回每个芯片的名称、设备路径与温度读数。

    不依赖第三方 ``sensors`` / ``psutil``：NAS 上经常两者都没装，但内核
    暴露的 hwmon（nvme / drivetemp / spd5118 / k10temp / amdgpu 等）一直可读。
    """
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

    for chip in _hwmon_chips():
        chip_name = chip["name"].lower()
        if chip_name not in ("coretemp", "k10temp", "zenpower", "cpu_thermal", "acpitz"):
            continue
        for entry in chip["temps"]:
            label = entry["label"].lower()
            if "package" in label or label in ("tdie", "tctl") or not label:
                value = _valid_temp(entry["value"])
                if value is not None:
                    return value
    return None


def get_motherboard_temperature() -> Optional[float]:
    """主板温度：sensors 模块 → hwmon 的 SuperIO 芯片（nct/it87 等）。"""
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

    board_chip_keys = ("nct", "it87", "it86", "it8", "f718", "w836", "asus", "gigabyte", "msi", "asrock")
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
        # 没有标签时退回 temp1（SuperIO 的 temp1 通常是主板/系统温度）
        for entry in chip["temps"]:
            if entry["name"] == "temp1_input":
                value = _valid_temp(entry["value"])
                if value is not None:
                    return value
    return None


def get_memory_temperature() -> Optional[float]:
    """内存温度：优先 LM75/SPD5118 之类的 hwmon 芯片，读不到返回 None。"""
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


def get_gpu_temperature() -> Optional[float]:
    """GPU 温度：Intel 用打包内 intel_gpu_top，AMD/NVIDIA 用 hwmon。"""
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

    # amdgpu 直接在 sysfs 暴露 GPU 占用率
    drm = Path("/sys/class/drm")
    if drm.exists():
        for busy in sorted(drm.glob("card*/device/gpu_busy_percent")):
            try:
                return float(busy.read_text().strip())
            except Exception:
                continue
    return None


def get_amd_gpu_usage() -> Optional[float]:
    """AMD GPU：调用打包内的 libryzenadj.so（需要 root）。"""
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
    out: List[str] = []
    base = Path("/sys/block")
    if not base.exists():
        return out
    for dev in sorted(base.iterdir(), key=lambda p: p.name):
        if re.match(r"^nvme\d+n\d+$", dev.name):
            out.append(dev.name)
    return out


def get_smartctl_bin() -> Optional[str]:
    """找 smartctl：打包内 bin/linux/smartctl，其次系统路径（含 /usr/sbin）。"""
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
    # 服务进程的 PATH 可能不含 /usr/sbin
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
    """解析 ATA 硬盘温度：取属性 194（Temperature_Celsius）/ 190 的 RAW_VALUE。"""
    for attr in ("194", "190"):
        m = re.search(r"^\s*%s\s+\S+.*?\s-\s+(\d+)" % attr, text, re.MULTILINE)
        if m:
            return float(m.group(1))
    m = re.search(r"Temperature_Celsius\s+\S+\s+\S+\s+\S+\s+\S+\s+\S+\s+\S+\s+-\s+(\d+)", text)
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
    """HDD 温度：优先 drivetemp hwmon，其次 SMART attribute 194 / 190。"""
    temp = _hwmon_disk_temperature(device)
    if temp is not None:
        return temp
    return _parse_hdd_smartctl(_smartctl_attribute_text(device))


def get_ssd_disk_temperature(device: str) -> Optional[float]:
    """SSD/NVMe 温度：优先 nvme hwmon，其次 smartctl（NVMe 温度行）。"""
    temp = _hwmon_disk_temperature(device)
    if temp is not None:
        return temp
    return _parse_ssd_smartctl(_smartctl_attribute_text(device))


def collect_storage() -> Dict[str, Dict[str, Any]]:
    """返回 {hdd: [...], ssd: [...]}，每项含 temperature / used。"""
    used = get_disk_usage_percent("/")
    hdd: List[Dict[str, Any]] = []
    for dev in get_hdd_devices():
        hdd.append({
            "device": dev,
            "temperature": get_hdd_disk_temperature(dev),
            "used": used,
            "size": 0,
        })
    ssd: List[Dict[str, Any]] = []
    for dev in get_nvme_devices():
        ssd.append({
            "device": dev,
            "temperature": get_ssd_disk_temperature(dev),
            "used": used,
            "size": 0,
        })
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
