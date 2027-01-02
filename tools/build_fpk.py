#!/usr/bin/env python3
"""构建飞牛 fnOS 插件包（.fpk）。

包结构与官方 1.3.6 fpk 保持一致（已按 fnOS 安装后的实际目录逐项核对）::

    <appname>-<版本>-x86-飞牛专用.fpk   (tar.gz)
    ├── app.tgz                  应用负载（内层 tar.gz）
    │   ├── server/               程序本体（启动脚本 + app/ + resources/）
    │   ├── ui/                   桌面图标（config + images/）
    │   ├── www/                  占位目录（官方包同样为空）
    │   └── config/               privilege / resource
    ├── manifest                 应用清单（appname/version/service_port/…）
    ├── cmd/                     进程管理与安装/卸载钩子
    │   ├── main
    │   └── {install,uninstall,config,upgrade}_{init,callback}
    ├── config/                  privilege（run-as: root）+ resource（共享目录）
    ├── wizard/                  安装/卸载向导文案
    ├── ICON.PNG
    └── ICON_256.PNG

社区版安装后落到 ``/var/apps/AOOSTAR-X-Community/``（清单/脚本/向导）与
``/usr/local/apps/@appcenter/AOOSTAR-X-Community/``（负载），服务由
``cmd/main`` 拉起；默认端口 5124，与官方版（5123）不冲突，两者可并存。

用法::

    python3 tools/build_fpk.py [--version 0.1.0] [--out dist] [--appname AOOSTAR-X-Community]
"""

from __future__ import annotations

import argparse
import io
import os
import shutil
import sys
import tarfile
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_VERSION = (ROOT / "VERSION").read_text(encoding="utf-8").strip() \
    if (ROOT / "VERSION").exists() else "0.1.0"

#: 产品名（社区版身份：与官方 AOOSTAR-X 区分开）
PRODUCT = "AOOSTAR-X-Community"

#: 统一网关的路径前缀（与 ui/config 的 gatewayPrefix 一致）
GATEWAY_PREFIX = "/app/" + PRODUCT

#: Linux 通用包 / systemd 仍然使用 TCP 端口（官方版是 5123，社区版 5124 可并存）；
#: 飞牛插件不占用端口，改由统一网关的 Unix Socket 转发。
SERVICE_PORT = 5124

#: 统一网关要求的最低系统版本。走网关的插件必须显式声明，缺了会被应用商店
#: 以「未声明 os_min_version，低于统一网关应用要求」驳回（0.3.3 就是这么被退的）。
#: 取值与 cleaner / Harness / fnspacesniffer 等同样走网关的插件一致。
OS_MIN_VERSION = "1.1.3100"

#: 官方包的 manifest 字段（顺序与官方一致），{version} 由构建时填充
#
# 不声明 ``service_port`` / ``checkport``：本应用走飞牛统一网关（应用目录下的
# Unix Socket + ``/app/AOOSTAR-X-Community`` 前缀），不监听任何 TCP 端口，
# 声明端口会让应用中心去检测一个并不存在的端口。参考 Transmission-SeedArk、
# deen-music-downloader、fnspacesniffer 等同样走网关的插件。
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

#: 项目开源地址（写进 manifest 的 maintainer_url / distributor_url，
#: 应用中心会把它显示成可点击的开发者链接）
REPO_URL = "https://github.com/TTcheng/AOOSTAR-X-Community"


def store_desc(version: str) -> str:
    """manifest.desc —— 应用中心列表页与详情页展示的应用介绍。

    写成产品化表述：说的是用户能得到什么，而不是实现用了什么。
    仓库地址同时写进 manifest 的 maintainer_url / distributor_url，
    详情页会渲染成可点击的开发者链接。
    """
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

