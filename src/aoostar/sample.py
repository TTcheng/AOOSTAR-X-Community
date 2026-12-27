"""示例指标数据。

给「离线渲染自检」用：不接副屏也能渲染出一张完整画面，
用来验证资源、字体、绘图链路是否正常。
"""

from __future__ import annotations

import datetime
from typing import Any, Dict

#: 离线样张使用的固定时刻（与原程序基准帧同一时刻）。
#: 面板里的日期元素是实时生成的，样张若也用实时时间，
#: 每次渲染出来的 PNG 哈希都会变，无法做"包内渲染 == 工程样张"的比对。
SAMPLE_NOW = datetime.datetime(2026, 12, 24, 21, 45, 0)


def sample_values() -> Dict[str, Any]:
    """返回一份固定的示例指标（与副屏无关，仅供渲染自检）。"""
    values: Dict[str, Any] = {
        "cpu_percent": 23.4,
        "cpu_temperature": 48.0,
        "gpu_core": 51.0,
        "gpu_temperature": 55.0,
        "memory_Temperature": 0,
        "memory_usage": 62.5,
        "motherboard_temperature": 40.0,
        "net_download_speed": 1048576.0,
        "net_upload_speed": 262144.0,
        "net_ip_address": "203.0.113.7",
        "DATE_m_d_h_m_2": "2026-12-24 21:45:00",
    }
    for i in range(8):
        values[f"storage_hdd[{i}]['temperature']"] = 34 + i
        values[f"storage_hdd[{i}]['used']"] = 41.2
        values[f"storage_ssd[{i}]['temperature']"] = 39 + i
        values[f"storage_ssd[{i}]['used']"] = 55.5
    return values
