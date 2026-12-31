#!/usr/bin/env python3
"""从 SVG 源文件生成全部应用图标。

源文件（手写，改图标只改这里）：
    design/src/icon.svg              完整版（≥48px）
    design/src/icon-small.svg        简化版（≤32px，只留亮屏）

产物：
    design/shots/icon-256.png        Chromium 渲染出的 256 透明底母版
    design/shots/icon-small-256.png  简化版母版
    packaging/fnos/ICON.PNG          64
    packaging/fnos/ICON_256.PNG      256
    packaging/fnos/ui/images/icon_64.png
    packaging/fnos/ui/images/icon_256.png
    resources/static/images/icon.ico 16/24/32/48/64/72/80/96/128

用法：
    node design/src/render_icon.mjs design/shots icon=design/src/icon.svg icon-small=design/src/icon-small.svg
    python3 design/src/make_icons.py

依赖：Node 22+、Playwright 缓存里的 Chromium（见 render_icon.mjs）、Pillow。
"""
import struct
from io import BytesIO
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
SHOTS = ROOT / "design" / "shots"
FULL = SHOTS / "icon-256.png"
SMALL = SHOTS / "icon-small-256.png"

ICO_SIZES = [16, 24, 32, 48, 64, 72, 80, 96, 128]


def scaled(size: int) -> Image.Image:
    """≤32px 用简化版，否则用完整版；统一从 256 母版缩小。"""
    src = SMALL if size <= 32 else FULL
    im = Image.open(src).convert("RGBA")
    if im.size != (256, 256):
        raise SystemExit(f"{src} 不是 256×256：{im.size}")
    return im.resize((size, size), Image.LANCZOS)


def write_png(size: int, *paths: Path) -> None:
    im = scaled(size)
    for p in paths:
        p.parent.mkdir(parents=True, exist_ok=True)
        im.save(p, format="PNG", optimize=True)
        print(f"{p.relative_to(ROOT)}  {size}×{size}  {p.stat().st_size} B")


def write_ico(path: Path) -> None:
    """手写 ICO 容器，各档位都是 PNG（Vista 起支持；与旧文件同为 32bpp）。"""
    blobs = []
    for s in ICO_SIZES:
        buf = BytesIO()
        scaled(s).save(buf, format="PNG", optimize=True)
        blobs.append(buf.getvalue())

    header = struct.pack("<HHH", 0, 1, len(ICO_SIZES))
    offset = 6 + 16 * len(ICO_SIZES)
    directory = bytearray()
    for s, blob in zip(ICO_SIZES, blobs):
        directory += struct.pack(
            "<BBBBHHII", s, s, 0, 0, 1, 32, len(blob), offset
        )
        offset += len(blob)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + bytes(directory) + b"".join(blobs))
    print(f"{path.relative_to(ROOT)}  {len(ICO_SIZES)} 档  {path.stat().st_size} B")


def main() -> None:
    for src in (FULL, SMALL):
        if not src.exists():
            raise SystemExit(f"缺母版 {src}，先跑 render_icon.mjs")
    fnos = ROOT / "packaging" / "fnos"
    write_png(64, fnos / "ICON.PNG", fnos / "ui" / "images" / "icon_64.png")
    write_png(256, fnos / "ICON_256.PNG", fnos / "ui" / "images" / "icon_256.png")
    write_ico(ROOT / "resources" / "static" / "images" / "icon.ico")


if __name__ == "__main__":
    main()
