"""副屏服务主循环（等价还原自官方 AOOSTAR-X.py 的 main()）。

流程
    1. 单实例互斥（PID 锁文件）。
    2. 后台线程起 Flask 管理服务（默认端口 5124）。
    3. 采集系统指标 → 渲染 960×376 面板 → 转 RGB565 → 分块加帧头写串口。
    4. 按 setup.switchTime 轮换面板，按 setup.diskUpdate 轮询硬盘温度。
    5. 断线自动重连；串口写失败即置空端口重新枚举。

未实现（原程序在 Windows 上依赖、Linux 上不可用的部分）：
    * 托盘图标（pystray / win32api）与电源事件监听（Windows 专有）。
    * PawnIO / LibreHardwareMonitorLib / RyzenAdj 深度调参（Windows 与 root 场景）。
"""

from __future__ import annotations

import logging
import os
import signal
import threading
import time
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import protocol
from . import runtime
from .config import (
    DEFAULT_WEB_PORT,
    LOG_DIR_NAME,
    SingleInstanceLock,
    append_vendor_path,
    ensure_config,
    get_config_path,
    load_config,
    resource_path,
)
from .render import active_panels, render_panel
from .sensors import SensorCollector


def setup_logging(log_dir: Path) -> logging.Logger:
    log_dir.mkdir(parents=True, exist_ok=True)
    handler = TimedRotatingFileHandler(
        log_dir / "app.log", when="midnight", interval=1,
        backupCount=7, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s - %(levelname)s - %(message)s"))
    logger = logging.getLogger("aoostar")
    logger.setLevel(logging.INFO)
    logger.addHandler(handler)
    return logger


class DisplayService:
    """副屏服务：串口 + 采集 + 渲染 + 推帧。"""

    def __init__(self, config: Dict[str, Any] | None = None) -> None:
        self.config = config if config is not None else load_config()
        self.collector = SensorCollector(self.config)
        self.ser = None
        self._prev_blocks: Optional[List[bytes]] = None
        self._panel_index = 0
        self._panel_switch_at = 0.0
        self._running = False
        #: 上一次下发给副屏的亮灭状态（None = 还没下发过）。
        #: 设置页改了「副屏点亮」不会立刻生效——主循环发现这个值与配置不一致时
        #: 才补发 DISPLAY_ON / DISPLAY_OFF，否则用户改了开关屏幕毫无反应。
        self._screen_state: Optional[bool] = None
        self.logger = logging.getLogger("aoostar")

    # ------------------------------------------------------------ 串口

    def connect(self) -> bool:
        """按 VID/PID 打开串口并握手。"""
        try:
            port = protocol.find_serial_port()
            if not port:
                self.logger.warning("找不到副屏设备")
                runtime.set_connected(False, "找不到副屏设备")
                return False
            off_display = (self.config.get("setup") or {}).get("offDisplay")
            cmd = protocol.DISPLAY_OFF if off_display else protocol.DISPLAY_ON
            self.ser = protocol.open_serial(port)
            # 设备只在收到主机数据后才回 'A'（见 protocol.handshake 的说明），
            # 所以把「马上要下发的开/关屏命令」同时当作握手探测帧。
            if not protocol.handshake(self.ser, probe=cmd):
                self.disconnect()
                runtime.set_connected(False, "握手无响应")
                return False
            if not protocol.send_data(self.ser, cmd, retries=2):
                self.disconnect()
                runtime.set_connected(False, "开屏命令发送失败")
                return False
            # 刚建立的串口上，设备显存里的内容是未知的（可能是上一次断开前的
            # 旧画面，也可能是掉电后的空白）。必须把增量刷新基准丢掉，让重连后
            # 的第一帧按「全量」推送。否则 _prev_blocks 里还留着断开前那一帧，
            # 逐块比较会认为「什么都没变」，一帧下来一个数据块都不发，设备只收到
            # 光秃秃的首尾帧头 —— 表现为服务一切正常（serial=true、帧计数在涨、
            # 握手拿到 'A'），副屏却永久黑屏。
            self._prev_blocks = None
            self._screen_state = not bool(off_display)
            runtime.update(serial=self.ser is not None,
                           screen_on=self._screen_state, last_error="")
            return True
        except Exception as exc:
            self.logger.warning("连接副屏失败: %s", exc)
            self.disconnect()
            runtime.set_connected(False, str(exc))
            return False

    def disconnect(self) -> None:
        if self.ser is not None:
            try:
                self.ser.close()
            except Exception:
                pass
            self.ser = None
        # 断开即作废增量基准（理由见 connect 里的说明）。放在 disconnect 里
        # 再兜一层：push_frame 的写失败路径会直接调 disconnect，之后主循环
        # 重新 connect，两条路径都要保证下一帧是全量。
        self._prev_blocks = None

    # ------------------------------------------------------------ 推帧

    def _current_panel(self) -> Dict[str, Any]:
        panels = active_panels(self.config)
        if not panels:
            runtime.set_panel(0, 0, "", 0.0, 0.0)
            return {"img": "", "sensor": []}
        now = time.time()
        try:
            switch = float((self.config.get("setup") or {}).get("switchTime") or 30)
        except (TypeError, ValueError):
            switch = 30.0
        if switch <= 0:
            switch = 30.0
        if now >= self._panel_switch_at:
            # 首次选面板直接显示 panels[0]（_panel_switch_at 初值 0 只表示
            # 「还没开始计时」，不能当作「该翻页了」）
            if self._panel_switch_at > 0.0:
                self._panel_index = (self._panel_index + 1) % len(panels)
            self._panel_switch_at = now + switch
        index = self._panel_index % len(panels)
        panel = panels[index]
        runtime.set_panel(
            index, len(panels),
            str(panel.get("name") or panel.get("id") or ("面板 %d" % (index + 1))),
            self._panel_switch_at, switch)
        return panel

    def push_frame(self) -> bool:
        """采集 → 渲染 → 分块发送。返回是否成功。"""
        if self.ser is None:
            return False
        values = self.collector.collect()
        image = render_panel(self._current_panel(), values)

        payload = protocol.image_to_rgb565(image.convert("RGB"))
        if len(payload) != protocol.FRAME_PAYLOAD_BYTES:
            self.logger.warning("负载长度异常: %d != %d",
                                len(payload), protocol.FRAME_PAYLOAD_BYTES)
            return False

        if not protocol.send_data(self.ser, protocol.FRAME_START, retries=5):
            self.disconnect()
            return False

        blocks = list(protocol.iter_blocks(payload))
        for idx, block in enumerate(blocks):
            if self._prev_blocks is not None and idx < len(self._prev_blocks) \
                    and self._prev_blocks[idx] == block:
                continue          # 未变化，跳过（增量刷新）
            if not protocol.send_data(self.ser, protocol.data_block(idx, block), retries=3):
                self.disconnect()
                return False

        if not protocol.send_data(self.ser, protocol.FRAME_END, retries=3):
            self.disconnect()
            return False

        self._prev_blocks = blocks
        runtime.count_frame()
        return True

    def sync_screen_power(self) -> None:
        """配置里的亮灭状态变了就补发命令（设置页改开关后立刻可见）。"""
        if self.ser is None:
            return
        off_display = bool((self.config.get("setup") or {}).get("offDisplay"))
        want_on = not off_display
        if self._screen_state is None:
            self._screen_state = want_on
            runtime.update(screen_on=want_on)
            return
        if want_on == self._screen_state:
            return
        cmd = protocol.DISPLAY_ON if want_on else protocol.DISPLAY_OFF
        if protocol.send_data(self.ser, cmd, retries=2):
            self._screen_state = want_on
            runtime.update(screen_on=want_on)
            self.logger.info("副屏%s", "点亮" if want_on else "熄灭")
        else:
            self.logger.warning("下发亮灭命令失败，下一轮重试")

    # ------------------------------------------------------------ 主循环

    def run(self, interval: float = 1.0) -> None:
        self._running = True
        while self._running:
            if self.ser is None and not self.connect():
                time.sleep(2)
                continue
            try:
                self.config = load_config()
                # 更新配置但保留采集器实例：网速差分基线、磁盘温度缓存都在
                # 实例里，重建它们会让速率恒为 0、diskUpdate 缓存失效
                self.collector.update_config(self.config)
                self.sync_screen_power()
                self.push_frame()
            except Exception:
                self.logger.exception("推帧异常")
                self.disconnect()
            time.sleep(interval)


def main() -> None:
    append_vendor_path()          # 随包依赖兜底（不覆盖系统已装的同名包）
    ensure_config()
    logger = setup_logging(get_config_path().parent / LOG_DIR_NAME)

    lock = SingleInstanceLock()
    if not lock.acquire():
        logger.warning("程序已在运行，禁止重复启动！")
        return

    service = DisplayService()

    def _stop(signum, frame):
        service._running = False
        service.disconnect()

    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            signal.signal(sig, _stop)
        except Exception:
            pass

    web_thread = threading.Thread(
        target=_run_web, name="aoostar-web", daemon=True)
    web_thread.start()

    logger.info("副屏服务启动, PID=%s", __import__("os").getpid())

    # 仅后台模式：不连接副屏串口（离线自检 / 只想开后台时用）
    if os.environ.get("AOOSTAR_DISABLE_SERIAL") == "1":
        logger.info("AOOSTAR_DISABLE_SERIAL=1：仅启动后台，不连接副屏")
        service._running = True      # DisplayService.run() 不会被调用，这里自己置位
        try:
            while service._running:      # 收到 SIGTERM/SIGINT 后由 _stop 置 False
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
        finally:
            lock.release()
            logger.info("副屏服务退出（仅后台模式）")
        return

    try:
        service.run()
    finally:
        lock.release()
        logger.info("副屏服务退出")


def _run_web() -> None:
    from .web import run_web_server

    # 飞牛插件：走统一网关的 Unix Socket，由网关按 /app/AOOSTAR-X-Community
    # 转发并校验 NAS 登录态，不再占用 TCP 端口。
    # Linux 包 / systemd / 手动试跑：仍监听 5124（可用 AOOSTAR_WEB_PORT 覆盖，
    # 离线自检时用来避开已占用端口，或显式改回官方版的 5123）。
    sock = os.environ.get("AOOSTAR_X_GATEWAY_SOCK") or ""
    prefix = os.environ.get("AOOSTAR_X_GATEWAY_PREFIX") or ""
    if sock:
        run_web_server(unix_socket=sock, script_name=prefix)
        return
    port = int(os.environ.get("AOOSTAR_WEB_PORT", str(DEFAULT_WEB_PORT)))
    try:
        run_web_server(port=port)
    except Exception:
        logging.getLogger("aoostar").exception("Web 服务异常")


if __name__ == "__main__":
    main()
