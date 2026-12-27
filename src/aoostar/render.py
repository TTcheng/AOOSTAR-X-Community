"""副屏画面合成（按官方原程序 AOOSTAR-X.py 的绘制逻辑等价重写）。

本模块的排版规则**不是**照着旧还原实现抄的，而是 2026-01 用官方 1.3.6
程序自己的运行帧 + 字节码逐项校准出来的，与原程序对齐的关键点：

* 画布固定 960×376；背景是主题图（``sys_img``），**仅在尺寸不是 960×376 时**
  才用 LANCZOS 缩放（原程序是 ``get_cached_image2``）。
* 每个元素先画在**独立的透明图层**上，最后逐层取墨迹包围盒（``getbbox()``）
  裁剪后 alpha 合成到背景（原程序的 ``composite_layers``）。
* 绘制类型由元素的 ``mode`` 字段决定：**1=文本 2=扇形 3=进度条 4=指针**。
  注意 ``type`` 是*数据源*类型（1=整机指标 2=存储指标 7=实时查询），
  不是绘制类型 —— 旧还原实现用 ``type`` 分派，把进度条当文本画，是错的。
* 文字排版（原程序 ``get_text_dimensions`` + 对齐分支）：
    - 字号/坐标先过 ``css_to_actual``（dpi 默认 72，等价于恒等变换）；
    - 文字宽度 = Σ 字形前进宽度 × 字号 / unitsPerEm；
    - 文字高度 = (hhea.ascent − hhea.descent) × 字号 / unitsPerEm；
    - 水平：left → x，right → x + width − w，其它 → x + (width − w) / 2；
    - 垂直：y + (height − h) / 2。
  **width/height 为 0 时依然要按上述公式居中**，旧还原实现因为
  ``align == "center" and w`` 的判空把所有文字都退回成了左对齐。
* 数值格式由 ``format_value`` 决定：整数位溢出用 '9' 兜底，
  小数位按 ``round(num % 1, d)`` 截断（不补前导零）。
* 日期类标签由程序实时生成：``DATE_m_d_h_m_2`` → ``"12/24  21:45"``。
* 文字颜色把元素里的 ``fontColor`` 原值透传给 Pillow（原程序就是这么做的；
  ``-1`` 在 Pillow 里等于白色，字符串 ``#fff`` 也直接支持）。
"""

from __future__ import annotations

import datetime
import struct
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .config import resource_path

SCREEN_WIDTH = 960
SCREEN_HEIGHT = 376

#: 原程序用 HarmonyOS Sans SC（无再分发授权），这里换成同风格的
#: Noto Sans CJK SC Bold（SIL OFL 1.1，可再分发）。
FONT_SPECS: Dict[str, Tuple[str, int]] = {
    "HarmonyOS_Sans_SC_Bold": ("NotoSansCJK-Bold.ttc", 2),
    "HarmonyOS_Sans_SC": ("NotoSansCJK-Bold.ttc", 2),
    "default_font": ("NotoSansCJK-Bold.ttc", 2),
}

#: 首选字体不可用时的兜底（纯拉丁字体，体积小）
FALLBACK_FONT_SPECS: Tuple[Tuple[str, int], ...] = (
    ("DejaVuSans-Bold.ttf", 0),
    ("DejaVuSans.ttf", 0),
)

DEFAULT_FONT_SPEC = ("NotoSansCJK-Bold.ttc", 2)

FONT_EXTS = (".ttf", ".otf", ".ttc", ".TTF")


def fonts_dir() -> Path:
    return resource_path("fonts")


def images_dir() -> Path:
    return resource_path("sys_img")


# --------------------------------------------------------------------------
# 字体
# --------------------------------------------------------------------------

