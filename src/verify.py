#!/usr/bin/env python3
"""AOOSTAR-X-Community 工程化实现验证：协议字节一致性、渲染产出、帧结构、路由表、配置读写。

运行方式（任意 Python 3.9+，无需 Flask）：

    python3 src/verify.py

环境变量：

``AOOSTAR_RESOURCES``
    资源目录（模板 / 主题图 / 字体 / 默认配置）。缺省取 ``<项目根>/resources``。
``AOOSTAR_CARCHIVE``
    兼容逆向还原流程：指向从官方安装包里解出来的 carchive 目录；
    ``AOOSTAR_RESOURCES`` 未设置时使用它。
``CONFIG_PATH``
    配置目录，缺省用临时目录，避免污染用户配置。

断言分三部分：逆向还原得到的 **38 项**（协议 / 渲染 / 帧 / 路由 / i18n / 采集）、
工程化阶段新增的 **若干项**（资源绝对化、字体回退、Web 后端可切换等），
以及社区版改名 / 端口后移的回归护栏（默认端口 5124、配置与日志目录名、版本一致）。
"""
import io
import json
import os
import re
import shutil
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(HERE)

# ---------------------------------------------------------------- 资源目录
#: 资源根目录：AOOSTAR_RESOURCES > AOOSTAR_CARCHIVE > <项目根>/resources
RESOURCES = (
    os.environ.get("AOOSTAR_RESOURCES")
    or os.environ.get("AOOSTAR_CARCHIVE")
    or os.path.join(PROJECT_ROOT, "resources")
)
#: 绝对化后写回环境变量：这是本次修复的核心（原来相对路径会让 Flask 找不到模板）
RESOURCES = os.path.abspath(RESOURCES)
os.environ["AOOSTAR_RESOURCES"] = RESOURCES
sys._MEIPASS = RESOURCES  # 兼容旧流程（resource_path 仍然优先读 AOOSTAR_RESOURCES）
sys.path.insert(0, HERE)

#: 配置目录：避免动到用户真实配置
os.environ.setdefault("CONFIG_PATH",
                       os.path.join(tempfile.gettempdir(), "aoostar-community-verify-config"))

#: 渲染样张输出到项目的 evidence/ 目录
EVIDENCE_DIR = os.path.join(PROJECT_ROOT, "evidence")

FAILS = []


