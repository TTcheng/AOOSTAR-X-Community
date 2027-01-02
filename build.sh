#!/bin/sh
# AOOSTAR-X-Community 工程化构建入口（一条命令产出三种包）
#
#   ./build.sh              构建 Linux 通用包 + 飞牛 fnOS .fpk
#   ./build.sh linux        只构建 Linux 通用包
#   ./build.sh fnos         只构建飞牛 .fpk（未签名；上架用 make fnos-signed）
#   ./build.sh verify       只跑实现验证
#   ./build.sh check        只校验已产出的包结构
#   ./build.sh all          验证 + 构建 + 校验
#
# 环境变量：
#   VERSION   覆盖版本号（默认读 VERSION 文件）
#   VENDOR    可选：把该目录里的第三方依赖一起打进包
set -e

HERE=$(cd "$(dirname "$0")" && pwd)
cd "$HERE"

PYTHON="${PYTHON:-python3}"
VERSION="${VERSION:-$(cat VERSION 2>/dev/null || echo 0.1.0)}"
TARGET="${1:-dist}"

run_build() {
    echo "==> 构建 $1"
    if [ -n "$VENDOR" ]; then
        "$PYTHON" "$2" --version "$VERSION" --out dist --vendor "$VENDOR"
    else
        "$PYTHON" "$2" --version "$VERSION" --out dist
    fi
}

case "$TARGET" in
    linux)
        run_build "Linux 通用包" tools/build_linux.py
        ;;
    fnos)
        run_build "飞牛 fnOS 插件包" tools/build_fpk.py
        ;;
    src)
        "$PYTHON" tools/build_src.py --version "$VERSION"
        ;;
    verify)
        "$PYTHON" src/verify.py
        ;;
    check)
        "$PYTHON" tools/check_packages.py --version "$VERSION"
        ;;
    all)
        "$PYTHON" src/verify.py
        run_build "Linux 通用包" tools/build_linux.py
        run_build "飞牛 fnOS 插件包" tools/build_fpk.py
        "$PYTHON" tools/check_packages.py --version "$VERSION"
        ;;
    dist|*)
        run_build "Linux 通用包" tools/build_linux.py
        run_build "飞牛 fnOS 插件包" tools/build_fpk.py
        ;;
esac

echo
echo "产物目录: $HERE/dist"
ls -lh dist 2>/dev/null || true
