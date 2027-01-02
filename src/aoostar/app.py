"""副屏服务主循环：单实例 → 后台 Web → 采集/渲染/推帧 → 轮换与断线重连。"""

from __future__ import annotations

import logging
import os
import signal
import threading
import time
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import protocol, runtime
from .config import (
    DEFAULT_WEB_PORT,
    LOG_DIR_NAME,
    SingleInstanceLock,
    append_vendor_path,
    ensure_config,
    get_config_path,
    load_config,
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
        self._screen_state: Optional[bool] = None
        self.logger = logging.getLogger("aoostar")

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
            if not protocol.handshake(self.ser, probe=cmd):
                self.disconnect()
                runtime.set_connected(False, "握手无响应")
                return False
            if not protocol.send_data(self.ser, cmd, retries=2):
                self.disconnect()
                runtime.set_connected(False, "开屏命令发送失败")
                return False
            # 重连后设备上的画面未知，作废增量基准，下一帧必须全量
            self._prev_blocks = None
            self._screen_state = not bool(off_display)
            runtime.update(serial=True, screen_on=self._screen_state, last_error="")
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
        self._prev_blocks = None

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
                continue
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
        """配置里的亮灭状态变了就补发命令。"""
        if self.ser is None:
            return
        want_on = not bool((self.config.get("setup") or {}).get("offDisplay"))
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

    def run(self, interval: float = 1.0) -> None:
        self._running = True
        while self._running:
            if self.ser is None and not self.connect():
                time.sleep(2)
                continue
            try:
                self.config = load_config()
                # 复用采集器实例，保留网速差分基线与磁盘温度缓存
                self.collector.update_config(self.config)
                self.sync_screen_power()
                self.push_frame()
            except Exception:
                self.logger.exception("推帧异常")
                self.disconnect()
            time.sleep(interval)


def main() -> None:
    append_vendor_path()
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

    logger.info("副屏服务启动, PID=%s", os.getpid())

    if os.environ.get("AOOSTAR_DISABLE_SERIAL") == "1":
        logger.info("AOOSTAR_DISABLE_SERIAL=1：仅启动后台，不连接副屏")
        service._running = True
        try:
            while service._running:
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
