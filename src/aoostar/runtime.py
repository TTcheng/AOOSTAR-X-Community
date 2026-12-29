"""进程内共享的运行时状态。

后台页面要回答「副屏连没连上」「现在显示的是哪张面板」「下一张还有多少秒」
这类问题，可这些只有推帧线程知道。用一个模块级对象在进程内传递，
不引入锁文件或 IPC 之类的东西。

没接副屏时（``AOOSTAR_DISABLE_SERIAL=1``、或者网页单独跑起来测试）
字段保持默认值，页面显示「未连接」，但画面预览依然可用 —— 预览走的是
渲染链路，不依赖串口。
"""

from __future__ import annotations

import threading
import time
from typing import Any, Dict, Optional

_lock = threading.Lock()

_state: Dict[str, Any] = {
    "serial": False,          # 串口是否连上
    "screen_on": True,        # 副屏当前是否点亮
    "panel_index": 0,         # 正在显示的轮换位次（0 起）
    "panel_count": 0,         # 轮换里一共有几张
    "panel_name": "",         # 正在显示的这张叫什么
    "next_switch_at": 0.0,    # 下一张的切换时刻（epoch 秒；0 表示还没开始轮换）
    "switch_time": 30.0,      # 配置里的轮换间隔
    "started_at": time.time(),# 服务启动时刻
    "frames": 0,              # 累计成功推帧数
    "last_error": "",         # 最近一次失败原因（给页面排查用）
}


def reset() -> None:
    """测试用：把状态恢复到初始值。"""
    with _lock:
        _state.update({
            "serial": False, "screen_on": True, "panel_index": 0,
            "panel_count": 0, "panel_name": "", "next_switch_at": 0.0,
            "switch_time": 30.0, "started_at": time.time(),
            "frames": 0, "last_error": "",
        })


def update(**fields: Any) -> None:
    """更新若干字段（只写传入的键）。"""
    with _lock:
        for key, value in fields.items():
            if key in _state:
                _state[key] = value


def snapshot() -> Dict[str, Any]:
    """取一份拷贝，供视图使用（避免调用方读到半更新状态）。"""
    with _lock:
        data = dict(_state)
    data["uptime"] = max(0.0, time.time() - float(data["started_at"]))
    data["rotate_left"] = _rotate_left(data)
    return data


def _rotate_left(data: Dict[str, Any]) -> float:
    """距离下一张还有多少秒（0 表示即将切换或还没开始轮换）。"""
    if not data.get("next_switch_at"):
        return 0.0
    left = float(data["next_switch_at"]) - time.time()
    if left < 0:
        return 0.0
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
