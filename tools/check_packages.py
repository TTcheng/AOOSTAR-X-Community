#!/usr/bin/env python3
"""校验已构建的三个包：结构完整、内容齐全、可解包。

用法::

    python3 tools/check_packages.py [--dist dist]

检查项
------
Linux tar.gz：顶层目录、启动脚本（可执行位）、app/ 源码、resources/ 资源、
VERSION、requirements.txt、service 脚本。

fpk：manifest 字段齐全且版本正确、cmd/ 全部钩子、config/privilege、
config/resource、wizard/、ICON、app.tgz 可解包且内含 server/、ui/、
www/、config/，manifest.checksum 与 app.tgz 的 md5 一致。

源码包：README/源码/构建脚本齐全，无 __pycache__、无重复条目、权限正确。
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

#: 产品名（社区版身份：与官方 AOOSTAR-X 区分开）
PRODUCT = "AOOSTAR-X-Community"

#: 社区版默认端口（官方版是 5123）。仅 Linux 通用包 / systemd 使用；
#: 飞牛插件改走统一网关的 Unix Socket，manifest 不声明端口。
SERVICE_PORT = "5124"

#: 签名包（流水线产物）用 ASCII 名，未签名包保持本地的「-飞牛专用.fpk」
SIGNED_SUFFIX = "-x86-fnos.fpk"
UNSIGNED_SUFFIX = "-x86-飞牛专用.fpk"

#: 签名包必须带的三个成员（fnpack 生成）
SIGNATURE_MEMBERS = (
    "META-INF/checksums.json",
    "META-INF/developer.crt",
    "META-INF/signature.json",
)

#: 飞牛统一网关的接入点：ui/config 的 gatewaySocket / gatewayPrefix
GATEWAY_SOCK = f"{PRODUCT}.sock"
GATEWAY_PREFIX = f"/app/{PRODUCT}"

#: 走统一网关的插件必须声明的最低系统版本。低于它应用商店会驳回，
#: 所以这里既校验字段存在、也校验数值够高。
GATEWAY_MIN_OS_VERSION = "1.1.3100"


def _version_tuple(text: str) -> tuple:
    """把 ``1.1.3100`` 这类点分版本转成可比较的元组。

    段数不同的版本（``1.2.0`` vs ``1.1.3100``）按位比较即可；
    非数字段一律当 0，避免畸形值把整轮校验打断。
    """
    parts = []
    for seg in str(text).strip().split("."):
        try:
            parts.append(int(seg))
        except ValueError:
            parts.append(0)
    return tuple(parts)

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


def _members(tf: tarfile.TarFile) -> list:
    return tf.getnames()


def _check_modes(tf: tarfile.TarFile, label: str) -> None:
    """检查包内成员权限：目录要可进入（x 位），文件要可读。"""
    bad_dirs = []
    bad_files = []
    for member in tf.getmembers():
        if member.isdir():
            if not member.mode & 0o111:
                bad_dirs.append(member.name)
        elif not member.mode & 0o444:
            bad_files.append(member.name)
    check(f"{label}：目录成员可进入", not bad_dirs,
          f"不可进入: {bad_dirs[:5]}" if bad_dirs else "")
    check(f"{label}：文件成员可读", not bad_files,
          f"不可读: {bad_files[:5]}" if bad_files else "")


def _check_exec(tf: tarfile.TarFile, label: str, names: list) -> None:
    """检查指定成员是否带可执行位。"""
    bad = []
    for name in names:
        try:
            member = tf.getmember(name)
        except KeyError:
            bad.append(f"{name}(缺失)")
            continue
        if not member.mode & 0o111:
            bad.append(f"{name}({oct(member.mode)})")
    check(f"{label}：脚本带可执行位", not bad, ", ".join(bad[:5]))


def check_src(tar_path: Path, version: str) -> None:
    print(f"\n=== 源码包: {tar_path.name} ===")
    with tarfile.open(tar_path, "r:gz") as tf:
        names = _members(tf)
        root = f"{PRODUCT}-project-{version}"
        check("含 README.md", f"{root}/README.md" in names)
        check("含 src/aoostar/web.py",
              f"{root}/src/aoostar/web.py" in names)
        check("含 tools/build_fpk.py",
              f"{root}/tools/build_fpk.py" in names)
        # 开源发布必备：源码包要能独立看出授权与来源，不能只有代码
        for _doc in ("LICENSE", "THIRD-PARTY-NOTICES.md",
                     "CONTRIBUTING.md", "SECURITY.md", "CODE_OF_CONDUCT.md",
                     "CHANGELOG.md", "VERSION"):
            check(f"含 {_doc}", f"{root}/{_doc}" in names)
        check("含 CI 工作流",
              f"{root}/.github/workflows/ci.yml" in names)
        check("不含 __pycache__", not any("__pycache__" in n for n in names))
        check("不含 .pyc", not any(n.endswith(".pyc") for n in names))
        check("不含 .worktrees（worktree 工作目录）",
              not any("/.worktrees/" in n or n.endswith("/.worktrees") for n in names),
              f"命中: {[n for n in names if '.worktrees' in n][:3]}")
        # 源码包会随 Release 公开：本地临时目录里常带用户配置与运行日志
        # （0.3.0 首次打包就把 .backup-tmp/.aox-config-backup.tgz 打了进去）
        _temp_hits = [n for n in names
                      if any(p in n for p in (
                          "/.pkgtest/", "/.backup-tmp/", "/.ui-shots/",
                          "/.webui-check/", "/.webui-shots/", "/.uitest-cfg/",
                          "/design/shots/", "/design/pages/"))]
        check("不含本地临时目录（.pkgtest / .backup-tmp / .ui-shots ……）",
              not _temp_hits, f"命中: {_temp_hits[:3]}")
        _user_hits = [n for n in names
                      if n.endswith("Monitor3.json") or n.endswith(".log")]
        check("不含用户配置与日志（Monitor3.json / *.log）",
              not _user_hits, f"命中: {_user_hits[:3]}")
        dupes = sorted({n for n in names if names.count(n) > 1})
        check("无重复条目", not dupes, f"重复: {dupes[:5]}" if dupes else "")
        _check_modes(tf, "源码包")
        _check_exec(tf, "源码包", [
            f"{root}/build.sh",
            f"{root}/packaging/linux/create_service.sh",
            f"{root}/packaging/linux/remove_service.sh",
            f"{root}/packaging/fnos/cmd/main",
            f"{root}/packaging/fnos/cmd/install_init",
            f"{root}/packaging/fnos/cmd/install_callback",
            f"{root}/packaging/fnos/cmd/uninstall_init",
            f"{root}/packaging/fnos/cmd/uninstall_callback",
            f"{root}/packaging/fnos/cmd/config_init",
            f"{root}/packaging/fnos/cmd/config_callback",
            f"{root}/packaging/fnos/cmd/upgrade_init",
            f"{root}/packaging/fnos/cmd/upgrade_callback",
        ])


def check_linux(tar_path: Path, version: str) -> None:
    print(f"\n=== Linux 通用包: {tar_path.name} ===")
    with tarfile.open(tar_path, "r:gz") as tf:
        names = _members(tf)
        root = f"{PRODUCT}-linux-{version}"
        check("顶层目录正确", root in names or f"{root}/" in names, root)
        check(f"含启动脚本 {PRODUCT}", f"{root}/{PRODUCT}" in names)
        check("含 app/main.py", f"{root}/app/main.py" in names)
        check("含 aoostar 包源码", f"{root}/app/aoostar/web.py" in names)
        check("含 miniweb 零依赖运行时", f"{root}/app/aoostar/miniweb.py" in names)
        check("含 resources 模板", f"{root}/resources/static/web/login.html" in names)
        # 0.3.0 起界面靠这三样：设计令牌样式表、通用脚本、内联图标雪碧
        check("含界面样式表 aox.css", f"{root}/resources/static/css/aox.css" in names)
        check("含界面脚本 aox.js", f"{root}/resources/static/js/aox.js" in names)
        check("含图标雪碧 icons.svg",
              f"{root}/resources/static/images/icons.svg" in names)
        check("含 resources 主题图", f"{root}/resources/sys_img/default_1_index.jpg" in names)
        check("含 resources 主字体 NotoSansCJK-Bold.ttc",
              f"{root}/resources/fonts/NotoSansCJK-Bold.ttc" in names)
        check("含 resources 兜底字体 DejaVuSans-Bold.ttf",
              f"{root}/resources/fonts/DejaVuSans-Bold.ttf" in names)
        check("含 resources 字体许可文件",
              f"{root}/resources/fonts/LICENSE-NotoSansCJK.txt" in names)
        check("含默认配置模板", f"{root}/resources/Monitor3_linux.json" in names)
        check("含 VERSION", f"{root}/VERSION" in names)
        check("含 requirements.txt", f"{root}/requirements.txt" in names)
        check("含 systemd 安装脚本", f"{root}/create_service.sh" in names)
        check("含 systemd 卸载脚本", f"{root}/remove_service.sh" in names)
        check("含 README.txt", f"{root}/README.txt" in names)

        member = tf.getmember(f"{root}/{PRODUCT}")
        check("启动脚本可执行", bool(member.mode & 0o111), oct(member.mode))
        launcher = tf.extractfile(member).read().decode("utf-8")
        check("启动脚本设置资源目录", "AOOSTAR_RESOURCES" in launcher)
        check("启动脚本设置 PYTHONPATH", "PYTHONPATH" in launcher)

        ver = tf.extractfile(f"{root}/VERSION").read().decode("utf-8").strip()
        check("VERSION 与构建版本一致", ver == version, ver)

        # 有 vendor/ 时，包里必须带上 Pillow（飞牛以 root 运行，看不到用户 site-packages）
        if (ROOT / "vendor").exists():
            check("含 vendor/PIL（离线 Pillow）", f"{root}/vendor/PIL" in names)
            check("含 vendor/pillow.libs", f"{root}/vendor/pillow.libs" in names)


def check_fpk(fpk_path: Path, version: str, appname: str) -> None:
    print(f"\n=== fnOS 插件包: {fpk_path.name} ===")
    signed = fpk_path.name.endswith(SIGNED_SUFFIX)
    print("[INFO] 签名状态: " + ("已签名（上架用）" if signed else
                                 "未签名（仅本地调试；上架会被开发者中心拒绝）"))
    with tarfile.open(fpk_path, "r:gz") as tf:
        if signed:
            _check_signature(tf)
        names = _members(tf)
        check("含 app.tgz", "app.tgz" in names)
        check("含 manifest", "manifest" in names)
        check("含 cmd/main", "cmd/main" in names)
        for hook in ("install_init", "install_callback", "uninstall_init",
                     "uninstall_callback", "config_init", "config_callback",
                     "upgrade_init", "upgrade_callback"):
            check(f"含 cmd/{hook}", f"cmd/{hook}" in names)
        check("含 config/privilege", "config/privilege" in names)
        check("含 config/resource", "config/resource" in names)
        check("含 wizard/install", "wizard/install" in names)
        # fnOS 的 appcenter-cli 遇到「带卸载向导」的应用会拒绝 CLI 卸载
        # （只提示去 Web UI 点），所以包里不能带 wizard/uninstall
        check("不含 wizard/uninstall（保证 appcenter-cli 可卸载）",
              "wizard/uninstall" not in names,
              "命中" if "wizard/uninstall" in names else "")
        check("含 ICON.PNG", "ICON.PNG" in names)
        check("含 ICON_256.PNG", "ICON_256.PNG" in names)

        manifest = tf.extractfile("manifest").read().decode("utf-8")
        fields = {}
        for line in manifest.splitlines():
            if "=" in line:
                key, _, value = line.partition("=")
                fields[key.strip()] = value.strip()
        check("manifest.appname 正确", fields.get("appname") == appname, str(fields.get("appname")))
        check("manifest.version 正确", fields.get("version") == version, str(fields.get("version")))
        # 飞牛插件走统一网关，不监听 TCP 端口：声明 service_port 会让应用中心
        # 去检测一个不存在的端口（参考 Transmission-SeedArk / deen-music-downloader）。
        check("manifest 不声明 service_port（走统一网关）",
              "service_port" not in fields, str(fields.get("service_port")))
        check("manifest 不声明 checkport（走统一网关）",
              "checkport" not in fields, str(fields.get("checkport")))
        check("manifest.install_type=root", fields.get("install_type") == "root",
              str(fields.get("install_type")))
        check("manifest.platform=x86", fields.get("platform") == "x86", str(fields.get("platform")))
        check("manifest.checksum 存在", bool(fields.get("checksum")), str(fields.get("checksum")))
        check("manifest.display_name 含 Community",
              "Community" in (fields.get("display_name") or ""),
              str(fields.get("display_name")))
        # 走统一网关的插件必须声明 os_min_version >= 1.1.3100，缺了会被应用商店
        # 直接驳回（0.3.3 就栽在这里）。只断言「字段存在」不够，还要够高。
        _os_min = (fields.get("os_min_version") or "").strip().strip('"')
        check("manifest 声明 os_min_version（统一网关要求）", bool(_os_min),
              f"os_min_version={_os_min or '缺失'}")
        if _os_min:
            check(f"manifest.os_min_version >= {GATEWAY_MIN_OS_VERSION}",
                  _version_tuple(_os_min) >= _version_tuple(GATEWAY_MIN_OS_VERSION),
                  f"实际 {_os_min}，要求 >= {GATEWAY_MIN_OS_VERSION}")

        privilege = tf.extractfile("config/privilege").read().decode("utf-8")
        check("privilege run-as root", '"run-as": "root"' in privilege, privilege.strip()[:60])
        resource = tf.extractfile("config/resource").read().decode("utf-8")
        check("resource 声明共享目录", PRODUCT in resource, "")

        main = tf.extractfile("cmd/main").read().decode("utf-8")
        # 负载启动脚本写在常量里再拼 ${TRIM_APPDEST}，断言常量本身而不是拼好的字面量。
        check(f"cmd/main 拉起 server/{PRODUCT}",
              'LAUNCHER="server/${APP_NAME}"' in main
              or f"server/{PRODUCT}" in main, "")
        check("cmd/main 使用 TRIM_PKGETC", "TRIM_PKGETC" in main, "")
        check("cmd/main 传入网关 Socket 路径",
              "AOOSTAR_X_GATEWAY_SOCK" in main, "")
        check("cmd/main 传入网关前缀", "AOOSTAR_X_GATEWAY_PREFIX" in main, "")
        check("cmd/main 启动前清理残留 Socket",
              'rm -f "${GATEWAY_SOCK}"' in main, "")
        check("cmd/main 等待 Socket 就绪后再报成功",
              "wait_for_socket" in main, "")
        uninstall_init = tf.extractfile("cmd/uninstall_init").read().decode("utf-8")
        check("cmd/uninstall_init 默认保留配置", "TRIM_UNINSTALL_DELETE" in uninstall_init, "")
        check("cmd/uninstall_init 删除配置用 rm -rf 且带目录判空",
              'rm -rf "$TRIM_PKGETC"' in uninstall_init and '-d "$TRIM_PKGETC"' in uninstall_init, "")
        cmd_main = tf.getmember("cmd/main")
        check("cmd/main 可执行", bool(cmd_main.mode & 0o111), oct(cmd_main.mode))
        for hook in ("install_init", "install_callback", "uninstall_init",
                     "uninstall_callback", "config_init", "config_callback",
                     "upgrade_init", "upgrade_callback"):
            member = tf.getmember(f"cmd/{hook}")
            check(f"cmd/{hook} 可执行", bool(member.mode & 0o111), oct(member.mode))

        app_tgz = tf.extractfile("app.tgz").read()
        md5 = hashlib.md5(app_tgz).hexdigest()
        check("manifest.checksum 与 app.tgz 一致", md5 == fields.get("checksum"),
              f"manifest={fields.get('checksum')} actual={md5}")

        with tarfile.open(fileobj=io.BytesIO(app_tgz), mode="r:gz") as inner:
            inames = inner.getnames()
            check("app.tgz 含 server/", any(n.startswith("server") for n in inames), "")
            check(f"app.tgz 含 server/{PRODUCT}", f"server/{PRODUCT}" in inames)
            check("app.tgz 含 server/app/main.py", "server/app/main.py" in inames)
            check("app.tgz 含 server/resources 模板",
                  "server/resources/static/web/login.html" in inames)
            check("app.tgz 含 server/resources 主字体 NotoSansCJK-Bold.ttc",
                  "server/resources/fonts/NotoSansCJK-Bold.ttc" in inames)
            check("app.tgz 含 server/resources 兜底字体 DejaVuSans-Bold.ttf",
                  "server/resources/fonts/DejaVuSans-Bold.ttf" in inames)
            check("app.tgz 含 ui/", any(n.startswith("ui") for n in inames), "")
            check("app.tgz 含网关接入声明 ui/config", "ui/config" in inames)
            _ui = json.loads(inner.extractfile("ui/config").read().decode("utf-8"))
            _entry = next(iter(_ui[".url"].values()))
            check(f"ui/config gatewaySocket={GATEWAY_SOCK}",
                  _entry.get("gatewaySocket") == GATEWAY_SOCK,
                  str(_entry.get("gatewaySocket")))
            check(f"ui/config gatewayPrefix={GATEWAY_PREFIX}",
                  _entry.get("gatewayPrefix") == GATEWAY_PREFIX,
                  str(_entry.get("gatewayPrefix")))
            check("ui/config 的 url 使用网关前缀",
                  str(_entry.get("url", "")).startswith(GATEWAY_PREFIX),
                  str(_entry.get("url")))
            check("ui/config 不再声明 port（走网关）",
                  "port" not in _entry, str(_entry.get("port")))
            check("app.tgz 含 www/", any(n.startswith("www") for n in inames), "")
            check("app.tgz 含 config/", any(n.startswith("config") for n in inames), "")
            launcher = inner.extractfile(f"server/{PRODUCT}").read().decode("utf-8")
            check("负载启动脚本设置资源目录", "AOOSTAR_RESOURCES" in launcher)
            launcher_member = inner.getmember(f"server/{PRODUCT}")
            check("负载启动脚本可执行", bool(launcher_member.mode & 0o111),
                  oct(launcher_member.mode))
            if (ROOT / "vendor").exists():
                check("app.tgz 含 vendor/PIL（离线 Pillow）",
                      "server/vendor/PIL" in inames)
                check("app.tgz 含 vendor/pillow.libs",
                      "server/vendor/pillow.libs" in inames)
            _check_modes(inner, "app.tgz")
        _check_modes(tf, "fpk")


def _check_signature(tf: tarfile.TarFile) -> None:
    """校验签名包的 META-INF：成员齐全、checksums 与实体一致、证书指纹自洽。

    只断言「离线能证明的部分」：数量、哈希、证书与 signature.json 是否同一张。
    密码学验签由 fnOS 安装器完成——这里的目标是让「包被动过 / 证书贴错」
    这类上架前最常见的事故在本机就暴露。
    """
    import base64
    import hashlib
    import json as _json

    names = set(tf.getnames())
    for member in SIGNATURE_MEMBERS:
        check(f"签名包含 {member}", member in names)

    try:
        checksums = _json.loads(tf.extractfile("META-INF/checksums.json").read().decode("utf-8"))
        signature = _json.loads(tf.extractfile("META-INF/signature.json").read().decode("utf-8"))
        crt_pem = tf.extractfile("META-INF/developer.crt").read()
    except Exception as exc:  # noqa: BLE001
        check(f"签名包 META-INF 可解析: {exc}", False)
        return

    check("signature.json 版本为 1", signature.get("version") == 1, str(signature.get("version")))
    check("signature.json 算法为 RSA-SHA256",
          signature.get("algorithm") == "RSA-SHA256", str(signature.get("algorithm")))

    bad = []
    for item in checksums.get("files") or []:
        member = item.get("path", "")
        if member not in names:
            bad.append(f"{member}(缺失)")
            continue
        if hashlib.sha256(tf.extractfile(member).read()).hexdigest() != item.get("sha256"):
            bad.append(member)
    check(f"checksums.json 覆盖 {len(checksums.get('files') or [])} 个文件且哈希一致",
          not bad, ", ".join(bad[:5]))

    body = b"".join(line for line in crt_pem.splitlines() if not line.startswith(b"-----"))
    fingerprint = hashlib.sha256(base64.b64decode(body)).hexdigest()
    check("signature.json 绑定的证书即包内 developer.crt",
          fingerprint == signature.get("certificate_sha256"),
          str(signature.get("certificate_sha256", ""))[:16] + "…")
    check("签名为 RSA-2048（256 字节）",
          len(base64.b64decode(signature.get("signature", ""))) == 256)


def _default_version() -> str:
    """从 VERSION 文件读取版本号；文件缺失时回退到 0.1.0。"""
    version_file = ROOT / "VERSION"
    if version_file.exists():
        return version_file.read_text(encoding="utf-8").strip()
    return "0.1.0"


def main() -> int:
    parser = argparse.ArgumentParser(description="校验 AOOSTAR-X-Community 构建产物")
    parser.add_argument("--dist", default=str(ROOT / "dist"))
    parser.add_argument("--version", default=_default_version())
    parser.add_argument("--appname", default=PRODUCT)
    args = parser.parse_args()

    dist = Path(args.dist)
    linux = dist / f"{PRODUCT}-linux-{args.version}.tar.gz"
    # 上架用签名包优先；没有就退回未签名包（会打印警告）
    fpk = dist / f"{args.appname}-{args.version}{SIGNED_SUFFIX}"
    if not fpk.exists():
        fpk = dist / f"{args.appname}-{args.version}{UNSIGNED_SUFFIX}"
    src = dist / f"{PRODUCT}-project-{args.version}-src.tar.gz"

    print("=" * 70)
    print("AOOSTAR-X-Community 产物结构校验")
    print("=" * 70)
    if not linux.exists():
        check(f"Linux 包存在: {linux}", False)
    else:
        check_linux(linux, args.version)
    if not fpk.exists():
        check(f"fpk 存在: {fpk}", False)
    else:
        check_fpk(fpk, args.version, args.appname)
    if not src.exists():
        check(f"源码包存在: {src}", False)
    else:
        check_src(src, args.version)

    print("=" * 70)
    if FAILS:
        print(f"校验失败 {len(FAILS)} 项: {FAILS}")
        return 1
    print(f"全部通过（{PASSES} 项）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
