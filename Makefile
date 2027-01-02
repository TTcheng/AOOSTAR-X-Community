# AOOSTAR-X-Community 工程化构建入口
#
#   make verify       运行实现验证（协议 / 渲染 / 帧 / 路由 / 字体 / 身份与端口）
#   make linux        构建 Linux 通用包（tar.gz）
#   make fnos         构建飞牛 fnOS 插件包（.fpk，未签名，本地调试用）
#   make fnos-signed  用 fnpack + 开发者证书构建已签名插件包（上架用）
#   make src          打包工程源码
#   make dist         构建三种包（含签名包；没有证书时自动退回未签名包）
#   make check        校验已产出的包结构（签名包会额外校验 META-INF）
#   make check-render 校验两个包内的离线渲染与工程样张逐字节一致
#   make clean        清理构建中间物

PYTHON  ?= python3
VERSION := $(shell cat VERSION 2>/dev/null || echo 0.1.0)
NAME    := AOOSTAR-X-Community
DIST    := dist

.PHONY: all verify linux fnos fnos-signed fnos-auto src dist check check-render clean vendor

all: verify dist

verify:
	$(PYTHON) src/verify.py

vendor:
	$(PYTHON) tools/make_vendor.py

linux:
	$(PYTHON) tools/build_linux.py --version $(VERSION)

fnos:
	$(PYTHON) tools/build_fpk.py --nosign --version $(VERSION)

# 签名包：需要 fnpack + 开发者证书（--key/--crt、FNOS_DEV_KEY/FNOS_DEV_CRT，
# 或事先 fnpack cert import）。没有证书时这个目标会直接失败，不会悄悄出未签名包。
fnos-signed:
	$(PYTHON) tools/build_fpk.py --signed --version $(VERSION)

# dist 用这个：有证书就签名，没证书退回未签名包并打印警告（CI 里靠 secret 判断）
fnos-auto:
	@if [ -n "$$FNOS_DEV_KEY" ] || fnpack cert status 2>/dev/null | grep -q "is ready"; then \
		$(MAKE) fnos-signed; \
	else \
		echo "::warning::没有开发者证书，产出未签名 fpk（仅供本地调试，不能上架）"; \
		$(MAKE) fnos; \
	fi

src:
	$(PYTHON) tools/build_src.py --version $(VERSION)

dist: linux fnos-auto src

check:
	$(PYTHON) tools/check_packages.py

check-render:
	$(PYTHON) tools/check_render.py

clean:
	rm -rf build $(DIST)/*.tar.gz $(DIST)/*.fpk
