"""配置读写与路径解析。

源自 AOOSTAR-X 1.3.6 的等价还原实现（社区版 AOOSTAR-X-Community），
工程化时做了两处调整：

1. **资源路径一律绝对化**（修复原还原包 README 第 4 步的已知缺陷）。
   原实现用 ``Path(sys._MEIPASS).joinpath(*parts)``，当 ``AOOSTAR_CARCHIVE``
   指向相对路径时，Flask 会按 ``app.root_path`` 去解析模板目录，导致模板找不到
   （登录页 / 配置页三项验证失败）。这里统一用绝对路径。
2. **资源根目录可配置**：``AOOSTAR_RESOURCES`` > ``AOOSTAR_CARCHIVE`` >
   ``sys._MEIPASS`` > 源码树内的 ``resources/``，让同一份代码在
   「源码运行 / 打包运行 / 逆向验证」三种场景下都能找到资源。

配置文件
  * 文件名固定为 ``Monitor3.json``，放在 ``CONFIG_PATH`` 环境变量指定的目录；
    未设置时按 POSIX 约定取 ``~/.config/AOOSTAR-X-Community/Monitor3.json``。
  * 首次运行把打包内的 ``Monitor3_linux.json`` / ``Monitor3_win.json`` 复制成
    ``Monitor3.json``（原程序用 ``shutil.copyfile``）。
  * 用一个 ``.pid`` 锁文件做单实例互斥。

``setup`` 段控制刷新行为：
    type          面板类型
    offDisplay    是否在开机时关屏
    controlParams 是否允许改监控参数
    controlDiskTemp 是否允许监控硬盘温度
    customPanel   是否使用自定义面板
    language      0=中文 1=English 2=日本語
    switchTime    面板轮换间隔（秒，字符串）
    operationMode 电源模式
    theme         主题
    diskUpdate    硬盘轮询周期（秒，默认 300）
    refresh       刷新标记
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

#: 用户级配置目录名（社区版独立于官方版，避免两边互相覆盖）
CONFIG_DIR_NAME = "AOOSTAR-X-Community"

#: 日志目录名（放在配置目录之下；社区版与官方版区分开）
LOG_DIR_NAME = "aoostar-x-community-logs"

#: 后台管理服务默认端口。官方版用 5123，社区版改用 5124，
#: 这样官方插件与社区版可以同时运行、互不抢端口。
#: 需要改回时用环境变量 ``AOOSTAR_WEB_PORT=5123`` 覆盖。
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
    """返回 ``Monitor3.json`` 的绝对路径。

    优先使用 ``CONFIG_PATH`` 环境变量（飞牛 fpk 通过它指向
    ``/var/apps/AOOSTAR-X-Community/etc``），否则退回 XDG 风格目录。
    """
    custom = os.environ.get("CONFIG_PATH")
    if custom:
        return Path(custom).expanduser().resolve() / CONFIG_FILENAME
    return Path(os.path.expanduser("~")) / ".config" / CONFIG_DIR_NAME / CONFIG_FILENAME


def get_custom_panels_path() -> Path:
    return get_config_path().parent / CUSTOM_PANELS_FILENAME


def get_lock_path() -> Path:
    return get_config_path().parent / LOCK_FILENAME


def get_resource_root() -> Path:
    """返回资源根目录（绝对路径）。

    解析顺序：

    1. ``AOOSTAR_RESOURCES`` —— 打包后由启动脚本注入，指向 ``resources/``；
    2. ``AOOSTAR_CARCHIVE``  —— 兼容逆向还原流程（指向 PyInstaller 解包目录）；
    3. ``sys._MEIPASS``      —— PyInstaller onefile 运行时的临时解包目录；
    4. 源码树布局的 ``<项目根>/resources/``（开发态直接 ``python src/main.py``）。
    """
    import sys

    env = os.environ.get("AOOSTAR_RESOURCES") or os.environ.get("AOOSTAR_CARCHIVE")
    if env:
        return Path(env).expanduser().resolve()
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass).expanduser().resolve()
    # src/aoostar/config.py -> <项目根>/resources
    return Path(__file__).resolve().parent.parent.parent / "resources"


def resource_path(*parts: str) -> Path:
    """打包资源路径。**始终返回绝对路径**。

    绝对化是必须的：Flask 的 ``template_folder`` 会与 ``app.root_path``
    一起参与模板查找，传入相对路径会解析到错误的目录下。
    """
    return get_resource_root().joinpath(*parts)


def append_vendor_path() -> Path | None:
    """把随包依赖目录（``vendor/``）**追加**到 ``sys.path`` 末尾。

    只做兜底：系统里已经装好的 Pillow / psutil 优先级更高。
    之所以不放在 ``PYTHONPATH`` 前面，是因为随包的二进制依赖是按某个
    Python ABI 编译的（例如 cp311），顶掉系统里可用的同名包反而会坏事。

    目录位置：与源码目录同级 —— ``<包根>/app/aoostar`` → ``<包根>/vendor``，
    ``<包根>/src/aoostar`` → ``<包根>/vendor``。
    """
    import sys

    vendor = Path(__file__).resolve().parent.parent.parent / "vendor"
    if not vendor.is_dir():
        return None
    path = str(vendor)
    if path not in sys.path:
        sys.path.append(path)
    return vendor


def default_config_template() -> Path:
    """返回随包附带的默认配置模板（按平台区分）。"""
    name = "Monitor3_win.json" if os.name == "nt" else "Monitor3_linux.json"
    return resource_path(name)


def ensure_config() -> Path:
    """首次运行时生成 ``Monitor3.json``，返回其路径。"""
    path = get_config_path()
    if path.exists():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    template = default_config_template()
    if template.exists():
        shutil.copyfile(template, path)
    else:
        path.write_text(
            json.dumps(
                {"credentials": {"username": "admin", "password": "123456"},
                 "setup": dict(DEFAULT_SETUP), "mianban": [1, 2], "diy": []},
                ensure_ascii=False, indent=2),
            encoding="utf-8")
    return path


def load_config() -> Dict[str, Any]:
    """读取配置；文件缺失或损坏时返回一份带默认值的配置。"""
    path = ensure_config()
    try:
        with open(path, "r", encoding="utf-8") as fh:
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
    """原子写回配置。"""
    path = ensure_config()
    tmp = path.with_suffix(".json.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def load_custom_panels() -> list:
    path = get_custom_panels_path()
    if not path.exists():
        return []
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError):
        return []
    # 文件被手工改坏 / 旧接口写进了非列表数据时不要把异常抛给渲染循环
    if not isinstance(data, list):
        return []
    return [p for p in data if isinstance(p, dict)]


def save_custom_panels(panels: list) -> None:
    """原子写回自定义面板（先写临时文件再替换，避免截断造成整份丢失）。"""
    path = get_custom_panels_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(panels, fh, ensure_ascii=False, indent=2)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


class SingleInstanceLock:
    """基于 PID 文件的单实例互斥，等价于原程序的 prevent_multiple_instances。"""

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
        if self._fd is not None:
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
