"""副屏后台管理 Web 服务（等价还原自官方 AOOSTAR-X.py 的 Flask 部分）。

路由表（由原程序运行时的 app.url_map 精确取出，共 12 条）：

    GET  /                      → 登录页
    POST /                      → 提交登录
    GET  /config                → 配置页
    POST /config                → 保存配置
    GET  /logout                → 注销
    POST /change_password       → 修改密码
    POST /save_custom_panels    → 保存自定义面板
    GET  /custom_panel          → 自定义面板编辑器
    GET  /export_panel/<id>     → 导出面板（zip）
    POST /import_panel          → 导入面板（zip）
    GET  /img/<filename>        → 面板背景图
    GET  /fonts/<filename>      → 字体文件
    GET  /icon.ico              → 图标

默认账号 admin / 123456，服务端口 5124（社区版默认；官方版是 5123）。
界面文案由 aoostar.i18n 提供的原程序同款三语文案表驱动。

**Web 后端**：优先使用 Flask（与原程序完全一致）；没有 Flask 时自动改用
内置的零依赖运行时 ``aoostar.miniweb``（Flask/Jinja2 的最小子集实现，
只用标准库）。两者共用同一份视图与模板，行为一致。
"""

from __future__ import annotations

import io
import json
import os
import secrets
import time
import urllib.parse
import zipfile
from typing import Any, Dict, List

try:  # 优先使用 Flask（与原程序完全一致）
    from flask import (
        Flask,
        Response,
        flash,
        jsonify,
        redirect,
        render_template,
        request,
        send_file,
        send_from_directory,
        session,
    )
    WEB_BACKEND = "flask"
except ImportError:  # 没有 Flask 时落到内置的零依赖运行时（stdlib only）
    from .miniweb import (
        Flask,
        Response,
        flash,
        jsonify,
        redirect,
        render_template,
        request,
        send_file,
        send_from_directory,
        session,
    )
    WEB_BACKEND = "miniweb"

from .config import (
    DEFAULT_WEB_PORT,
    load_config,
    load_custom_panels,
    resource_path,
    save_config,
    save_custom_panels,
)
from .i18n import LANGUAGES, get_translations

DEFAULT_USER = "admin"
DEFAULT_PASSWORD = "123456"
AUTO_LOGOUT_SECONDS = 30 * 60
MAX_FAILED_ATTEMPTS = 5
LOCK_SECONDS = 300

#: 可选主题 / 电源模式的中文名（与原程序 theme_options / mode_options 对应）
THEME_NAMES = ["默认主题", "赛博朋克", "星际穿越", "卡通像素"]
MODE_NAMES = ["平衡模式", "性能模式", "节能模式", "30W", "20W", "10W"]