def _find_font_file(name: str) -> Optional[Path]:
    """在随包字体目录里按文件名找字体。

    ``name`` 可以带扩展名（如 ``NotoSansCJK-Bold.ttc``），也可以只是字体族名
    （如 ``HarmonyOS_Sans_SC_Bold``，此时按已知扩展名依次尝试）。
    """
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
    """解析字体族 → (文件路径, ttc 子字体索引)。

    顺序：字体族同名文件 → 映射表 → 首选字体 → 兜底字体。
    """
    candidates: List[Tuple[str, int]] = []
    if family:
        candidates.append((family, 0))
    spec = FONT_SPECS.get(family or "")
    if spec:
        candidates.append(spec)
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
    """加载并缓存字体对象（找不到时返回 None，跳过该元素）。"""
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
    """直接读字体文件里的 ``head``/``hhea`` 表。

    返回 ``(units_per_em, ascender, descender)``，与原程序用 fontTools
    读到的口径一致（``descender`` 为负值）。这样不用额外依赖 fontTools。
    """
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

    for index in (0, 1, 2, 3, 4):
        off = _dir_offset(index)
        if off is None:
            continue
        try:
            num_tables = int.from_bytes(data[off + 4:off + 6], "big")
            tables = {}
            for i in range(num_tables):
                rec = off + 12 + i * 16
                tag = data[rec:rec + 4].decode("latin-1")
                toff = int.from_bytes(data[rec + 8:rec + 12], "big")
                tables[tag] = toff
            head = tables["head"]
            hhea = tables["hhea"]
            units = int.from_bytes(data[head + 18:head + 20], "big")
            asc = int.from_bytes(data[hhea + 4:hhea + 6], "big", signed=True)
            desc = int.from_bytes(data[hhea + 6:hhea + 8], "big", signed=True)
            return units, asc, desc
        except Exception:
            continue
    return None


def get_font_metrics(family: str) -> Optional[Tuple[int, int, int]]:
    """返回字体的 ``(units_per_em, ascender, descender)``。"""
    spec = get_font_spec(family)
    if spec is None:
        return None
    return _font_tables(str(spec[0]))


def text_dimensions(font, text: str, font_size: float, family: str = "") -> Tuple[float, float]:
    """计算文字尺寸（与原程序 ``get_text_dimensions`` 同口径）。

    * 宽度：各字形前进宽度之和 × 字号 / unitsPerEm
      （Pillow 的 ``getlength`` 即为前进宽度之和，不含字距调整）。
    * 高度：(ascent − descent) × 字号 / unitsPerEm
    """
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
    height = (asc - desc) * scale
    return width, height


def css_to_actual(value: Any, dpi: int = 72) -> float:
    """CSS 像素 → 实际像素（原程序同名函数，dpi 默认 72 即恒等）。"""
    try:
        return float(value) * dpi / 72
    except (TypeError, ValueError):
        return 0.0


# --------------------------------------------------------------------------
# 数值格式化
# --------------------------------------------------------------------------

def format_value(value: Any, integer_digits: int = -1, decimal_digits: int = -1,
                 unit: str = "") -> str:
    """按整数位/小数位/单位格式化数值（与原程序 ``format_value`` 一致）。

    * 整数位 ``-1`` = 不限制；``0`` = 不补零；位数不足补零，超出则整段填 ``'9'``。
    * 小数位 ``>0`` 时按 ``round(num % 1, d)`` 取小数（不补前导零）。
    * 无法转成数字时原样输出字符串。
    """
    try:
        num = float(value)
    except (TypeError, ValueError):
        return str(value) + unit

    integer_part = str(int(num))
    decimal_part = ""

    if integer_digits == -1:
        integer_filled = integer_part
    elif integer_digits == 0:
        integer_filled = integer_part.zfill(integer_digits)
    elif len(integer_part) > integer_digits:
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
    """按标签把原始数值转成适合显示的文本。

    原程序在采集阶段就把速率、占用率等转成字符串（bytes_to_speed /
    bytes_to_storage / format_bytes），这里在渲染前做等价处理。
    """
    if value is None:
        return value
    from .sensors import bytes_to_speed, bytes_to_storage, format_bytes

    if label in ("net_download_speed", "net_upload_speed"):
        try:
            return bytes_to_speed(float(value))
        except (TypeError, ValueError):
            return value
    if "['used']" in label:
        try:
            return "%.1f%%" % float(value)
        except (TypeError, ValueError):
            return value
    if "['temperature']" in label:
        return value
    if label in ("memory_usage", "cpu_percent", "gpu_core"):
        return value
    if label in ("net_ip_address", "DATE_m_d_h_m_2"):
        return value
    return value


