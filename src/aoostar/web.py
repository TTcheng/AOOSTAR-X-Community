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
import threading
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
    DEFAULT_SETUP,
    DEFAULT_WEB_PORT,
    load_config,
    load_custom_panels,
    resource_path,
    save_config,
    save_custom_panels,
)
from .i18n import LANGUAGES, get_translations
from . import runtime

DEFAULT_USER = "admin"
DEFAULT_PASSWORD = "123456"
AUTO_LOGOUT_SECONDS = 30 * 60
MAX_FAILED_ATTEMPTS = 5
LOCK_SECONDS = 300

#: 飞牛统一网关校验 NAS 登录态后注入的身份头（见 fnOS 的 trim_http_cgi）。
#: 值是网关自己从 NAS 会话里取出来的，客户端伪造同名头进来会被网关覆盖。
GATEWAY_UID_HEADER = "X-Trim-Userid"
GATEWAY_USER_HEADER = "X-Trim-Username"
GATEWAY_ADMIN_HEADER = "X-Trim-Isadmin"

#: 可选主题 / 电源模式的中文名（与原程序 theme_options / mode_options 对应）
THEME_NAMES = ["默认主题", "赛博朋克", "星际穿越", "卡通像素"]
MODE_NAMES = ["平衡模式", "性能模式", "节能模式", "30W", "20W", "10W"]

#: 轮换间隔的可选值（秒）。界面上是步进器，值来自这里，
#: 避免用户填一个 0 或负数让副屏不刷新。
SWITCH_TIME_CHOICES = ["5", "10", "30", "60", "120"]

#: 面板库页面里「系统面板」的分组键：diy 段按主题两两成对
SYSTEM_PANEL_NAMES = ["系统面板 %d" % i for i in range(1, 9)]