def create_app(config: Dict[str, Any] | None = None) -> Flask:
    app = Flask(__name__,
                template_folder=str(resource_path("static", "web")),
                static_folder=str(resource_path("static")))
    app.secret_key = os.environ.get("AOOSTAR_SECRET_KEY") or secrets.token_hex(16)

    state: Dict[str, Any] = {
        "failed_attempts": 0,
        "locked_until": 0.0,
        "last_activity": time.time(),
    }

    def _cfg() -> Dict[str, Any]:
        return config if config is not None else load_config()

    def _credentials() -> Dict[str, str]:
        creds = (_cfg().get("credentials") or {})
        return {
            "username": creds.get("username") or DEFAULT_USER,
            "password": creds.get("password") or DEFAULT_PASSWORD,
        }

    def verify_credentials(username: str, password: str) -> bool:
        creds = _credentials()
        return (secrets.compare_digest(username or "", creds["username"])
                and secrets.compare_digest(password or "", creds["password"]))

    def _lang() -> int:
        try:
            return int((_cfg().get("setup") or {}).get("language", 0))
        except (TypeError, ValueError):
            return 0

    # ---------------------------------------------------------- 会话守卫

    @app.before_request
    def _guard():
        if request.path == "/":
            return None
        # 静态资源（CSS / JS / 图标）不要求登录
        if request.path.startswith("/static/"):
            return None
        if not session.get("logged_in"):
            return redirect("/")
        if time.time() - state["last_activity"] > AUTO_LOGOUT_SECONDS:
            session.clear()
            return redirect("/")
        state["last_activity"] = time.time()
        return None

    @app.after_request
    def _refresh_activity(resp: Response):
        if session.get("logged_in"):
            state["last_activity"] = time.time()
        return resp

    # ---------------------------------------------------------- 登录

    @app.route("/", methods=["GET", "POST"])
    def index():
        """GET 显示登录页，POST 校验账号密码。"""
        if request.method == "POST":
            username = request.form.get("username", "")
            password = request.form.get("password", "")
            if state["locked_until"] > time.time():
                return render_template("login.html",
                                       translations=get_translations(_lang()),
                                       error="登录失败次数过多，请稍后再试"), 429
            if verify_credentials(username, password):
                state["failed_attempts"] = 0
                state["locked_until"] = 0.0
                session["logged_in"] = True
                session["username"] = username
                state["last_activity"] = time.time()
                return redirect("/config")
            state["failed_attempts"] += 1
            if state["failed_attempts"] >= MAX_FAILED_ATTEMPTS:
                state["locked_until"] = time.time() + LOCK_SECONDS
            return render_template("login.html",
                                   translations=get_translations(_lang()),
                                   error="用户名或密码错误"), 401
        return render_template("login.html", translations=get_translations(_lang()))

    @app.route("/logout")
    def logout():
        session.clear()
        return redirect("/")

    @app.route("/change_password", methods=["POST"])
    def change_password():
        current = request.form.get("current_password", "")
        new = request.form.get("new_password", "")
        confirm = request.form.get("confirm_password", "")
        if not verify_credentials(session.get("username", ""), current):
            flash("当前密码不正确", "error")
            return redirect("/config")
        if new != confirm:
            flash("新密码输入不一致", "error")
            return redirect("/config")
        cfg = _cfg()
        cfg.setdefault("credentials", {})["password"] = new
        save_config(cfg)
        session.clear()
        flash("密码修改成功，请重新登录", "success")
        return redirect("/")

    # ---------------------------------------------------------- 配置页

    @app.route("/config", methods=["GET", "POST"])
    def config_view():
        cfg = _cfg()
        if request.method == "POST":
            settings = cfg.setdefault("setup", {})
            # 复选框未勾选时表单里根本没有这个字段，必须显式写 False，
            # 否则“取消勾选 → 保存”不会生效（原程序在这里也有同样的坑）。
            for key in ("offDisplay", "controlParams", "controlDiskTemp", "customPanel"):
                settings[key] = key in request.form
            # 数值项统一存成 int：模板里有 `type == 1`、`language_options[language]`
            # 这类按下标取值的地方，存成字符串会静默失配。
            for key, default in (("type", 1), ("operationMode", 0),
                                 ("theme", 0), ("language", 0)):
                if key in request.form:
                    settings[key] = _int_or(request.form.get(key), default)
            for key in ("switchTime", "diskUpdate", "ha_url", "ha_token", "refresh"):
                if key in request.form:
                    settings[key] = request.form.get(key)
            for key in ("switchTime", "diskUpdate", "ha_url", "ha_token", "language"):
                if key in request.form:
                    settings[key] = request.form.get(key)
            save_config(cfg)
            flash("配置已保存！", "success")
            return redirect("/config")

        setup = cfg.get("setup") or {}
        lang = _lang()
        translations = get_translations(lang)
        return render_template(
            "config.html",
            translations=translations,
            language=lang,
            language_options=LANGUAGES,
            # 机器型号（1=WTR MAX / 2=GEM12）。之前漏传，模板里 type 是未定义值，
            # `'WTR MAX' if type == 1 else 'GEM12'` 恒走 else 分支，
            # 于是不管配置里是什么，页面上永远显示 GEM12。
            type=_int_or(setup.get("type", 1), 1),
            theme_options=translations.get("theme_options") or THEME_NAMES,
            mode_options=translations.get("mode_options") or MODE_NAMES,
            switchTime=setup.get("switchTime", "30"),
            operationMode=setup.get("operationMode", 0),
            theme=setup.get("theme", 0),
            offDisplay=setup.get("offDisplay", True),
            controlParams=setup.get("controlParams", True),
            controlDiskTemp=setup.get("controlDiskTemp", True),
            customPanel=setup.get("customPanel", False),
        )

    # ---------------------------------------------------------- 自定义面板

    @app.route("/save_custom_panels", methods=["POST"])
    def save_custom_panels_route():
        payload = request.get_json(silent=True)
        if payload is None:
            try:
                payload = json.loads(request.form.get("panels", "[]"))
            except json.JSONDecodeError:
                payload = []
        save_custom_panels(payload)
        return jsonify({"ok": True, "count": len(payload)})

    @app.route("/custom_panel")
    def custom_panel():
        return render_template(
            "custom_panel.html",
            translations=get_translations(_lang()),
            custom_panels=load_custom_panels(),
            fonts=_available_fonts(),
            system_options=_system_options(),
        )

    @app.route("/export_panel/<panel_id>")
    def export_panel(panel_id: str):
        panels = load_custom_panels()
        panel = next((p for p in panels if str(p.get("id")) == str(panel_id)), None)
        if panel is None:
            return Response("panel not found", status=404)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("panel.json", json.dumps(panel, ensure_ascii=False, indent=2))
        buf.seek(0)
        return send_file(buf, mimetype="application/zip",
                         as_attachment=True, download_name="panel_%s.zip" % panel_id)

    @app.route("/import_panel", methods=["POST"])
    def import_panel():
        upload = request.files.get("file")
        if upload is None:
            return jsonify({"ok": False, "error": "缺少文件"}), 400
        try:
            with zipfile.ZipFile(upload) as zf:
                raw = zf.read("panel.json")
            panel = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        panels = [p for p in load_custom_panels()
                  if str(p.get("id")) != str(panel.get("id"))]
        panels.append(panel)
        save_custom_panels(panels)
        return jsonify({"ok": True})

    # ---------------------------------------------------------- 静态资源

    @app.route("/img/<filename>")
    def serve_image(filename: str):
        return send_from_directory(str(resource_path("sys_img")), filename)

    @app.route("/fonts/<filename>")
    def serve_font(filename: str):
        return send_from_directory(str(resource_path("fonts")), filename)

    @app.route("/icon.ico")
    def favicon():
        return send_from_directory(str(resource_path("static", "images")), "icon.ico")

    return app


