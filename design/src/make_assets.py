#!/usr/bin/env python3
"""生成设计稿用的面板素材（只读项目渲染器，不改任何业务代码）。

产出：
  design/assets/panels/*.png      960x376 的面板画面（系统 8 张 + 自定义 3 张）
  design/assets/panels/boxes.json 每个面板里元素的包围盒（给编辑器设计稿画选中框）
  design/assets/panels/pics/*.png 自定义面板用到的仪表 / 指针 / 进度条贴图（占位素材）

系统面板直接取 resources/Monitor3_linux.json 里的 diy 段，用项目自己的
render_panel 渲染，所以设计稿里的预览就是副屏真实会显示的样子。
"""
from __future__ import annotations

import datetime
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from aoostar.config import append_vendor_path  # noqa: E402
from aoostar.render import render_panel, set_fixed_now  # noqa: E402

append_vendor_path()

from PIL import Image, ImageDraw  # noqa: E402

OUT = ROOT / "design" / "assets" / "panels"
PICS = OUT / "pics"
OUT.mkdir(parents=True, exist_ok=True)
PICS.mkdir(parents=True, exist_ok=True)

W, H = 960, 376
SS = 4  # 贴图超采样倍数

set_fixed_now(datetime.datetime(2026, 12, 29, 17, 5, 0))

VALUES = {
    "cpu_percent": 23.4,
    "cpu_temperature": 48.0,
    "gpu_core": 51.0,
    "gpu_temperature": 55.0,
    "memory_Temperature": 41.0,
    "memory_usage": 62.5,
    "motherboard_temperature": 40.0,
    "net_download_speed": "12.4 MB/s",
    "net_upload_speed": "2.1 MB/s",
    "net_ip_address": "203.0.113.7",
}
for i in range(8):
    VALUES[f"storage_hdd[{i}]['temperature']"] = 34 + i
    VALUES[f"storage_hdd[{i}]['used']"] = 41.2 + i * 6.3
    VALUES[f"storage_ssd[{i}]['temperature']"] = 39 + i
    VALUES[f"storage_ssd[{i}]['used']"] = 55.5 - i * 4.1


# ------------------------------------------------------------------ 占位贴图
def make_gauge(path: Path, size: int = 260) -> None:
    """270° 环形仪表底图（扇形元素按数值遮罩后只露出一段）。"""
    s = size * SS
    im = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    pad = 14 * SS
    box = (pad, pad, s - pad, s - pad)
    d.arc(box, start=-90, end=180, fill=(53, 224, 161, 255), width=18 * SS)
    cx = cy = s / 2
    for i in range(0, 271, 15):
        a = math.radians(i - 90)
        r1 = (s / 2 - pad) - 26 * SS
        r2 = (s / 2 - pad) - (40 * SS if i % 45 == 0 else 33 * SS)
        d.line((cx + r1 * math.cos(a), cy + r1 * math.sin(a),
                cx + r2 * math.cos(a), cy + r2 * math.sin(a)),
               fill=(255, 255, 255, 150 if i % 45 == 0 else 80), width=3 * SS)
    im.resize((size, size), Image.Resampling.LANCZOS).save(path)


def make_dial(path: Path, size: int = 260) -> None:
    """指针仪表的刻度盘底图。"""
    s = size * SS
    im = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    pad = 14 * SS
    box = (pad, pad, s - pad, s - pad)
    d.arc(box, start=-90, end=180, fill=(255, 255, 255, 46), width=4 * SS)
    cx = cy = s / 2
    for i in range(0, 271, 15):
        a = math.radians(i - 90)
        r1 = (s / 2 - pad) - 10 * SS
        r2 = (s / 2 - pad) - (28 * SS if i % 45 == 0 else 18 * SS)
        d.line((cx + r1 * math.cos(a), cy + r1 * math.sin(a),
                cx + r2 * math.cos(a), cy + r2 * math.sin(a)),
               fill=(255, 255, 255, 170 if i % 45 == 0 else 90), width=3 * SS)
    im.resize((size, size), Image.Resampling.LANCZOS).save(path)


