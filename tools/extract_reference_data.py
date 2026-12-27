#!/usr/bin/env python3
"""在沙箱里执行原程序模块体，并调用其纯函数取得精确参考数据。

只调用无副作用的查询函数（format_system_options / get_available_fonts /
load_custom_panels / get_config），不触碰串口、不启服务、不写文件。
"""
import json
import marshal
import os
import sys

CARCHIVE = os.environ.get("AOOSTAR_CARCHIVE",
                           "/tmp/aoostar-re-work/extract/onefile/carchive")
sys._MEIPASS = CARCHIVE

MAGIC = bytes.fromhex("f30d0d0a")
SRC, OUT = sys.argv[1], sys.argv[2]
raw = open(SRC, "rb").read()
if raw[:4] == MAGIC:
    raw = raw[16:]
code = marshal.loads(raw)

ns = {"__name__": "aoostar_recovered", "__file__": os.path.abspath(SRC),
      "__builtins__": __builtins__}
exec(code, ns)

out = {}

# 传感器/硬件选项表（web 后台"选择监控参数"下拉框的数据源）
try:
    out["system_options"] = ns["format_system_options"]()
except Exception as exc:
    out["system_options_error"] = repr(exc)

# 可用字体
try:
    out["fonts"] = list(ns["get_available_fonts"]())
except Exception as exc:
    out["fonts_error"] = repr(exc)

# 默认配置（第一次运行时复制到 CONFIG_PATH 的那份）
try:
    cfg = ns["get_config"]()
    out["default_config"] = cfg
except Exception as exc:
    out["default_config_error"] = repr(exc)

# 路由表
out["routes"] = sorted(
    ({"rule": r.rule, "methods": sorted(m for m in r.methods if m not in ("HEAD", "OPTIONS"))}
     for r in ns["app"].url_map.iter_rules()),
    key=lambda r: r["rule"])

# 协议常量（运行时真值）
out["protocol"] = {
    "header_start": ns["header_start"].hex(),
    "header_end": ns["header_end"].hex(),
    "header": ns["header"].hex(),
}

# 传感器标签解析正则
pat = ns.get("SENSOR_LABEL_PATTERN")
out["sensor_label_pattern"] = getattr(pat, "pattern", None)

os.makedirs(os.path.dirname(OUT), exist_ok=True)
with open(OUT, "w", encoding="utf-8") as fh:
    json.dump(out, fh, ensure_ascii=False, indent=1)

print("system_options:", type(out.get("system_options")),
      len(out.get("system_options") or []))
print("fonts:", len(out.get("fonts") or []))
print("default_config keys:", list((out.get("default_config") or {}).keys()))
print("wrote", OUT)