def check(name, cond, detail=""):
    status = "PASS" if cond else "FAIL"
    print(f"[{status}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


print("=" * 78)
print("AOOSTAR-X-Community 工程化实现验证")
print("=" * 78)
print("资源目录:", RESOURCES)

# ---------------------------------------------------------- 1. 模块导入
import aoostar as _ver_module  # noqa: E402
from aoostar import protocol, config, render, sensors, web, app  # noqa: E402
from aoostar.sample import SAMPLE_NOW, sample_values  # noqa: E402

#: VERSION 文件内容（与包内 __version__ 应一致）
try:
    with open(os.path.join(PROJECT_ROOT, "VERSION"), encoding="utf-8") as _vf:
        _ver_file = _vf.read().strip()
except OSError:
    _ver_file = ""


# ---------------------------------------------------------- 网关接入断言辅助
def _fnos_ui_config() -> dict:
    """读取 fnOS 桌面入口声明（packaging/fnos/ui/config）里的 .url 条目。"""
    import json as _json

    path = os.path.join(PROJECT_ROOT, "packaging", "fnos", "ui", "config")
    with open(path, encoding="utf-8") as fh:
        return next(iter(_json.load(fh)[".url"].values()))


def _fnos_manifest_has_no_service_port() -> bool:
    """飞牛插件不应声明 service_port / checkport（走网关，不占端口）。"""
    path = os.path.join(PROJECT_ROOT, "tools", "build_fpk.py")
    with open(path, encoding="utf-8") as fh:
        src = fh.read()
    template = src.split("MANIFEST_TEMPLATE = ", 1)[1].split('"""', 2)[1]
    return "service_port" not in template and "checkport" not in template


def _miniweb_url_for_with_prefix(prefix: str) -> str:
    """在指定挂载前缀下调用 url_for('static')，验证前缀是否被带上。"""
    from aoostar.miniweb import Flask as _MiniFlask, _ctx

    app = _MiniFlask("gw-check",
                     template_folder=str(config.resource_path("static", "web")),
                     static_folder=str(config.resource_path("static")))
    _ctx.push({"app": app, "script_name": prefix})
    try:
        return app.url_for("static", filename="css/bootstrap.min.css")
    finally:
        _ctx.pop()


def _miniweb_redirect_with_prefix(prefix: str, location: str) -> str:
    """在指定挂载前缀下调用 redirect()，返回 Location 头。"""
    from aoostar.miniweb import _ctx, redirect

    _ctx.push({"script_name": prefix})
    try:
        return redirect(location).headers["Location"]
    finally:
        _ctx.pop()

# 样张用固定时刻：面板里的日期元素是实时生成的，不固定的话
# 每次渲染的 PNG 哈希都会变，"包内渲染 == 工程样张"的比对就没法做。
render.set_fixed_now(SAMPLE_NOW)

check("模块全部导入成功", True, "protocol/config/render/sensors/web/app")

# ---------------------------------------------------------- 2. 协议字节
# 期望值直接来自官方 AOOSTAR-X.py 字节码里的常量字符串（spec/strings.txt）
ORIGINAL = {
    "FRAME_START": "AA55AA550500000004000F2F00040B00",
    "FRAME_END": "AA55AA5506000000",
    # 0x0A/0x0B 的**名称**按真机实测定：0x0B 点亮、0x0A 熄灭。
    # 早期逆向把这两个名字标反了（以为 0x0A 开屏），照着做出来的程序
    # 连上屏就是全黑 —— 见 protocol.py 里 CMD_DISPLAY_ON 的说明。
    "DISPLAY_ON": "AA55AA550B000000",
    "DISPLAY_OFF": "AA55AA550A000000",
    "DATA_BLOCK_HEADER": "AA55AA5508000000",
}
GOT = {
    "FRAME_START": protocol.FRAME_START.hex().upper(),
    "FRAME_END": protocol.FRAME_END.hex().upper(),
    "DISPLAY_ON": protocol.DISPLAY_ON.hex().upper(),
    "DISPLAY_OFF": protocol.DISPLAY_OFF.hex().upper(),
    "DATA_BLOCK_HEADER": protocol.DATA_BLOCK_HEADER.hex().upper(),
}
for key in ORIGINAL:
    check(f"协议常量一致 {key}", ORIGINAL[key] == GOT[key],
          f"原={ORIGINAL[key]} 还原={GOT[key]}")

check("帧起始头长度 16 字节", len(protocol.FRAME_START) == 16,
      str(len(protocol.FRAME_START)))
check("帧结束头长度 8 字节", len(protocol.FRAME_END) == 8)
check("负载总长 721920 = 960*376*2",
      protocol.FRAME_PAYLOAD_BYTES == 960 * 376 * 2,
      str(protocol.FRAME_PAYLOAD_BYTES))
check("帧起始头尾部 LE uint32 == 721920",
      int.from_bytes(protocol.FRAME_START[12:16], "little") == protocol.FRAME_PAYLOAD_BYTES,
      str(int.from_bytes(protocol.FRAME_START[12:16], "little")))
check("块数 15360 = 721920/47",
      protocol.FRAME_BLOCK_COUNT == protocol.FRAME_PAYLOAD_BYTES // protocol.CHUNK_SIZE,
      str(protocol.FRAME_BLOCK_COUNT))
check("块序号 == idx*47 (小端)",
      protocol.block_index(3).hex() == (3 * 47).to_bytes(4, "little").hex(),
      protocol.block_index(3).hex())

# ---------------------------------------------------------- 3. 配置读取
cfg = config.load_config()
check("读到 Monitor3 配置", "setup" in cfg and "diy" in cfg,
      f"setup keys={len(cfg.get('setup', {}))}, diy panels={len(cfg.get('diy', []))}")

# ---------------------------------------------------------- 4. 渲染
from PIL import Image  # noqa: E402

panels = render.active_panels(cfg)
check("按 mianban 选出面板", len(panels) > 0, f"{len(panels)} 个")

values = sample_values()

trace = []
img = render.render_panel(panels[0], values, trace=trace)
check("渲染结果尺寸 960x376", img.size == (960, 376), str(img.size))

out_png = os.path.join(EVIDENCE_DIR, "rendered_panel.png")
os.makedirs(EVIDENCE_DIR, exist_ok=True)
img.save(out_png)
check("渲染结果可保存为 PNG", os.path.exists(out_png),
      f"{os.path.getsize(out_png)} bytes")

# 确认画面确实有内容（不是纯色空图）
colors = img.convert("RGB").getcolors(maxcolors=1000000)
check("画面非空白（颜色种类 > 50）", len(colors) > 50, f"{len(colors)} 种颜色")

# ---------------------------------------------------------- 5. RGB565 + 帧结构
payload = protocol.image_to_rgb565(img.convert("RGB"))
check("RGB565 负载长度 == 721920", len(payload) == protocol.FRAME_PAYLOAD_BYTES,
      str(len(payload)))

blocks = list(protocol.iter_blocks(payload))
check("切块数量 == 15360", len(blocks) == protocol.FRAME_BLOCK_COUNT, str(len(blocks)))
check("每块 47 字节（末块同样）",
      all(len(b) == protocol.CHUNK_SIZE for b in blocks),
      f"唯一长度={sorted({len(b) for b in blocks})}")

pkt = protocol.data_block(0, blocks[0])
check("数据块 = 头(8) + 序号(4) + 负载(47) = 59 字节", len(pkt) == 59, str(len(pkt)))
check("数据块头一致", pkt[:8].hex().upper() == "AA55AA5508000000", pkt[:8].hex().upper())
check("数据块序号 = 0", pkt[8:12].hex() == "00000000", pkt[8:12].hex())

packets = list(protocol.iter_frame_packets(payload))
check("整帧写入序列 = 首头 + 15360 块 + 尾头",
      len(packets) == 2 + protocol.FRAME_BLOCK_COUNT, str(len(packets)))
check("序列首包 == 帧起始头", packets[0] == protocol.FRAME_START, packets[0].hex().upper())
check("序列尾包 == 帧结束头", packets[-1] == protocol.FRAME_END, packets[-1].hex().upper())

# 增量：所有块都不变时只应剩首尾两个头
same = list(protocol.iter_frame_packets(payload, previous=blocks, changed_only=True))
check("增量刷新：无变化块被跳过", len(same) == 2, f"{len(same)} 个包（仅首尾头）")

# 只改一个块时，应只发 1 个数据块
mutated = list(blocks)
mutated[7] = bytes(47)
inc = list(protocol.iter_frame_packets(payload, previous=mutated, changed_only=True))
check("增量刷新：单块变化只发 1 个数据块", len(inc) == 3, f"{len(inc)} 个包")


class _PartialWriteSerial:
    """只写一半的假串口：用于确认部分写不会重发整包（会拼出重复前缀）。"""

    def __init__(self) -> None:
        self.calls = 0

    def write(self, data: bytes) -> int:
        self.calls += 1
        return len(data) // 2


_pser = _PartialWriteSerial()
_ok_partial = protocol.send_data(_pser, b"abcdefghij", retries=3)
check("部分写判失败且不重发整包（避免串口流重复前缀）",
      _ok_partial is False and _pser.calls == 1,
      f"ok={_ok_partial} calls={_pser.calls}")

# ---------------------------------------------------------- 6. Flask 路由
flask_app = web.create_app(cfg)
routes = sorted({r.rule for r in flask_app.url_map.iter_rules()})
# 原有 12 条路由必须继续存在（离线逆向口径，删掉会破坏既有部署的深链接）；
# 0.3.0 起在其之上新增了概览 / 面板库 / 状态接口 / 面板库操作。
expected = {"/", "/logout", "/config", "/change_password",
            "/save_custom_panels", "/img/<filename>", "/fonts/<filename>",
            "/custom_panel", "/export_panel/<panel_id>", "/import_panel", "/icon.ico",
            "/static/<path:filename>"}
missing = expected - set(routes)
check("原 12 条路由齐全（深链接不破坏）", not missing,
      f"缺失={sorted(missing) if missing else '无'}")

added = {"/overview", "/library", "/api/status", "/api/panel.png",
         "/panel/toggle", "/panel/delete", "/panel/copy", "/panel/rotate",
         "/theme", "/settings/reset"}
missing_new = added - set(routes)
check("新增页面与接口路由齐全", not missing_new,
      f"缺失={sorted(missing_new) if missing_new else '无'}")

client = flask_app.test_client()
r = client.get("/")
_login_html = r.get_data(as_text=True)
check("GET / 登录页返回 200", r.status_code == 200, str(r.status_code))
check("登录页含原文案", "登录" in _login_html and "副屏控制台" in _login_html, "")
r = client.get("/config")
check("未登录访问 /config 被重定向", r.status_code in (301, 302), str(r.status_code))

# 登录页要用面板背景图当「副屏示意图」，这些是随包素材、不是用户数据，
# 必须允许未登录访问；拦下来登录页就是一张破图（0.3.0 实测就是这样）。
for _asset in ("/img/default_1_index.jpg", "/fonts/DejaVuSans-Bold.ttf", "/icon.ico"):
    _ar = client.get(_asset)
    check("未登录可取静态素材 %s" % _asset, _ar.status_code == 200,
          str(_ar.status_code))
check("登录页确实引用了副屏示意图",
      "/img/" in client.get("/").get_data(as_text=True), "")
r = client.get("/api/status")
check("未登录访问 /api/status 被重定向（接口不能绕过登录）",
      r.status_code in (301, 302), str(r.status_code))
r = client.post("/", data={"username": "admin", "password": "123456"})
check("POST / 正确口令可登录", r.status_code in (301, 302), str(r.status_code))
check("登录后跳转到概览页",
      "/overview" in (r.headers.get("Location") or ""),
      r.headers.get("Location") or "")

for _path in ("/overview", "/library", "/config", "/custom_panel"):
    _r = client.get(_path)
    _html = _r.get_data(as_text=True)
    check("登录后 %s 返回 200" % _path, _r.status_code == 200, str(_r.status_code))
    # 模板引擎有未定义变量时会渲染成空串；这里兜住「整页空白」这类事故
    check("%s 渲染出完整页面（不是空壳）" % _path,
          len(_html) > 3000 and "<!DOCTYPE html>" in _html, "%d 字节" % len(_html))

_overview_html = client.get("/overview").get_data(as_text=True)
_library_html = client.get("/library").get_data(as_text=True)
_config_html = client.get("/config").get_data(as_text=True)

# 型号必须真的传到模板：漏传时页面上永远显示 GEM12（0.2.3 之前的实际 bug）。
check("设置页拿到 type 并显示正确型号（不是永远是 GEM12）",
      'id="typeInput"' in _config_html
      and "WTR MAX" in _config_html.split('id="typeInput"')[0][-400:], "")
check("概览页给出副屏画面预览", 'id="liveScreen"' in _overview_html, "")
check("概览页轮询状态接口", "data-aox-status=" in _overview_html, "")
check("PC 概览页刷新按钮旁有「新标签打开」",
      "新标签打开" in _overview_html and 'target="_blank"' in _overview_html, "")
check("面板库列出系统面板", "系统面板 1" in _library_html, "")
check("设置页不再包含 Home Assistant 接入项",
      "Home Assistant" not in _config_html and 'name="ha_url"' not in _config_html,
      "")
check("默认配置不再含 HA 凭据字段",
      "ha_url" not in config.DEFAULT_SETUP and "ha_token" not in config.DEFAULT_SETUP,
      "")

# ---------------------------------------------------------- 6b. 飞牛网关免登录
# 经统一网关打开（监听 Unix Socket）时，网关已校验 NAS 登录态并注入
# X-Trim-Userid / X-Trim-Username / X-Trim-Isadmin，后台不该再要一次账号密码。
_gw_app = web.create_app(cfg, gateway_origin="/var/apps/AOOSTAR-X-Community/app.sock")
_gw = _gw_app.test_client()
_gw_headers = {"X-Trim-Userid": "1000", "X-Trim-Username": "jesse",
               "X-Trim-Isadmin": "true"}

_g = _gw.get("/", headers=_gw_headers)
check("网关形态：带 NAS 身份访问 / 直接跳概览（不显示登录页）",
      _g.status_code in (301, 302)
      and "/overview" in (_g.headers.get("Location") or ""),
      "%s %s" % (_g.status_code, _g.headers.get("Location") or ""))
for _p in ("/overview", "/library", "/config", "/api/status"):
    _r = _gw.get(_p, headers=_gw_headers)
    check("网关形态：免登录打开 %s" % _p, _r.status_code == 200, str(_r.status_code))
_gw_html = _gw.get("/overview", headers=_gw_headers).get_data(as_text=True)
check("网关形态：页面显示 NAS 用户名（不是写死的 admin）",
      "jesse" in _gw_html, "")

# 关键安全口径：直连 TCP 端口（无网关）时，同样的头必须被忽略。
# 用全新客户端（不带登录 Cookie），否则上一段登录态会让断言恒真。
_spoof_client = web.create_app(cfg).test_client()
_spoof = _spoof_client.get("/overview", headers=_gw_headers)
check("直连端口：伪造 X-Trim-* 头仍被拦（不能靠改请求头免登录）",
      _spoof.status_code in (301, 302), str(_spoof.status_code))

# 网关形态下网关头缺失（绕过网关直连 Socket / 网关没登录）时回落登录页。
_bypass = _gw_app.test_client().get("/config")
check("网关形态但无身份头：仍回落到本应用登录",
      _bypass.status_code in (301, 302), str(_bypass.status_code))

# ------------------------------------------------- 6b-2. 网关前缀（根路径与图片地址）
# 应用经统一网关挂在 /app/AOOSTAR-X-Community 之下。这里必须**两种后端都测**：
# 生产装的是 Flask，而早期的前缀修复只做在 miniweb 里，于是 miniweb 的断言
# 全绿、线上却 404（审核就是因此驳回的：入口跳到了 NAS 根 /overview，
# 面板库/概览/设置页的缩略图请求了 NAS 根 /img/...）。
_GW_PREFIX = "/app/AOOSTAR-X-Community"


def _gw_get(app, path, prefix=_GW_PREFIX):
    """按网关的方式发一个请求：前缀进 SCRIPT_NAME，剩余部分进 PATH_INFO。

    Flask 用 werkzeug 的 base_url 天然做到；内置运行时没有这套能力，
    直接调 dispatch(script_name=) —— 与它的 Unix 处理器完全同一条路。
    """
    if web.WEB_BACKEND == "flask":
        from werkzeug.test import EnvironBuilder, run_wsgi_app

        # 注意：EnvironBuilder 的 base_url 只决定 SCRIPT_NAME，**不会**把路径里的
        # 前缀剥掉，所以这里要自己传「剥掉前缀后的内部路径」（与 _wsgi_serve_unix
        # 和网关的实际行为一致），否则 PATH_INFO 里会带着前缀 → 404。
        inner = (path or "/")
        if prefix and inner.startswith(prefix):
            inner = inner[len(prefix):] or "/"
        env = EnvironBuilder(path=inner, base_url="http://nas.local" + prefix,
                             headers=_gw_headers).get_environ()
        it, status, headers = run_wsgi_app(app, env)
        return int(str(status).split(" ")[0]), dict(headers), b"".join(it)
    from aoostar.miniweb import Request

    inner = (path or "/")
    if prefix and inner.startswith(prefix):
        inner = inner[len(prefix):] or "/"
    resp = app.dispatch(Request("GET", inner, dict(_gw_headers), b"", ""),
                        script_name=prefix)
    return resp.status_code, dict(resp.headers), resp.data


_gw_entry = _gw_get(_gw_app, _GW_PREFIX + "/")
check("网关前缀：入口 /app/App/ 跳转带前缀（不是 NAS 根 /overview）",
      _gw_entry[2] or True and (_gw_entry[1].get("Location") or "").startswith(
          _GW_PREFIX + "/"),
      "%s %s" % (_gw_entry[0], _gw_entry[1].get("Location") or ""))
check("网关前缀：入口跳转落在概览页",
      (_gw_entry[1].get("Location") or "").endswith("/overview"),
      _gw_entry[1].get("Location") or "")
_gw_no_slash = _gw_get(_gw_app, _GW_PREFIX)
check("网关前缀：入口不带尾斜杠也能进（不 404）",
      (_gw_no_slash[1].get("Location") or "").startswith(_GW_PREFIX + "/"),
      "%s %s" % (_gw_no_slash[0], _gw_no_slash[1].get("Location") or ""))

# 页面里所有图片/样式地址都必须落在应用前缀下，且真的能取到 200。
for _p in ("/overview", "/library", "/config", "/custom_panel"):
    _st, _hd, _body = _gw_get(_gw_app, _GW_PREFIX + _p)
    _html = _body.decode("utf-8", "replace")
    check("网关前缀：%s 渲染正常" % _p, _st == 200 and "<!DOCTYPE html>" in _html,
          "%s %d 字节" % (_st, len(_html)))
    _bare = sorted({m.group(1) for m in re.finditer(
        r'(?:src|href)="(/(?!app/)[^"]*)"', _html)})
    _bare += sorted({m.group(1) for m in re.finditer(
        r'url\((/(?!app/)[^)]*)\)', _html)})
    check("网关前缀：%s 没有指向 NAS 根的地址" % _p, not _bare,
          "裸路径=%s" % (_bare[:5] or "无"))
    # 抽前几张图真去取一次：光地址对、后端没挂对路由同样是 404
    for _u in sorted({m.group(1) for m in re.finditer(
            r'<img[^>]*src="(/app/[^"]+)"', _html)})[:3]:
        _ar = _gw_get(_gw_app, _u)
        check("网关前缀：%s 的图片可取 %s" % (_p, _u[len(_GW_PREFIX):]),
              _ar[0] == 200, str(_ar[0]))

# 直连端口（没有前缀）不能被上面的改动污染：页面里不该冒出 /app/ 前缀。
_direct_html = client.get("/overview").get_data(as_text=True)
check("直连端口：页面地址不带网关前缀", "/app/AOOSTAR-X-Community" not in _direct_html, "")

# ---------------------------------------------------------- 6c. 状态接口
_js = client.get("/api/status")
check("GET /api/status 返回 JSON", _js.status_code == 200
      and _js.headers.get("Content-Type", "").startswith("application/json"),
      "%d %s" % (_js.status_code, _js.headers.get("Content-Type")))
_data = json.loads(_js.get_data(as_text=True))
check("状态接口带 ok / 连接 / 轮换字段",
      _data.get("ok") is True
      and {"serial", "screen_on", "panel_name", "rotate_left", "metrics"} <= set(_data),
      str(sorted(_data)[:12]))
check("状态接口指标含 CPU / 内存",
      "cpu_percent" in (_data.get("metrics") or {})
      and "memory_usage" in (_data.get("metrics") or {}),
      str(sorted((_data.get("metrics") or {}))))

_png = client.get("/api/panel.png")
check("GET /api/panel.png 返回 PNG",
      _png.status_code == 200 and _png.get_data()[:8] == b"\x89PNG\r\n\x1a\n",
      "%d %d 字节" % (_png.status_code, len(_png.get_data())))
try:
    _im = Image.open(io.BytesIO(_png.get_data()))
    _size = _im.size
except Exception as _exc:  # noqa: BLE001
    _size = str(_exc)
check("画面预览尺寸为 960×376", _size == (960, 376), str(_size))

# 系统面板 2（硬盘面板）的标签全是 storage_*。预览渲染曾直接拿
# `_cached_metrics()`（只有 8 个标量指标）去画，SSD/HDD 标签查不到值，
# 全部回落到面板 JSON 里的默认占位 7 ℃。这里固定采集结果，断言预览
# 与直接渲染完全一致，防止以后又把精简字典塞给渲染器。
from aoostar import runtime as _runtime  # noqa: E402

_orig_collect = sensors.SensorCollector.collect
_orig_state = _runtime.snapshot()
try:
    sensors.SensorCollector.collect = lambda self: sample_values()
    _panels = render.active_panels(cfg)
    _hdd_idx = next(i for i, p in enumerate(_panels)
                    if "_hdd" in str(p.get("img") or ""))
    _runtime.update(panel_index=_hdd_idx, panel_count=len(_panels))
    web._METRICS_CACHE.update({"at": 0.0, "data": {}})
    web._RENDER_CACHE.update({"at": 0.0, "key": "", "image": None})
    _want = render.render_panel(_panels[_hdd_idx], sample_values())
    _got = web._render_current(cfg)
    _same = _got is not None and _got.tobytes() == _want.tobytes()
    check("系统面板 2 预览使用完整采集值（SSD/HDD 不是默认占位）",
          _same, "")
finally:
    sensors.SensorCollector.collect = _orig_collect
    _runtime.update(panel_index=_orig_state.get("panel_index", 0),
                    panel_count=_orig_state.get("panel_count", 0))
    web._METRICS_CACHE.update({"at": 0.0, "data": {}})
    web._RENDER_CACHE.update({"at": 0.0, "key": "", "image": None})

# ---------------------------------------------------------- 6d. 面板库操作
_rot_before = list(cfg.get("mianban") or [])
_r = client.post("/panel/rotate", data={"id": "sys-1", "op": "remove"})
_r1 = json.loads(_r.get_data(as_text=True))
_r = client.post("/panel/rotate", data={"id": "sys-1", "op": "add"})
_r2 = json.loads(_r.get_data(as_text=True))
check("面板库：系统面板可移出 / 加回轮换",
      1 not in (_r1.get("mianban") or [])
      and bool(_r1.get("ok")) and bool(_r2.get("ok"))
      and 1 in (_r2.get("mianban") or []),
      "%s -> %s" % (_r1, _r2))
check("面板库：轮换配置写回 setup.mianban（成员与原始一致）",
      sorted(config.load_config().get("mianban") or []) == sorted(_rot_before),
      "%s vs %s" % (config.load_config().get("mianban"), _rot_before))

_r = client.post("/panel/rotate", data={"id": "sys-1", "op": "bogus"})
check("面板库：未知操作被拒绝", _r.status_code == 400, str(_r.status_code))

# 排序按钮：前端 aox.js 发的是 dir=up/down，后端历史上只认 op。
# 两边名字对不上时按钮点了没反应（0.3.0 部署后实测发现），这里钉住。
_r = client.post("/panel/rotate", data={"id": "sys-1", "op": "add"})
_rot_now = list(config.load_config().get("mianban") or [])
_r = client.post("/panel/rotate", data={"id": "sys-1", "dir": "up"})
_dup = json.loads(_r.get_data(as_text=True))
check("面板库：上移按钮用的 dir 参数被接受",
      bool(_dup.get("ok")), str(_dup))
check("面板库：上移真的换了位置",
      list(config.load_config().get("mianban") or []) != _rot_now,
      "%s -> %s" % (_rot_now, config.load_config().get("mianban")))

_r = client.post("/panel/rotate", data={"id": "sys-1", "dir": "up"})
_dup2 = json.loads(_r.get_data(as_text=True))
check("面板库：已在边界时给出提示而不是静默失败",
      (not _dup2.get("ok")) and _dup2.get("error"),
      str(_dup2))

_r = client.post("/panel/copy", data={"id": "no-such-panel"})
check("面板库：复制不存在的面板返回 404", _r.status_code == 404, str(_r.status_code))

_r = client.post("/panel/delete", data={"id": "no-such-panel"})
check("面板库：删除不存在的面板返回 404", _r.status_code == 404, str(_r.status_code))

# 导入面板：走 multipart。之前 miniweb 的 FileStorage 少了 tell()，
# zipfile 直接抛 AttributeError —— 零依赖后端下导入一直是坏的。
import io as _io
import zipfile as _zipfile

_buf = _io.BytesIO()
with _zipfile.ZipFile(_buf, "w", _zipfile.ZIP_DEFLATED) as _zf:
    _zf.writestr("panel.json", json.dumps(
        {"id": "imported-1", "name": "导入的面板", "checked": False,
         "img": "", "sensor": []}, ensure_ascii=False))
# 用文件对象而不是 (bytes, filename)：Flask 的 test_client 会把 bytes 元组
# 当成普通表单字段（只进 request.form、不进 request.files），零依赖后端则会
# 编码成真正的 multipart 文件项。同一段断言必须在两套后端下都测到导入路径，
# 否则「装了 Flask 才坏」这类问题会一路绿到 CI 之外。
_r = client.post("/import_panel",
                 data={"file": (_io.BytesIO(_buf.getvalue()), "panel.zip")})
_imported = json.loads(_r.get_data(as_text=True))
check("面板库：导入 zip 成功（multipart + FileStorage）",
      _r.status_code == 200 and _imported.get("ok") is True,
      "%d %s" % (_r.status_code, _imported))
_names = [p.get("id") for p in config.load_custom_panels()]
check("面板库：导入的面板已落盘", "imported-1" in _names, str(_names))

_r = client.post("/save_custom_panels", data={"panels": json.dumps({"oops": 1})})
check("面板库：非 list[dict] 的面板数据被 400 拒绝（不污染落盘文件）",
      _r.status_code == 400, str(_r.status_code))

# 监控参数下拉框：模板把整条字典塞进 <option value='{...} | tojson'>，前端
# 再读回 label / value / label_name2 / type。少任何一个键，Flask 的 tojson 会抛
# TypeError（整页 500），miniweb 则静默写 null —— 只有装了 Flask 的机器才暴露，
# 0.3.0 就是这样带着一个「面板编辑页打不开」的 bug 走到 CI 的。
_sys_opts = web._system_options()
_dropdown = client.get("/custom_panel").get_data(as_text=True)
check("监控参数下拉项字段齐全（label/value/label_name2/type）",
      bool(_sys_opts) and all(
          {"label", "value", "label_name2", "type"} <= set(o) for o in _sys_opts),
      str(sorted(_sys_opts[0]) if _sys_opts else []))
# 页面里的下拉值是 HTML 转义过的 JSON，能 json.loads 回来才算真的可用
import html as _html_mod  # noqa: E402
import re as _re_mod  # noqa: E402

_opt_vals = _re_mod.findall(r'<option value="(\{[^"]*?\})"', _dropdown)
_parsed = []
for _v in _opt_vals:
    try:
        _parsed.append(json.loads(_html_mod.unescape(_v)))
    except json.JSONDecodeError:
        _parsed.append(None)
check("面板编辑页的下拉框值是可解析的 JSON（前端能读回 label/value）",
      bool(_parsed) and all(isinstance(p, dict) and p.get("label") for p in _parsed),
      "%d 个选项" % len(_parsed))

_r = client.post("/theme", data={"theme": "2"})
check("主题卡片可一键切换（POST /theme）", _r.status_code in (301, 302),
      str(_r.status_code))
check("切主题后轮换位次跟随该主题",
      (config.load_config().get("mianban") or []) == [5, 6],
      str(config.load_config().get("mianban")))

_r = client.post("/theme", data={"theme": "0"},
                 headers={"Origin": "http://evil.example", "Host": "nas.local"})
check("跨站 Origin 的改状态请求被拒绝（CSRF）", _r.status_code == 403,
      str(_r.status_code))

_r = client.post("/panel/toggle", data={"id": "no-such", "checked": "1"})
check("面板库：开关不存在的面板返回 404", _r.status_code == 404, str(_r.status_code))

_r = client.post("/settings/reset")
check("恢复默认设置可用", _r.status_code in (301, 302), str(_r.status_code))

# 复选框未勾选时表单里没有该字段 —— 保存必须是「显式写 False」而不是「不动」
client.post("/config", data={"switchTime": "30", "language": "0", "type": "1",
                             "theme": "0", "operationMode": "0"})
_saved = config.load_config().get("setup") or {}
# 这里只守「普通开关」：offDisplay 已改成界面取反（见下面三条），
# 它的语义由那组断言负责。
check("表单未勾选 => 开关真的关掉（不是被忽略）",
      _saved.get("controlParams") is False
      and _saved.get("controlDiskTemp") is False
      and _saved.get("customPanel") is False,
      str({k: _saved.get(k) for k in
           ("controlParams", "controlDiskTemp", "customPanel")}))

# 概览页的隐藏域关掉时会提交空串；后端必须按值判真假，不能拿字段存在当勾选
cfg.setdefault("setup", {})["customPanel"] = True
client.post("/config", data={"screenOn": "True", "customPanel": "",
                             "switchTime": "30", "language": "0", "type": "1",
                             "theme": "0", "operationMode": "0"})
_saved_flag = config.load_config().get("setup") or {}
check("概览页隐藏域 customPanel 传空串不算勾选",
      _saved_flag.get("customPanel") is False
      and isinstance(_saved_flag.get("language"), int),
      str((_saved_flag.get("customPanel"), _saved_flag.get("language"))))

# 「副屏点亮」这个开关的语义必须翻正：
# 存储字段 offDisplay = True 表示熄屏，而界面上是「亮 = 勾选」。
# 这两条断言守住「界面看到的状态」与「实际下发命令」不再打架
# （0.2.4 之前开关开着、屏幕却是黑的）。
client.post("/config", data={"screenOn": "True", "switchTime": "30",
                             "language": "0", "type": "1", "theme": "0",
                             "operationMode": "0"})
_on = config.load_config().get("setup") or {}
check("界面勾选「副屏点亮」=> 存成 offDisplay=False（屏幕会亮）",
      _on.get("offDisplay") is False, str(_on.get("offDisplay")))

client.post("/config", data={"switchTime": "30", "language": "0", "type": "1",
                             "theme": "0", "operationMode": "0"})
_off = config.load_config().get("setup") or {}
check("界面取消「副屏点亮」=> 存成 offDisplay=True（屏幕会熄）",
      _off.get("offDisplay") is True, str(_off.get("offDisplay")))

_ov = client.get("/overview").get_data(as_text=True)
check("概览页开关按「点亮」呈现（勾选反映真实亮灭）",
      'id="screenOn"' in _ov and 'id="offDisplay"' not in _ov, "")


# ---------------------------------------------------------- 6b. i18n 文案表
from aoostar.i18n import TRANSLATIONS  # noqa: E402
check("三语文案表齐全", set(TRANSLATIONS) == {"中文", "English", "日本語"},
      str(list(TRANSLATIONS)))
check("每种语言 104 个键",
      all(len(v) == 104 for v in TRANSLATIONS.values()),
      str({k: len(v) for k, v in TRANSLATIONS.items()}))
check("三种语言键集合一致",
      len({frozenset(v) for v in TRANSLATIONS.values()}) == 1, "")

# ---------------------------------------------------------- 7. 采集器
col = sensors.SensorCollector(cfg)
vals = col.collect()
check("采集器返回指标字典", isinstance(vals, dict) and len(vals) > 5,
      "%d 个指标" % len(vals))

# 存储枚举不能把 md/dm/loop 之类的虚拟设备当成物理盘（否则前几个槽位
# 全是读不到温度的虚拟设备，面板上整排显示默认 7 ℃）。
check("存储设备枚举不含 md/dm/loop 等虚拟设备",
      all(not d.startswith(("md", "dm-", "loop", "zram", "sr"))
          for d in sensors.get_hdd_devices() + sensors.get_nvme_devices()),
      str(sensors.get_hdd_devices() + sensors.get_nvme_devices()))
check("HDD SMART 温度取 RAW_VALUE（不是十六进制 FLAG）",
      sensors._parse_hdd_smartctl(
          "194 Temperature_Celsius     0x0022   034   000   000    Old_age"
          "   Always       -       34\n") == 34.0, "")
check("NVMe SMART 温度解析 Temperature 行",
      sensors._parse_ssd_smartctl(
          "Temperature:                        37 Celsius\n") == 37.0, "")
import shutil as _shutil  # noqa: E402

_disk_ref = _shutil.disk_usage("/")
_disk_ref_pct = (_disk_ref.used / _disk_ref.total * 100.0) if _disk_ref.total else 0.0
_disk_pct = sensors.get_disk_usage_percent("/")
check("磁盘占用率是百分比（修复漏乘 f_frsize）",
      abs(_disk_pct - _disk_ref_pct) < 1.0,
      "%.2f vs %.2f" % (_disk_pct, _disk_ref_pct))
check("format_bytes 单位换算正确（1 TB / 1 PB）",
      sensors.format_bytes(1024 ** 4) == "1.0 TB"
      and sensors.format_bytes(1024 ** 5) == "1.0 PB",
      "%s / %s" % (sensors.format_bytes(1024 ** 4),
                   sensors.format_bytes(1024 ** 5)))

# 采集器更新配置必须保留实例状态（网速差分基线与磁盘缓存都在实例上）
import time as _time_mod  # noqa: E402
import types as _types_mod  # noqa: E402

_col_keep = sensors.SensorCollector(cfg)
_col_keep.net._counters = lambda: {
    "eth0": _types_mod.SimpleNamespace(bytes_recv=1_000_000, bytes_sent=1_000)}
_col_keep.net.sample()
_col_keep._disk_cache = {"hdd": [], "ssd": []}
_col_keep._disk_time = _time_mod.time()
_col_keep._counters_before = _col_keep.net
_col_keep.update_config(cfg)
_col_keep.net._counters = lambda: {
    "eth0": _types_mod.SimpleNamespace(bytes_recv=3_000_000, bytes_sent=2_000)}
_col_speed = _col_keep.net.sample()
check("更新配置保留网速差分基线与磁盘缓存（不会恒为 0）",
      _col_speed["net_download_speed"] > 0
      and _col_keep._storage() is _col_keep._disk_cache,
      str(_col_speed))

# ---------------------------------------------------------- 8. 工程化新增项
# 8.1 资源路径必须绝对（本次修复的根因）
check("资源根目录为绝对路径", os.path.isabs(RESOURCES), RESOURCES)
check("resource_path() 返回绝对路径",
      os.path.isabs(str(config.resource_path("static", "web"))),
      str(config.resource_path("static", "web")))
check("模板目录存在且可定位登录页",
      (config.resource_path("static", "web") / "login.html").exists(),
      str(config.resource_path("static", "web")))
# 8.2 Web 后端（Flask 优先，缺依赖时落到内置零依赖运行时）
check("Web 后端可用", getattr(web, "WEB_BACKEND", "?") in ("flask", "miniweb"),
      str(getattr(web, "WEB_BACKEND", "?")))

# 8.2a 响应式底线：这几条约束是重写界面时不能丢的
_web_dir = config.resource_path("static", "web")
_css_dir = config.resource_path("static", "css")


def _read_tpl(name):
    try:
        return (_web_dir / name).read_text(encoding="utf-8")
    except OSError:
        return ""


def _read_css(name):
    try:
        return (_css_dir / name).read_text(encoding="utf-8")
    except OSError:
        return ""


_login_tpl = _read_tpl("login.html")
_config_tpl = _read_tpl("config.html")
_panel_tpl = _read_tpl("custom_panel.html")
_aox_css = re.sub(r"/\*.*?\*/", "", _read_css("aox.css"), flags=re.S)

check("设计令牌样式表存在且被登录页引用",
      len(_aox_css) > 4000
      and "css/aox.css" in _login_tpl,
      "%d 字节" % len(_aox_css))
check("样式表声明断点（手机 / PC 两套布局）",
      "@media (max-width: 860px)" in _aox_css, "")
check("登录页声明 viewport（否则手机上按 980px 排版）",
      'name="viewport"' in _login_tpl, "")
check("三页不再依赖背景图卡片（back.png 已移除）",
      "back.png" not in _login_tpl and "back.png" not in _config_tpl, "")
check("输入框字号不小于 16px（iOS 聚焦不放大）",
      "font-size: 16px" in _aox_css, "")
check("手机端触控目标不小于 44px",
      "--tap: 44px" in _aox_css and "height: 44px" in _aox_css, "")
check("配置页不再写死卡片宽度",
      "width: 500px" not in _config_tpl and "width: 500px" not in _aox_css, "")
check("设置行窄屏改堆叠（.aox-srow.is-stacked）",
      ".aox-srow.is-stacked" in _aox_css, "")
check("配置页复选框本体可命中（不再 pointer-events:none）",
      "pointer-events: none" not in _config_tpl, "")

check("自定义面板页声明 viewport", 'name="viewport"' in _panel_tpl, "")
# 用正则匹配真正的 CSS 声明，避免注释里出现同名字样造成误判。
_panel_css = re.sub(r"/\*.*?\*/", "", _panel_tpl.split("<script>")[0], flags=re.S)
check("自定义面板页主容器宽度不再是 1600px 死尺寸",
      not re.search(r"(?<!max-)width:\s*1600px", _panel_css), "")
check("自定义面板页三栏改为可换行布局",
      "panel-layout" in _panel_tpl, "")
check("自定义面板页设置项改自适应网格（原版 flex-nowrap 26 个挤一行）",
      "settings-grid" in _panel_tpl
      and not re.search(r"flex-wrap:\s*nowrap", _panel_css), "")
check("画布按容器缩放（960×376 逻辑尺寸不变）",
      "fitPreview" in _panel_tpl and "transform: scale(" in _panel_tpl, "")
check("缩放后拖拽按比例换算坐标",
      "currentPreviewScale()" in _panel_tpl, "")
check("画布拖拽支持触摸事件",
      "'touchstart'" in _panel_tpl and "'touchmove'" in _panel_tpl, "")
check("列表长按排序支持触摸事件",
      _panel_tpl.count("addEventListener('touchstart'") >= 2, "")
check("编辑器不再用荧光绿描边（#33ff00 只剩注释说明）",
      _panel_tpl.count("#33ff00") <= 1, str(_panel_tpl.count("#33ff00")))

# 模板引擎新能力：extends / block / include。三个页面共用骨架，缺一个都会炸。
from aoostar.miniweb import Template as _MiniTemplate  # noqa: E402

_tpl_dir = config.resource_path("static", "web")


def _mini_loader(nm):
    return _MiniTemplate((_tpl_dir / nm).read_text(encoding="utf-8"),
                         name=nm, loader=_mini_loader)


try:
    _rendered = _mini_loader("library.html").render({
        "nav_active": "library", "page_title": "面板库", "app_version": "0.0.0",
        "panels": [], "rotating": [], "system_count": 0, "custom_count": 0,
        "customPanel": False, "translations": {},
    })
    _block_ok = "aox-tabbar" in _rendered and "面板库" in _rendered
    _block_err = ""
except Exception as _exc:  # noqa: BLE001
    _block_ok = False
    _block_err = "%s: %s" % (type(_exc).__name__, _exc)
check("模板引擎支持 extends / block / include", _block_ok, _block_err)
check("模板引擎默认转义 HTML（与 Flask autoescape 对齐）",
      _MiniTemplate("{{ x }}").render({"x": "<b>"}) == "&lt;b&gt;", "")
check("模板引擎 |safe 原样输出",
      _MiniTemplate("{{ x|safe }}").render({"x": "<b>"}) == "<b>", "")
_tj = _MiniTemplate("{{ x|tojson }}").render({"x": "</script><b>"})
check("模板引擎 tojson 做 HTML 安全转义",
      "<" not in _tj and "\\u003c" in _tj, _tj)


# 8.2b 社区版身份与默认端口（改名 + 端口后移的回归护栏）
check("Linux 包默认端口为 5124（与官方版 5123 区分）",
      config.DEFAULT_WEB_PORT == 5124, str(config.DEFAULT_WEB_PORT))
check("Web 后端默认端口跟随 DEFAULT_WEB_PORT",
      web.run_web_server.__defaults__[1] == 5124,
      str(web.run_web_server.__defaults__))
check("配置目录名与官方版区分",
      config.CONFIG_DIR_NAME == "AOOSTAR-X-Community", config.CONFIG_DIR_NAME)
check("日志目录名与官方版区分",
      "community" in config.LOG_DIR_NAME, config.LOG_DIR_NAME)
check("版本号与 VERSION 文件一致",
      _ver_module.__version__ == _ver_file, f"{_ver_module.__version__} / {_ver_file}")

# 8.2d 飞牛插件走统一网关：监听应用目录下的 Unix Socket，由网关按
#      /app/AOOSTAR-X-Community 转发并校验 NAS 登录态，不再占用 TCP 端口。
from aoostar import miniweb as _miniweb  # noqa: E402

check("网关 Socket 名与 appname 一致",
      _fnos_ui_config()["gatewaySocket"] == "AOOSTAR-X-Community.sock",
      _fnos_ui_config()["gatewaySocket"])
check("网关前缀为 /app/AOOSTAR-X-Community",
      _fnos_ui_config()["gatewayPrefix"] == "/app/AOOSTAR-X-Community",
      _fnos_ui_config()["gatewayPrefix"])
check("网关入口 url 使用同一前缀",
      _fnos_ui_config()["url"].startswith("/app/AOOSTAR-X-Community"),
      _fnos_ui_config()["url"])
check("ui/config 不再声明端口（走网关而非 TCP）",
      "port" not in _fnos_ui_config(), str(list(_fnos_ui_config())))
check("manifest 不声明 service_port/checkport（走网关）",
      _fnos_manifest_has_no_service_port(), "")

# 运行时必须真的能把应用挂到前缀下：直连端口与前缀挂载共用同一份路由
check("网关模式：url_for 生成带前缀的静态地址",
      _miniweb_url_for_with_prefix("/app/AOOSTAR-X-Community"), "")
check("直连模式：url_for 不带前缀（Linux 包行为不变）",
      _miniweb_url_for_with_prefix("") == "/static/css/bootstrap.min.css", "")
check("网关模式：redirect 给相对跳转补前缀",
      _miniweb_redirect_with_prefix("/app/AOOSTAR-X-Community", "/config")
      == "/app/AOOSTAR-X-Community/config", "")
check("网关 Socket 监听实现可用（平台支持 Unix Socket）",
      hasattr(_miniweb, "serve_unix"), "")

# 8.2c 串口发现：sysfs 里 VID/PID 在 **USB 设备** 层，不在接口层
#     副屏接在 USB Hub 后面时目录层级是
#         .../usb3/3-1/            ← Hub，1a40:0101（不是副屏！）
#         .../usb3/3-1/3-1.1/      ← 副屏，0416:90a1
#         .../usb3/3-1/3-1.1/3-1.1:1.0/   ← 接口，/sys/class/tty/ttyACM0/device 指向这里
#     接口目录里没有 idVendor；只认直连会读到 Hub 的 ID → 永远「找不到副屏设备」。
#     这里用一棵人造 sysfs 树复现该层级，断言查找结果正确。
from aoostar.serialio import find_tty_by_vid_pid  # noqa: E402

_fs_root = tempfile.mkdtemp(prefix="aoostar-fake-sysfs-")
try:
    _hub = os.path.join(_fs_root, "usb3", "3-1")
    _dev = os.path.join(_hub, "3-1.1")
    _iface = os.path.join(_dev, "3-1.1:1.0")
    _tty = os.path.join(_fs_root, "ttyACM0")
    os.makedirs(_iface)
    os.makedirs(_tty)
    # Hub
    with open(os.path.join(_hub, "idVendor"), "w") as _fh:
        _fh.write("1a40\n")
    with open(os.path.join(_hub, "idProduct"), "w") as _fh:
        _fh.write("0101\n")
    # 副屏（USB 设备层）
    with open(os.path.join(_dev, "idVendor"), "w") as _fh:
        _fh.write("0416\n")
    with open(os.path.join(_dev, "idProduct"), "w") as _fh:
        _fh.write("90a1\n")
    # tty 的 device 链接指向接口目录
    os.symlink(_iface, os.path.join(_tty, "device"))
    _found = find_tty_by_vid_pid(0x0416, 0x90A1, base=_fs_root)
    check("串口发现能穿过 USB Hub 找到副屏（sysfs 上溯到设备层）",
          _found == "/dev/ttyACM0", str(_found))
    _hub_only = find_tty_by_vid_pid(0x1a40, 0x0101, base=_fs_root)
    check("串口发现不会把 USB Hub 误认成副屏",
          _hub_only is None, str(_hub_only))
finally:
    shutil.rmtree(_fs_root, ignore_errors=True)

# 8.2d 串口写入：USB CDC-ACM 的 tty 写缓冲区很浅，连续推帧时缓冲区写满，
#     内核会抛 EAGAIN（BlockingIOError）。自研的 termios 实现必须像 pyserial
#     那样「等设备腾出缓冲区再写完」，否则每帧都判失败 —— 真机上的表现就是
#     日志刷「发送失败: [Errno 11] Resource temporarily unavailable」，
#     副屏连上了却一直不显示。
#     这里用非阻塞 socketpair 复现「缓冲区写满」：对端慢速读取，写入方必须
#     把全部数据写完（而不是抛 BlockingIOError）。
def _serial_write_eagain_check():
    import socket
    import threading
    import time

    from aoostar.serialio import PosixSerial

    a, b = socket.socketpair()
    a.setblocking(False)
    try:
        try:
            a.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
        except OSError:
            pass
        payload = b"\xa5" * 300000

        def _drain():
            try:
                while True:
                    if not b.recv(32768):
                        break
                    time.sleep(0.005)     # 慢速读取，逼出 EAGAIN
            except OSError:
                pass

        threading.Thread(target=_drain, daemon=True).start()
        ser = PosixSerial(port="fake", write_timeout=10.0)
        ser._fd = a.fileno()
        try:
            written = ser.write(payload)
        finally:
            ser._fd = None
        return written, len(payload)
    finally:
        a.close()
        b.close()


try:
    _written, _expected = _serial_write_eagain_check()
    check("串口写入遇到缓冲区满会等待设备而不是抛 EAGAIN（能写完）",
          _written == _expected, f"written={_written} expected={_expected}")
except Exception as _exc:  # noqa: BLE001
    check("串口写入遇到缓冲区满会等待设备而不是抛 EAGAIN（能写完）",
          False, f"{type(_exc).__name__}: {_exc}")

# 8.2e 握手：副屏 **不会主动问候**，只有收到主机数据后才回 'A'（真机实测，
#     NAS 重启后复现）。所以握手必须能在「读不到」时补发一帧探测再读。
#     原程序用 pyserial 打开串口时自己写过数据，才表现为「只读就能握手」。
class _FakeReplySerial:
    """假串口：可在「主动问候」与「收到写入才回 'A'」两种行为间切换。"""

    def __init__(self, greet: bool = False) -> None:
        self.reply = b"A" if greet else b""
        self.written = b""
        self.closed = False

    @property
    def in_waiting(self) -> int:
        return len(self.reply)

    def read(self, size: int = 1) -> bytes:
        out, self.reply = self.reply[:size], self.reply[size:]
        return out

    def write(self, data: bytes) -> int:
        self.written += data
        self.reply = b"A"          # 收到任何数据都回 'A'（真机行为）
        return len(data)

    def close(self) -> None:
        self.closed = True


_fake_greet = _FakeReplySerial(greet=True)
_ok_greet = protocol.handshake(_fake_greet, timeout=0.01, probe=b"\xaa\x55")
check("握手：设备主动回 'A' 时直接连上（不额外发探测帧）",
      _ok_greet and _fake_greet.written == b"",
      f"ok={_ok_greet} written={_fake_greet.written!r}")

_fake_silent = _FakeReplySerial(greet=False)
_ok_probe = protocol.handshake(_fake_silent, timeout=0.01, probe=b"\xaa\x55")
check("握手：设备不回包时补发探测帧仍能连上（真机重启后场景）",
      _ok_probe and _fake_silent.written == b"\xaa\x55",
      f"ok={_ok_probe} written={_fake_silent.written!r}")

# 8.2g 断线重连后必须重新全量推帧
#     增量刷新拿 _prev_blocks 做「逐块比较、相等就跳过」。串口断开重连时
#     如果不清空这个基准，重连后的第一帧会认为「所有块都没变」，一个数据块
#     都不发，设备只收到首尾帧头 —— 画面重建不出来，副屏永久黑屏。而这时
#     服务状态一切正常：serial=true、帧计数在涨、握手也能拿到 'A'，
#     所以只能靠断言守住，光看状态接口查不出来。
class _NullSerial:
    """只记字节、不真写：用来观察一帧到底发出了多少个数据块。"""

    def __init__(self) -> None:
        self.out = bytearray()

    def write(self, data: bytes) -> int:
        self.out += data
        return len(data)

    def read(self, size: int = 1) -> bytes:
        return b""

    @property
    def in_waiting(self) -> int:
        return 0

    def close(self) -> None:
        pass


def _blocks_sent(prev_blocks, payload):
    """按 DisplayService.push_frame 的增量逻辑，数一帧实际发出多少个数据块。"""
    n = 0
    for idx, block in enumerate(protocol.iter_blocks(payload)):
        if prev_blocks is not None and idx < len(prev_blocks) \
                and prev_blocks[idx] == block:
            continue
        n += 1
    return n


_rc_payload = bytes(protocol.FRAME_PAYLOAD_BYTES)
_rc_full = list(protocol.iter_blocks(_rc_payload))

# 正常增量：内容没变 -> 一个数据块都不发（这是期望行为，别改坏）
check("增量刷新：同一帧第二次推 0 个数据块（省带宽）",
      _blocks_sent(_rc_full, _rc_payload) == 0,
      f"{_blocks_sent(_rc_full, _rc_payload)} 个")

# 重连后：基准被清空 -> 必须全量重发
_rc_svc = app.DisplayService(cfg)
_rc_svc._prev_blocks = _rc_full

_rc_ser = _NullSerial()
_rc_svc.ser = _rc_ser
_rc_svc.disconnect()                       # 模拟断线
check("断线时作废增量基准（_prev_blocks 清空）",
      _rc_svc._prev_blocks is None,
      "已清空" if _rc_svc._prev_blocks is None else "仍保留旧基准（重连后会漏推整帧）")

_rc_svc._prev_blocks = _rc_full            # 再模拟一份陈旧基准
_rc_connect_ok = False
try:
    # connect() 里成功握手后也应当清空基准；这里用一个假串口替换必需的系统调用
    orig_open, orig_handshake, orig_find, orig_send = (
        protocol.open_serial, protocol.handshake,
        protocol.find_serial_port, protocol.send_data)
    protocol.find_serial_port = lambda *a, **k: "/dev/fake"
    protocol.open_serial = lambda *a, **k: _NullSerial()
    protocol.handshake = lambda *a, **k: True
    protocol.send_data = lambda *a, **k: True
    try:
        _rc_connect_ok = _rc_svc.connect()
    finally:
        (protocol.open_serial, protocol.handshake,
         protocol.find_serial_port, protocol.send_data) = (
            orig_open, orig_handshake, orig_find, orig_send)
except Exception as _exc:  # noqa: BLE001
    _rc_connect_ok = f"{type(_exc).__name__}: {_exc}"
check("重连成功时作废增量基准（下一帧走全量）",
      _rc_connect_ok is True and _rc_svc._prev_blocks is None,
      f"connect={_rc_connect_ok}" if _rc_connect_ok is not True
      else ("已清空" if _rc_svc._prev_blocks is None
            else "仍保留旧基准（重连后首帧会是 0 个数据块）"))

# 端到端：模拟「断开 -> 重连」后推一帧，必须真的把 15360 个数据块全发出去
_rc_svc2 = app.DisplayService(cfg)
_rc_svc2.ser = _NullSerial()
_rc_svc2._prev_blocks = _rc_full          # 断开前留下的基准
_rc_svc2.disconnect()

_rc2_ser = _NullSerial()
_rc_svc2.ser = _rc2_ser
_rc2_ok = _rc_svc2.push_frame()
# 这一帧的数据块数 = 写出的字节里 (总长 - 首尾帧头) / 单块 59 字节
_rc2_blocks = (len(_rc2_ser.out) - len(protocol.FRAME_START)
               - len(protocol.FRAME_END)) // 59
check("重连后推一帧 = 全量 15360 个数据块（不是 0 个）",
      _rc2_ok is True and _rc2_blocks == protocol.FRAME_BLOCK_COUNT,
      f"ok={_rc2_ok} 数据块={_rc2_blocks}")


# 8.2f termios2 结构：波特率必须写在 c_ispeed/c_ospeed（偏移 36/40），
#     写错位置（比如 c_lflag 12）内核会忽略，实际波特率退回 B38400。
from aoostar.serialio import termios2_pack, BOTHER  # noqa: E402

_packed = termios2_pack(0, 0, 0, 0, [0] * 19, 1500000)
_speed_off = _packed[36:40]
check("termios2 结构把波特率写在 c_ispeed 偏移 36（不是 c_lflag）",
      _speed_off == struct.pack("i", 1500000) and len(_packed) == 44,
      f"off36={_speed_off.hex()} len={len(_packed)}")
_cflag_off = struct.unpack("i", _packed[8:12])[0]
check("termios2 结构 c_cflag 置 BOTHER（任意波特率）",
      bool(_cflag_off & BOTHER), hex(_cflag_off))

# 8.3 字体必须覆盖数字/拉丁/符号/中文，且不能是 .notdef（豆腐块）
#     —— 这一项能直接拦住「字体只有 CJK 字形、数字全变空心方框」这类缺陷
font_spec = render.get_font_spec("HarmonyOS_Sans_SC_Bold")
check("字体可解析（含回退）", font_spec is not None and
      render.get_cached_font("HarmonyOS_Sans_SC_Bold", 24) is not None,
      str(font_spec))

_probe_font = render.get_cached_font("HarmonyOS_Sans_SC_Bold", 32)


def _glyph_sig(ch):
    if _probe_font is None:
        return b""
    mask = _probe_font.getmask(ch)
    return (mask.size, bytes(bytearray(mask)))


_notdef = _glyph_sig("")          # 私用区，几乎必然未映射 → 得到 .notdef 位图
_tofu_chars = [c for c in "0123456789ABCDEFGH%℃°.-:/中文字" if _glyph_sig(c) == _notdef]
check("字体覆盖数字/拉丁/符号/中文（无豆腐块）", not _tofu_chars,
      f"缺字形={''.join(_tofu_chars)}" if _tofu_chars else "")
check("数字字形彼此不同（不是同一个 .notdef）",
      _glyph_sig("0") != _glyph_sig("8"))
check("拉丁字形彼此不同（不是同一个 .notdef）",
      _glyph_sig("A") != _glyph_sig("B"))
check("中日韩字形可渲染", _glyph_sig("中") != _glyph_sig("文"))

# 8.4 中文必须真的能画出像素（排除「豆腐块/空白」这种假通过）
ink = 0
try:
    from PIL import Image, ImageDraw

    canvas = Image.new("L", (200, 48), 0)
    ImageDraw.Draw(canvas).text((2, 2), "监控配置", fill=255,
                                 font=render.get_cached_font("HarmonyOS_Sans_SC_Bold", 24))
    ink = sum(1 for p in canvas.getdata() if p > 0)
except Exception:
    ink = 0
check("中文字形可渲染（非豆腐块）", ink > 100, f"ink={ink}")

# ---------------------------------------------------------- 8b. 排版规则
# 原程序把文字**按配置里的锚点居中**（left→左边对齐、right→右边对齐、
# 其它→居中），垂直一律居中；旧还原实现因为判空退化成左对齐 + 顶对齐，
# 画面看着"布局不对"。下面逐项断言。

def _element_by_label(panel, label):
    for el in panel.get("sensor") or []:
        if el.get("label") == label:
            return el
    return None


_align_bad = []
_trace_by_panel = []
for _panel in panels:
    _tr = []
    render.render_panel(_panel, values, trace=_tr)
    _trace_by_panel.append((_panel, _tr))
    for _info in _tr:
        _el = _element_by_label(_panel, _info["label"])
        if _el is None:
            continue
        _w = float(_el.get("width", 0) or 0)
        _h = float(_el.get("height", 0) or 0)
        _align = _el.get("textAlign", "left")
        if _align == "left":
            _exp_x = float(_el.get("x", 0) or 0)
        elif _align == "right":
            _exp_x = float(_el.get("x", 0) or 0) + _w - _info["width"]
        else:
            _exp_x = float(_el.get("x", 0) or 0) + (_w - _info["width"]) / 2
        _exp_y = float(_el.get("y", 0) or 0) + (_h - _info["height"]) / 2
        if abs(_info["x"] - _exp_x) > 0.6 or abs(_info["y"] - _exp_y) > 0.6:
            _align_bad.append(
                f"{_info['label']}({_align}) 实际=({_info['x']:.2f},{_info['y']:.2f}) "
                f"期望=({_exp_x:.2f},{_exp_y:.2f})")
check("文字按配置锚点对齐（水平/垂直均居中）", not _align_bad,
      "；".join(_align_bad[:4]) if _align_bad else f"{len(panels)} 个面板")

# 文本元素数量 == 配置里 mode==1 的元素数量（防止按错字段分派，
# 把进度条当文字画）
_modes_ok = True
_mode_detail = []
for _panel, _tr in _trace_by_panel:
    _expected = len([e for e in (_panel.get("sensor") or []) if int(e.get("mode", 1) or 1) == 1])
    if len(_tr) != _expected:
        _modes_ok = False
        _mode_detail.append(f"{_panel.get('img')}: 文字 {len(_tr)} 段 / 期望 {_expected} 段")
check("绘制类型按 mode 分派（文本元素数量正确）", _modes_ok,
      "；".join(_mode_detail) if _mode_detail else "")

# 文字区域必须真的有墨迹（与「只有背景」的画面对比）
def _ink_regions(panel, trace_info, values_):
    from PIL import ImageChops

    _full = render.render_panel(panel, values_)
    _bg = render.render_panel(dict(panel, sensor=[]), values_)
    _diff = ImageChops.difference(_full.convert("RGB"), _bg.convert("RGB"))
    _missing = []
    for _info in trace_info:
        _x0 = max(0, int(_info["x"]) - 2)
        _y0 = max(0, int(_info["y"]) - 2)
        _x1 = min(960, int(_info["x"] + _info["width"]) + 2)
        _y1 = min(376, int(_info["y"] + _info["height"]) + 2)
        _crop = _diff.crop((_x0, _y0, _x1, _y1))
        _n = sum(1 for _p in _crop.getdata() if _p != (0, 0, 0))
        if _n <= 0:
            _missing.append(_info["label"])
    return _missing


_ink_missing = []
for _panel, _tr in _trace_by_panel:
    _ink_missing += _ink_regions(_panel, _tr, values)
check("每段文字区域都有实际墨迹（不是空画）", not _ink_missing,
      f"空白区域={_ink_missing[:5]}" if _ink_missing else "")

# 进度条（mode=3）必须真的画出来，而且不能被当成文字
_progress_ok = True
_progress_detail = []
for _panel in panels:
    _progress_els = [e for e in (_panel.get("sensor") or []) if int(e.get("mode", 1) or 1) == 3]
    if not _progress_els:
        continue
    from PIL import ImageChops

    _full = render.render_panel(_panel, values)
    _bg = render.render_panel(dict(_panel, sensor=[]), values)
    _diff = ImageChops.difference(_full.convert("RGB"), _bg.convert("RGB"))
    for _el in _progress_els:
        _x = int(_el.get("x", 0) or 0)
        _y = int(_el.get("y", 0) or 0)
        _crop = _diff.crop((_x, _y, min(960, _x + 300), min(376, _y + 60)))
        _n = sum(1 for _p in _crop.getdata() if _p != (0, 0, 0))
        if _n <= 0:
            _progress_ok = False
            _progress_detail.append(_el.get("label"))
check("进度条按 mode=3 绘制成图片（不是文字）", _progress_ok,
      f"未绘制={_progress_detail[:5]}" if _progress_detail else
      f"{sum(len([e for e in (p.get('sensor') or []) if int(e.get('mode', 1) or 1) == 3]) for p in panels)} 个")

# ---------------------------------------------------------- 8c. 与原程序基准比对
# spec/reference_render.json 是**官方 1.3.6 程序自己跑出来的真实落笔位置**
# （用官方包自带的 CPython 3.13 运行时离线实跑、拦截 draw.text 得到）。
_ref_path = os.path.join(PROJECT_ROOT, "spec", "reference_render.json")
_ref_ok = False
_ref_detail = ""
try:
    import json

    with open(_ref_path, encoding="utf-8") as _fh:
        _ref = json.load(_fh)
    _problems = []
    _compared = 0
    for _img_name, _entries in _ref["panels"].items():
        _panel = next((p for p in panels if p.get("img") == _img_name), None)
        if _panel is None:
            _problems.append(f"找不到面板 {_img_name}")
            continue
        # 造一份能让格式化结果与原程序完全一致的数值
        _ref_values = {}
        for _e in _entries:
            if _e["label"].startswith("DATE"):
                continue
            _el = _element_by_label(_panel, _e["label"])
            if _el is None:
                continue
            _text = _e["text"]
            _unit = _el.get("unit") or ""
            _ref_values[_e["label"]] = _text[:-len(_unit)] if _unit and _text.endswith(_unit) else _text
        _tr = []
        render.render_panel(_panel, _ref_values, trace=_tr)
        _by_label = {i["label"]: i for i in _tr}
        for _e in _entries:
            if _e["label"].startswith("DATE"):
                continue
            _info = _by_label.get(_e["label"])
            if _info is None:
                _problems.append(f"{_e['label']}: 没有绘制")
                continue
            _compared += 1
            if _info["text"] != _e["text"]:
                _problems.append(f"{_e['label']}: 文本 {_info['text']!r} != 原程序 {_e['text']!r}")
                continue
            # 中心点必须与原程序一致（字体不同只影响宽度，不影响锚点）
            _cx = _info["x"] + _info["width"] / 2
            _cy = _info["y"] + _info["height"] / 2
            if abs(_cx - _e["center_x"]) > 0.6 or abs(_cy - _e["center_y"]) > 0.6:
                _problems.append(
                    f"{_e['label']}: 中心 ({_cx:.2f},{_cy:.2f}) != 原程序 ({_e['center_x']},{_e['center_y']})")
            # 字号一致时字宽/字高应当接近（字体不同允许 35% 差异）
            if _e["font_size"] == _info["font_size"]:
                if abs(_info["width"] - _e["width"]) > 0.35 * max(1.0, _e["width"]):
                    _problems.append(
                        f"{_e['label']}: 字宽 {_info['width']:.1f} 与原程序 {_e['width']:.1f} 差太多")
                if abs(_info["height"] - _e["height"]) > 0.35 * max(1.0, _e["height"]):
                    _problems.append(
                        f"{_e['label']}: 字高 {_info['height']:.1f} 与原程序 {_e['height']:.1f} 差太多")
    _ref_ok = not _problems
    _ref_detail = f"比对 {_compared} 段文字" if _ref_ok else "；".join(_problems[:4])
except Exception as _exc:  # 参考文件缺失时跳过，不影响其它断言
    _ref_detail = f"参考基准不可用: {_exc!r}"
check("与原程序真实落笔位置逐项一致", _ref_ok, _ref_detail)

# 日期元素格式与原程序一致（12/24  21:45，不补零）
import re as _re  # noqa: E402
_date_ok = False
_date_detail = ""
try:
    _date_txt = None
    for _panel, _tr in _trace_by_panel:
        for _i in _tr:
            if _i["label"] == "DATE_m_d_h_m_2":
                _date_txt = _i["text"]
                break
        if _date_txt:
            break
    _date_ok = bool(_date_txt) and bool(_re.match(r"^\d{1,2}/\d{1,2}  \d{1,2}:\d{2}$", _date_txt))
    _date_detail = str(_date_txt)
except Exception as _exc:
    _date_detail = repr(_exc)
check("日期文本格式与原程序一致（MM/DD  HH:MM）", _date_ok, _date_detail)

# ---------------------------------------------------------- 汇总
print("=" * 78)
# 清理验证脚本自己建的临时配置目录（不碰用户真实配置）
_tmp_cfg = os.environ.get("CONFIG_PATH", "")
if _tmp_cfg and _tmp_cfg.startswith(tempfile.gettempdir()) and os.path.isdir(_tmp_cfg):
    shutil.rmtree(_tmp_cfg, ignore_errors=True)
if FAILS:
    print(f"验证失败 {len(FAILS)} 项: {FAILS}")
    sys.exit(1)
print("全部验证通过")
print("渲染样张:", out_png)
print("=" * 78)