def create_app(config: Dict[str, Any] | None = None,
               gateway_origin: str = "") -> Flask:
    """构造 Web 应用。

    ``gateway_origin`` 非空表示「这个实例只经由飞牛统一网关的 Unix Socket 被访问」
    （值是 Socket 路径，仅用于页面提示）。此时网关已经校验过 NAS 登录态并注入了
    ``X-Trim-Userid`` 等身份头，后台不再要求二次输入本应用的账号密码 —— 只有
    网关头缺失（例如绕过网关直连 Socket）才回落到自己的登录页。

    直连 TCP 端口（Linux 包 / systemd）永远是空串：那里没有任何可信的身份来源，
    必须用本应用的账号密码登录。
    """
    app = Flask(__name__,
                template_folder=str(resource_path("static", "web")),
                static_folder=str(resource_path("static")))
    app.secret_key = os.environ.get("AOOSTAR_SECRET_KEY") or secrets.token_hex(16)

    state: Dict[str, Any] = {
        # 登录失败计数按来源地址分桶：单个陌生客户端不能靠 5 次输错把所有人锁死
        "locks": {},
        "last_activity": time.time(),
    }

    def _version() -> str:
        from . import __version__

        return __version__

    def _ctx(nav: str, title: str, **extra: Any) -> Dict[str, Any]:
        """页面级公共上下文：导航高亮、页头标题、版本号。

        每个视图都自己拼这些变量太啰嗦，也容易漏（漏了模板里就是空白标题）。
        """
        data: Dict[str, Any] = {
            "nav_active": nav,
            "page_title": title,
            "app_version": _version(),
        }
        # current_user / gateway_mode 由 context_processor 统一注入（登录页也要用）
        data.update(extra)
        return data


    def _cfg() -> Dict[str, Any]:
        return config if config is not None else load_config()

    def _credentials() -> Dict[str, str]:
        creds = (_cfg().get("credentials") or {})
        username = creds.get("username")
        password = creds.get("password")
        return {
            "username": str(username) if username else DEFAULT_USER,
            # 历史配置里可能存过空密码（旧版会回落默认口令）；新建/修改密码
            # 已在 change_password 里禁止空值，这里保留兼容兜底
            "password": str(password) if password else DEFAULT_PASSWORD,
        }

    def verify_credentials(username: str, password: str) -> bool:
        creds = _credentials()
        return (secrets.compare_digest(username or "", creds["username"])
                and secrets.compare_digest(password or "", creds["password"]))

    def _client_key() -> str:
        try:
            addr = request.remote_addr
        except Exception:
            addr = ""
        return str(addr or "local")

    def _lock_bucket() -> Dict[str, Any]:
        key = _client_key()
        locks: Dict[str, Dict[str, Any]] = state["locks"]
        bucket = locks.get(key)
        if bucket is None:
            if len(locks) > 512:
                locks.clear()
            bucket = {"failed_attempts": 0, "locked_until": 0.0}
            locks[key] = bucket
        return bucket

    def _same_origin() -> bool:
        """对浏览器发起的改状态请求做同源校验（Origin/Referer 兜底）。"""
        if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
            return True
        origin = _header("Origin") or _header("Referer")
        if not origin:
            # 非浏览器客户端（CLI / 测试客户端）不带这两个头，放行；
            # 浏览器跨站表单 POST 一定会带 Origin。
            return True
        try:
            parsed = urllib.parse.urlsplit(origin)
        except ValueError:
            return False
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return False
        host = _header("Host")
        if not host:
            return True
        origin_host = (parsed.hostname or "").lower()
        host_only = host.split(":", 1)[0].lower()
        return bool(origin_host) and origin_host == host_only

    def _lang() -> int:
        try:
            return int((_cfg().get("setup") or {}).get("language", 0))
        except (TypeError, ValueError):
            return 0

    # ---------------------------------------------------------- 网关身份

    def _header(name: str) -> str:
        """取请求头（两套后端的大小写规则不同：Flask 不区分，miniweb 全小写）。"""
        value = request.headers.get(name)
        if value is None:
            value = request.headers.get(name.lower())
        return (value or "").strip()

    def gateway_identity() -> Dict[str, str]:
        """飞牛网关注入的用户身份；不在网关形态下或网关头缺失时返回空字典。

        ``X-Trim-Userid`` 是网关从 NAS 会话里取的，客户端自己带同名头进来会被
        网关覆盖；而直连 TCP 端口时 ``gateway_origin`` 为空，这里一律不信 ——
        否则任何人都能伪造一个请求头绕过登录。
        """
        if not gateway_origin:
            return {}
        uid = _header(GATEWAY_UID_HEADER)
        if not uid:
            return {}
        return {
            "uid": uid,
            "username": _header(GATEWAY_USER_HEADER) or DEFAULT_USER,
            "isadmin": _header(GATEWAY_ADMIN_HEADER).lower() == "true",
        }

    def current_user() -> Dict[str, str]:
        """当前请求的操作者：网关模式下就是 NAS 登录用户，否则是本应用登录用户。"""
        ident = gateway_identity()
        if ident:
            return {"username": ident["username"], "uid": ident["uid"],
                    "isadmin": "true" if ident["isadmin"] else ""}
        return {"username": session.get("username", "") or DEFAULT_USER,
                "uid": "", "isadmin": ""}

    app.config.update({
        "gateway_mode": bool(gateway_origin),
        "gateway_origin": gateway_origin,
        "SESSION_COOKIE_SAMESITE": "Lax",
    })

    # ---------------------------------------------------------- 会话守卫

    @app.before_request
    def _guard():
        # 跨站改状态请求先挡掉（防 CSRF）；同站表单与 CLI 请求不受影响
        if not _same_origin():
            return ("跨站请求被拒绝", 403)
        # 网关形态下，网关已经用 NAS 登录态挡在前面；注入了身份头的请求直接放行。
        # 网关头缺失（绕过网关直连 Socket / 网关没登录）时仍走本应用的登录页。
        if gateway_identity():
            state["last_activity"] = time.time()
            return None
        if request.path == "/":
            return None
        # 静态资源不要求登录：CSS / JS / 图标 / 面板背景图 / 字体。
        # /img/ 与 /fonts/ 是随包素材（主题图、字体），不是用户数据；
        # 登录页本身就要用它们显示副屏示意图，拦下来会变成破图。
        if request.path.startswith(("/static/", "/img/", "/fonts/")):
            return None
        if request.path.endswith("/icon.ico"):
            return None
        if not session.get("logged_in"):
            return _redirect("/")
        if time.time() - state["last_activity"] > AUTO_LOGOUT_SECONDS:
            session.clear()
            return _redirect("/")
        state["last_activity"] = time.time()
        return None

    @app.after_request
    def _refresh_activity(resp: Response):
        if session.get("logged_in") or gateway_identity():
            state["last_activity"] = time.time()
        return resp

    # ---------------------------------------------------------- 页面上下文

    @app.context_processor
    def _inject_identity():
        """所有模板都能拿到 ``current_user`` / ``gateway_mode``（Flask 与 miniweb 同款）。"""
        return {"current_user": current_user(),
                "gateway_mode": bool(gateway_origin)}

    # ---------------------------------------------------------- 登录

    def _login_context(**extra: Any) -> Dict[str, Any]:
        """登录页共用的上下文（错误提示、默认口令提示、品牌画面）。"""
        cfg = _cfg()
        creds = _credentials()
        panels = _library_panels(cfg)
        hero = next((p["img_url"] for p in panels if p["kind"] == "system"), "")
        ctx: Dict[str, Any] = {
            "page_title": "登录",
            "app_version": _version(),
            "hero_image": hero,
            # 还在用初始口令就明说，别让用户以为已经安全了
            "show_default_hint": creds["password"] == DEFAULT_PASSWORD,
            "gateway_mode": bool(gateway_origin),
        }
        ctx.update(extra)
        return ctx

    @app.route("/", methods=["GET", "POST"])
    def index():
        """GET 显示登录页，POST 校验账号密码。

        经飞牛网关打开时不需要这一步：网关已经拦住未登录的人，请求里带着
        NAS 用户身份，直接进概览页。只有绕过网关（直连 Socket / 直连端口）
        或网关没带身份头时，才走本应用自己的登录页。
        """
        if request.method == "GET" and gateway_identity():
            return _redirect("/overview")
        if request.method == "POST":
            username = request.form.get("username", "")
            password = request.form.get("password", "")
            bucket = _lock_bucket()
            now = time.time()
            if bucket["locked_until"] and bucket["locked_until"] <= now:
                # 锁定期满：清零计数，重新给满 5 次机会
                bucket["locked_until"] = 0.0
                bucket["failed_attempts"] = 0
            if bucket["locked_until"] > now:
                return render_template("login.html", **_login_context(
                    error="登录失败次数过多，请稍后再试")), 429
            if verify_credentials(username, password):
                bucket["failed_attempts"] = 0
                bucket["locked_until"] = 0.0
                session["logged_in"] = True
                session["username"] = username
                state["last_activity"] = time.time()
                return _redirect("/overview")
            bucket["failed_attempts"] += 1
            if bucket["failed_attempts"] >= MAX_FAILED_ATTEMPTS:
                bucket["locked_until"] = time.time() + LOCK_SECONDS
            return render_template("login.html", **_login_context(
                error="用户名或密码错误")), 401
        return render_template("login.html", **_login_context())

    @app.route("/logout")
    def logout():
        session.clear()
        # 网关形态下「注销」的本意是退出 NAS 登录，那只有飞牛桌面能做；
        # 这里不能假装把头注销掉了（下一个请求网关照旧带身份），所以直说。
        if gateway_origin:
            flash("已退出副屏控制台；要彻底退出请在飞牛桌面右上角注销 NAS 账号", "success")
            return _redirect("/overview")
        return _redirect("/")

    @app.route("/change_password", methods=["POST"])
    def change_password():
        current = request.form.get("current_password", "")
        new = request.form.get("new_password", "")
        confirm = request.form.get("confirm_password", "")
        # 网关形态下没有本应用会话的用户名，口令只能校验密码本身；
        # 直连端口沿用「用户名 + 密码」一并核对的老口径。
        if gateway_origin:
            ok = secrets.compare_digest(current or "", _credentials()["password"])
        else:
            ok = verify_credentials(session.get("username", ""), current)
        if not ok:
            flash("当前密码不正确", "error")
            return _redirect("/config")
        if not new:
            flash("新密码不能为空", "error")
            return _redirect("/config")
        if new != confirm:
            flash("新密码输入不一致", "error")
            return _redirect("/config")
        cfg = _cfg()
        cfg.setdefault("credentials", {})["password"] = new
        save_config(cfg)
        if gateway_origin:
            # 网关身份还在，清会话没意义；保持在设置页，避免又被弹回登录页
            flash("密码修改成功（经飞牛网关访问时不需要重新登录）", "success")
            return _redirect("/config")
        session.clear()
        flash("密码修改成功，请重新登录", "success")
        return _redirect("/")

    # ---------------------------------------------------------- 配置页

    @app.route("/config", methods=["GET", "POST"])
    def config_view():
        cfg = _cfg()
        if request.method == "POST":
            settings = cfg.setdefault("setup", {})
            # 复选框未勾选时表单里根本没有这个字段，必须显式写 False，
            # 否则“取消勾选 → 保存”不会生效（原程序在这里也有同样的坑）。
            #
            # screenOn 是界面上的「副屏点亮」，与存储字段 offDisplay 互为取反：
            # offDisplay 这个字段名与语义是从原程序沿用的（True = 熄屏），
            # 但界面上按「亮 = 勾选」呈现，否则会出现「开关开着、屏幕是黑的」。
            if "screenOn" in request.form:
                settings["offDisplay"] = False
            elif "offDisplay" in request.form:
                settings["offDisplay"] = request.form.get("offDisplay") in (
                    "True", "1", "on", "true")
            else:
                settings["offDisplay"] = True
            for key in ("controlParams", "controlDiskTemp", "customPanel"):
                # 复选框未勾选时字段缺失；隐藏域可能带空串（概览页的 customPanel），
                # 所以必须按值判真假，不能拿「字段存在」当勾选
                settings[key] = _flag(request.form.get(key))
            # 数值项统一存成 int：模板里有 `type == 1`、`language_options[language]`
            # 这类按下标取值的地方，存成字符串会静默失配。
            for key, default in (("type", 1), ("operationMode", 0),
                                 ("theme", 0), ("language", 0)):
                if key in request.form:
                    settings[key] = _int_or(request.form.get(key), default)
            for key in ("switchTime", "diskUpdate", "refresh"):
                if key in request.form:
                    settings[key] = request.form.get(key)
            # 旧版本可能还留着 Home Assistant 凭据，保存时顺手清掉
            settings.pop("ha_url", None)
            settings.pop("ha_token", None)
            save_config(cfg)
            flash("配置已保存！", "success")
            return _redirect("/config")

        setup = cfg.get("setup") or {}
        lang = _lang()
        translations = get_translations(lang)
        lang_value = _int_or(setup.get("language", 0), 0)
        if lang_value < 0 or lang_value >= len(LANGUAGES):
            lang_value = 0
        return render_template(
            "config.html",
            **_ctx("settings", "设置",
                   translations=translations,
                   language=lang_value,
                   language_options=LANGUAGES,
                   # 机器型号（1=WTR MAX / 2=GEM12）。之前漏传，模板里 type 是未定义值，
                   # `'WTR MAX' if type == 1 else 'GEM12'` 恒走 else 分支，
                   # 于是不管配置里是什么，页面上永远显示 GEM12。
                   type=_int_or(setup.get("type", 1), 1),
                   theme_options=translations.get("theme_options") or THEME_NAMES,
                   mode_options=translations.get("mode_options") or MODE_NAMES,
                   switchTime=str(setup.get("switchTime", "30")),
                   switch_choices=SWITCH_TIME_CHOICES,
                   operationMode=_int_or(setup.get("operationMode", 0), 0),
                   theme=_int_or(setup.get("theme", 0), 0),
                   screenOn=not bool(setup.get("offDisplay", True)),
                   controlParams=bool(setup.get("controlParams", True)),
                   controlDiskTemp=bool(setup.get("controlDiskTemp", True)),
                   customPanel=bool(setup.get("customPanel", False)),
                   diskUpdate=setup.get("diskUpdate", 300),
                   state=runtime.snapshot(),
                   auto_logout_minutes=AUTO_LOGOUT_SECONDS // 60)
        )

    @app.route("/settings/reset", methods=["POST"])
    def reset_settings():
        """恢复默认设置。自定义面板与账号密码都不动 —— 那属于用户数据。"""
        cfg = _cfg()
        defaults = dict(DEFAULT_SETUP)
        # 语言是用户明确选过的偏好，重置时保留
        defaults["language"] = _int_or((cfg.get("setup") or {}).get("language", 0), 0)
        cfg["setup"] = defaults
        cfg["mianban"] = [1, 2]
        save_config(cfg)
        flash("设置已恢复默认值", "success")
        return _redirect("/config")

    # ---------------------------------------------------------- 自定义面板

    @app.route("/save_custom_panels", methods=["POST"])
    def save_custom_panels_route():
        payload = request.get_json(silent=True)
        if payload is None and "panels" in request.form:
            try:
                payload = json.loads(request.form.get("panels") or "[]")
            except json.JSONDecodeError:
                return jsonify({"ok": False, "error": "面板数据格式不正确"}), 400
        if not isinstance(payload, list) or not all(isinstance(p, dict) for p in payload):
            # 不是 list[dict] 时落盘会让后续 load_custom_panels / 渲染循环持续崩溃
            return jsonify({"ok": False, "error": "面板数据格式不正确"}), 400
        with _PANELS_LOCK:
            save_custom_panels(payload)
        return jsonify({"ok": True, "count": len(payload)})

    @app.route("/custom_panel")
    def custom_panel():
        return render_template(
            "custom_panel.html",
            **_ctx("editor", "面板编辑",
                   translations=get_translations(_lang()),
                   language=_lang(),
                   language_options=LANGUAGES,
                   custom_panels=load_custom_panels(),
                   fonts=_available_fonts(),
                   system_options=_system_options(),
                   system_count=len(_cfg().get("diy") or []),
                   state=runtime.snapshot())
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
        if not isinstance(panel, dict) or not isinstance(panel.get("id"), str) \
                or not panel.get("id"):
            return jsonify({"ok": False, "error": "panel.json 格式不正确"}), 400
        with _PANELS_LOCK:
            panels = [p for p in load_custom_panels()
                      if str(p.get("id")) != str(panel.get("id"))]
            panels.append(panel)
            save_custom_panels(panels)
        return jsonify({"ok": True})

    # ---------------------------------------------------------- 概览 / 面板库

    @app.route("/overview")
    def overview():
        cfg = _cfg()
        setup = cfg.get("setup") or {}
        panels = _library_panels(cfg)
        rotating = [p for p in panels if p["in_rotation"]]
        snap = runtime.snapshot()
        tr = get_translations(_lang())
        return render_template(
            "overview.html",
            **_ctx("overview", "概览",
                   translations=tr,
                   language=_lang(),
                   language_options=LANGUAGES,
                   theme_options=tr.get("theme_options") or THEME_NAMES,
                   mode_options=tr.get("mode_options") or MODE_NAMES,
                   setup=setup,
                   type=_int_or(setup.get("type", 1), 1),
                   theme=_int_or(setup.get("theme", 0), 0),
                   operationMode=_int_or(setup.get("operationMode", 0), 0),
                   screenOn=not bool(setup.get("offDisplay", True)),
                   controlParams=bool(setup.get("controlParams", True)),
                   controlDiskTemp=bool(setup.get("controlDiskTemp", True)),
                   customPanel=bool(setup.get("customPanel", False)),
                   switchTime=str(setup.get("switchTime", "30")),
                   switch_choices=SWITCH_TIME_CHOICES,
                   themes=_theme_cards(panels),
                   panels=panels,
                   rotating=rotating,
                   state=snap))

    @app.route("/library")
    def library():
        cfg = _cfg()
        panels = _library_panels(cfg)
        return render_template(
            "library.html",
            **_ctx("library", "面板库",
                   translations=get_translations(_lang()),
                   panels=panels,
                   rotating=[p for p in panels if p["in_rotation"]],
                   system_count=sum(1 for p in panels if p["kind"] == "system"),
                   custom_count=sum(1 for p in panels if p["kind"] == "custom"),
                   customPanel=bool((cfg.get("setup") or {}).get("customPanel", False))))

    @app.route("/theme", methods=["POST"])
    def set_theme():
        """主题卡片：概览页上一键切换（比进设置页翻下拉快得多）。"""
        try:
            index = int(request.form.get("theme", "0"))
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "参数不正确"}), 400
        cfg = _cfg()
        setup = cfg.setdefault("setup", {})
        setup["theme"] = max(0, min(len(THEME_NAMES) - 1, index))
        # 主题和轮换位次是绑定的：切主题要把轮换重置到这个主题的整机面板，
        # 否则会出现「主题选了赛博朋克、画面还是默认主题」的错位。
        setup["refresh"] = 1
        cfg["mianban"] = [setup["theme"] * 2 + 1, setup["theme"] * 2 + 2]
        save_config(cfg)
        return _redirect("/overview")

    # ---------------------------------------------------------- 状态接口

    @app.route("/api/status")
    def api_status():
        """概览页轮询用：副屏状态 + 几个关键指标。

        指标采集在 NAS 上是毫秒级（读 /proc、跑一次 psutil），
        但仍然按 1 秒缓存，避免多个标签页同时开着时把 CPU 拉满。
        """
        metrics = _cached_metrics(_cfg())
        snap = runtime.snapshot()
        return jsonify({
            "ok": True,
            "serial": snap["serial"],
            "screen_on": snap["screen_on"],
            "panel_index": snap["panel_index"],
            "panel_count": snap["panel_count"],
            "panel_name": snap["panel_name"],
            "rotate_left": snap["rotate_left"],
            "switch_time": snap["switch_time"],
            "uptime": round(snap["uptime"], 1),
            "frames": snap["frames"],
            "last_error": snap["last_error"],
            "metrics": metrics,
        })

    @app.route("/api/panel.png")
    def api_panel_image():
        """当前副屏画面（实时渲染）。给概览页的预览用。"""
        cfg = _cfg()
        image = _render_current(cfg)
        if image is None:
            return Response("no panel", status=404)
        buf = io.BytesIO()
        image.convert("RGB").save(buf, format="PNG")
        buf.seek(0)
        return send_file(buf, mimetype="image/png")

    # ---------------------------------------------------------- 面板库操作

    @app.route("/panel/toggle", methods=["POST"])
    def panel_toggle():
        """勾选 / 取消自定义面板（对应 setup.customPanel 生效时的 checked 字段）。"""
        panel_id = request.form.get("id", "")
        checked = _flag(request.form.get("checked"))
        with _PANELS_LOCK:
            panels = load_custom_panels()
            hit = False
            for panel in panels:
                if str(panel.get("id")) == str(panel_id):
                    panel["checked"] = checked
                    hit = True
            if not hit:
                return jsonify({"ok": False, "error": "面板不存在"}), 404
            save_custom_panels(panels)
        return jsonify({"ok": True})

    @app.route("/panel/delete", methods=["POST"])
    def panel_delete():
        panel_id = request.form.get("id", "")
        with _PANELS_LOCK:
            panels = load_custom_panels()
            remain = [p for p in panels if str(p.get("id")) != str(panel_id)]
            if len(remain) == len(panels):
                return jsonify({"ok": False, "error": "面板不存在"}), 404
            save_custom_panels(remain)
        _drop_from_rotation(panel_id)
        return jsonify({"ok": True})

    @app.route("/panel/copy", methods=["POST"])
    def panel_copy():
        panel_id = request.form.get("id", "")
        with _PANELS_LOCK:
            panels = load_custom_panels()
            source = next((p for p in panels if str(p.get("id")) == str(panel_id)), None)
            if source is None:
                return jsonify({"ok": False, "error": "面板不存在"}), 404
            clone = json.loads(json.dumps(source, ensure_ascii=False))
            new_id = _unique_panel_id(panels)
            base_name = str(source.get("name") or "面板")
            clone["id"] = new_id
            clone["name"] = _unique_panel_name(panels, base_name + " 副本")
            clone["checked"] = False
            panels.append(clone)
            save_custom_panels(panels)
        return jsonify({"ok": True, "id": new_id, "name": clone["name"]})

    @app.route("/panel/rotate", methods=["POST"])
    def panel_rotate():
        """维护 setup.mianban（轮换顺序，值是从 1 开始的 diy 序号）。

        op=add / remove 增删轮换项；op=up / down 调整顺序。
        前端 aox.js 传的是 ``dir``，这里两个名字都认，免得按钮点了没反应。
        """
        cfg = _cfg()
        op = request.form.get("op", "")
        direction = request.form.get("dir", "")
        panel_id = request.form.get("id", "")
        panels = _library_panels(cfg)
        entry = next((p for p in panels if str(p["id"]) == str(panel_id)), None)
        if entry is None:
            return jsonify({"ok": False, "error": "面板不存在"}), 404
        if entry["kind"] != "system":
            return jsonify({"ok": False,
                            "error": "自定义面板请用「使用自定义面板」总开关"}), 400

        order = [int(x) for x in (cfg.get("mianban") or []) if str(x).isdigit()]
        slot = int(entry["index"]) + 1        # mianban 里的值从 1 开始
        if op == "add":
            if slot not in order:
                order.append(slot)
        elif op == "remove":
            order = [x for x in order if x != slot]
            if not order:
                return jsonify({"ok": False, "error": "至少要保留一张轮换面板"}), 400
        elif op in ("up", "down", "dir") or direction in ("up", "down"):
            move = direction if direction in ("up", "down") else op
            if slot in order:
                i = order.index(slot)
                j = i - 1 if move == "up" else i + 1
                if 0 <= j < len(order):
                    order[i], order[j] = order[j], order[i]
                else:
                    return jsonify({"ok": False, "error": "已经在边界位置"}), 400
            else:
                return jsonify({"ok": False, "error": "该面板不在轮换里"}), 400
        else:
            return jsonify({"ok": False, "error": "未知操作"}), 400

        cfg["mianban"] = order
        save_config(cfg)
        return jsonify({"ok": True, "mianban": order})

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