#: 离线样张用的固定时间（None = 用真实当前时间）。
#: 面板里的日期元素是实时生成的，如果样张也用实时时间，
#: 每分钟渲染出来的 PNG 哈希都会变，包内渲染就没法和工程样张比对。
FIXED_NOW: Optional[datetime.datetime] = None


def set_fixed_now(now: Optional[datetime.datetime]) -> None:
    """设置/清除固定时间（仅离线自检与样张渲染用）。"""
    global FIXED_NOW
    FIXED_NOW = now


def date_value(label: str, now: Optional[datetime.datetime] = None) -> Optional[str]:
    """日期类标签由程序实时生成（与原程序一致）。

    ``DATE_second`` → ``"08"``；``DATE_m_d_h_m_1`` → ``"12月24日  21:45"``；
    ``DATE_m_d_h_m_2`` → ``"12/24  21:45"``（不补零）。
    """
    now = now or FIXED_NOW or datetime.datetime.now()
    if label == "DATE_second":
        return str(now.second)
    if label == "DATE_m_d_h_m_1":
        return "%d月%d日  %d:%d" % (now.month, now.day, now.hour, now.minute)
    if label == "DATE_m_d_h_m_2":
        return "%d/%d  %d:%d" % (now.month, now.day, now.hour, now.minute)
    return None


# --------------------------------------------------------------------------
# 元素绘制
# --------------------------------------------------------------------------

def _resolve_color(element: Dict[str, Any]):
    """文字颜色：原值透传给 Pillow（``-1`` → 白色，``'#fff'`` → 白色）。"""
    color = element.get("fontColor", -1)
    if color is None:
        return (255, 255, 255)
    return color


def _element_value(element: Dict[str, Any], values: Dict[str, Any]) -> Any:
    label = element.get("label") or ""
    value = values.get(label)
    if value is None:
        value = element.get("value")
    dated = date_value(label)
    if dated is not None:
        return dated
    return format_sensor_value(label, value)


def _draw_text(layer, element: Dict[str, Any], value: Any, family: str = "") -> Dict[str, Any]:
    """在图层上绘制文本，返回本次绘制的定位信息（供验证脚本比对）。"""
    from PIL import ImageDraw

    text = format_value(
        value,
        element.get("integerDigits", -1),
        element.get("decimalDigits", -1),
        element.get("unit") or "",
    )
    if not text:
        return {}

    font_size = css_to_actual(element.get("fontSize", 24))
    item_width = css_to_actual(element.get("width", 0))
    item_height = css_to_actual(element.get("height", 0))
    pos_x = css_to_actual(element.get("x", 0))
    pos_y = css_to_actual(element.get("y", 0))

    family = element.get("fontFamily", "") or family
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
    weight = element.get("fontWeight", "normal")
    draw.text((text_x, text_y), text, font=font, fill=color)
    if weight == "bold":
        # 原程序的伪粗体：同位置再画一次，向右偏移 1 像素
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


def _progress_ratio(element: Dict[str, Any], value: Any) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return 0.0
    lo = float(element.get("minValue", 0) or 0)
    hi = float(element.get("maxValue", 100) or 100)
    if hi <= lo:
        return 0.0
    return max(0.0, min(1.0, (num - lo) / (hi - lo)))