#: fnOS 插件负载里的启动脚本（路径相对 server/ 目录）
PAYLOAD_LAUNCHER = """#!/bin/sh
# AOOSTAR-X-Community 副屏控制程序启动脚本（飞牛 fnOS 插件包）
# 由 /var/apps/AOOSTAR-X-Community/cmd/main 拉起，CONFIG_PATH 指向插件配置目录。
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
            # 归一化权限：源目录在 NAS 上是 000 模式，直接复制会让非 root 用户读不了
            os.chmod(target, 0o755 if path.suffix == ".sh" else 0o644)


def _write(path: Path, text: str, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    os.chmod(path, mode)


def _normalize_modes(root: Path) -> None:
    """把打包目录里的权限归一化（NAS 挂载点默认把新建文件/目录设成 000）。

    已带可执行位的文件保留 x 位：官方包里 cmd/* 与 server/AOOSTAR-X 都是 0755。
    """
    for path in [root] + sorted(root.rglob("*")):
        if path.is_dir():
            os.chmod(path, 0o755)
        else:
            os.chmod(path, 0o755 if path.stat().st_mode & 0o111 else 0o644)


def _md5_of(path: Path) -> str:
    import hashlib

    h = hashlib.md5()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def build_app_tgz(staging: Path, appname: str, version: str, vendor_dir: Path | None) -> bytes:
    """生成 app.tgz（内层负载包）的字节内容。"""
    payload = staging / "payload"
    if payload.exists():
        shutil.rmtree(payload)
    payload.mkdir(parents=True)

    # server/：程序本体
    server = payload / "server"
    server.mkdir(parents=True)
    # 目录结构与 Linux 包保持一致：server/app/{main.py, aoostar/}
    app_dir = server / "app"
    app_dir.mkdir(parents=True)
    shutil.copyfile(ROOT / "src" / "main.py", app_dir / "main.py")
    os.chmod(app_dir / "main.py", 0o644)
    _copy_tree(ROOT / "src" / "aoostar", app_dir / "aoostar")
    _copy_tree(ROOT / "resources", server / "resources")
    for vendor_src in (vendor_dir, ROOT / "vendor"):
        if vendor_src and vendor_src.exists():
            _copy_tree(vendor_src, server / "vendor")
    _write(server / PRODUCT, PAYLOAD_LAUNCHER, 0o755)
    _write(server / "VERSION", version + "\n")
    req = ROOT / "requirements.txt"
    if req.exists():
        shutil.copyfile(req, server / "requirements.txt")
        os.chmod(server / "requirements.txt", 0o644)

    # ui/：桌面图标
    ui_src = ROOT / "packaging" / "fnos" / "ui"
    if ui_src.exists():
        _copy_tree(ui_src, payload / "ui")

    # www/：占位（官方包同样为空目录）
    (payload / "www").mkdir(parents=True, exist_ok=True)

    # config/：权限与共享目录声明
    cfg_src = ROOT / "packaging" / "fnos" / "config"
    if cfg_src.exists():
        _copy_tree(cfg_src, payload / "config")

    buf = io.BytesIO()
    _normalize_modes(payload)
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for name in sorted(payload.iterdir()):
            tf.add(name, arcname=name.name)
    shutil.rmtree(payload)
    return buf.getvalue()


def build(version: str, out_dir: Path, appname: str, vendor_dir: Path | None) -> Path:
    fnos = ROOT / "packaging" / "fnos"
    if not fnos.exists():
        raise SystemExit(f"缺少 fnOS 打包素材: {fnos}")

    staging = ROOT / "build" / "fpk" / appname
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)

    # 1) app.tgz（负载）
    app_tgz = build_app_tgz(staging, appname, version, vendor_dir)
    (staging / "app.tgz").write_bytes(app_tgz)

    # 2) manifest（checksum 用 app.tgz 的 md5，与官方包同口径）
    manifest = MANIFEST_TEMPLATE.format(
        appname=appname,
        version=version,
        desc=store_desc(version),
        repo_url=REPO_URL,
        os_min_version=OS_MIN_VERSION,
        checksum=_md5_of(staging / "app.tgz"),
    )
    _write(staging / "manifest", manifest)

    # 3) cmd/ config/ wizard/ ICON
    for sub in ("cmd", "config", "wizard"):
        src = fnos / sub
        if src.exists():
            _copy_tree(src, staging / sub)
    # cmd/* 都是无扩展名的 shell 脚本，官方包里是 0755，必须保留可执行位
    cmd_dir = staging / "cmd"
    if cmd_dir.exists():
        for script in cmd_dir.iterdir():
            if script.is_file():
                os.chmod(script, 0o755)
    for icon in ("ICON.PNG", "ICON_256.PNG"):
        if (fnos / icon).exists():
            shutil.copyfile(fnos / icon, staging / icon)
            os.chmod(staging / icon, 0o644)

    # 4) 打包成 fpk（tar.gz），app.tgz 放在最前（与官方包一致）
    _normalize_modes(staging)
    os.chmod(staging / "app.tgz", 0o644)
    out_dir.mkdir(parents=True, exist_ok=True)
    fpk_path = out_dir / f"{appname}-{version}-x86-飞牛专用.fpk"
    if fpk_path.exists():
        fpk_path.unlink()
    with tarfile.open(fpk_path, "w:gz") as tf:
        tf.add(staging / "app.tgz", arcname="app.tgz")
        for name in ("manifest", "cmd", "config", "wizard", "ICON.PNG", "ICON_256.PNG"):
            p = staging / name
            if p.exists():
                tf.add(p, arcname=name)
    shutil.rmtree(staging)
    os.chmod(fpk_path, 0o644)
    return fpk_path


def main() -> int:
    parser = argparse.ArgumentParser(description="构建 AOOSTAR-X-Community 飞牛 fnOS 插件包")
    parser.add_argument("--version", default=DEFAULT_VERSION)
    parser.add_argument("--out", default=str(ROOT / "dist"))
    parser.add_argument("--appname", default=PRODUCT)
    parser.add_argument("--vendor", default=None)
    args = parser.parse_args()

    fpk = build(args.version, Path(args.out), args.appname,
                Path(args.vendor) if args.vendor else None)
    print(f"fnOS 插件包: {fpk}  ({fpk.stat().st_size} 字节)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
