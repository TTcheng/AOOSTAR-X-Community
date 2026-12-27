#!/usr/bin/env python3
"""AOOSTAR-X-Community 副屏服务入口。

用法::

    python3 main.py                    启动副屏服务（串口 + 后台 5124）
    python3 main.py --version          打印版本号
    python3 main.py --render out.png   离线渲染一张样张（不接副屏）
    CONFIG_PATH=/some/dir python3 main.py

环境变量::

    CONFIG_PATH       配置目录（Monitor3.json 所在位置）
    AOOSTAR_RESOURCES 资源目录（模板 / 主题图 / 字体）
    AOOSTAR_WEB_PORT  后台端口（默认 5124；改成 5123 可与官方版并存）
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from aoostar import __version__  # noqa: E402
from aoostar.app import main  # noqa: E402


def _render_sample(out_path: str) -> int:
    """离线渲染样张：不连串口，只验证资源/字体/绘图链路。

    样张使用**固定时刻**，保证同一份代码每次渲染出来的 PNG 完全一致
    （可以拿来和包内渲染逐字节比对）。
    """
    from aoostar.config import append_vendor_path, load_config
    from aoostar.render import active_panels, render_panel, set_fixed_now
    from aoostar.sample import SAMPLE_NOW, sample_values

    append_vendor_path()
    set_fixed_now(SAMPLE_NOW)
    cfg = load_config()
    panels = active_panels(cfg)
    if not panels:
        print("没有可用面板", file=sys.stderr)
        return 2
    image = render_panel(panels[0], sample_values())
    image.save(out_path)
    print(f"样张已输出: {out_path}  {image.size[0]}x{image.size[1]}")
    return 0


if __name__ == "__main__":
    argv = sys.argv[1:]
    if "--version" in argv or "-V" in argv:
        print(f"AOOSTAR-X-Community {__version__}")
        sys.exit(0)
    if "--render" in argv:
        idx = argv.index("--render")
        target = argv[idx + 1] if len(argv) > idx + 1 else "aoostar-community-sample.png"
        sys.exit(_render_sample(target))
    main()