def make_needle(path: Path, size: int = 160) -> None:
    """指针贴图：0° 指向正上方，绕图片中心旋转。"""
    s = size * SS
    im = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c = s / 2
    d.polygon([(c - 5 * SS, c + 14 * SS), (c + 5 * SS, c + 14 * SS), (c, c - 62 * SS)],
              fill=(255, 180, 84, 255))
    d.ellipse((c - 13 * SS, c - 13 * SS, c + 13 * SS, c + 13 * SS), fill=(233, 238, 240, 255))
    d.ellipse((c - 5 * SS, c - 5 * SS, c + 5 * SS, c + 5 * SS), fill=(17, 21, 24, 255))
    im.resize((size, size), Image.Resampling.LANCZOS).save(path)


def make_bg(path: Path) -> None:
    """自定义面板背景（占位）：深色斜向渐变 + 细网格。"""
    im = Image.new("RGB", (W, H), (10, 13, 15))
    px = im.load()
    for y in range(H):
        for x in range(W):
            t = (x / W) * 0.5 + (y / H) * 0.5
            px[x, y] = (int(10 + 10 * t), int(14 + 16 * t), int(17 + 20 * t))
    d = ImageDraw.Draw(im, "RGBA")
    for x in range(0, W, 40):
        d.line((x, 0, x, H), fill=(255, 255, 255, 9))
    for y in range(0, H, 40):
        d.line((0, y, W, y), fill=(255, 255, 255, 9))
    im.save(path, quality=95)


make_gauge(PICS / "gauge.png")
make_dial(PICS / "dial.png")
make_needle(PICS / "needle.png")
make_bg(PICS / "bg-custom.jpg")


# ------------------------------------------------------------------ 自定义面板
def _base(name, mode, label, x, y):
    return {"id": name, "name": name, "mode": mode, "type": 1, "label": label,
            "x": x, "y": y, "width": 0, "height": 0, "fontSize": 24,
            "fontColor": -1, "fontFamily": "HarmonyOS_Sans_SC_Bold",
            "fontWeight": "normal", "textAlign": "center", "integerDigits": -1,
            "decimalDigits": 0, "unit": "", "minAngle": 0, "maxAngle": 180,
            "minValue": 0, "maxValue": 100, "direction": 1, "textDirection": 0,
            "pic": "", "xz_x": 0, "xz_y": 0}


def text(name, label, x, y, size, unit="", align="center"):
    el = _base(name, 1, label, x, y)
    el.update(fontSize=size, unit=unit, textAlign=align)
    return el


def gauge(name, label, x, y, pic="gauge.png"):
    el = _base(name, 2, label, x, y)
    el.update(maxAngle=270, pic=pic)
    return el


def bar(name, label, x, y, pic="progress2.png"):
    el = _base(name, 3, label, x, y)
    el.update(textAlign="left", pic=pic)
    return el


def pointer(name, label, x, y, pic="needle.png"):
    el = _base(name, 4, label, x, y)
    el.update(maxAngle=270, pic=pic)
    return el


BG = str(PICS / "bg-custom.jpg")

