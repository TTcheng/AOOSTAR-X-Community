#!/usr/bin/env python3
"""打包工程源码（便于分发/归档）。

产物::

    dist/AOOSTAR-X-Community-project-<版本>-src.tar.gz

排除：build/、dist/、vendor/、__pycache__、*.pyc。
"""

from __future__ import annotations

import argparse
import os
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
#: 不进源码包的目录：构建产物、依赖缓存、git 元数据、worktree 工作目录
SKIP_DIRS = {"build", "dist", "vendor", "__pycache__", ".git", ".venv", ".worktrees"}

#: 产品名（社区版身份：与官方 AOOSTAR-X 区分开）
PRODUCT = "AOOSTAR-X-Community"


def main() -> int:
    parser = argparse.ArgumentParser(description="打包 AOOSTAR-X-Community 工程源码")
    parser.add_argument("--version",
                        default=(ROOT / "VERSION").read_text(encoding="utf-8").strip()
                        if (ROOT / "VERSION").exists() else "0.1.0")
    parser.add_argument("--out", default=str(ROOT / "dist"))
    args = parser.parse_args()

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    arc_root = f"{PRODUCT}-project-{args.version}"
    tar_path = out_dir / f"{arc_root}-src.tar.gz"
    if tar_path.exists():
        tar_path.unlink()

    count = 0
    with tarfile.open(tar_path, "w:gz") as tf:
        for path in sorted(ROOT.rglob("*")):
            rel = path.relative_to(ROOT)
            if any(part in SKIP_DIRS for part in rel.parts):
                continue
            if path.suffix in (".pyc", ".pyo"):
                continue
            if path.is_dir():
                # 目录条目单独写入：tf.add() 会递归，导致同一文件被写多次
                info = tarfile.TarInfo(f"{arc_root}/{rel}")
                info.type = tarfile.DIRTYPE
                info.mode = 0o755
                info.mtime = int(path.stat().st_mtime)
                tf.addfile(info)
                count += 1
                continue
            # gettarinfo + addfile：只收单个文件，不递归
            info = tf.gettarinfo(str(path), arcname=f"{arc_root}/{rel}")
            # 可执行位：*.sh、fnOS 的 cmd 钩子（无扩展名）、构建入口脚本
            _is_exec = (
                path.suffix == ".sh"
                or rel.parts[:3] == ("packaging", "fnos", "cmd")
                or rel.name == "build.sh"
            )
            info.mode = 0o755 if _is_exec else 0o644
            with open(path, "rb") as fh:
                tf.addfile(info, fh)
            count += 1

    os.chmod(tar_path, 0o644)
    print(f"源码包: {tar_path}  ({tar_path.stat().st_size} 字节, {count} 个条目)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
