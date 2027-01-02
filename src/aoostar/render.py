"""副屏画面合成（960×376 RGBA）。

排版口径与原程序一致：
* 画布 960×376，背景图只在尺寸不符时 LANCZOS 缩放；
* 每个元素画在独立透明图层上，按墨迹包围盒裁剪后 alpha 合成；
* 按 ``mode`` 分派绘制类型：1=文本 2=扇形 3=进度条 4=指针；
* 文字宽 = 各字形前进宽度之和，高 = (ascent − descent) × 字号 / unitsPerEm；
* 水平按 textAlign 定位，垂直居中。
"""

from __future__ import annotations

import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .config import resource_path

SCREEN_WIDTH = 960
SCREEN_HEIGHT = 376

#: 原程序用 HarmonyOS Sans SC，这里换成可再分发的 Noto Sans CJK SC Bold
DEFAULT_FONT_SPEC = ("NotoSansCJK-Bold.ttc", 2)
FONT_ALIASES = {"HarmonyOS_Sans_SC_Bold", "HarmonyOS_Sans_SC", "default_font"}
FALLBACK_FONT_SPECS: Tuple[Tuple[str, int], ...] = (
    ("DejaVuSans-Bold.ttf", 0),
    ("DejaVuSans.ttf", 0),
)
FONT_EXTS = (".ttf", ".otf", ".ttc", ".TTF")


def fonts_dir() -> Path:
    return resource_path("fonts")


def images_dir() -> Path:
    return resource_path("sys_img")


def _find_font_file(name: str) -> Optional[Path]:
    d = fonts_dir()
    if not d.exists():
        return None
    if Path(name).suffix in FONT_EXTS:
        p = d / name
        return p if p.exists() else None
    for ext in FONT_EXTS:
        p = d / (name + ext)
        if p.exists():
            return p
    return None


@lru_cache(maxsize=64)
def get_font_spec(family: str) -> Optional[Tuple[Path, int]]:
    """解析字体族 → (文件路径, ttc 子字体索引)。"""
    candidates: List[Tuple[str, int]] = []
    if family:
        candidates.append((family, 0))
        if family in FONT_ALIASES:
            candidates.append(DEFAULT_FONT_SPEC)
    candidates.append(DEFAULT_FONT_SPEC)
    candidates.extend(FALLBACK_FONT_SPECS)

    seen = set()
    for name, index in candidates:
        if (name, index) in seen:
            continue
        seen.add((name, index))
        path = _find_font_file(name)
        if path is not None:
            return path, index
    return None


@lru_cache(maxsize=128)
def get_cached_font(family: str, size: int):
    from PIL import ImageFont

    spec = get_font_spec(family)
    if spec is None:
        return None
    path, index = spec
    try:
        return ImageFont.truetype(str(path), int(size), index=index)
    except Exception:
        try:
            return ImageFont.truetype(str(path), int(size))
        except Exception:
            return None


@lru_cache(maxsize=32)
def _font_tables(path: str) -> Optional[Tuple[int, int, int]]:
    """直接读字体文件 head/hhea 表，返回 (units_per_em, ascender, descender)。"""
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError:
        return None

    def _dir_offset(index: int) -> Optional[int]:
        if data[:4] == b"ttcf":
            if index + 1 > int.from_bytes(data[8:12], "big"):
                index = 0
            base = 12 + index * 4
            return int.from_bytes(data[base:base + 4], "big")
        return 0 if index == 0 else None

    for index in range(5):
        off = _dir_offset(index)
        if off is None:
            continue
        try:
            num_tables = int.from_bytes(data[off + 4:off + 6], "big")
            tables = {}
            for i in range(num_tables):
                rec = off + 12 + i * 16
                tag = data[rec:rec + 4].decode("latin-1")
                tables[tag] = int.from_bytes(data[rec + 8:rec + 12], "big")
            head, hhea = tables["head"], tables["hhea"]
            units = int.from_bytes(data[head + 18:head + 20], "big")
            asc = int.from_bytes(data[hhea + 4:hhea + 6], "big", signed=True)
            desc = int.from_bytes(data[hhea + 6:hhea + 8], "big", signed=True)
            return units, asc, desc
        except Exception:
            continue
    return None