CUSTOM = {
    "c1-minimal": {
        "name": "极简监控",
        "img": BG,
        "sensor": [
            text("CPU 温度", "cpu_temperature", 250, 150, 132),
            text("CPU 占用", "cpu_percent", 250, 290, 44, "%"),
            text("内存占用", "memory_usage", 700, 110, 44, "%"),
            text("时间", "DATE_m_d_h_m_2", 700, 200, 40),
            text("下行", "net_download_speed", 700, 290, 32),
        ],
    },
    "c2-gauge": {
        "name": "仪表盘",
        "img": BG,
        "sensor": [
            gauge("CPU 温度表", "cpu_temperature", 190, 200),
            text("CPU 温度值", "cpu_temperature", 190, 214, 56),
            text("CPU 温度标签", "cpu_temperature", 190, 62, 22, "℃"),
            pointer("CPU 占用指针", "cpu_percent", 500, 200),
            text("CPU 占用值", "cpu_percent", 500, 250, 44, "%"),
            text("CPU 占用标签", "cpu_percent", 500, 62, 22),
            bar("内存占用条", "memory_usage", 690, 150),
            text("内存占用值", "memory_usage", 800, 110, 32, "%"),
            text("内存标签", "memory_usage", 690, 110, 22, "", align="left"),
            text("时间", "DATE_m_d_h_m_2", 800, 270, 30),
        ],
    },
    "c3-storage": {
        "name": "存储占用",
        "img": BG,
        "sensor": [
            text("标题", "DATE_m_d_h_m_2", 200, 50, 28),
            bar("固态1 占用", "storage_ssd[0]['used']", 80, 120),
            text("固态1 温度", "storage_ssd[0]['temperature']", 340, 128, 26, "℃"),
            bar("固态2 占用", "storage_ssd[1]['used']", 80, 180),
            text("固态2 温度", "storage_ssd[1]['temperature']", 340, 188, 26, "℃"),
            bar("固态3 占用", "storage_ssd[2]['used']", 80, 240),
            text("固态3 温度", "storage_ssd[2]['temperature']", 340, 248, 26, "℃"),
            bar("硬盘1 占用", "storage_hdd[0]['used']", 520, 120),
            text("硬盘1 温度", "storage_hdd[0]['temperature']", 780, 128, 26, "℃"),
            bar("硬盘2 占用", "storage_hdd[1]['used']", 520, 180),
            text("硬盘2 温度", "storage_hdd[1]['temperature']", 780, 188, 26, "℃"),
            bar("硬盘3 占用", "storage_hdd[2]['used']", 520, 240),
            text("硬盘3 温度", "storage_hdd[2]['temperature']", 780, 248, 26, "℃"),
            text("主板温度", "motherboard_temperature", 480, 320, 30, "℃"),
        ],
    },
}


# ------------------------------------------------------------------ 渲染 + 包围盒
def boxes_for(panel, trace):
    out = []
    tr = {}
    for t in trace:
        tr.setdefault(t["label"], []).append(t)
    for el in panel["sensor"]:
        mode = int(el.get("mode", 1))
        item = {"id": el.get("id") or el.get("name"), "name": el["name"], "mode": mode,
                "label": el["label"]}
        if mode == 1 and tr.get(el["label"]):
            # 同一数据源可能画多个文本元素，渲染器按顺序逐个落笔，这里按顺序取回
            t = tr[el["label"]].pop(0)
            item["box"] = [round(t["x"]), round(t["y"]), round(t["width"]), round(t["height"])]
        else:
            pic = el.get("pic") or ""
            w, h = 0, 0
            if pic:
                p = PICS / pic
                if not p.exists():
                    p = ROOT / "resources" / "sys_img" / pic
                if p.exists():
                    w, h = Image.open(p).size
            if mode == 2:
                item["box"] = [el["x"] - w // 2, el["y"] - h // 2, w, h]
            elif mode == 3:
                item["box"] = [el["x"], el["y"], w, h]
            elif mode == 4:
                item["box"] = [el["x"] + el.get("xz_x", 0) - w // 2,
                               el["y"] + el.get("xz_y", 0) - h // 2, w, h]
            else:
                item["box"] = [el["x"], el["y"], 0, 0]
        out.append(item)
    return out


def render(key, panel):
    trace = []
    img = render_panel(panel, VALUES, trace=trace)
    img.convert("RGB").save(OUT / f"{key}.png")
    return boxes_for(panel, trace)


result = {}
cfg = json.loads((ROOT / "resources" / "Monitor3_linux.json").read_text(encoding="utf-8"))
for i, panel in enumerate(cfg["diy"], start=1):
    key = f"t{i}"
    result[key] = {"name": f"系统面板 {i}", "img": panel["img"], "elements": render(key, panel)}
for key, panel in CUSTOM.items():
    result[key] = {"name": panel["name"], "img": Path(panel["img"]).name,
                   "elements": render(key, panel)}

(OUT / "boxes.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
print("已生成", len(result), "张面板：", ", ".join(result))
