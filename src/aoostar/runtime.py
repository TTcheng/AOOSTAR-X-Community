"""进程内共享的运行时状态（推帧线程写，Web 页面读）。"""

from __future__ import annotations

import threading
import time
from typing import Any, Dict

_lock = threading.Lock()


def _initial_state() -> Dict[str, Any]:
    return {
        "serial": False,
        "screen_on": True,
        "panel_index": 0,
        "panel_count": 0,
        "panel_name": "",
        "next_switch_at": 0.0,
        "switch_time": 30.0,
        "started_at": time.time(),
        "frames": 0,
        "last_error": "",
    }


_state: Dict[str, Any] = _initial_state()


def reset() -> None:
    with _lock:
        _state.clear()
        _state.update(_initial_state())


def update(**fields: Any) -> None:
    with _lock:
        for key, value in fields.items():
            if key in _state:
                _state[key] = value


def snapshot() -> Dict[str, Any]:
    with _lock:
        data = dict(_state)
    data["uptime"] = max(0.0, time.time() - float(data["started_at"]))
    data["rotate_left"] = _rotate_left(data)
    return data


def _rotate_left(data: Dict[str, Any]) -> float:
    if not data.get("next_switch_at"):
        return 0.0
    left = max(0.0, float(data["next_switch_at"]) - time.time())
    ceiling = float(data.get("switch_time") or 0)
    if ceiling > 0:
        left = min(left, ceiling)
    return round(left, 1)


def set_connected(connected: bool, error: str = "") -> None:
    update(serial=bool(connected), last_error=error if not connected else "")


def set_panel(index: int, count: int, name: str, next_at: float,
              switch_time: float) -> None:
    update(panel_index=index, panel_count=count, panel_name=name,
           next_switch_at=next_at, switch_time=switch_time)


def count_frame() -> None:
    with _lock:
        _state["frames"] = int(_state["frames"]) + 1
