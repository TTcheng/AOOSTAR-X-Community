#!/usr/bin/env python3
"""构建飞牛 fnOS 插件包（.fpk）。

一个入口、两种产物（布局相同，仅签名不同），输出同名：

    dist/<appname>-<version>-x86-fnos.fpk

    --nosign（默认）  纯 Python 拼 tar.gz，不依赖 fnpack / 证书，本地调试用
    --signed          摊出打包目录后调用官方 fnpack 签名，上架用

包结构（tar.gz）::

    ├── app.tgz                  应用负载（server/ ui/ www/ config/）
    ├── manifest                 应用清单
    ├── cmd/                     进程管理与安装/卸载钩子
    ├── config/                  privilege / resource
    ├── wizard/                  安装/卸载向导文案
    ├── ICON.PNG
    └── ICON_256.PNG
       └── META-INF/             仅签名包含 fnpack 生成的证书与签名
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_VERSION = (ROOT / "VERSION").read_text(encoding="utf-8").strip() \
    if (ROOT / "VERSION").exists() else "0.1.0"

PRODUCT = "AOOSTAR-X-Community"
FPK_SUFFIX = "-x86-fnos.fpk"

#: 统一网关要求的最低系统版本，须显式声明否则应用商店驳回
OS_MIN_VERSION = "1.1.3100"

#: 官方包的 manifest 字段（顺序与官方一致）。不声明 service_port / checkport：
#: 本应用走统一网关的 Unix Socket，不监听 TCP 端口。
MANIFEST_TEMPLATE = """appname               = {appname}
version               = {version}
display_name          = AOOSTAR X Community
desc                  = {desc}
platform              = x86
source                = thirdparty
maintainer            = AOOSTAR-X-Community
maintainer_url        = {repo_url}
distributor           = AOOSTAR-X-Community
distributor_url       = {repo_url}
ctl_stop              = true
os_min_version        = {os_min_version}
install_type          = root
desktop_uidir         = ui
desktop_applaunchname = {appname}.Application
checksum              = {checksum}
"""

REPO_URL = "https://github.com/TTcheng/AOOSTAR-X-Community"


def store_desc(version: str) -> str:
    """manifest.desc —— 应用中心展示的应用介绍。"""
    return (
        "为天钡 WTR MAX / GEM12 副屏款打造的控制台，在手机或电脑上"
        "随时查看、调整那块小屏显示的一切。"
        "全新设计的后台界面：概览页实时同步副屏画面，轮换进度与系统负载一处尽收眼底；"
        "面板库以卡片管理所有面板，可拖动排序、一键启用、复制微调、导出备份与导入换机；"
        "内置文本、仪表盘、进度条、指针四种元素，八套面板与四套主题开箱即用。"
        "手机端自动收起为顶栏加底部标签栏，每个按钮都留有足够的点击空间。"
        "装机即出现在应用中心，点击图标直接打开，无需记端口、无需另行登录。"
        f"开源地址：{REPO_URL}"
    )


PAYLOAD_LAUNCHER = """#!/bin/sh
# AOOSTAR-X-Community 副屏控制程序启动脚本（飞牛 fnOS 插件包）
HERE=$(cd "$(dirname "$0")" && pwd)
export AOOSTAR_RESOURCES="$HERE/resources"
export PYTHONPATH="$HERE/app${PYTHONPATH:+:$PYTHONPATH}"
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
    echo "AOOSTAR-X-Community: 找不到 python3" >&2
    exit 1