def _draw_fan(layer, element: Dict[str, Any], value: Any) -> None:
    """扇形仪表（原程序 mode=2）：贴图 + 扇形遮罩。"""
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

    pos_x = int(css_to_actual(element.get("x", 0)))
    pos_y = int(css_to_actual(element.get("y", 0)))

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
    temp.paste(target, (pos_x - img_w // 2, pos_y - img_h // 2), mask)
    layer.alpha_composite(temp)


def _draw_progress(layer, element: Dict[str, Any], value: Any) -> None:
    """进度条（原程序 mode=3）：用 ``pic`` 指向的进度条图片按比例裁剪。"""
    from PIL import Image, ImageChops, ImageDraw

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

    mask = Image.new("L", (img_w, img_h), 0)
    draw = ImageDraw.Draw(mask)
    if direction in (1, 2):
        crop_w = max(1, int(round(img_w * progress)))
        if direction == 1:
            bbox = (0, 0, crop_w, img_h)
        else:
            bbox = (img_w - crop_w, 0, img_w, img_h)
    else:
        crop_h = max(1, int(round(img_h * progress)))
        if direction == 3:
            bbox = (0, 0, img_w, crop_h)
        else:
            bbox = (0, img_h - crop_h, img_w, img_h)
    draw.rectangle(bbox, fill=255)

    combined_alpha = ImageChops.multiply(processed.getchannel("A"), mask)
    processed.putalpha(combined_alpha)

    x = int(css_to_actual(element.get("x", 0)))
    y = int(css_to_actual(element.get("y", 0)))
    layer.alpha_composite(processed, (x, y))


def _draw_pointer(layer, element: Dict[str, Any], value: Any) -> None:
    """指针（原程序 mode=4）：贴图绕 (x, y) 旋转。"""
    from PIL import Image

    x_center = int(css_to_actual(element.get("x", 0)))
    y_center = int(css_to_actual(element.get("y", 0)))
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
    offset_x = xz_x - rotated.width // 2
    offset_y = xz_y - rotated.height // 2
    final_x = x_center + int(offset_x)
    final_y = y_center + int(offset_y)
    layer.paste(rotated, (final_x, final_y), rotated)


@lru_cache(maxsize=64)
def _load_rgba(path_str: str):
    """按路径加载 RGBA 图片（带缓存）。"""
    from PIL import Image

    try:
        with open(path_str, "rb") as fh:
            img = Image.open(fh)
            img.load()
        return img.convert("RGBA")
    except Exception:
        return None


def _load_background(path: Path):
    """背景图：RGBA，尺寸不是 960×376 时用 LANCZOS 缩放（原程序口径）。

    必须返回**副本**：``_load_rgba`` 的结果是缓存对象，直接拿去 alpha 合成
    会把缓存里的背景图污染掉（同一进程内第二次渲染就会拿到画过字的背景）。
    """
    from PIL import Image

    img = _load_rgba(str(path))
    if img is None:
        return None
    if img.size != (SCREEN_WIDTH, SCREEN_HEIGHT):
        img = img.resize((SCREEN_WIDTH, SCREEN_HEIGHT), Image.Resampling.LANCZOS)
    return img.copy()


# --------------------------------------------------------------------------
# 面板合成
# --------------------------------------------------------------------------

def render_panel(panel: Dict[str, Any], values: Dict[str, Any],
                  base: Optional[Any] = None, trace: Optional[List[Dict[str, Any]]] = None):
    """合成单个面板，返回 960×376 的 RGBA 画布。

    ``values`` 是 label → 数值 的字典，例如 ``{"cpu_percent": 23.4}``。
    ``trace`` 非空时会把每段文字的落笔位置写进去（验证脚本据此比对原程序）。
    """
    from PIL import Image

    bg = panel.get("img") or ""
    canvas = None
    if bg:
        path = Path(bg)
        if not path.exists():
            path = images_dir() / bg
    if base is not None:
        canvas = base.copy()
    else:
        canvas = Image.new("RGBA", (SCREEN_WIDTH, SCREEN_HEIGHT), (0, 0, 0, 255))
    if bg:
        bg_img = _load_background(path)
        if bg_img is not None:
            canvas.alpha_composite(bg_img, dest=(0, 0))
    for element in panel.get("sensor") or []:
        value = _element_value(element, values)
        mode = element.get("mode", 1)
        try:
            mode = int(mode)
        except (TypeError, ValueError):
            mode = 1

        # 原程序为每个元素单独建一层，最后逐层合成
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
            # 原程序：image.alpha_composite(layer.crop(bbox), dest=bbox[:2])
            canvas.alpha_composite(layer.crop(bbox), dest=bbox[:2])

    return canvas


def active_panels(config: Dict[str, Any]) -> List[Dict[str, Any]]:
    """按 ``setup.customPanel`` 与 ``mianban`` 选出要显示的面板。"""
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


def render(config: Dict[str, Any], values: Dict[str, Any], panel_index: int = 0):
    """渲染第 panel_index 个面板。"""
    panels = active_panels(config)
    if not panels:
        from PIL import Image

        return Image.new("RGBA", (SCREEN_WIDTH, SCREEN_HEIGHT), (0, 0, 0, 255))
    return render_panel(panels[panel_index % len(panels)], values)
