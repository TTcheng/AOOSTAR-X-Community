#!/usr/bin/env python3
"""生成 vendor/ 目录：把第三方依赖收集到包内，让安装包不依赖系统 pip。

收集内容（默认）：
  * Pillow     —— 必需（渲染）
  * psutil     —— 可选（CPU/内存/网卡采集）

两种来源：
  1. 本机已安装的 site-packages（``--site-packages``，默认自动探测）；
  2. 本地 wheel 文件（``--wheel-dir``，例如离线 pip download 出来的目录）。

用法::

    python3 tools/make_vendor.py
    python3 tools/make_vendor.py --site-packages /usr/lib/python3/dist-packages \\
        --wheel-dir ./wheels

产物写入 ``<项目根>/vendor/``，构建脚本会自动把它打进两种安装包。
"""

from __future__ import annotations

import argparse
import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VENDOR = ROOT / "vendor"

#: 需要从 site-packages 复制的名字（Pillow 的二进制扩展与元数据）
PILLOW_ITEMS = ("PIL", "pillow.libs")


def _find_site_packages() -> list:
    """探测可能存在的 site-packages 目录（当前解释器优先）。"""
    candidates = []
    # 当前解释器自己的 site-packages：venv、GitHub Actions 的 hostedtoolcache
    # 都装在这里，硬编码 /usr/lib 那几条会漏掉
    try:
        import site as _site

        for p in _site.getsitepackages():
            candidates.append(Path(p))
        user_site = _site.getusersitepackages()
        if user_site:
            candidates.append(Path(user_site))
    except Exception:
        pass
    try:
        import sysconfig

        purelib = sysconfig.get_paths().get("purelib")
        if purelib:
            candidates.append(Path(purelib))
    except Exception:
        pass
    candidates += [
        Path.home() / ".local/lib/python3.11/site-packages",
        Path("/usr/lib/python3/dist-packages"),
        Path("/usr/local/lib/python3.11/site-packages"),
        Path("/usr/local/lib/python3.12/site-packages"),
    ]
    seen = set()
    unique = []
    for c in candidates:
        if c.exists() and str(c) not in seen:
            seen.add(str(c))
            unique.append(c)
    return unique


def _copy_pillow(site_packages: Path) -> int:
    count = 0
    for name in list(PILLOW_ITEMS) + ["pillow"]:
        for src in sorted(site_packages.glob(name + "-*.dist-info")):
            dst = VENDOR / src.name
            if dst.exists():
                shutil.rmtree(dst)
            shutil.copytree(src, dst)
            count += 1
    for name in PILLOW_ITEMS:
        src = site_packages / name
        if src.exists():
            dst = VENDOR / name
            if dst.exists():
                shutil.rmtree(dst)
            shutil.copytree(src, dst)
            count += 1
    return count


def _extract_wheels(wheel_dir: Path) -> int:
    count = 0
    if not wheel_dir.exists():
        return 0
    for wheel in sorted(wheel_dir.glob("*.whl")):
        name = wheel.name.split("-")[0].lower()
        if name not in ("psutil", "pyserial", "flask", "werkzeug", "jinja2",
                        "itsdangerous", "click", "blinker", "markupsafe"):
            continue
        with zipfile.ZipFile(wheel) as zf:
            zf.extractall(VENDOR)
        count += 1
        print(f"  解包 {wheel.name}")
    return count


def main() -> int:
    parser = argparse.ArgumentParser(description="收集第三方依赖到 vendor/")
    parser.add_argument("--site-packages", default=None,
                        help="Pillow 来源目录（默认自动探测）")
    parser.add_argument("--wheel-dir", default=None,
                        help="本地 wheel 目录（可选）")
    args = parser.parse_args()

    VENDOR.mkdir(parents=True, exist_ok=True)

    total = 0
    if args.site_packages:
        sites = [Path(args.site_packages)]
    else:
        sites = _find_site_packages()
    for site in sites:
        if (site / "PIL").exists():
            n = _copy_pillow(site)
            print(f"  从 {site} 复制 Pillow（{n} 项）")
            total += n
            break
    if total == 0:
        print("警告：没有找到 Pillow，安装包将依赖系统已安装的 Pillow", file=sys.stderr)

    if args.wheel_dir:
        total += _extract_wheels(Path(args.wheel_dir))

    print(f"\nvendor/ 完成：{VENDOR}")
    if VENDOR.exists():
        for child in sorted(VENDOR.iterdir()):
            size = sum(f.stat().st_size for f in child.rglob("*") if f.is_file())
            print(f"  {child.name:<40} {size / 1024 / 1024:8.2f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