#: 采集缓存：多标签页同时开概览页时，别把 /proc 和 smartctl 读爆。
#: 缓存的是**完整**采集结果（含 storage_* 等所有面板标签）；状态接口和
#: ``/api/panel.png`` 都从这一份里取，否则系统面板 2 的硬盘/SSD 标签查不到值，
#: 只能回落到面板 JSON 里的默认占位 7 ℃。
_METRICS_CACHE: Dict[str, Any] = {"at": 0.0, "data": {}}
_METRICS_TTL = 1.0
_RENDER_CACHE: Dict[str, Any] = {"at": 0.0, "key": "", "image": None}
_RENDER_TTL = 0.8
#: Web 预览用的进程级采集器（复用才保留网速差分基线与磁盘温度缓存）
_COLLECTOR: Any = None
_COLLECTOR_LOCK = threading.RLock()
#: 自定义面板文件读改写串行化（线程化的 Web 服务里并发请求会丢更新）
_PANELS_LOCK = threading.RLock()


def _get_collector(cfg: Dict[str, Any]):
    global _COLLECTOR
    from .sensors import SensorCollector

    if _COLLECTOR is None:
        _COLLECTOR = SensorCollector(cfg)
    else:
        _COLLECTOR.update_config(cfg)
    return _COLLECTOR


