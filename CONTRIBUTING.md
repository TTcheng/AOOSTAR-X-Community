# 贡献指南

感谢你愿意参与 AOOSTAR-X-Community。这是一个**非官方**的社区重建项目，
与天钡官方没有隶属关系，请不要把它当成官方支持渠道。

## 这个项目在做什么

从官方 AOOSTAR-X 1.3.6 安装包做**只读**逆向，还原副屏的串口协议、画面布局、
后台路由与三语文案，再用可维护的模块化 Python 代码等价重写一遍。

因此本项目有两条硬规矩：

1. **不修改、不重新分发官方二进制**。官方程序只作只读参考。
   不要提交从官方包解出来的可执行文件、`.pyz`、`.pyc` 或反编译产物。
2. **行为兼容优先**。改动画面布局、协议字节、路由或文案时，
   `make verify` 里对应的断言必须继续通过；确实要变更兼容性，
   请在 PR 里说明旧固件会怎样。

## 开发环境

只需 Python 3.9+；Pillow 是渲染的必需依赖，其余都可选：

```bash
git clone <你的 fork>
cd AOOSTAR-X-Community

python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt        # Pillow 必需，Flask/psutil/pyserial 可选

make verify                            # 实现断言，秒级完成，不需要硬件
```

没有副屏也能开发：`AOOSTAR_DISABLE_SERIAL=1` 只起后台不连串口，
`python3 src/main.py --render /tmp/panel.png` 直接把画面渲染成 PNG。

```bash
AOOSTAR_DISABLE_SERIAL=1 AOOSTAR_WEB_PORT=15124 python3 src/main.py
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:15124/   # 200
```

## 提交前必须跑

```bash
make verify            # 必跑：任何改动都不能让断言变红
make dist && make check   # 动了 resources/、packaging/ 或构建脚本时必跑
make check-render      # 动了渲染或字体时必跑
```

> `make check` 会校验三个包，所以要先 `make dist`；
> 只跑过 `./build.sh`（只出两个包）时它会以「源码包不存在」失败。

CI 也会跑这三条，红了的 PR 不会被合并。

## 代码风格

* Python 3.9 兼容（用 `from __future__ import annotations`，别用 3.10+ 的语法）。
* 不新增硬依赖。新增第三方库前先想清楚：**没有它能不能用标准库兜底**？
  现有模块都遵循这个约定（`miniweb` 兜底 Flask、`serialio` 兜底 pyserial）。
* 面向用户的文案走 `aoostar/i18n.py`，**三种语言一起加**（中文 / English / 日本語）。
* 提交信息用 `type: 一句话` 的形式，type 取 `feat` / `fix` / `docs` / `refactor` /
  `test` / `build` / `chore` / `evidence`，正文说清楚**为什么**改。

## 提交 PR

1. 从 `main` 切分支，一个 PR 只做一件事；
2. 在 PR 描述里写：改了什么、为什么、怎么验证的（贴 `make verify` 的输出）；
3. 涉及画面的改动请附一张渲染样张（`python3 src/main.py --render`）；
4. 新增/修改的字幕、图标等素材，**确认你有权分发**，并在
   [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md) 里补一行来源与许可。

## 报 Bug

请用 issue 模板，附上：

* 版本号（`cat VERSION`）与部署方式（Linux 包 / systemd / 飞牛插件）；
* 机器型号（WTR MAX / GEM12）与系统版本；
* 日志 `tail -50 <CONFIG_PATH>/aoostar-x-community-logs/app.log`；
* 如果是画面问题，请附 `--render` 出来的 PNG。

**安全问题请走 [SECURITY.md](SECURITY.md)，不要开公开 issue。**

## 许可

你对本仓库代码的贡献按 [MIT](LICENSE) 授权；你提交的第三方素材仍归原作者，
请在 PR 里写明来源与许可。