fi
exec "$PYTHON" "$HERE/app/main.py" "$@"
"""


def _copy_tree(src: Path, dst: Path) -> None:
    for path in sorted(src.rglob("*")):
        rel = path.relative_to(src)
        if "__pycache__" in rel.parts or path.suffix in (".pyc", ".pyo"):
            continue
        target = dst / rel
        if path.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            os.chmod(target, 0o755)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
            # 源目录在 NAS 上是 000 模式，复制后归一化权限
            os.chmod(target, 0o755 if path.suffix == ".sh" else 0o644)


def _write(path: Path, text: str, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    os.chmod(path, mode)


def _normalize_modes(root: Path) -> None:
    """归一化权限（NAS 挂载点默认把新建文件/目录设成 000）。"""
    for path in [root] + sorted(root.rglob("*")):
        if path.is_dir():
            os.chmod(path, 0o755)
        else:
            os.chmod(path, 0o755 if path.stat().st_mode & 0o111 else 0o644)


def _md5_of(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _stage_app(app: Path, version: str, vendor_dir: Path | None) -> None:
    """摊出 app/ 负载目录（fnpack 的 app/ 内容，也是 app.tgz 的内容）。"""
    server = app / "server"
    (server / "app").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / "src" / "main.py", server / "app" / "main.py")
    os.chmod(server / "app" / "main.py", 0o644)
    _copy_tree(ROOT / "src" / "aoostar", server / "app" / "aoostar")
    _copy_tree(ROOT / "resources", server / "resources")
    for vendor_src in (vendor_dir, ROOT / "vendor"):
        if vendor_src and Path(vendor_src).exists():
            _copy_tree(Path(vendor_src), server / "vendor")
    _write(server / PRODUCT, PAYLOAD_LAUNCHER, 0o755)
    _write(server / "VERSION", version + "\n")
    req = ROOT / "requirements.txt"
    if req.exists():
        shutil.copyfile(req, server / "requirements.txt")
        os.chmod(server / "requirements.txt", 0o644)

    ui_src = ROOT / "packaging" / "fnos" / "ui"
    if ui_src.exists():
        _copy_tree(ui_src, app / "ui")
    (app / "www").mkdir(parents=True, exist_ok=True)
    cfg_src = ROOT / "packaging" / "fnos" / "config"
    if cfg_src.exists():
        _copy_tree(cfg_src, app / "config")


def _stage_project(src: Path, version: str, vendor_dir: Path | None,
                   checksum: str = "") -> None:
    """摊出完整工程目录（app/ + cmd/ config/ wizard/ + manifest + 图标）。"""
    _stage_app(src / "app", version, vendor_dir)
    fnos = ROOT / "packaging" / "fnos"
    for sub in ("cmd", "config", "wizard"):
        sub_src = fnos / sub
        if sub_src.exists():
            _copy_tree(sub_src, src / sub)
    for icon in ("ICON.PNG", "ICON_256.PNG"):
        if (fnos / icon).exists():
            shutil.copyfile(fnos / icon, src / icon)
    _write(src / "manifest", MANIFEST_TEMPLATE.format(
        appname=PRODUCT, version=version, desc=store_desc(version),
        repo_url=REPO_URL, os_min_version=OS_MIN_VERSION, checksum=checksum))
    _normalize_modes(src)
    cmd_dir = src / "cmd"
    if cmd_dir.exists():
        for script in cmd_dir.iterdir():
            if script.is_file():
                os.chmod(script, 0o755)


def build_unsigned(version: str, out_dir: Path,
                   vendor_dir: Path | None) -> Path:
    """纯 Python 拼包（不需要 fnpack / 证书）。"""
    staging = Path(tempfile.mkdtemp(prefix="aox-fpk-"))
    try:
        _stage_project(staging, version, vendor_dir)
        app_tgz = staging / "app.tgz"
        with tarfile.open(app_tgz, "w:gz") as tf:
            for name in sorted((staging / "app").iterdir()):
                tf.add(name, arcname=name.name)
        os.chmod(app_tgz, 0o644)
        checksum = _md5_of(app_tgz)
        _write(staging / "manifest", MANIFEST_TEMPLATE.format(
            appname=PRODUCT, version=version, desc=store_desc(version),
            repo_url=REPO_URL, os_min_version=OS_MIN_VERSION,
            checksum=checksum))
        shutil.rmtree(staging / "app")

        out_dir.mkdir(parents=True, exist_ok=True)
        final = out_dir / f"{PRODUCT}-{version}{FPK_SUFFIX}"
        if final.exists():
            final.unlink()
        with tarfile.open(final, "w:gz") as tf:
            tf.add(app_tgz, arcname="app.tgz")
            for name in ("manifest", "cmd", "config", "wizard",
                         "ICON.PNG", "ICON_256.PNG"):
                path = staging / name
                if path.exists():
                    tf.add(path, arcname=name)
        os.chmod(final, 0o644)
        return final
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def _import_cert(fnpack: str, key: Path, crt: Path) -> None:
    subprocess.run([fnpack, "cert", "import", "-key", str(key), "-crt", str(crt)],
                   check=True, capture_output=True, text=True)
    print(f"已导入开发者证书: {crt.name}")


def _resolve_cert(fnpack: str, key: Path | None, crt: Path | None) -> None:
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
        return
    status = subprocess.run([fnpack, "cert", "status"],
                            capture_output=True, text=True)
    if "is ready" not in (status.stdout or ""):
        raise SystemExit(
            "没有可用的开发者证书：请用 --key/--crt 传入，"
            "或先执行 fnpack cert import。（本地调试请用 --nosign）")
    print("使用已导入的开发者证书")


def build_signed(version: str, out_dir: Path, vendor_dir: Path | None,
                 key: Path | None, crt: Path | None, fnpack: str) -> Path:
    """用官方 fnpack 打包并签名。"""
    if not shutil.which(fnpack):
        raise SystemExit(
            f"找不到 fnpack（{fnpack}）。下载官方固定版本：\n"
            "  curl -fsSL -o /usr/local/bin/fnpack "
            "https://static2.fnnas.com/fnpack/fnpack-1.3.3-linux-amd64\n"
            "  chmod +x /usr/local/bin/fnpack")
    _resolve_cert(fnpack, key, crt)

    staging = Path(tempfile.mkdtemp(prefix="fnpack-src-"))
    work = Path(tempfile.mkdtemp(prefix="fnpack-out-"))
    try:
        _stage_project(staging, version, vendor_dir)
        # checksum 由 fnpack 打包时自行计算
        subprocess.run([fnpack, "build", "-d", str(staging)],
                       check=True, cwd=work)
        produced = work / f"{PRODUCT}.fpk"
        if not produced.is_file():
            raise SystemExit(f"fnpack 未产出预期的 .fpk: {produced}")

        out_dir.mkdir(parents=True, exist_ok=True)
        final = out_dir / f"{PRODUCT}-{version}{FPK_SUFFIX}"
        if final.exists():
            final.unlink()
        shutil.copyfile(produced, final)
        os.chmod(final, 0o644)
        return final
    finally:
        shutil.rmtree(staging, ignore_errors=True)
        shutil.rmtree(work, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="构建 AOOSTAR-X-Community 飞牛 fnOS 插件包")
    parser.add_argument("--version", default=DEFAULT_VERSION)
    parser.add_argument("--out", default=str(ROOT / "dist"))
    parser.add_argument("--vendor", default=None)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--signed", dest="signed", action="store_true",
                      help="用 fnpack + 开发者证书签名（上架用）")
    mode.add_argument("--nosign", dest="signed", action="store_false",
                      help="不签名（默认，本地调试用）")
    parser.set_defaults(signed=False)
    parser.add_argument("--key", default=None, help="开发者私钥 developer.key")
    parser.add_argument("--crt", default=None, help="开发者证书 developer.crt")
    parser.add_argument("--fnpack", default=os.environ.get("FNPACK", "fnpack"))
    args = parser.parse_args()

    out_dir = Path(args.out)
    vendor_dir = Path(args.vendor) if args.vendor else None
    if args.signed:
        fpk = build_signed(args.version, out_dir, vendor_dir,
                           Path(args.key) if args.key else None,
                           Path(args.crt) if args.crt else None,
                           args.fnpack)
    else:
        fpk = build_unsigned(args.version, out_dir, vendor_dir)
    print(f"fnOS 插件包: {fpk}  ({fpk.stat().st_size} 字节)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