def _cached_values(cfg: Dict[str, Any]) -> Dict[str, Any]:
    """按 1 秒缓存完整采集结果（面板渲染用）。"""
    with _COLLECTOR_LOCK:
        now = time.time()
        if now - float(_METRICS_CACHE["at"]) < _METRICS_TTL and _METRICS_CACHE["data"]:
            return dict(_METRICS_CACHE["data"])
        try:
            values = _get_collector(cfg).collect()
        except Exception:
            values = dict(_METRICS_CACHE["data"]) or {}
        _METRICS_CACHE.update({"at": now, "data": values})
        return dict(values)


def _cached_metrics(cfg: Dict[str, Any]) -> Dict[str, Any]:
    """状态接口用的精简指标（网页端只用来显示几个关键数字）。"""
    values = _cached_values(cfg)
    return {
        "cpu_percent": _round_or_none(values.get("cpu_percent"), 0),
        "cpu_temperature": _round_or_none(values.get("cpu_temperature"), 0),
        "memory_usage": _round_or_none(values.get("memory_usage"), 1),
        "gpu_temperature": _round_or_none(values.get("gpu_temperature"), 0),
        "motherboard_temperature": _round_or_none(values.get("motherboard_temperature"), 0),
        "net_download_speed": _speed_text(values.get("net_download_speed")),
        "net_upload_speed": _speed_text(values.get("net_upload_speed")),
        "net_ip_address": values.get("net_ip_address") or "",
    }


