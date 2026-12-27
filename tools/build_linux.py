#!/usr/bin/env python3
"""构建 AOOSTAR-X-Community 的 Linux 通用包（tar.gz）。

产物结构::

    AOOSTAR-X-Community-linux-<版本>/
    ├── AOOSTAR-X-Community   启动脚本（设置资源路径与 PYTHONPATH 后 exec python3）
    ├── app/                 程序源码（main.py + aoostar/ 包）
    ├── resources/           模板 / 主题图 / 字体 / 默认配置
    ├── vendor/              可选：离线安装的第三方依赖（Flask、Pillow、psutil…）
    ├── requirements.txt     依赖清单
    ├── install_deps.sh      有外网时一键建 venv 装依赖
    ├── create_service.sh    安装 systemd 服务
    ├── remove_service.sh    卸载 systemd 服务
    ├── VERSION
    └── README.txt

用法::

    python3 tools/build_linux.py [--version 0.1.0] [--out dist] [--vendor DIR]
"""

from __future__ import annotations

import argparse
import os
import shutil
import stat
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_VERSION = (ROOT / "VERSION").read_text(encoding="utf-8").strip() \
    if (ROOT / "VERSION").exists() else "0.1.0"

#: 产品名（社区版身份：与官方 AOOSTAR-X 区分开）
PRODUCT = "AOOSTAR-X-Community"

LAUNCHER = """#!/bin/sh
# AOOSTAR-X-Community 副屏控制程序启动脚本（Linux 通用包）
# 用法: ./AOOSTAR-X-Community        启动服务（串口 + 后台 5124）
#       CONFIG_PATH=/dir ./AOOSTAR-X-Community
set -e

HERE=$(cd "$(dirname "$0")" && pwd)
export AOOSTAR_RESOURCES="$HERE/resources"
export PYTHONPATH="$HERE/app${PYTHONPATH:+:$PYTHONPATH}"
# 说明：随包依赖 vendor/ 由程序自己追加到 sys.path 末尾（只做兜底，
#       不覆盖系统里已装好的 Pillow / psutil），所以这里不放进 PYTHONPATH。

PYTHON="${AOOSTAR_PYTHON:-}"
if [ -z "$PYTHON" ]; then
    for cand in python3 /usr/bin/python3 /usr/local/bin/python3 python; do
        if command -v "$cand" >/dev/null 2>&1; then
            PYTHON="$cand"
            break
        fi
    done
fi
if [ -z "$PYTHON" ]; then
    echo "AOOSTAR-X-Community: 找不到 python3，请先安装 Python 3.9+" >&2
    exit 1
fi

exec "$PYTHON" "$HERE/app/main.py" "$@"
"""

INSTALL_DEPS = """#!/bin/sh
# 在有外网的机器上创建 venv 并安装依赖（可选）。
# 不装也能跑：程序内置了零依赖 Web 运行时，psutil / pyserial 缺失时自动降级。
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
cd "$HERE"

python3 -m venv .venv || exit 1
.venv/bin/pip install -r requirements.txt
echo
echo "依赖已装到 $HERE/.venv"
echo "启动时指定解释器： AOOSTAR_PYTHON=$HERE/.venv/bin/python ./AOOSTAR-X-Community"
"""


def _copy_tree(src: Path, dst: Path, skip: tuple = ("__pycache__",)) -> int:
    """复制目录树（跳过 __pycache__ 等），返回文件数。"""
    count = 0
    for path in sorted(src.rglob("*")):
        rel = path.relative_to(src)
        if any(part in skip for part in rel.parts):
            continue
        if path.suffix in (".pyc", ".pyo"):
            continue
        target = dst / rel
        if path.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            os.chmod(target, 0o755)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        # 归一化权限：源目录在 NAS 上是 000 模式，直接复制会让非 root 用户读不了
        os.chmod(target, 0o755 if path.suffix == ".sh" else 0o644)
        count += 1
    return count


def _write(path: Path, text: str, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    os.chmod(path, mode)


def _normalize_modes(root: Path) -> None:
    """把打包目录里的权限归一化。

    NAS 挂载点会把新建目录/文件的权限强制成 000，不归一化的话，
    非 root 用户解压后根本读不了（fnOS 以 root 安装，正好会掩盖这个问题）。

    注意：已带可执行位的文件（如启动脚本 AOOSTAR-X-Community）必须保留 x 位，
    官方包里的启动脚本就是 0755，丢了 x 位解压出来直接跑不了。
    """
    for path in [root] + sorted(root.rglob("*")):
        if path.is_dir():
            os.chmod(path, 0o755)
        else:
            os.chmod(path, 0o755 if path.stat().st_mode & 0o111 else 0o644)


def build(version: str, out_dir: Path, vendor_dir: Path | None) -> Path:
    name = f"{PRODUCT}-linux-{version}"
    staging = ROOT / "build" / name
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)

    # 应用源码
    app_dir = staging / "app"
    app_dir.mkdir(parents=True)
    shutil.copyfile(ROOT / "src" / "main.py", app_dir / "main.py")
    os.chmod(app_dir / "main.py", 0o644)
    _copy_tree(ROOT / "src" / "aoostar", app_dir / "aoostar")

    # 资源
    _copy_tree(ROOT / "resources", staging / "resources")

    # 可选的离线依赖：--vendor 指定的目录 + 项目自带的 vendor/
    for vendor_src in (vendor_dir, ROOT / "vendor"):
        if vendor_src and vendor_src.exists():
            _copy_tree(vendor_src, staging / "vendor")

    # 启动脚本
    _write(staging / PRODUCT, LAUNCHER, 0o755)
    _write(staging / "install_deps.sh", INSTALL_DEPS, 0o755)

    # systemd 脚本
    for script in ("create_service.sh", "remove_service.sh"):
        src = ROOT / "packaging" / "linux" / script
        if src.exists():
            shutil.copyfile(src, staging / script)
            os.chmod(staging / script, 0o755)

    # 依赖清单
    req = ROOT / "requirements.txt"
    if req.exists():
        shutil.copyfile(req, staging / "requirements.txt")
        os.chmod(staging / "requirements.txt", 0o644)

    # 版本与说明
    _write(staging / "VERSION", version + "\n")
    readme = ROOT / "packaging" / "linux" / "README.txt"
    if readme.exists():
        shutil.copyfile(readme, staging / "README.txt")
        os.chmod(staging / "README.txt", 0o644)

    # 打包
    _normalize_modes(staging)
    out_dir.mkdir(parents=True, exist_ok=True)
    tar_path = out_dir / f"{name}.tar.gz"
    if tar_path.exists():
        tar_path.unlink()
    with tarfile.open(tar_path, "w:gz") as tf:
        tf.add(staging, arcname=name)
    shutil.rmtree(staging)
    os.chmod(tar_path, 0o644)
    return tar_path


def main() -> int:
    parser = argparse.ArgumentParser(description="构建 AOOSTAR-X-Community Linux 通用包")
    parser.add_argument("--version", default=DEFAULT_VERSION)
    parser.add_argument("--out", default=str(ROOT / "dist"))
    parser.add_argument("--vendor", default=None,
                        help="可选：把该目录里的第三方依赖一起打进包里")
    args = parser.parse_args()

    tar_path = build(args.version, Path(args.out),
                     Path(args.vendor) if args.vendor else None)
    size = tar_path.stat().st_size
    print(f"Linux 包: {tar_path}  ({size} 字节)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
