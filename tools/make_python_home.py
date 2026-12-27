#!/usr/bin/env python3
"""从 PyInstaller 解包目录构建一个可直接运行的 CPython 3.13 运行时。

用法
    python3 make_python_home.py <carchive 目录> <目标 home 目录>

产物布局（与 CPython 的 PYTHONHOME 约定一致）：

    <home>/lib/libpython3.13.so.1.0
    <home>/lib/python3.13/            ← base_library.zip 解出的标准库
    <home>/lib/python3.13/lib-dynload/ ← C 扩展模块
    <home>/lib/python3.13/struct.pyc   ← struct 包装模块
    <home>/lib/python3.13/site-packages/ ← PYZ 里的 1511 个模块 + 第三方包数据

构建完成后即可用 tools/py313run.c 启动这个解释器。
"""
import os
import shutil
import struct
import sys
import zipfile

PYC_MAGIC = bytes.fromhex("f30d0d0a")  # CPython 3.13
PYC_HEADER = PYC_MAGIC + struct.pack("<III", 0, 0, 0)

#: 打包里与运行时无关的大目录
SKIP_DIRS = {"fonts", "sys_img", "static", "intel", "bin"}

#: 第三方包数据文件（.pyd / .so / cacert.pem / dist-info 元数据）所在目录
PACKAGE_DIRS = [
    "certifi", "charset_normalizer", "PIL", "pillow.libs", "numpy", "numpy.libs",
    "numba", "llvmlite", "psutil", "flask", "werkzeug", "click", "itsdangerous",
    "blinker", "jinja2", "markupsafe", "setuptools", "orjson", "fontTools",
]


def build_site_packages(carchive: str, site: str) -> int:
    """把 PYZ 里的模块写成可导入的 .pyc，并补齐第三方包的数据文件。"""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from pyz_to_pyc import main as pyz_main  # 复用同一份 PYZ 解析逻辑

    os.makedirs(site, exist_ok=True)
    pyz_main(os.path.join(carchive, "PYZ.pyz"), site)

    copied = 0
    for name in sorted(os.listdir(carchive)):
        src = os.path.join(carchive, name)
        if not os.path.isdir(src):
            continue
        if name in SKIP_DIRS:
            continue
        if name not in PACKAGE_DIRS and not name.endswith(".dist-info"):
            continue
        dst = os.path.join(site, name)
        os.makedirs(dst, exist_ok=True)
        for root, _dirs, files in os.walk(src):
            rel = os.path.relpath(root, src)
            target_dir = dst if rel == "." else os.path.join(dst, rel)
            os.makedirs(target_dir, exist_ok=True)
            for fn in files:
                if fn.endswith(".pyc"):
                    continue  # .pyc 由 PYZ 提供
                shutil.copyfile(os.path.join(root, fn), os.path.join(target_dir, fn))
                copied += 1
    return copied


def main(carchive: str, home: str) -> None:
    lib = os.path.join(home, "lib")
    std = os.path.join(lib, "python3.13")
    site = os.path.join(std, "site-packages")
    os.makedirs(std, exist_ok=True)

    # 1) CPython 共享库
    shutil.copyfile(os.path.join(carchive, "libpython3.13.so.1.0"),
                    os.path.join(lib, "libpython3.13.so.1.0"))

    # 2) 标准库（纯 Python 部分）
    with zipfile.ZipFile(os.path.join(carchive, "base_library.zip")) as zf:
        zf.extractall(std)

    # 3) C 扩展模块
    dyn = os.path.join(std, "lib-dynload")
    os.makedirs(dyn, exist_ok=True)
    src_dyn = os.path.join(carchive, "lib-dynload")
    for fn in sorted(os.listdir(src_dyn)):
        shutil.copyfile(os.path.join(src_dyn, fn), os.path.join(dyn, fn))

    # 4) struct：标准库的 struct.py 包装模块被打包在 CArchive 的 'm' 条目里
    struct_blob = open(os.path.join(carchive, "struct"), "rb").read()
    with open(os.path.join(std, "struct.pyc"), "wb") as fh:
        fh.write(PYC_HEADER + struct_blob)

    # 5) PYZ 模块 + 第三方包数据
    n = build_site_packages(carchive, site)
    print("home:", home)
    print("site-packages 数据文件:", n)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    main(sys.argv[1], sys.argv[2])
