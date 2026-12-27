#!/usr/bin/env python3
"""在沙箱里执行原程序的模块体，取出精确的模块级常量（不启动任何服务）。

安全边界
  * 用 __name__ = 'aoostar_recovered' 执行，模块末尾的
    `if __name__ == '__main__': main()` 因此不会触发。
  * 模块体内唯一的 I/O 是 Flask app 对象创建与若干 print；
    所有 mkdir / copyfile / app.run / 线程启动都位于函数体内，不会执行。
  * CWD 与 CONFIG_PATH 都指向本次任务的临时目录。
"""
import json
import marshal
import os
import sys

MAGIC = bytes.fromhex("f30d0d0a")
SRC = sys.argv[1]
OUT = sys.argv[2]

raw = open(SRC, "rb").read()
if raw[:4] == MAGIC:
    raw = raw[16:]
code = marshal.loads(raw)

namespace = {
    "__name__": "aoostar_recovered",
    "__file__": os.path.abspath(SRC),
    "__builtins__": __builtins__,
}
sys.modules["aoostar_recovered"] = type(sys)("aoostar_recovered")
exec(code, namespace)

result = {
    "TRANSLATIONS": namespace.get("TRANSLATIONS"),
    "DEFAULT_SETUP_KEYS": sorted((namespace.get("DEFAULT_SETUP") or {}).keys()),
}
# 模块级常量里与协议/配置相关的值
for key in ("header_start", "header_end", "header", "USB_VID", "USB_PID",
            "CONFIG_FILENAME", "SENSOR_LABEL_PATTERN"):
    if key in namespace:
        v = namespace[key]
        if isinstance(v, bytes):
            result[key] = v.hex()
        elif hasattr(v, "pattern"):
            result[key] = {"pattern": v.pattern, "flags": str(v.flags)}
        elif isinstance(v, (int, float, str, bool, type(None))):
            result[key] = v
        else:
            result[key] = repr(v)

# 路由表
app = namespace.get("app")
routes = []
if app is not None:
    for rule in app.url_map.iter_rules():
        routes.append({"rule": rule.rule, "methods": sorted(rule.methods)})
result["routes"] = sorted(routes, key=lambda r: r["rule"])

os.makedirs(os.path.dirname(OUT), exist_ok=True)
with open(OUT, "w", encoding="utf-8") as fh:
    json.dump(result, fh, ensure_ascii=False, indent=1)

t = result["TRANSLATIONS"] or {}
print("TRANSLATIONS languages:", list(t.keys()))
for lang, d in t.items():
    print(f"  {lang}: {len(d)} keys")
print("routes:", len(result["routes"]))
for r in result["routes"]:
    print("   ", r["rule"], r["methods"])
print("wrote", OUT)
