#!/usr/bin/env python3
"""用官方 ``fnpack`` 构建**签名**的飞牛 fnOS 插件包（.fpk）。

为什么需要这个脚本
------------------
``tools/build_fpk.py`` 自己用 tarfile 拼包，产物**未签名**——本地调试够用，
但不能提交应用商店：开发者中心只接受用当前开发者证书签名的包（``--nosign``
的包会被判为「缺少可信签名」，连审核队列都进不去）。

只有 ``fnpack`` 会在包内写 ``META-INF/{checksums.json,developer.crt,signature.json}``，
而 ``fnpack build`` 不吃现成的 .fpk，它要求把工程按它的布局摊在一个目录里：

    <staging>/
    ├── app/          app.tgz 的内容（server/ ui/ www/ config/）
    ├── cmd/ config/ wizard/
    ├── manifest
    └── ICON.PNG  ICON_256.PNG

所以这个脚本做两件事：按 ``build_fpk.py`` 同样的口径摊出 staging 目录，
再调用 ``fnpack build`` 打包签名。载荷内容与 ``build_fpk.py`` 完全一致，
差别只是外壳由官方工具生成、多了 META-INF。

证书从哪来
----------
按优先级：

1. ``--key`` / ``--crt`` 显式传文件；
2. 环境变量 ``FNOS_DEV_KEY`` / ``FNOS_DEV_CRT``（流水线里由 secret 落成的临时文件）；
3. 已经 ``fnpack cert import`` 过的本机证书库（``fnpack cert status`` 能看到）。

都没有就会在打包前直接报错，不会静默产出未签名包——上架前最怕的就是
「以为签了，其实没签」。

用法::

    python3 tools/build_fpk_fnpack.py                       # 用已导入的证书
    python3 tools/build_fpk_fnpack.py --key k --crt c       # 临时指定
    python3 tools/build_fpk_fnpack.py --nosign              # 只本地调试

CI 里没有 fnpack 时先下官方固定版本::

    curl -fsSL -o /usr/local/bin/fnpack \\
        https://static2.fnnas.com/fnpack/fnpack-1.3.3-linux-amd64
    chmod +x /usr/local/bin/fnpack
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_fpk as B  # noqa: E402

ROOT = B.ROOT


def _stage(src: Path, version: str, vendor_dir: Path | None) -> None:
    """按 fnpack 的工程布局摊出打包目录（内容与 build_fpk.py 一致）。"""
    app = src / "app"
    app.mkdir(parents=True, exist_ok=True)

    server = app / "server"
    server.mkdir(exist_ok=True)
    (server / "app").mkdir(exist_ok=True)
    shutil.copyfile(ROOT / "src" / "main.py", server / "app" / "main.py")
    B._copy_tree(ROOT / "src" / "aoostar", server / "app" / "aoostar")
    B._copy_tree(ROOT / "resources", server / "resources")
    for vendor_src in (vendor_dir, ROOT / "vendor"):
        if vendor_src and Path(vendor_src).exists():
            B._copy_tree(Path(vendor_src), server / "vendor")
    B._write(server / B.PRODUCT, B.PAYLOAD_LAUNCHER, 0o755)
    B._write(server / "VERSION", version + "\n")
    req = ROOT / "requirements.txt"
    if req.exists():
        shutil.copyfile(req, server / "requirements.txt")

    ui_src = ROOT / "packaging" / "fnos" / "ui"
    if ui_src.exists():
        B._copy_tree(ui_src, app / "ui")
    (app / "www").mkdir(exist_ok=True)
    cfg_src = ROOT / "packaging" / "fnos" / "config"
    if cfg_src.exists():
        B._copy_tree(cfg_src, app / "config")

    for sub in ("cmd", "config", "wizard"):
        sub_src = ROOT / "packaging" / "fnos" / sub
        if sub_src.exists():
            B._copy_tree(sub_src, src / sub)

    for icon in ("ICON.PNG", "ICON_256.PNG"):
        if (ROOT / "packaging" / "fnos" / icon).exists():
            shutil.copyfile(ROOT / "packaging" / "fnos" / icon, src / icon)

    # checksum 由 fnpack 打包时自行计算，这里留空；
    # desc 与仓库地址复用 build_fpk 的口径，两个构建脚本产出一致的 manifest
    # （os_min_version 也走同一份常量，签名包与未签名包不会漂移）
    B._write(src / "manifest", B.MANIFEST_TEMPLATE.format(
        appname=B.PRODUCT, version=version, desc=B.store_desc(version),
        repo_url=B.REPO_URL, os_min_version=B.OS_MIN_VERSION, checksum=""))

    # NAS 挂载点会把新建目录设成 000，必须整体归一化，否则 fnpack 复制时 permission denied
    B._normalize_modes(src)
    cmd_dir = src / "cmd"
    if cmd_dir.exists():
        for script in cmd_dir.iterdir():
            if script.is_file():
                os.chmod(script, 0o755)


def _import_cert(fnpack: str, key: Path, crt: Path) -> None:
    subprocess.run([fnpack, "cert", "import", "-key", str(key), "-crt", str(crt)],
                   check=True, capture_output=True, text=True)
    print(f"已导入开发者证书: {crt.name}")


def build(version: str, out: Path, vendor_dir: Path | None,
          key: Path | None, crt: Path | None, nosign: bool, fnpack: str) -> Path:
    if not nosign:
        env_key = os.environ.get("FNOS_DEV_KEY")
        env_crt = os.environ.get("FNOS_DEV_CRT")
        key = key or (Path(env_key) if env_key else None)
        crt = crt or (Path(env_crt) if env_crt else None)
        if key or crt:
            if not (key and crt):
                raise SystemExit("签名需要同时提供私钥与证书（--key 与 --crt）")
            if not key.is_file():
                raise SystemExit(f"私钥不存在: {key}")
            if not crt.is_file():
                raise SystemExit(f"证书不存在: {crt}")
            _import_cert(fnpack, key, crt)
        else:
            status = subprocess.run([fnpack, "cert", "status"],
                                    capture_output=True, text=True)
            if "is ready" not in (status.stdout or ""):
                raise SystemExit(
                    "没有可用的开发者证书：请用 --key/--crt 传入，"
                    "或先执行 fnpack cert import。"
                    "（只做本地调试请显式加 --nosign）")
            print("使用已导入的开发者证书")

    staging = Path(tempfile.mkdtemp(prefix="fnpack-src-"))
    work = Path(tempfile.mkdtemp(prefix="fnpack-out-"))
    try:
        _stage(staging, version, vendor_dir)
        args = [fnpack, "build", "-d", str(staging)]
        if nosign:
            args.append("--nosign")
        print("执行:", " ".join(args))
        subprocess.run(args, check=True, cwd=work)

        produced = work / f"{B.PRODUCT}.fpk"
        if not produced.is_file():
            raise SystemExit(f"fnpack 未产出预期的 .fpk: {produced}")

        out.mkdir(parents=True, exist_ok=True)
        # 签名包用 ASCII 名（Release 资产名不能带非 ASCII，GitHub 会规范化掉）；
        # 未签名包沿用本地的「-飞牛专用.fpk」，与 build_fpk.py 保持一致。
        suffix = "-x86-飞牛专用.fpk" if nosign else "-x86-fnos.fpk"
        final = out / f"{B.PRODUCT}-{version}{suffix}"
        if final.exists():
            final.unlink()
        shutil.copyfile(produced, final)
        os.chmod(final, 0o644)
        return final
    finally:
        shutil.rmtree(staging, ignore_errors=True)
        shutil.rmtree(work, ignore_errors=True)


def main() -> int:
    p = argparse.ArgumentParser(description="用 fnpack 构建签名的飞牛 fnOS 插件包")
    p.add_argument("--version", default=B.DEFAULT_VERSION)
    p.add_argument("--out", default=str(ROOT / "dist"))
    p.add_argument("--vendor", default=None, help="额外的 vendor 目录")
    p.add_argument("--key", default=None, help="开发者私钥 developer.key")
    p.add_argument("--crt", default=None, help="开发者证书 developer.crt")
    p.add_argument("--nosign", action="store_true", help="不签名（仅本地调试）")
    p.add_argument("--fnpack", default=os.environ.get("FNPACK", "fnpack"))
    a = p.parse_args()

    if not shutil.which(a.fnpack):
        raise SystemExit(
            f"找不到 fnpack（{a.fnpack}）。下载官方固定版本：\n"
            "  curl -fsSL -o /usr/local/bin/fnpack "
            "https://static2.fnnas.com/fnpack/fnpack-1.3.3-linux-amd64\n"
            "  chmod +x /usr/local/bin/fnpack")

    fpk = build(a.version, Path(a.out),
                Path(a.vendor) if a.vendor else None,
                Path(a.key) if a.key else None,
                Path(a.crt) if a.crt else None,
                a.nosign, a.fnpack)
    print(f"fnOS 插件包: {fpk}  ({fpk.stat().st_size} 字节)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