def _int_or(value: Any, default: int) -> int:
    """把配置里的值稳妥地转成 int。

    ``setup`` 里的开关与型号既可能是数字也可能是字符串（表单回写与老配置
    混用），不统一转换的话模板里 ``type == 1`` 这类比较会失效。
    """
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _available_fonts() -> List[str]:
    """列出 fonts 目录下的字体名（不含扩展名）。"""
    d = resource_path("fonts")
    if not d.exists():
        return []
    return sorted(p.stem for p in d.iterdir() if p.suffix.lower() in (".ttf", ".otf"))


def _system_options() -> List[Dict[str, str]]:
    """监控参数下拉框的数据源。

    原程序用 format_system_options(hardware_data) 按硬件类型分组生成；
    这里给出等价的静态列表（label / label_name / value）。
    """
    return [
        {"label": "cpu_percent", "label_name": "CPU 占用", "value": "cpu_percent"},
        {"label": "cpu_temperature", "label_name": "CPU 温度", "value": "cpu_temperature"},
        {"label": "gpu_core", "label_name": "GPU 核心温度", "value": "gpu_core"},
        {"label": "gpu_temperature", "label_name": "GPU 温度", "value": "gpu_temperature"},
        {"label": "memory_usage", "label_name": "内存占用", "value": "memory_usage"},
        {"label": "memory_Temperature", "label_name": "内存温度", "value": "memory_Temperature"},
        {"label": "motherboard_temperature", "label_name": "主板温度",
         "value": "motherboard_temperature"},
        {"label": "net_download_speed", "label_name": "下行速率", "value": "net_download_speed"},
        {"label": "net_upload_speed", "label_name": "上行速率", "value": "net_upload_speed"},
        {"label": "net_ip_address", "label_name": "IP地址", "value": "net_ip_address"},
        {"label": "DATE_m_d_h_m_2", "label_name": "日期时间", "value": "DATE_m_d_h_m_2"},
    ]