def get_font_metrics(family: str) -> Optional[Tuple[int, int, int]]:
    spec = get_font_spec(family)
    if spec is None:
        return None
    return _font_tables(str(spec[0]))


def text_dimensions(font, text: str, font_size: float,
                    family: str = "") -> Tuple[float, float]:
    """与原程序 get_text_dimensions 同口径的文字 (宽, 高)。"""
    metrics = get_font_metrics(family) if family else None
    if metrics is None and font is not None:
        try:
            asc, desc = font.getmetrics()
            height = (asc + desc) * float(font_size) / max(1, int(font.size))
        except Exception:
            height = float(font_size)
        try:
            width = float(font.getlength(text))
        except Exception:
            width = float(font_size) * len(text)
        return width, height

    units, asc, desc = metrics
    scale = float(font_size) / float(units or 1)
    try:
        width = float(font.getlength(text)) if font is not None else 0.0
    except Exception:
        width = 0.0
    return width, (asc - desc) * scale


def _num(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def format_value(value: Any, integer_digits: int = -1, decimal_digits: int = -1,
                 unit: str = "") -> str:
    """按整数位/小数位/单位格式化数值（整数位超出填 '9'）。"""
    try:
        num = float(value)
    except (TypeError, ValueError):
        return str(value) + unit

    integer_part = str(int(num))
    if integer_digits == -1:
        integer_filled = integer_part
    elif integer_digits and len(integer_part) > integer_digits:
        integer_filled = "9" * integer_digits
    else:
        integer_filled = integer_part.zfill(integer_digits)

    if decimal_digits is not None and decimal_digits > 0:
        decimal_part = str(round(num % 1, decimal_digits))[2:]
        decimal_filled = decimal_part.ljust(decimal_digits, "0")[:decimal_digits]
        formatted = "%s.%s" % (integer_filled, decimal_filled)
    else:
        formatted = integer_filled
    return formatted + unit


def format_sensor_value(label: str, value: Any) -> Any:
    """渲染前把速率与占用率转成显示文本。"""
    if value is None:
        return value
    if label in ("net_download_speed", "net_upload_speed"):
        from .sensors import bytes_to_speed

        try:
            return bytes_to_speed(float(value))
        except (TypeError, ValueError):
            return value
    if "['used']" in label:
        try:
            return "%.1f%%" % float(value)
        except (TypeError, ValueError):
            return value
    return value


FIXED_NOW: Optional[datetime.datetime] = None


def set_fixed_now(now: Optional[datetime.datetime]) -> None:
    """设置/清除固定时间（仅离线样张用）。"""
    global FIXED_NOW
    FIXED_NOW = now


def date_value(label: str, now: Optional[datetime.datetime] = None) -> Optional[str]:
    now = now or FIXED_NOW or datetime.datetime.now()
    if label == "DATE_second":
        return str(now.second)
    if label == "DATE_m_d_h_m_1":
        return "%d月%d日  %d:%d" % (now.month, now.day, now.hour, now.minute)
    if label == "DATE_m_d_h_m_2":
        return "%d/%d  %d:%d" % (now.month, now.day, now.hour, now.minute)
    return None


def _resolve_color(element: Dict[str, Any]):
    color = element.get("fontColor", -1)
    return (255, 255, 255) if color is None else color


def _element_value(element: Dict[str, Any], values: Dict[str, Any]) -> Any:
    label = element.get("label") or ""
    value = values.get(label)
    if value is None:
        value = element.get("value")
    dated = date_value(label)
    if dated is not None:
        return dated
    return format_sensor_value(label, value)


def _draw_text(layer, element: Dict[str, Any], value: Any) -> Dict[str, Any]:
    """在图层上绘制文本，返回定位信息（供验证脚本比对）。"""
    from PIL import ImageDraw

    text = format_value(
        value,
        element.get("integerDigits", -1),
        element.get("decimalDigits", -1),
        element.get("unit") or "",
    )
    if not text:
        return {}

    font_size = _num(element.get("fontSize", 24))
    item_width = _num(element.get("width", 0))
    item_height = _num(element.get("height", 0))
    pos_x = _num(element.get("x", 0))
    pos_y = _num(element.get("y", 0))

    family = element.get("fontFamily", "") or ""
    font = get_cached_font(family, int(font_size))
    if font is None:
        return {}

    text_width, text_height = text_dimensions(font, text, font_size, family)

    align = element.get("textAlign", "left")
    if align == "left":
        text_x = pos_x
    elif align == "right":
        text_x = pos_x + item_width - text_width
    else:
        text_x = pos_x + (item_width - text_width) / 2
    text_y = pos_y + (item_height - text_height) / 2

    draw = ImageDraw.Draw(layer)
    color = _resolve_color(element)
    draw.text((text_x, text_y), text, font=font, fill=color)
    if element.get("fontWeight", "normal") == "bold":
        draw.text((text_x + 1, text_y), text, font=font, fill=color)

    return {
        "label": element.get("label"),
        "text": text,
        "x": text_x,
        "y": text_y,
        "width": text_width,
        "height": text_height,
        "font_size": font_size,
        "align": align,
    }


def _draw_fan(layer, element: Dict[str, Any], value: Any) -> None:
    """扇形仪表（mode=2）：贴图 + 扇形遮罩。"""
    from PIL import Image, ImageDraw

    try:
        current_value = float(value)
    except (TypeError, ValueError):
        return
    min_value = float(element.get("minValue", 0) or 0)
    max_value = float(element.get("maxValue", 100) or 100)
    if current_value <= min_value:
        return

    min_angle = float(element.get("minAngle", 0) or 0)
    max_angle = float(element.get("maxAngle", 180) or 180)
    direction = int(element.get("direction", 1) or 1)
    if direction not in (1, 2):
        return

    pic = element.get("pic") or ""
    if not pic:
        return
    path = images_dir() / pic
    if not path.exists():
        path = resource_path("img") / pic
    target = _load_rgba(path)
    if target is None:
        return

    progress = 1.0 if current_value >= max_value else (
        (current_value - min_value) / (max_value - min_value))
    if direction == 1:
        start = min_angle - 90
        end = min_angle + (max_angle - min_angle) * progress - 90
    else:
        start = 360 - min_angle - (max_angle - min_angle) * progress - 90
        end = 360 - min_angle - 90

    img_w, img_h = target.size
    mask = Image.new("L", (img_w, img_h), 0)
    ImageDraw.Draw(mask).pieslice((0, 0, img_w, img_h), start=start, end=end, fill=255)
    temp = Image.new("RGBA", (SCREEN_WIDTH, SCREEN_HEIGHT), (0, 0, 0, 0))
    temp.paste(target, (int(_num(element.get("x", 0))) - img_w // 2,
                        int(_num(element.get("y", 0))) - img_h // 2), mask)
    layer.alpha_composite(temp)


def _draw_progress(layer, element: Dict[str, Any], value: Any) -> None:
    """进度条（mode=3）：按比例裁剪进度条图片。"""
    min_val = float(element.get("minValue", 0) or 0)
    max_val = float(element.get("maxValue", 100) or 100)
    try:
        current = max(min_val, min(max_val, float(value)))
    except (TypeError, ValueError):
        return
    if current <= min_val:
        return

    pic = element.get("pic") or ""
    if not pic:
        return
    path = images_dir() / pic
    if not path.exists():
        path = resource_path("img") / pic
    processed = _load_rgba(path)
    if processed is None:
        return

    direction = int(element.get("direction", 1) or 1)
    if direction not in (1, 2, 3, 4):
        return

    progress = max(0.0, min(1.0, (current - min_val) / (max_val - min_val)))
    img_w, img_h = processed.size
    if direction in (1, 2):
        crop_w = max(1, int(round(img_w * progress)))
        bbox = ((0, 0, crop_w, img_h) if direction == 1
                else (img_w - crop_w, 0, img_w, img_h))
    else:
        crop_h = max(1, int(round(img_h * progress)))
        bbox = ((0, 0, img_w, crop_h) if direction == 3
                else (0, img_h - crop_h, img_w, img_h))

    x = int(_num(element.get("x", 0)))
    y = int(_num(element.get("y", 0)))
    layer.alpha_composite(processed.crop(bbox), (x + bbox[0], y + bbox[1]))


def _draw_pointer(layer, element: Dict[str, Any], value: Any) -> None:
    """指针（mode=4）：贴图绕 (x, y) 旋转。"""
    from PIL import Image

    x_center = int(_num(element.get("x", 0)))
    y_center = int(_num(element.get("y", 0)))
    xz_x = int(element.get("xz_x", 0) or 0)
    xz_y = int(element.get("xz_y", 0) or 0)
    direction = int(element.get("direction", 1) or 1)
    if direction not in (1, 2):
        return

    min_angle = float(element.get("minAngle", 0) or 0)
    max_angle = float(element.get("maxAngle", 360) or 360)
    min_val = float(element.get("minValue", 0) or 0)
    max_val = float(element.get("maxValue", 100) or 100)
    try:
        current = max(min_val, min(max_val, float(value)))
    except (TypeError, ValueError):
        return

    pic = element.get("pic") or ""
    if not pic:
        return
    path = images_dir() / pic
    if not path.exists():
        path = resource_path("img") / pic
    image = _load_rgba(path)
    if image is None:
        return

    progress = 0.0 if max_val <= min_val else (current - min_val) / (max_val - min_val)
    if direction == 1:
        angle = min_angle + (max_angle - min_angle) * progress
    else:
        angle = max_angle - (max_angle - min_angle) * progress

    rotated = image.rotate(-angle, resample=Image.BICUBIC, expand=True,
                           fillcolor=(0, 0, 0, 0))
    layer.paste(rotated, (x_center + xz_x - rotated.width // 2,
                          y_center + xz_y - rotated.height // 2), rotated)


@lru_cache(maxsize=64)
def _load_rgba(path_str: str):
    from PIL import Image

    try:
        with open(path_str, "rb") as fh:
            img = Image.open(fh)
            img.load()
        return img.convert("RGBA")
    except Exception:
        return None


def _load_background(path: Path):
    """背景图（返回副本，避免污染缓存对象）。"""
    from PIL import Image

    img = _load_rgba(str(path))
    if img is None:
        return None
    if img.size != (SCREEN_WIDTH, SCREEN_HEIGHT):
        img = img.resize((SCREEN_WIDTH, SCREEN_HEIGHT), Image.Resampling.LANCZOS)
    return img.copy()


def render_panel(panel: Dict[str, Any], values: Dict[str, Any],
                 base: Optional[Any] = None,
                 trace: Optional[List[Dict[str, Any]]] = None):
    """合成单个面板，返回 960×376 RGBA 画布。"""
    from PIL import Image

    bg = panel.get("img") or ""
    if base is not None:
        canvas = base.copy()
    else:
        canvas = Image.new("RGBA", (SCREEN_WIDTH, SCREEN_HEIGHT), (0, 0, 0, 255))
    if bg:
        path = Path(bg)
        if not path.exists():
            path = images_dir() / bg
        bg_img = _load_background(path)
        if bg_img is not None:
            canvas.alpha_composite(bg_img, dest=(0, 0))

    for element in panel.get("sensor") or []:
        value = _element_value(element, values)
        try:
            mode = int(element.get("mode", 1))
        except (TypeError, ValueError):
            mode = 1

        layer = Image.new("RGBA", (SCREEN_WIDTH, SCREEN_HEIGHT), (0, 0, 0, 0))
        if mode == 2:
            _draw_fan(layer, element, value)
        elif mode == 3:
            _draw_progress(layer, element, value)
        elif mode == 4:
            _draw_pointer(layer, element, value)
        else:
            info = _draw_text(layer, element, value)
            if trace is not None and info:
                trace.append(info)

        bbox = layer.getbbox()
        if bbox:
            canvas.alpha_composite(layer.crop(bbox), dest=bbox[:2])

    return canvas


def active_panels(config: Dict[str, Any]) -> List[Dict[str, Any]]:
    """按 setup.customPanel 与 mianban 选出要显示的面板。"""
    if config.get("setup", {}).get("customPanel"):
        from .config import load_custom_panels

        panels = load_custom_panels()
        chosen = [p for p in panels if p.get("checked")]
        return chosen or panels[:1]

    diy = config.get("diy") or []
    mianban = config.get("mianban") or []
    if not mianban:
        return diy[:1]
    out = []
    for idx in mianban:
        i = int(idx) - 1
        if 0 <= i < len(diy):
            out.append(diy[i])
    return out or diy[:1]