def _round_or_none(value: Any, digits: int) -> Any:
    try:
        return round(float(value), digits)
    except (TypeError, ValueError):
        return None


def _speed_text(value: Any) -> str:
    """把字节速率转成 ``12.4 MB/s`` 这样的文本（与副屏口径一致）。"""
    from .sensors import bytes_to_speed

    if value is None or value == "":
        return ""
    try:
        return bytes_to_speed(float(value))
    except (TypeError, ValueError):
        return str(value)


def _render_current(cfg: Dict[str, Any]):
    """渲染当前正在显示的面板。没配置面板时返回 None。

    画面按 (面板序号, 当前分钟) 缓存，别让每个浏览器标签都重新画一遍；
    每次推送也只渲染一帧，够网页预览用了。
    """
    from .render import active_panels, render_panel

    panels = active_panels(cfg)
    if not panels:
        return None
    index = int(runtime.snapshot().get("panel_index") or 0) % len(panels)
    now = time.time()
    key = "%d-%d" % (index, int(now // 2))
    cached = _RENDER_CACHE
    if cached["image"] is not None and cached["key"] == key \
            and now - float(cached["at"]) < _RENDER_TTL:
        return cached["image"]
    try:
        image = render_panel(panels[index], _cached_values(cfg))
    except Exception:
        return cached["image"]
    _RENDER_CACHE.update({"at": now, "key": key, "image": image})
    return image


def _library_panels(cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    """把「系统面板（diy 段）」和「自定义面板」统一成一个列表给页面用。

    系统面板不能删，但可以决定它是否参与轮换（``setup.mianban``）；
    自定义面板用自己那条记录里的 ``checked``。
    """
    out: List[Dict[str, Any]] = []
    order = [int(x) for x in (cfg.get("mianban") or []) if str(x).isdigit()]

    for idx, panel in enumerate(cfg.get("diy") or []):
        img = str(panel.get("img") or "")
        out.append({
            "id": "sys-%d" % (idx + 1),
            "name": SYSTEM_PANEL_NAMES[idx] if idx < len(SYSTEM_PANEL_NAMES)
                    else "系统面板 %d" % (idx + 1),
            "kind": "system",
            "index": idx,
            "img": img,
            "img_url": _image_url(img),
            "elements": len(panel.get("sensor") or []),
            "theme": _theme_name_by_image(img),
            "in_rotation": (idx + 1) in order,
            "checked": (idx + 1) in order,
            "rotation_pos": order.index(idx + 1) + 1 if (idx + 1) in order else 0,
        })

    for panel in load_custom_panels():
        img = str(panel.get("img") or "")
        out.append({
            "id": str(panel.get("id") or ""),
            "name": str(panel.get("name") or "未命名面板"),
            "kind": "custom",
            "index": -1,
            "img": img,
            "img_url": _image_url(img),
            "elements": len(panel.get("sensor") or []),
            "theme": "自备背景",
            "in_rotation": bool(panel.get("checked")),
            "checked": bool(panel.get("checked")),
            "rotation_pos": 0,
        })
    return out


def _theme_cards(panels: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """主题卡片：每个主题取它那张「整机」面板做缩略图。

    ``diy`` 是「整机 / 硬盘」成对存放的，所以偶数下标就是整机面板。
    """
    cards: List[Dict[str, Any]] = []
    system = [p for p in panels if p["kind"] == "system"]
    for i, name in enumerate(THEME_NAMES):
        idx = i * 2
        hit = next((p for p in system if p["index"] == idx), None)
        cards.append({
            "index": i,
            "name": name,
            "img_url": hit["img_url"] if hit else "",
        })
    return cards


def _theme_name_by_image(img: str) -> str:
    for i, name in enumerate(THEME_NAMES):
        if "default_%d_" % (i + 1) in img:
            return name
    return "默认主题"


def url_prefix() -> str:
    """当前请求的挂载前缀（飞牛网关为 ``/app/<appname>``，直连端口时为空串）。

    模板里的 ``url_for`` 会自动带前缀，但**手工拼出来的地址**必须自己补：
    面板背景图 ``_image_url``、重定向的 ``Location``、以及模板里给前端
    JS 用的 ``data-img``。漏补一处在网关下就是 404。

    两种后端的取法不同，这里统一：

    * miniweb：请求帧里记着 ``script_name``；
    * Flask：网关的 WSGI 适配层（``_wsgi_serve_unix``）把前缀塞进了
      ``SCRIPT_NAME``，Flask 会把它规整成 ``request.script_root``。
    """
    try:
        from .miniweb import _current_script_name

        name = (_current_script_name() or "").rstrip("/")
        if name:
            return name
    except Exception:
        pass
    try:
        root = str(request.script_root or "").rstrip("/")
        if root:
            return root
    except Exception:
        pass
    return ""


#: 兼容旧名字（模板层与外部脚本曾经直接调 _url_prefix）
_url_prefix = url_prefix


def prefixed(location: str) -> str:
    """把应用内绝对路径补上网关前缀；已带前缀或外部地址原样返回。"""
    if not location.startswith("/"):
        return location            # 相对地址由浏览器按当前目录解析，天然带前缀
    prefix = url_prefix()
    if not prefix:
        return location
    if location == prefix or location.startswith(prefix + "/"):
        return location
    return prefix + location


def _redirect(location: str, code: int = 302) -> Response:
    """应用内重定向：Location 必须带网关前缀。

    直接用裸 ``redirect("/overview")`` 时，浏览器会把它解析成 NAS 根路径下的
    ``/overview``（网关前缀被丢掉），点开应用就是 404。
    """
    return redirect(prefixed(location), code)


def _image_url(img: str) -> str:
    """面板背景图地址：优先 /img/（随包主题图），否则按文件名找自定义图。"""
    if not img:
        return ""
    base = os.path.basename(str(img))
    return url_prefix() + "/img/" + urllib.parse.quote(base)


def _drop_from_rotation(panel_id: str) -> None:
    """删除自定义面板后，把它从轮换配置里摘掉（系统面板无此问题）。"""
    if not panel_id:
        return
    cfg = load_config()
    mianban = [x for x in (cfg.get("mianban") or []) if str(x).isdigit()]
    cfg["mianban"] = mianban
    save_config(cfg)


def _unique_panel_id(panels: List[Dict[str, Any]]) -> str:
    used = {str(p.get("id")) for p in panels}
    i = 1
    while True:
        candidate = "panel-%d" % i
        if candidate not in used:
            return candidate
        i += 1


def _unique_panel_name(panels: List[Dict[str, Any]], base: str) -> str:
    used = {str(p.get("name")) for p in panels}
    if base not in used:
        return base
    i = 2
    while "%s %d" % (base, i) in used:
        i += 1
    return "%s %d" % (base, i)


def _int_or(value: Any, default: int) -> int:
    """把配置里的值稳妥地转成 int。

    ``setup`` 里的开关与型号既可能是数字也可能是字符串（表单回写与老配置
    混用），不统一转换的话模板里 ``type == 1`` 这类比较会失效。
    """
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _flag(value: Any) -> bool:
    """表单复选框语义：只有明确的真值才算勾选（缺失 / 空串 / "0" 都是 False）。"""
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in ("true", "1", "on", "yes")


def _available_fonts() -> List[str]:
    """列出 fonts 目录下的字体名（不含扩展名）。"""
    d = resource_path("fonts")
    if not d.exists():
        return []
    return sorted(p.stem for p in d.iterdir() if p.suffix.lower() in (".ttf", ".otf"))


def _system_options() -> List[Dict[str, Any]]:
    """监控参数下拉框的数据源。

    原程序用 ``format_system_options(hardware_data)`` 按硬件类型分组生成；
    这里给出等价的静态列表（label / label_name / value）。

    模板把整条字典塞进 ``<option value='{{ {...} | tojson }}'>``，前端再解析它
    回写 ``label`` / ``value`` / ``label_name2`` / ``type``，所以**四个键一个都
    不能少**：

    * ``type`` 是数据源类型（1=整机指标 2=存储指标 6=实时查询），
      这里全是整机指标；
    * ``label_name2`` 是存储类参数的二级键（如 ``storage_ssd[0]['used']``），
      整机指标没有，给空串。

    少了这两个键，Jinja 的 ``tojson`` 会在 Flask 下抛
    ``TypeError: Object of type Undefined is not JSON serializable``（整页 500）；
    内置 miniweb 的 ``tojson`` 会把 Undefined 静默转成 null，所以只有装了
    Flask 的机器才看得出来——CI 就是这么抓到的。
    """
    raw = [
        ("cpu_percent", "CPU 占用"),
        ("cpu_temperature", "CPU 温度"),
        ("gpu_core", "GPU 核心温度"),
        ("gpu_temperature", "GPU 温度"),
        ("memory_usage", "内存占用"),
        ("memory_Temperature", "内存温度"),
        ("motherboard_temperature", "主板温度"),
        ("net_download_speed", "下行速率"),
        ("net_upload_speed", "上行速率"),
        ("net_ip_address", "IP地址"),
        ("DATE_m_d_h_m_2", "日期时间"),
    ]
    return [{"label": label, "label_name": name, "value": label,
             "label_name2": "", "type": 1} for label, name in raw]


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
        # 网关形态：网关为本应用挡下了 NAS 登录态，后台因此不再要求二次登录
        # （见 create_app(..., gateway_origin=)）。
        _serve_unix(create_app(gateway_origin=unix_socket),
                    unix_socket, (script_name or "").rstrip("/"))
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
                # 网关把 /app/<app>（不带尾斜杠）转发过来时剥完前缀是空串，
                # WSGI 规范要求 PATH_INFO 为空或 "/"，空串会让 Flask 匹配不到 "/"。
                if path == "":
                    path = "/"
            environ = {
                "REQUEST_METHOD": self.command,
                "SCRIPT_NAME": script_name,
                "PATH_INFO": path,
                "QUERY_STRING": parsed.query,
                "SERVER_NAME": "localhost",
                "SERVER_PORT": "80",
                "SERVER_PROTOCOL": "HTTP/1.1",
                "REMOTE_ADDR": self.client_address[0] if self.client_address else "",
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