def run_web_server(host: str = "0.0.0.0", port: int = DEFAULT_WEB_PORT,
                   debug: bool = False, unix_socket: str | None = None,
                   script_name: str = "") -> None:
    """启动后台管理服务。

    两种部署形态：

    * **飞牛 fnOS 插件**：监听统一网关的 Unix Socket（``unix_socket`` 非空），
      由网关按 ``/app/<appname>`` 转发并校验 NAS 登录态，不再占用任何 TCP 端口；
    * **Linux 包 / systemd / 手动试跑**：监听 ``host:port``（默认 ``0.0.0.0:5124``）。
    """
    if unix_socket:
        _serve_unix(create_app(), unix_socket, (script_name or "").rstrip("/"))
        return
    app = create_app()
    app.run(host=host, port=port, debug=debug, threaded=True)


def _serve_unix(app: Flask, sock_path: str, script_name: str) -> None:
    """在 Unix Socket 上提供服务（飞牛统一网关）。

    内置运行时自带 Unix 监听（含前缀剥离与残留 Socket 清理）；
    Flask 没有这套能力，走 ``_wsgi_serve_unix`` 的 WSGI 适配层。
    """
    if WEB_BACKEND == "miniweb":
        from .miniweb import serve_unix as _miniweb_serve_unix

        _miniweb_serve_unix(app, sock_path, script_name)
        return
    _wsgi_serve_unix(app, sock_path, script_name)


def _wsgi_serve_unix(app: Flask, sock_path: str, script_name: str) -> None:
    """用 WSGI 适配层把 Flask 应用挂到 Unix Socket 上。

    网关转发时把我们挂在 ``/app/<appname>`` 下，所以要自己把这段前缀从
    ``PATH_INFO`` 剥掉、转成 ``SCRIPT_NAME``，``url_for`` 才会生成带前缀的地址。
    """
    import io
    import socketserver
    from http.server import BaseHTTPRequestHandler

    class Handler(BaseHTTPRequestHandler):
        server_version = "AOOSTAR-X-Community/1.0"

        def log_message(self, fmt: str, *args: Any) -> None:  # 静默
            pass

        def _handle(self) -> None:
            parsed = urllib.parse.urlsplit(self.path)
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else b""
            path = parsed.path
            if script_name:
                if path == script_name:
                    path = "/"
                elif path.startswith(script_name + "/"):
                    path = path[len(script_name):]
            environ = {
                "REQUEST_METHOD": self.command,
                "SCRIPT_NAME": script_name,
                "PATH_INFO": path,
                "QUERY_STRING": parsed.query,
                "SERVER_NAME": "localhost",
                "SERVER_PORT": "80",
                "SERVER_PROTOCOL": "HTTP/1.1",
                "CONTENT_LENGTH": str(len(body)),
                "wsgi.version": (1, 0),
                "wsgi.url_scheme": "http",
                "wsgi.input": io.BytesIO(body),
                "wsgi.errors": io.StringIO(),
                "wsgi.multithread": True,
                "wsgi.multiprocess": False,
                "wsgi.run_once": False,
            }
            for key, value in self.headers.items():
                lk = key.lower()
                if lk == "content-type":
                    environ["CONTENT_TYPE"] = value
                elif lk != "content-length":
                    environ["HTTP_" + lk.upper().replace("-", "_")] = value

            captured: dict = {}

            def start_response(status: str, headers: list, exc_info=None):
                captured["status"] = status
                captured["headers"] = headers
                return lambda data: None

            chunks = app.wsgi_app(environ, start_response)
            try:
                payload = b"".join(chunks)
            finally:
                close = getattr(chunks, "close", None)
                if close:
                    close()

            status_line = captured.get("status") or "500 Internal Server Error"
            self.send_response(int(status_line.split(" ", 1)[0]))
            for key, value in captured.get("headers") or []:
                self.send_header(key, value)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(payload)

        do_GET = _handle
        do_POST = _handle
        do_PUT = _handle
        do_DELETE = _handle
        do_HEAD = _handle

    class _Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
        daemon_threads = True

        def server_bind(self) -> None:
            path = str(self.server_address)
            try:
                if os.path.exists(path):
                    os.unlink(path)
            except OSError:
                pass
            socketserver.UnixStreamServer.server_bind(self)
            try:
                os.chmod(path, 0o660)
            except OSError:
                pass

    server = _Server(sock_path, Handler)
    print(f"AOOSTAR-X-Community web 服务已启动: unix:{sock_path} "
          f"(飞牛统一网关，前缀 {script_name or '/'})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        try:
            os.unlink(sock_path)
        except OSError:
            pass

