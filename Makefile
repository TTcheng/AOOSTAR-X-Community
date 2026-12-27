# AOOSTAR-X-Community 工程化构建入口
#
#   make verify       运行实现验证（协议 / 渲染 / 帧 / 路由 / 字体 / 身份与端口）
#   make linux        构建 Linux 通用包（tar.gz）
#   make fnos         构建飞牛 fnOS 插件包（.fpk）
#   make src          打包工程源码
#   make dist         构建三种包
#   make check        校验已产出的包结构
#   make check-render 校验两个包内的离线渲染与工程样张逐字节一致
#   make clean        清理构建中间物

PYTHON  ?= python3
VERSION := $(shell cat VERSION 2>/dev/null || echo 0.1.0)
NAME    := AOOSTAR-X-Community
DIST    := dist

.PHONY: all verify linux fnos src dist check check-render clean vendor

all: verify dist

verify:
	$(PYTHON) src/verify.py

vendor:
	$(PYTHON) tools/make_vendor.py

linux:
	$(PYTHON) tools/build_linux.py --version $(VERSION)

fnos:
	$(PYTHON) tools/build_fpk.py --version $(VERSION)

src:
	$(PYTHON) tools/build_src.py --version $(VERSION)

dist: linux fnos src

check:
	$(PYTHON) tools/check_packages.py

check-render:
	$(PYTHON) tools/check_render.py

clean:
	rm -rf build $(DIST)/*.tar.gz $(DIST)/*.fpk
