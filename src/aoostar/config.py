"""配置读写与资源路径解析。

资源根目录优先级：AOOSTAR_RESOURCES > AOOSTAR_CARCHIVE > sys._MEIPASS > 源码树 resources/。
配置文件为 CONFIG_PATH 目录下的 Monitor3.json（默认 ~/.config/AOOSTAR-X-Community/）。
"""

from __future__ import annotations

import fcntl
import json
import os
import shutil
from pathlib import Path
from typing import Any, Dict

CONFIG_FILENAME = "Monitor3.json"
CUSTOM_PANELS_FILENAME = "custom_panels.json"
LOCK_FILENAME = ".pid"
CONFIG_DIR_NAME = "AOOSTAR-X-Community"
LOG_DIR_NAME = "aoostar-x-community-logs"
DEFAULT_WEB_PORT = 5124

DEFAULT_SETUP: Dict[str, Any] = {
    "type": 1,
    "offDisplay": True,
    "controlParams": True,
    "controlDiskTemp": True,
    "customPanel": False,
    "language": 0,
    "switchTime": "30",
    "operationMode": 0,
    "theme": 0,
    "diskUpdate": 300,
    "refresh": 1,
}


def get_config_path() -> Path:
    custom = os.environ.get("CONFIG_PATH")
    if custom:
        return Path(custom).expanduser().resolve() / CONFIG_FILENAME
    return Path.home() / ".config" / CONFIG_DIR_NAME / CONFIG_FILENAME


def get_custom_panels_path() -> Path:
    return get_config_path().parent / CUSTOM_PANELS_FILENAME


def get_lock_path() -> Path:
    return get_config_path().parent / LOCK_FILENAME


def get_resource_root() -> Path:
    import sys

    env = os.environ.get("AOOSTAR_RESOURCES") or os.environ.get("AOOSTAR_CARCHIVE")
    if env:
        return Path(env).expanduser().resolve()
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass).expanduser().resolve()
    return Path(__file__).resolve().parent.parent.parent / "resources"


def resource_path(*parts: str) -> Path:
    """资源路径（必须绝对路径，Flask 模板查找依赖它）。"""
    return get_resource_root().joinpath(*parts)


def append_vendor_path():
    """把随包 vendor/ 追加到 sys.path 末尾（系统已装依赖优先）。"""
    import sys

    vendor = Path(__file__).resolve().parent.parent.parent / "vendor"
    if not vendor.is_dir():
        return None
    path = str(vendor)
    if path not in sys.path:
        sys.path.append(path)
    return vendor


def default_config_template() -> Path:
    name = "Monitor3_win.json" if os.name == "nt" else "Monitor3_linux.json"
    return resource_path(name)


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def ensure_config() -> Path:
    path = get_config_path()
    if path.exists():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    template = default_config_template()
    if template.exists():
        shutil.copyfile(template, path)
    else:
        path.write_text(json.dumps({
            "credentials": {"username": "admin", "password": "123456"},
            "setup": dict(DEFAULT_SETUP), "mianban": [1, 2], "diy": [],
        }, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def load_config() -> Dict[str, Any]:
    path = ensure_config()
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError):
        data = {}
    data.setdefault("credentials", {"username": "admin", "password": "123456"})
    setup = dict(DEFAULT_SETUP)
    setup.update(data.get("setup") or {})
    data["setup"] = setup
    data.setdefault("mianban", [1, 2])
    data.setdefault("diy", [])
    return data


def save_config(data: Dict[str, Any]) -> None:
    path = ensure_config()
    _atomic_write_json(path, data)


def load_custom_panels() -> list:
    path = get_custom_panels_path()
    if not path.exists():
        return []
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(data, list):
        return []
    return [p for p in data if isinstance(p, dict)]


def save_custom_panels(panels: list) -> None:
    _atomic_write_json(get_custom_panels_path(), panels)


class SingleInstanceLock:
    """基于 PID 文件的单实例互斥。"""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or get_lock_path()
        self._fd = None

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fd = open(self.path, "w")
        try:
            fcntl.flock(self._fd.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self._fd.close()
            self._fd = None
            return False
        self._fd.write(str(os.getpid()))
        self._fd.flush()
        return True

    def release(self) -> None:
        if self._fd is None:
            return
        try:
            fcntl.flock(self._fd.fileno(), fcntl.LOCK_UN)
        finally:
            self._fd.close()
            self._fd = None
        try:
            self.path.unlink()
        except OSError:
            pass

    def __enter__(self):
        if not self.acquire():
            raise RuntimeError("程序已在运行，禁止重复启动！")
        return self

    def __exit__(self, *exc):
        self.release()
