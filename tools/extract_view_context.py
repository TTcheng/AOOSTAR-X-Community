#!/usr/bin/env python3
"""抓取原程序 config / custom_panel 视图函数的局部变量（选项表、模板上下文）。

用 sys.settrace 捕获视图执行时的 frame locals，等价于"运行一次只读查询"。
视图只做 render_template 与查配置，不写盘、不开串口。
"""
import json
import marshal
import os
import sys

CARCHIVE = os.environ.get("AOOSTAR_CARCHIVE",
                           "/tmp/aoostar-re-work/extract/onefile/carchive")
sys._MEIPASS = CARCHIVE
os.chdir(CARCHIVE)  # Flask 模板目录 static/web 是相对 CWD 的

MAGIC = bytes.fromhex("f30d0d0a")
SRC, OUT = sys.argv[1], sys.argv[2]
raw = open(SRC, "rb").read()
if raw[:4] == MAGIC:
    raw = raw[16:]
code = marshal.loads(raw)
ns = {"__name__": "aoostar_recovered", "__file__": os.path.abspath(SRC),
      "__builtins__": __builtins__}
exec(code, ns)

app = ns["app"]
captured = {}


def tracer(frame, event, arg):
    if event == "return" and frame.f_code.co_name in ("config", "custom_panel"):
        captured[frame.f_code.co_name] = dict(frame.f_locals)
    return tracer


with app.test_request_context("/config"):
    sys.settrace(tracer)
    try:
        app.view_functions["config"]()
    except Exception as exc:
        captured["config_error"] = repr(exc)
    finally:
        sys.settrace(None)

with app.test_request_context("/custom_panel"):
    sys.settrace(tracer)
    try:
        app.view_functions["custom_panel"]()
    except Exception as exc:
        captured["custom_panel_error"] = repr(exc)
    finally:
        sys.settrace(None)

out = {}
for name, loc in captured.items():
    if name.endswith("_error"):
        out[name] = loc
        continue
    entry = {}
    for k, v in loc.items():
        try:
            json.dumps(v)
            entry[k] = v
        except Exception:
            entry[k] = repr(v)[:200]
    out[name] = entry

os.makedirs(os.path.dirname(OUT), exist_ok=True)
with open(OUT, "w", encoding="utf-8") as fh:
    json.dump(out, fh, ensure_ascii=False, indent=1, default=repr)
print("captured:", list(out.keys()))
for k, v in out.items():
    if isinstance(v, dict):
        print(" ", k, "->", sorted(v.keys()))
