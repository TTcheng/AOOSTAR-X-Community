#!/usr/bin/env python3
"""校验两个产物包内的**离线渲染**与工程样张逐字节一致。

这条检查是踩过坑之后加的：曾经出现过"工程里渲染正常、打包后字体没带上、
副屏上全是豆腐块"的��况，只查文件清单根本发现不了。

做法::

    1. 把 Linux 包解到临时目录，用**包内自带的** resources 渲染一张样张；
    2. 把 fpk 里的 app.tgz 解出来，同样用包内 resources 渲染；
    3. 与 evidence/rendered_panel.png 比 sha256。

用法::

    python3 tools/check_render.py [--version 0.1.0] [--dist dist]
"""

from __future__ import annotations

import argparse
import hashlib
import io
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVIDENCE = ROOT / "evidence" / "rendered_panel.png"

#: 产品名（社区版身份：与官方 AOOSTAR-X 区分开）
PRODUCT = "AOOSTAR-X-Community"

#: 签名包与未签名包统一使用 ASCII 文件名
FPK_SUFFIX = "-x86-fnos.fpk"

FAILS = []
PASSES = 0


def check(name: str, cond: bool, detail: str = "") -> bool:
    global PASSES
    if cond:
        PASSES += 1
    else:
        FAILS.append(name)
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    return bool(cond)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _render_in(root: Path, out: Path) -> None:
    """用指定目录里的 app/ + resources/ 渲染一张样张。"""
    env = dict(os.environ)
    env["AOOSTAR_RESOURCES"] = str(root / "resources")
    env["PYTHONPATH"] = str(root / "app")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    subprocess.run(
        [sys.executable, str(root / "app" / "main.py"), "--render", str(out)],
        cwd=str(root), env=env, check=True,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )


def same_pixels(a: Path, b: Path) -> tuple[bool, str]:
    """比对两张 PNG 的**解码后像素**（不是文件字节）。

    早先这里是逐字节比 sha256。Pillow 13 改了 PNG 压缩实现，同样的画面编出来
    字节不同（225 KB → 230 KB），CI 装到新 Pillow 就红了一片，而两张图解码后
    完全相同 —— 把"渲染对不对"和"PNG 编码实现"耦合在一起是错的。
    所以：sha 相同直接算过（快路径）；不同再解码比像素，像素一致就算过。
    像素真的不同时才报失败，并给出差异像素数。
    """
    if sha256(a) == sha256(b):
        return True, "字节一致"
    try:
        from PIL import Image, ImageChops
    except ImportError:
        return False, "Pillow 不可用，无法按像素比对"
    with Image.open(a) as ia, Image.open(b) as ib:
        if ia.size != ib.size:
            return False, f"尺寸不同 {ia.size} vs {ib.size}"
        ca, cb = ia.convert("RGBA"), ib.convert("RGBA")
        # 注意：不能对 ImageChops.difference(...).getbbox() 下判断 —— 在 RGBA 图上
        # getbbox() 只看 alpha 通道，两张图 alpha 相同（都不透明白底）就恒返回 None，
        # 改过画面也照样判"一致"。必须逐像素比 RGB。
        if ca.tobytes() == cb.tobytes():
            return True, "像素一致（PNG 编码不同）"
        diff = ImageChops.difference(ca, cb)
        # 只统计 RGB 通道：按通道取最大值合成单通道，再数非零点
        r, g, b_, _al = diff.split()
        worst = ImageChops.lighter(ImageChops.lighter(r, g), b_)
        differing = sum(1 for v in worst.getdata() if v)
        total = ca.width * ca.height
        box = worst.getbbox()
        return False, (f"像素不同：{differing}/{total}"
                       f"（{differing / total * 100:.2f}%），区域={box}")


def check_linux(tar_path: Path, workdir: Path) -> None:
    print(f"\n=== Linux 包离线渲染: {tar_path.name} ===")
    target = workdir / "linux"
    with tarfile.open(tar_path, "r:gz") as tf:
        tf.extractall(target)
    roots = [p for p in target.iterdir() if p.is_dir()]
    if not check("解出顶层目录", len(roots) == 1, str([p.name for p in roots])):
        return
    root = roots[0]
    out = workdir / "linux.png"
    _render_in(root, out)
    check("包内渲染产出样张", out.exists(), str(out))
    if out.exists():
        ok, detail = same_pixels(EVIDENCE, out)
        check("包内渲染与工程样张一致", ok,
              f"包={sha256(out)[:16]}… 工程={sha256(EVIDENCE)[:16]}… {detail}")


def check_fpk(fpk_path: Path, workdir: Path) -> None:
    print(f"\n=== fnOS 插件包离线渲染: {fpk_path.name} ===")
    target = workdir / "fpk"
    target.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fpk_path, "r:gz") as tf:
        app_tgz = tf.extractfile("app.tgz").read()
    with tarfile.open(fileobj=io.BytesIO(app_tgz), mode="r:gz") as tf:
        tf.extractall(target)
    server = target / "server"
    if not check("解出 server/", server.is_dir(), str(server)):
        return
    out = workdir / "fpk.png"
    _render_in(server, out)
    check("包内渲染产出样张", out.exists(), str(out))
    if out.exists():
        ok, detail = same_pixels(EVIDENCE, out)
        check("包内渲染与工程样张一致", ok,
              f"包={sha256(out)[:16]}… 工程={sha256(EVIDENCE)[:16]}… {detail}")


def main() -> int:
    parser = argparse.ArgumentParser(description="校验产物包内的离线渲染")
    parser.add_argument("--version", default=(ROOT / "VERSION").read_text(encoding="utf-8").strip())
    parser.add_argument("--dist", default=str(ROOT / "dist"))
    parser.add_argument("--appname", default=PRODUCT)
    args = parser.parse_args()

    dist = Path(args.dist)
    linux = dist / f"{PRODUCT}-linux-{args.version}.tar.gz"
    fpk = dist / f"{args.appname}-{args.version}{FPK_SUFFIX}"

    print("=" * 70)
    print("AOOSTAR-X-Community 产物离线渲染校验")
    print("=" * 70)
    check("工程样张存在", EVIDENCE.exists(), str(EVIDENCE))
    if not EVIDENCE.exists():
        return 1
    print("工程样张 sha256:", sha256(EVIDENCE))

    workdir = Path(tempfile.mkdtemp(prefix="aoostar-community-render-check-"))
    try:
        if not linux.exists():
            check(f"Linux 包存在: {linux}", False)
        else:
            check_linux(linux, workdir)
        if not fpk.exists():
            check(f"fpk 存在: {fpk}", False)
        else:
            check_fpk(fpk, workdir)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    print("=" * 70)
    if FAILS:
        print(f"校验失败 {len(FAILS)} 项: {FAILS}")
        return 1
    print(f"全部通过（{PASSES} 项）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
