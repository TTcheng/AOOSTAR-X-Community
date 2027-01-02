# 更新日志

本项目使用**自研版本序列**，从 **0.1.0** 起编号，不沿用官方 AOOSTAR-X 的 1.x 序列
（避免与官方安装包的版本号混淆）。版本号语义遵循语义化版本：

* **0.1.0** —— 社区版首个正式发布版本（改名 + 端口后移 + 画面修复已就绪）。
* **0.2.0** —— 飞牛插件改走统一网关（不再占用 5124 端口）。
* **0.2.1** —— 首个公开发布版本（MIT 开源 + 流水线出制品）。
* 往后的 **0.x.y** 为开发迭代版本；**1.0.0** 留给"与官方行为完全对齐且被实际使用验证"的稳定版。

## 0.3.4（2027-01-02）

### manifest 少了 os_min_version，上架被驳回

应用走飞牛统一网关，但打出来的 `manifest` 里没有 `os_min_version`，低于平台
对统一网关应用的最低要求 `1.1.3100`，审核因此退回。

这个字段其实早就在 `packaging/fnos/store/listing.md` 里写成「上架前还要补」，
但一直停在文档里没落到构建脚本 —— 文档说该补，代码没补，打包时自然不会出现。
现改为在 `tools/build_fpk.py` 的 `MANIFEST_TEMPLATE` 里生成（新增
`OS_MIN_VERSION = "1.1.3100"`），未签名包与签名包共用同一份模板与常量，
不会再漂移；本地只提交 x86 一种架构
（`platform = x86`），因此「所有提交架构」即这一个 manifest。

**守住回归**：`tools/check_packages.py` 新增 `GATEWAY_MIN_OS_VERSION` 与
`_version_tuple()`，对产物里的 manifest 既断言字段存在、也断言数值
`>= 1.1.3100`（只查存在不够 —— 写成 `1.1.24` 照样会被驳回，而按位比较时
`1.1.24 < 1.1.3100` 正是容易看错的地方）。

**复验网关入口**：从签名包解出的真实负载按生产形态（Unix Socket + 网关前缀）
跑一遍，`/app/AOOSTAR-X-Community/` 仍带前缀跳到概览页，四个页面与缩略图全部 200。

## 0.3.3（2026-12-31）

### 经统一网关打开就 404：入口跳到 NAS 根，缩略图也全挂

应用中心点开图标进入 `/app/AOOSTAR-X-Community/`，会被弹到 NAS 根路径的
`/overview` 并 404；面板库、概览、设置页里的缩略图同样在向 NAS 根的 `/img/...`
发请求，整片破图。

根因不是逻辑写错，而是**修在了没在跑的那条路径上**：网关前缀的补全只做在了
`_current_script_name()` 一处，而几处 `redirect("/overview")` 之类的裸绝对路径
没有走它。浏览器把绝对路径解析到 NAS 根，前缀直接丢掉，于是自检全绿、线上整站 404。

**网关前缀（`/app/<appname>`）** 现在统一由 `url_prefix()` 取（读请求帧里的
`script_name`）。在此基础上：

* `prefixed()` 统一补前缀，13 处裸 `redirect("/overview")` 之类的跳转全部改走它 ——
  否则浏览器会把绝对路径解析到 NAS 根，前缀直接丢掉；
* `_image_url()` 改用同一个 `url_prefix()`，面板缩略图也能带上挂载前缀；
* `custom_panel.html` 里 11 处硬编码的 `url(/img/${...})` 改成
  `{{ url_for('serve_image', filename='') }}`，交给模板按当前挂载点生成；
* 网关转发 `/app/<app>`（不带尾斜杠）时剥完前缀是空串，补上归一成 `/`，
  否则匹配不到 `/`。

**守住回归**：`verify.py` 新增「6b-2 网关前缀」一段：入口带/不带尾斜杠都要带前缀
跳到概览、四个页面的图片与样式地址必须落在应用前缀下且真能取到 200、直连端口不能
被污染出 `/app/` 前缀。另用真实 Unix Socket + 真实 HTTP 网关 + 真实 Chromium 过了
一遍：入口停在概览页，7/7 与 10/10 张缩略图 `naturalWidth > 0`，没有请求落到
NAS 根路径。

### 应用图标重做：不再是一个红色 X

旧图标是红底白 X，近乎复刻官方标，而这个包在商店介绍里写明了「非官方社区版」。
新图标画的是一块亮着的副屏：亮青绿底（`#4ceeb4 → #1fb47c`）+ 白屏，屏内一个环形进度
加两条读数（第二条琥珀色点缀），没有外圈描边 —— 飞牛桌面是深色的，亮色块本身就是轮廓。

* 进度环的渐变**沿弧线**从起点到头部由浅到深，头部最实；第一条读数同向。
* 16 / 24 / 32 三档改用简化版（只留白屏），屏内细节不到一个像素宽，缩下去会糊成一片灰。
* 图标不再只有位图：源文件是 `design/src/icon.svg` 与 `icon-small.svg`，
  经 `render_icon.mjs`（无头 Chromium）与 `make_icons.py` 落成 5 个正式文件。
* `icon.ico` 各档由 BMP 改为 PNG 存储（Vista 起支持），体积 188 KB → 29 KB。
* 顺带统一了后台里的配色：侧栏与登录页的品牌标本来就是青绿，现在和应用图标同色系
  （图形仍是字母 X，未改）。

## 0.3.2（2026-12-31）

### 0x0A / 0x0B 语义搞反了，屏幕连上就是全黑（真凶）

**这才是「副屏不亮」的真正原因**，0.3.1 修的那个增量基准只是另一个独立 bug。

`spec/` 阶段把点亮/熄灭标成了「`0x0A` = 开屏、`0x0B` = 关屏」，社区版据此实现。
真机实测是反的：

| 程序 | `setup.offDisplay` | 下发 | 屏幕实际 |
|---|---|---|---|
| 官方版 | `True` | `0x0B` | **亮着正常显示** |
| 社区版（旧） | `False` | `0x0A` | **全黑** |

同一端口、同一帧画面，只把命令换成 `0x0B`，屏幕立刻恢复 —— 语义确证。
现修正为 `CMD_DISPLAY_ON = 0x0B` / `CMD_DISPLAY_OFF = 0x0A`，
并在 `protocol.py`、`spec/PROTOCOL.md`、`spec/REVERSE_REPORT.md` 三处写明纠正经过
（逆向报告原来那句「命令本身是对的，只是提示语反了」是错的：反的是命令映射）。

**为什么这么难查**：这个 bug 让所有间接指标都正常 —— 串口打开成功、握手拿到 `'A'`、
帧计数每秒在涨、`serial=true`、`screen_on=true`，甚至设备也确实收到了全部 906264 字节
画面数据。唯一异常的是「屏不亮」这一个肉眼事实。中途还因为它引发过误判：
把表现当成硬件故障，差点下「换供电或返修」的结论。

**症状识别口诀**：屏黑 + 串口正常 + 帧在推 + 握手正常 → 先怀疑这对命令反了。

### 顺带修正的其它问题

* `_prev_blocks` 在断线重连后没作废（0.3.1 内容，一并保留）。
* `spec/PROTOCOL.md` 命令表、握手步骤、配置表三处 0x0A/0x0B 描述已对齐真机。
* `verify.py` 的协议常量断言同步更新，并加注说明这两个名字按真机实测命名。

## 0.3.1（2026-12-31）

### 副屏永久黑屏但服务一切正常

真机复现：进程活着、串口打开着、`/api/status` 里 `serial=true`、帧计数每秒还在涨，
握手也能拿到 `'A'`，但副屏一点画面都没有。所有自检项都是绿的，光看状态接口查不出来。

原因是串口断开重连后**增量刷新的基准没作废**。`push_frame` 拿 `_prev_blocks` 和上一帧
逐块比较、相等就跳过，以此省掉大部分数据块。设备掉线（USB 假死、hub 短暂失联、驱动
重枚举）时 `disconnect()` 只关了 fd，`_prev_blocks` 还留着断开前那一帧；重连之后若画面
内容没变（静止的监控面板本来就不会变），逐块比较判定「全部未变化」，一帧下来一个数据块
都不发，设备只收到光秃秃的首尾帧头（24 字节），显存重建不出来 —— 永久黑屏。

现改为 `connect()` 成功握手后、以及 `disconnect()` 里都置空 `_prev_blocks`：新建立的
串口上设备显存内容未知，第一帧必须全量重推。

配了 4 条断言守住（`src/verify.py` 8.2g）：增量省带宽的行为不能被改坏（同帧二次推送
仍是 0 个数据块）、断线与重连两条路径都要清空基准、以及端到端 —— 重连后推一帧必须是
完整的 15360 个数据块而不是 0 个。回退修复后最后这条断言会立刻失败。

真机验证：`cdc_acm` unbind（模拟掉线，日志刷「找不到副屏设备」）→ bind 重连 →
`serial` 回 true、帧计数继续增长、副屏画面自行恢复，不再需要重启服务或拔插 USB。

## 0.3.0（2026-12-30）

### 后台界面整体重写：从「钉子户」到真正的控制台

旧界面有三个结构性问题，修了三个版本也修不干净：登录/配置页都套在同一张带
LOGO 与描边框的 `back.png` 上，窄屏必裁边、内容必压框线；配置页把「开关」和
「下拉」硬凑成一行，看不出谁属于谁；面板编辑器 30 多个字段平铺，手机上只能缩放。
这一版按设计稿（`design/` 目录）重写，把问题从结构上消掉。

**页面从 3 页变 5 个入口**

| 旧 | 新 |
|---|---|
| 登录 | 登录 |
| 配置（开关 + 下拉混排） | **概览**（副屏当前画面、轮换、指标 + 常用开关） |
| 自定义面板编辑器 | **面板库**（卡片网格、轮换排序、启用/复制/删除/导入导出） |
| — | **面板编辑**（原编辑器，三栏暗色版，3000 行拖拽逻辑原样保留） |
| — | **设置**（电源模式、Home Assistant、账号安全、备份重置） |

**关键改动**

* **配色与组件**：新增设计令牌样式表 `resources/static/css/aox.css`，单一青绿
  强调色 `#35E0A1`（旧版荧光绿 `#33FF00` 只留色相），1px 细线卡片，58 个内联
  SVG 图标。彻底移除 `back.png` 背景图卡片。
* **响应式**：`<=860px` 折叠为顶栏 + 底部标签栏，所有触控目标 ≥ 44×44，
  输入框字号 ≥ 16px（iOS 聚焦不放大）。四个视口（375/414/768/1440）全无横向溢出。
* **新增状态接口**：`GET /api/status`（连接状态、轮换位次、CPU/内存/网速）、
  `GET /api/panel.png`（实时渲染的当前画面，概览页每 5 秒刷新）。
* **新增面板库操作**：`POST /panel/toggle|delete|copy|rotate`、`POST /theme`、
  `POST /settings/reset`。原有 12 条路由一条没删，深链接不受影响。
* **副屏状态可见**：新增 `src/aoostar/runtime.py`，推帧线程把「连没连上、
  正在放第几张、下次切换还有几秒」写进进程内状态，页面据此显示。

**模板引擎补齐能力**

`miniweb` 之前只支持片段级模板，这版加了 `{% extends %}` / `{% block %}` /
`{% include %}` 与循环里的 `loop` 变量（`index` / `index0` / `first` / `last` /
`length`）。没有这些，五个页面只能把导航栏抄五遍。

**顺手修的真 Bug**

* **`loop` 不展开**：分段控件的 `data-value` 全是空串，选中项无处高亮、
  点击无法回写——表现为「点了主题没反应」。
* **Bootstrap 工具类反噬**：`bootstrap-utilities.css` 自带
  `body{background-color: ... !important}`，会把整页底色刷回 `#212529`，
  任何设计令牌都盖不住。编辑器改为只加载 `bootstrap-grid`（并自备所需的
  十来个工具类）。
* **`.row` 负外边距**：全宽布局里会把页面顶宽 24px 出横向滚动条，已归零。
* **复选框点不动 / 取消勾选不生效**（0.2.4 修过一半）：新界面用
  「视觉隐藏但可聚焦」的开关，取消勾选会显式写 `False`。

**验证**

`make verify` 从 99 项扩到 **123 项**，新增覆盖：新路由、登录跳转、四个页面
都能渲染出完整页面（防整页空白）、状态接口字段、画面预览尺寸、面板库
增删改查的 404/400 分支、主题切换后轮换位次跟随、`loop` 变量、模板继承。

**新增工具**

* `tools/webui-shoot.mjs` —— 给真服务拍照（PC + 手机双视口），自动报告横向溢出。
* `tools/webui-probe-overflow.mjs` —— 定位横向溢出的具体元素。
* 删除 6 个只服务于旧背景图卡片的临时脚本。

### 部署到真机时又发现两个 bug（同日修复）

0.3.0 装到 WTR MAX 上实测，暴露了两个「光看代码看不出来」的问题：

**1. 「开启屏幕」这个开关是反的**

存储字段叫 `offDisplay`，`True` 表示**熄屏**（`app.py` 里据此下发
`DISPLAY_OFF`）。但界面上那个开关写的是「开启屏幕」，于是出现
「开关是绿的、副屏是黑的」。

这是从原程序沿用的语义陷阱，0.2.x 一直存在，只是旧界面不显示副屏状态
所以没人发现；新界面有实时画面预览，一眼就看出对不上。

改法：**UI 层翻正，存储格式不变**（不破坏老配置兼容）。界面上的开关改叫
「副屏点亮」，勾选 = 亮；提交时后端翻回 `offDisplay = not screenOn`。
`verify.py` 加三条断言守住这个映射。

**2. 改开关不会真的下发命令**

`offDisplay` 只在串口连接那一次被读取，之后用户改设置只写了 JSON，
推帧循环根本没重新下发 `DISPLAY_ON` / `DISPLAY_OFF`——表现为
「配置改了、页面状态变了、屏幕没动」。

改法：`DisplayService` 记住上次下发的亮灭状态，主循环每轮调
`sync_screen_power()`，发现与配置不一致就补发命令并更新运行期状态。
实测日志出 `副屏熄灭` / `副屏点亮` 两行，双向即时生效。

### 部署后逐项实测，又抓出四个 bug

装到真机上按「先 UI 后功能」逐项测，发现的问题都出在代码审查看不出来的地方。

**1. 所有图标都是黑的、看不见**

`aox.js` 用 `div.innerHTML` 把图标雪碧塞进文档。HTML 解析器不认识
`<symbol>`，会把它当未知 HTML 元素，**丢掉 viewBox / fill / stroke 这些
SVG 属性** —— 图标退化成默认黑色描边的空路径，在深色底上等于隐形。

表现是面板库的「上移 / 下移」按钮只有空框、删除按钮的 × 看不见。

修法：改用 `DOMParser` 按 XML 解析后整体插入文档；雪碧里每个 symbol
也补上自己的 `fill` / `stroke`（`<use>` 的 shadow tree 不继承外层 CSS）。
58 个图标现在全部正常。

**2. 面板库的上移 / 下移按钮是死的**

前端发 `dir=up`，后端只认 `op=up`，两边名字对不上 → 点按钮返回
「未知操作」，排序永远不变。

修法：后端两个名字都认，前端两个都发；到边界时给出明确提示而不是静默失败。

**3. 导入面板在零依赖后端下一直是坏的**

`miniweb` 的 `FileStorage` 少了 `tell()`，`zipfile` 直接抛
`'FileStorage' object has no attribute 'tell'`。装了 Flask 时正常，
没装 Flask（NAS 上默认）就必然失败。

修法：`FileStorage` 补齐 `tell` / `readable` / `writable` / `seekable`；
`TestClient` 也支持 `data={"file": (bytes, "x.zip")}`，测试才能覆盖这条路径。

**4. 编辑器的属性面板掉到页面最下面**

设计稿是「元素列表 | 画布 | 属性面板」三栏并排，但 `#childSettingsPanel`
在 DOM 里是 `.card-body` 的兄弟节点（原本在页面最下面）。改用 grid +
`grid-area` 把它挪到右栏，不动 DOM 结构（那 3000 行 JS 依赖
`getElementById('childSettingsPanel')`）。同时给属性面板固定高度 + 内部滚动，
字段多的时候不再把整页撑高。

**验证**

`make verify` 126 → **131 项**：新增导入面板的 multipart 往返、上移的
`dir` 参数、边界提示。

### 登录页的副屏示意图是破图

用户截图报的：登录页那张「副屏画面示意」显示成破图占位符。

根因是会话守卫只放行 `/static/` 开头的路径，`/img/` 和 `/fonts/` 被拦下
重定向到登录页——而 `/img/` 正是这张示意图的来源。登录页本身不需要登录，
它要用的素材却要登录，于是图永远加载不出来。

`/img/`（面板背景图）与 `/fonts/`（字体）都是随包素材、不是用户数据，
一并放行；`/icon.ico` 同理（网关模式下路径带前缀，按后缀判断）。
页面与 `/api/*` 仍然要求登录态。

`verify.py` 131 → **135 项**：新增三条「未登录可取静态素材」与一条
「登录页确实引用了示意图」。

### 通过飞牛网关打开时免登录

从飞牛桌面点图标进来，第一眼又是登录页——可网关明明已经校验过 NAS 登录态，
还注入了 `X-Trim-Userid` / `X-Trim-Username` / `X-Trim-Isadmin`，等于让用户
在同一台机器上登录两次。

改法：`create_app(config, gateway_origin=...)`，只由 `run_web_server()` 在
**监听 Unix Socket 时**填这个参数。

* 有 `X-Trim-Userid` → 直接放行，`/` 也已经改成「已登录就跳概览」（以前不带
  判断，永远渲染登录页）。侧栏和「设置 → 账号安全」显示 NAS 用户名，
  自动退出一行改成「跟随 NAS」（应用侧的 30 分钟超时只约束直连端口的登录）。
* 没有网关头（绕过网关直连 Socket / 网关没登录）→ 退回本应用登录页，并提示
  「请从飞牛桌面打开」。
* **直连 5124 端口时网关标志为空**，同样的 `X-Trim-*` 头一律无视，仍是账号密码
  登录——这条边界有断言兜住，防止以后被改成「看头就放行」。
* 免登录时「注销」回到概览并提示去飞牛桌面注销 NAS（应用侧注销不掉网关身份，
  假装注销只会让用户以为已经退出）；「修改密码」照常可用，只校验密码本身。

顺带给 `miniweb` 补了 `context_processor()`（框架原有能力里缺这一环），
两个后端才都能把 `current_user` / `gateway_mode` 注入所有模板。

**验证**

`make verify` 135 → **143 项**：新增网关免登录 200、`/` 跳概览、页面显示 NAS
用户名、伪造头在直连端口无效、网关头缺失回落登录等 8 条。另外用真 Unix Socket
+ `curl --unix-socket` 实测过三种请求（无头 302 / 带头 200 / `/` 302→/overview）。

### 源码包别再夹带用户配置（发版前拦下）

0.3.0 第一次打源码包时，`build_src.py` 的排除表只有「构建产物 / 依赖 / git」，
于是 `.pkgtest/`（55 MB，一份解包出来的整程序）、`.backup-tmp/`、`.ui-shots/`、
`.webui-check/`、`.webui-shots/`、`.uitest-cfg/`、`design/{pages,shots}/`
全被收了进去，源码包从 20 MB 涨到 **51 MB**。

体积还不是最要紧的：`.backup-tmp/.aox-config-backup.tgz` 里是**部署前备份的
用户配置**——`Monitor3.json` 带着账号口令，另有三天的 `app.log`。这个包挂在
Release 上就是公开下载。

改法：顶层点目录一律不收（`.github` 例外），另外排除 `design/{pages,shots}/`
与 `*.log`；`check_packages.py` 补两条断言（不含临时目录、不含
`Monitor3.json` / `*.log`），package 校验 110 → **112 项**。重打后源码包
**23.9 MB / 197 个条目**，与 0.2.4（20 MB / 152）同一量级。

### 装了 Flask 才暴露的两个 bug（CI 抓到，本地一直绿）

本地和 NAS 都没装 Flask，验证一直走内置 `miniweb`；CI 装了 Flask（requirements
里是可选依赖，流水线会 `pip install -r`），两个后端行为不同之处当场炸出来。

**1. 面板编辑页在 Flask 下整页 500**

模板把监控参数整条字典塞进 `<option value='{{ {...} | tojson }}'>`，前端再读回
`label` / `value` / `label_name2` / `type`。`_system_options()` 只给了前三个，
`option.label_name2` 在 Flask 里是 `Undefined`，Jinja 的 `tojson` 直接抛
`TypeError: Object of type Undefined is not JSON serializable`。

miniweb 的 `tojson` 会把 Undefined 静默转成 `null`，所以页面「能打开」，
只是那个选项永远匹配不上——两个后端一个崩、一个哑，都不对。

改法：`_system_options()` 补齐 `label_name2`（整机指标为空串）与
`type`（数据源类型，这里都是 1=整机指标）。

**2. 断言里的上传写法只对 miniweb 成立**

`client.post("/import_panel", data={"file": (_buf.getvalue(), "panel.zip")})`
在 miniweb 下会被编成真正的 multipart 文件项，在 Flask（Werkzeug）下 bytes
元组被当成普通表单字段——只进 `request.form`、不进 `request.files`，于是
后端返回「缺少文件」。也就是说这条断言从来没测到 Flask 的导入路径。

改法：断言统一用文件对象（`_io.BytesIO(...)`），并把 miniweb 的 multipart
编码器也补上对文件对象的支持，两边都对同一个写法给出相同结果。

**验证**

`make verify` 143 → **145 项**（新增下拉项字段齐全、下拉值可被 `json.loads`
读回），并且**两套后端各跑一遍**：`python3 src/verify.py`（miniweb）与
`pip install -r requirements.txt` 后的 `python3 src/verify.py`（Flask）都是 145 项全过。
CI 的 3.9 / 3.11 / 3.13 三档也正是这么分的。

**升级注意**

登录成功后现在跳 `/overview`（原来跳 `/config`）。`/config` 仍然可用，
只是变成了「设置」页。

飞牛插件升级要先 `appcenter-cli stop` + `uninstall` 再装新包：
`install-fpk` 对已安装的同名包会静默跳过（报 success 但文件没换）。
配置目录 `/usr/local/apps/@appconf/AOOSTAR-X-Community/` 在卸载时保留。

### 轮换到系统面板 2 全是默认值（7 ℃ / 98.0 ℃）

用户截图报的：概览页「副屏画面」轮到系统面板 2（硬盘面板）时，
SSD/HDD 全显示 `7 ℃`、主板 `98.0 ℃`，一模一样都是面板 JSON 里的占位值。

**1. 预览渲染拿错了字典（主因）**

`/api/panel.png` 走 `_render_current()` → `_cached_metrics()`。后者是给
状态接口挑出来的 8 个标量指标（CPU/内存/网速等），**所有 `storage_*` 标签
（以及 `memory_Temperature` / `gpu_core`）都不在里面**，渲染器查不到值
就回落到 `element.value`，于是整屏都是默认占位。物理副屏走的是另一条
`SensorCollector.collect()` 完整字典，所以只有网页预览这样。

改法：缓存改成存**完整采集结果** `_cached_values()`，`_cached_metrics()`
只负责再挑出状态接口要的几项；`_render_current()` 用完整字典渲染。

**2. 采集侧：虚拟盘混进硬盘槽位 + 温度源太依赖外部工具**

* `get_hdd_devices()` 之前把所有带 `queue` 的 `/sys/block/*` 都当硬盘，
  `md0..md4` 这些 RAID 阵列排在前面，占满 HDD1–HDD5 槽位且读不到温度，
  真盘被挤到后面。恢复原程序口径：只认 `^sd[a-z]+$` 且 `rotational=1`，
  排除 removable / USB；NVMe 独立按 `^nvme[0-9]+n[0-9]+$` 枚举。
* 温度读取原来只认 Python `sensors` 模块（NAS 上没装）和 `smartctl`，
  没有用内核 `/sys/class/hwmon`。现在硬盘/NVMe/内存/GPU 都优先读 hwmon
  （drivetemp / nvme / spd5118 / amdgpu），`smartctl` 作为兜底并补上
  `/usr/sbin` 等路径查找；同时修了 ATA 温度把十六进制 FLAG 当数值的解析
  错误（应取 `RAW_VALUE`）。
* `get_disk_usage_percent()` 漏乘 `f_frsize`，占用率算成 0.01% 级；
  一并修正。

真机（WTR MAX）实测采集结果：HDD `sda 34℃ / sdb 36℃ / sdd 25℃`，
NVMe `37.85℃ / 35.85℃`，内存 `42.75℃`，GPU `53℃`。本机没有暴露
主板温度传感器（hwmon 里只有 k10temp/amdgpu/spd5118/nvme/drivetemp），
`motherboard_temperature` 仍为 `None`，面板继续显示占位；有 nct/it87 等
SuperIO 芯片的机器会走新加的 hwmon 兜底。

**验证**

`make verify` 145 → **150 项**：新增「系统面板 2 预览使用完整采集值」
（固定样本对比像素）、虚拟设备过滤、HDD/NVMe SMART 解析、磁盘占用率口径。

### 移除 Home Assistant 接入

设置页删掉 Home Assistant 卡片（服务地址 / 长期令牌），后台不再保存这两个字段；
采集器里的 `HomeAssistantClient`（以及可选的 `requests` 调用）一并删除，
默认配置模板和 Linux 包说明里的 `ha_url` / `ha_token` 也清掉。旧配置里残留的
凭据会在下次在设置页保存时顺手移除。

`make verify` 150 → **152 项**：新增「设置页不再包含 Home Assistant 接入项」和
「默认配置不再含 HA 凭据字段」。

### PC 概览页增加「新标签打开」

PC 页头刷新按钮旁新增「新标签打开」按钮（`target="_blank"`），手机端顶栏不变。
图标雪碧补了 `i-external`。

`make verify` 152 → **153 项**：新增概览页按钮断言。

## 0.2.4（2026-12-29）

### 修三个真 Bug：型号显示、复选框点不动、配置页超出框线

**1. 型号永远显示 GEM12**

`config_view` **从来没把 `type` 传给模板**，所以模板里的
`{{ 'WTR MAX' if type == 1 else 'GEM12' }}` 里 `type` 是未定义值，
恒走 else 分支。配置里 `setup.type` 明明是 `1`（WTR MAX），页面却显示 GEM12。

这个 bug 从原版沿袭下来，我前几轮重写时也没发现。修法：`config_view` 补传
`type`，并加 `_int_or()` 把配置里的值稳妥转成 int（表单回写与老配置
会混用字符串和数字，不转换的话 `type == 1` 这类比较会静默失配）。

顺带修了 POST 处理里的两个同类问题：

* 复选框未勾选时表单里根本没这个字段，原来只在字段存在时写入，
  导致「取消勾选 → 保存」不生效；现在显式写 False；
* `type` / `operationMode` / `theme` / `language` 统一存成 int。

**2. 复选框点不动**

两层原因叠加：

* `.form-check-input` 用了 `clip` + `pointer-events: none`，输入框本体根本无法命中；
* HTML 把 `<input>` **嵌在 `<label>` 内部**，而 CSS 用
  `.form-check-input:checked + .form-check-label::after`（相邻兄弟）画选中方块——
  选择器永远不匹配，所以即使状态变了，**勾选后也没有任何视觉反馈**，
  看起来就像点不动。

修法：`<input>` 移到 `<label>` 之前成为兄弟；输入框改成 `opacity: 0` 覆盖在
方块位置上（仍可点击、仍有 `for` 关联）。实测点击后 `checked` 切换、
`::after` 出现 12px 的绿色方块。

**3. 配置页表单超出背景框线**

config 卡片原来是 `min-height: 380px` + 靠内容撑高，手机上内容最低点到 **94.7%**，
正好压在内框上横线（93.3%–94.3%）上。改成和登录页同一套安全区模型：
`--head-h: 15%` / `--foot-h: 11%` 两段 flex 留白。实测内容最低点降到
**90%–91%**，三个宽度均在内框内。

### 登录页上边超出（图二）

LOGO 实测占卡片高度 **5%–14%**，其下装饰线到 **23%**；上一版 `--head-h: 13%`
不够，标题与「用户名」标签压到了 LOGO 上。改为 `--head-h: 23%`，
header 用固定 `flex-basis` 而不是靠文字撑高（文字会把 13% 撑到 17.5%）。
实测 header 精确占 0%–23%，用户名从 27.6% 起，LOGO 完整无遮挡。

`make verify` 新增 4 项断言（95 → 99 项）：型号显示、checkbox 兄弟关系、
输入框可命中、config 安全区。

## 0.2.3（2026-12-29）

### 修登录按钮压在背景内框横线上

上一版把背景图改成整图铺满后，LOGO 与左右框线回来了，但按钮盖住了内框的
下横线。原因是之前只按「卡片比例」缩放，没有按背景图里**内框的实际位置**排版。

实测 `back.png` 的纵向关键坐标（1500×1200）：

| 元素 | 位置 |
|---|---|
| LOGO 区 | y ≈ 7.5% – 13% |
| 表单可用区 | y ≈ 16% – 92.5% |
| 内框上横线 | y ≈ **93.3% – 94.3%** |
| 内框下横线 | y ≈ **96.0% – 96.9%** |

375px 下按钮底部当时到 **96.17%**，正好压在下横线上；同时卡片内容
`contentBottomPct` 是 **100.07%**，说明内容已经溢出卡片——靠调边距碰运气不可靠。

改法：

* 卡片保留 `aspect-ratio: 5 / 4`（贴合图片比例）并加 `min-height: 280px`；
* 用 `--head-h: 13%` / `--foot-h: 13%` 两段 flex 留白，把表单锁在
  「LOGO 行之下、内框横线之上」的安全区里，底部留 6% 余量；
* 表单区改用 `flex: 1 1 auto` + `min-height: 0` 吃掉剩余高度并垂直居中。
  这里踩了一个坑：`padding` 的百分比是按**宽度**算的，不能拿来控制纵向留白，
  一开始那样写完全没有效果。

实测（CDP 驱动 Chrome）六个宽度，按钮底部距内框横线的余量：

| 宽度 | 按钮纵向 | 距横线余量 |
|---|---|---|
| 320 | 67.3% – 80.2% | 13.1% |
| 360 | 75.9% – 90.1% | 3.2% |
| 375 | 75.7% – 90.0% | 3.3% |
| 390 | 74.6% – 88.3% | 5.0% |
| 412 | 70.2% – 83.7% | 9.6% |
| 430 | 69.2% – 82.1% | 11.2% |

截图逐行核对：卡片内只有两条长绿线（58.8% 与 63.3%，都是按钮自身上下边框），
背景图的内框横线已不再被跨越。

`make verify` 新增 2 项安全区断言（93 → 95 项）。

## 0.2.2（2026-12-29）

### 修手机端登录页背景图裁切（LOGO 与左右框线超出屏幕）

`back.png` 是 1500×1200，图里的 LOGO、左右绿色边框、底部装饰都是**贴着图边**的
（实测：绿色内容水平范围 2.5%–97.7%）。原版用 `background-size: cover`，
在 500×390 这种接近图片比例的卡片上看不出问题；但卡片一旦变成接近正方形
（手机 375px 下是 343×341），`cover` 会按**高度**把图放大到 427×341，
左右各裁掉 42px——LOGO 从 2.5% 起、左侧框线在 4.3%，两者一起被切掉，
于是看到的就是「左上角 logo 和左右框线超出屏幕」。

修法：

* 两个页面的背景图都改为 `background-size: 100% 100%`，整图完整铺满，不裁切；
* 登录卡片加 `aspect-ratio: 5 / 4` 贴合图片比例，避免 `100% 100%` 造成拉伸；
* 卡片内边距改为百分比（原图里的绿框位置是固定比例），并针对 ≤400px、
  ≤340px 两档收紧字号与控件高度，防止内容把卡片撑破比例。

实测（CDP 驱动 Chrome）：320 / 360 / 375 / 390 / 400 / 412 / 414 / 430 px
八个宽度下，卡片比例稳定在 **1.25**、**左右裁切 0px**、内容不撑高；
渲染截图的绿色内容包围盒左右各留 5.4%，框线完整。

`make verify` 新增 3 项背景图断言（90 → 93 项）。

## 未发布

### 换了图标但浏览器还是显示旧的（favicon 没有缓存校验头）

0.3.3 换掉应用图标后，已经装了应用的浏览器里标签页还是那张旧的红底白 X。
代码、路由、`<link rel="shortcut icon">` 的 href、`/icon.ico` 的 200 响应全都正常，
问题在**响应头**：`/icon.ico` 只发了 `Content-Type`，没有任何缓存校验头，
浏览器按启发式规则把这个文件长期缓存住；而图标文件名一直是 `icon.ico` 没变，
地址相同，浏览器就直接用缓存、根本不回源。

现在 `/icon.ico` 带 `ETag`（文件内容 SHA-1 前 16 位）+ `Last-Modified`，
`Cache-Control: no-cache`：图标没变时浏览器回源校验拿到 304（不重传 29 KB），
图标一变立刻生效。`verify.py` 补了 6 条断言守住：三个头都在、带匹配 `If-None-Match`
回 304、304 不带 body。

顺带修掉 CHANGELOG 里 0.3.3 一段的失实描述：那段说「生产包跑的是 Flask、两套 Web
运行时」，但 `web.py` 一直 `from .miniweb import Flask`，`requirements.txt` 只有
Pillow，`verify.py` 也有「Web 后端为内置 miniweb」的断言——Flask 分支早已移除。
按实际根因（裸绝对路径没走 `prefixed()`）重写了那段，不影响结论。

### Web 后台响应式（手机/平板可用）

原版三页是给 1600px 桌面写的，手机上整页横向滚动、画布被裁、触屏拖不动。
这次把布局改成响应式，并给交互补上触摸支持。**副屏协议与画面不受影响。**

* **登录页**：写死 500×390 的卡片改为流式（`max-width: 460px`）；输入框字号
  16px（iOS 聚焦不再放大整页）；按钮热区 30px → 46px；用 `dvh` 而不是 `vh`，
  并处理刘海屏安全区。
* **配置页**：卡片去掉 500px 死宽；导航栏改 `flex-wrap`，三个按钮原先各
  `min-width:120px` 单行放不下（375px 屏上溢出 13px），现在窄屏平分一行；
  设置行在 ≤576px 改为上下堆叠；按钮统一成 `.btn-aox`，去掉十几处重复内联样式。
* **自定义面板页**：主容器去掉 1600px 死宽；设置面板原先把 26 个字段塞进两行
  `flex-nowrap`，改为自适应网格；三栏在 ≤991px 堆叠且画布优先。
* **画布缩放**：`#previewPanel` 的逻辑尺寸保持 960×376（副屏分辨率，坐标都按它存），
  显示层用 `transform: scale()` 等比缩放，外壳高度按缩放比写入。面板改为绝对定位
  脱离布局流，否则 960px 的固定宽度会把父容器撑宽——这是原先 375px 屏上
  溢出 601px 的直接原因。
* **坐标换算**：缩放后屏幕位移要除以缩放比才是画布位移。`startDrag` / `onDrag`
  已按 `__previewScale` 换算，`maxX/maxY` 改用逻辑尺寸。实测触摸拖动 60px 屏幕，
  画布坐标变化 174.55px，与理论上限 60/0.34375=174.55 完全一致。
* **触摸交互**：画布元素拖拽、列表长按排序都补了 `touchstart` / `touchmove` /
  `touchend` / `touchcancel`。注意长按排序里的旧代码用了 `preventDefault()`，
  直接套到 `touchstart` 会把列表纵向滚动锁死，已改为只在鼠标事件上阻止默认行为。

验证（CDP 驱动 Chrome 实测，新增 `tools/webui-*.mjs` 四个脚本）：

| 项 | 改造前 | 改造后 |
|---|---|---|
| `/custom_panel` @375px 横向溢出 | 601px | 0 |
| `/config` @375px 横向溢出 | 13px | 0 |
| 字号 < 16px 的输入控件 | 23 个 | 0 |
| 触控热区 < 36px 的按钮 | 5 个 | 0 |

`make verify` 新增 15 项响应式断言（75 → 90 项），全绿；
`make check`（107 项）与 `make check-render`（7 项）同样通过。

## 0.2.1（2026-12-28）

首个公开版本（MIT）。**运行行为与 0.2.0 完全一致**，本版只动仓库外层与流水线。

### 开源

* **许可**：新增 [`LICENSE`](LICENSE)（MIT，纯文本，GitHub 可识别）与
  [`THIRD-PARTY-NOTICES.md`](THIRD-PARTY-NOTICES.md)——逐项登记官方素材、
  Bootstrap 5.3.5、Noto/DejaVu 字体与运行时依赖的版权与许可，并说明
  HarmonyOS 字体为何不再随包分发。
* **社区**：新增 `CONTRIBUTING.md`、`CODE_OF_CONDUCT.md`、`SECURITY.md`，
  以及 issue（Bug / 功能）与 PR 模板；模板的 `config.yml` 把安全问题与
  部署求助引导到私密渠道与 Discussions。
* **元数据**：`pyproject.toml` 补 `[project.urls]`、`dev` extras、
  License 与 Python 版本 classifier。

### 流水线出制品

* 新增 `.github/workflows/release.yml`：打 `v*` tag 时由流水线
  `make vendor → make dist → make check → make check-render`，
  全绿后把三个包挂到 Release。**不再在本地构建再手动上传**——
  本机到 GitHub 只有 ~34 KiB/s，三个包 70 MB 要传很久，
  本地产物与 CI 产物也无法互相印证。
* 新增 `.github/workflows/ci.yml`、`codeql.yml`、`dependabot.yml`。

### 修掉两个"假绿"

1. **CI 里包的 `vendor/` 是空的**。`check_packages.py` 的 `vendor/PIL` 断言是
   「有 vendor 才查」，于是 CI 一路绿，但产出的包在 fnOS 上（以 root 运行、
   看不到用户 site-packages）会 `ModuleNotFoundError: No module named 'PIL'`。
   CI 与 Release 现在都先 `make vendor` 再构建。
2. **`make_vendor.py` 只探测硬编码路径**（`/usr/lib`、`~/.local/lib/python3.11`），
   GitHub Actions 的 hostedtoolcache 和 venv 都不在里面，于是只打一行警告、
   退出码仍为 0。改为优先用当前解释器的 site-packages
   （`site.getsitepackages` / `sysconfig` purelib），再退回原有路径。

### 顺带修掉的真 Bug

* `src/aoostar/i18n.py` 缺 `from __future__ import annotations`，
  函数签名里的 `int | str` 在 Python 3.9 下模块体求值就抛
  `TypeError: unsupported operand type(s) for |: 'type' and 'type'`。
  `web.py` 在 import 阶段就 import i18n，所以 3.9 上后台根本起不来——
  而 `pyproject.toml` 声明的是 `requires-python = ">=3.9"`。
  这是 3.9 矩阵项真正跑起来之后才暴露的。

### 隐私

* 清掉 `spec/` 里的本机工作目录路径、示例配置里的真实内网 / 公网 IP，
  换成 RFC 5737 保留地址（`192.0.2.0/24`、`203.0.113.0/24`）。

### 校验

`make verify` 75 项、`make check` 107 项、`make check-render` 7 项全通过；
CI 在 Python 3.9 / 3.11 / 3.13 与 CodeQL 上全绿。

## 0.2.0（2026-12-28）

### 飞牛插件改走统一网关（不再占用 5124 端口）

参考 Transmission-SeedArk、deen-music-downloader、fnspacesniffer 的实现，飞牛插件
从「独立端口 + 应用中心写死 URL」改为「应用目录下的 Unix Socket + 统一网关转发」：

* **程序侧**：`aoostar/miniweb.py` 新增 `serve_unix()`（Unix Socket 监听、删残留节点、
  0660 权限）；`url_for()` 与 `redirect()` 支持网关挂载前缀；后台服务在
  `AOOSTAR_X_GATEWAY_SOCK` 存在时监听 Socket，否则仍监听 TCP 5124。
* **接入声明**：`packaging/fnos/ui/config` 改用 `gatewaySocket` =
  `AOOSTAR-X-Community.sock`、`gatewayPrefix` = `/app/AOOSTAR-X-Community`，
  并去掉 `port` / `protocol: http`。
* **清单**：`manifest` 不再声明 `service_port` / `checkport`——走网关的插件不占端口，
  声明了应用中心会去探测一个不存在的端口。
* **生命周期**：`cmd/main` 重写为 Socket 生命周期管理——启动前清残留 Socket、
  传 `AOOSTAR_X_GATEWAY_SOCK` / `AOOSTAR_X_GATEWAY_PREFIX`、等 Socket 真正就绪
  才报成功，超时则回滚进程并写明原因到 `TRIM_TEMP_LOGFILE`；`status` 要求
  「进程在 + Socket 在」才算运行；PID 身份核对兼容 `exec` 之后的
  `python3 .../server/app/main.py` 命令行。
* **模板**：`config.html` / `custom_panel.html` 里 7 处写死路径
  （`/custom_panel`、`/logout`、`/change_password`、`/save_custom_panels`、
  `/import_panel`、`/export_panel/…`、`/img/…`）改为 `url_for`，
  保证在网关前缀下不会跳到网关根目录。
* **验证**：`src/verify.py` 新增 10 项网关断言（Socket 名、前缀、`url_for` 带/不带
  前缀、`redirect` 补前缀、清单无端口）；`tools/check_packages.py` 新增
  manifest、`ui/config`、`cmd/main` 的网关断言，共 99 项全过。

Linux 通用包与 systemd 部署**行为不变**，仍监听 `http://<IP>:5124`。

真机验证（NAS 重装后）：`/app/AOOSTAR-X-Community/` 经网关返回 200，
5124 不再监听，登录 / 配置页 / 保存配置 / 静态资源全流程通过，重启后 Socket 自动重建。

## 0.1.0（2026-12-27）

**社区版首个正式发布**：工程从 `AOOSTAR-X-project` 更名为
**`AOOSTAR-X-Community`**，改用自研版本序列（**0.1.0**），并把默认服务端口
从 5123 改为 **5124**，使社区版能与官方 AOOSTAR-X 插件**并存**、互不抢端口。

### 版本序列

* 版本号来源统一为仓库根的 `VERSION` 文件；`src/aoostar/__init__.py` 的
  `__version__`、`pyproject.toml` 的 `version`、fpk `manifest` 的 `version`、
  三个产物的文件名与文档全部随之同步。
* 验证脚本断言包内 `__version__` 与 `VERSION` 文件一致，防止两处漂移。

### 改名范围（我们的身份）

| 项 | 改前 | 改后 |
|---|---|---|
| 工程目录 | `AOOSTAR-X-project` | `AOOSTAR-X-Community` |
| Linux 包 | `AOOSTAR-X-linux-<ver>.tar.gz` | `AOOSTAR-X-Community-linux-<ver>.tar.gz` |
| Linux 包启动脚本 | `AOOSTAR-X` | `AOOSTAR-X-Community` |
| fnOS appname | `AOOSTAR-X` | `AOOSTAR-X-Community` |
| fnOS 显示名 | AOOSTAR X | AOOSTAR X Community |
| fnOS 负载启动脚本 | `server/AOOSTAR-X` | `server/AOOSTAR-X-Community` |
| fnOS 共享目录 | `AOOSTAR-X`、`AOOSTAR-X/data` | `AOOSTAR-X-Community`、`AOOSTAR-X-Community/data` |
| 源码包 | `AOOSTAR-X-project-<ver>-src.tar.gz` | `AOOSTAR-X-Community-project-<ver>-src.tar.gz` |
| systemd 服务 | `aoostar-x.service` | `aoostar-x-community.service` |
| 系统配置目录 | `/etc/aoostar-x` | `/etc/aoostar-x-community` |
| 用户配置目录 | `~/.config/AOOSTAR-X` | `~/.config/AOOSTAR-X-Community` |
| 运行日志目录 | `<配置目录>/logs` | `<配置目录>/aoostar-x-community-logs` |
| pip 包名 / 命令 | `aoostar-x` | `aoostar-x-community` |
| 后台端口 | 5123 | **5124** |

端口可用 `AOOSTAR_WEB_PORT=5123` 改回官方端口。

官方原版的标识**保持不变**：`spec/` 下的逆向证据、`resources/static/` 与
`resources/sys_img/` 的官方资源、官方字体名（HarmonyOS_Sans_SC*）、
以及文档中描述官方版行为的表述，均按原样保留。

### 其它

* 新增社区版身份护栏断言：默认端口 5124、Web 后端默认端口一致、
  配置与日志目录名区分、版本号与 `VERSION` 文件一致。
* 工程初始化为独立 git 仓库（仓库级 `user.name` / `user.email`），
  `.gitignore` 忽略 `__pycache__`、`build/`、`vendor/`、`dist/`。
* 修正源码包内 fnOS `cmd/*` 钩子丢失可执行位的问题，并加回归断言。

### 真机部署（fnOS）后修复的四处缺陷

0.1.0 的 fpk 已在飞牛 fnOS 上实际安装并联机跑过一次副屏，暴露了四处只有真机
才会出现的问题，均已在 0.1.0 内修掉：

1. **串口发现穿不过 USB Hub** —— `/sys/class/tty/ttyACM0/device` 指向的是 USB
   **接口**目录（`.../3-1/3-1.1/3-1.1:1.0`），接口目录里没有 `idVendor`；
   副屏的 `0416:90a1` 在它的上一级 USB 设备目录（`.../3-1/3-1.1`）里，而再上一级
   `3-1` 是 Hub（`1a40:0101`）。旧实现只认直连，读到的是 Hub 的 ID，永远找不到
   副屏（日志刷「找不到副屏设备」）。现改为从接口目录逐级上溯（最多 6 级），
   找到同时含 `idVendor` + `idProduct` 的 USB 设备层。
2. **串口写入遇到 EAGAIN 整帧失败** —— USB CDC-ACM 的 tty 写缓冲区很浅，连续推帧
   时缓冲区写满，内核直接抛 `EAGAIN`。自研的 termios 实现把它当成致命错误，
   于是每帧都判失败（日志刷「发送失败: [Errno 11] Resource temporarily
   unavailable」）。现按 pyserial 的阻塞语义处理：`EAGAIN` 时 `select` 等 fd 可写
   （最长 `write_timeout`），把数据写完再返回。
3. **CLI 装不上新版包** —— fnOS 的 `appcenter-cli` 遇到「带卸载向导」的应用会拒绝
   CLI 卸载（只提示 `please uninstall it from Web UI`），导致无法用命令行替换
   已安装的旧包。现去掉 `wizard/uninstall`，`cmd/uninstall_init` 默认保留配置、
   需要删配置时用 `TRIM_UNINSTALL_DELETE=1` 卸载。
4. **重启后握手失败，一帧都推不出去** —— 真机实测：副屏 **不会主动问候**，只有
   收到主机发过去的数据之后才回一个 `'A'`。原程序用 pyserial 打开串口时
   pyserial 自己会写数据，所以表现为「只读就能握手」；自研的 termios 实现不写，
   机器重启后串口缓冲区是空的，于是永远握手失败 —— 表现为进程活着、端口在听、
   副屏不亮。现保留「先读」的原语义，读不到时补发一帧设备认识的命令做探测
   （探测帧就用马上要下发的开/关屏命令），再读一次；两条路径都能拿到 `'A'`。
   顺带修好 `struct termios2` 的打包布局：波特率原先写在偏移 12（那是 `c_lflag`），
   内核直接忽略，实际波特率停在 B38400，与原程序的 1 500 000 不符。

四处都补了回归断言（人造 sysfs 树找 Hub 后面的副屏；非阻塞 socketpair 慢速读
对端逼出 `EAGAIN`；假串口模拟「收到写入才回 A」的握手；termios2 波特率偏移），
旧实现会被这些断言拦下。

---

## 0.0.x —— 开发迭代期（未发布）

下面三条是社区版成型前的开发迭代记录。当时为了对照官方包，版本号临时沿用了
官方序列（1.4.0 / 1.4.1 / 1.5.0）；正式发布时统一改用自研序列，
它们对应的自研编号记为 0.0.1 / 0.0.2 / 0.0.3。

### 0.0.3（原 1.5.0，2026-12-27）

**整体改名 + 默认端口后移**（即 0.1.0 的主体内容，此处不重复）。

### 0.0.2（原 1.4.1，2026-12-27）

**副屏画面修复**：上一版的渲染有两个真问题，用户在副屏上直接看得到。

### 根因（以官方 1.3.6 程序为基准定位）

把官方安装包里的 PyInstaller 运行时解出来，离线跑起**原程序**并拦截
`draw.text` 调用，拿到原程序自己的真实帧与每一段文字的真实落笔位置
（存进 `spec/reference_render.json`），据此逐项校对：

1. **数字/英文全是豆腐块**：随包字体用的是 Droid Sans Fallback，
   它的字形表里**根本没有拉丁字母和数字**，所有 ASCII 字符都落到同一个
   .notdef（空心方框），画面上只有背景图自带的 "°C / CPU / RAM / GPU:" 还能看。
   → 改用 **Noto Sans CJK SC Bold**（SIL OFL 1.1，可再分发），覆盖中文/数字/英文/℃。
2. **文字没有按锚点居中**：原程序的水平对齐是
   `left → x`、`right → x + width − w`、其它 → `x + (width − w) / 2`，
   垂直一律 `y + (height − h) / 2`；配置里 `width/height` 是 0 时即"以 (x, y) 居中"。
   旧还原实现写成 `align == "center" and w`，判空后**所有文字都变成左对齐 + 顶对齐**
   —— 这才是旧样张"布局乱"的真正原因，与字体无关。
3. **绘制类型分派字段搞错**：原程序按元素的 `mode` 分派（1=文本 2=扇形 3=进度条
   4=指针），`type` 是数据源类型（1=整机 2=存储）。旧实现用 `type` 分派，
   把进度条当文字画。

### 其它同步修正

* 文字宽度改为与原程序同口径：Σ 字形前进宽度 × 字号 / unitsPerEm；
  文字高度 = (hhea.ascent − hhea.descent) × 字号 / unitsPerEm
  （直接读字体文件的 head/hhea 表，不需要额外依赖 fontTools）。
* 元素画在**独立透明图层**上、按墨迹包围盒裁剪后再合成（原程序的 composite_layers）。
* 背景图只在尺寸不是 960×376 时才 LANCZOS 缩放（旧实现每次都重采样，背景发虚）。
* 数值格式对齐原程序 `format_value`（整数位溢出用 '9' 兜底、小数位不补前导零）。
* 速率单位改回原程序口径：1000 进制、`≥100` 用整数、否则一位小数。
* 日期元素由程序实时生成，格式同原程序 `MM/DD  HH:MM`。
* **背景图缓存污染**：背景图带缓存，直接拿去 alpha 合成会把缓存对象改掉，
  同一进程里第二次渲染会拿到"画过字的背景"。现在合成前先复制。

### 验证补强（44 → 54 项）

新增：字体字形覆盖（数字/拉丁/符号/中文都不得是 .notdef）、数字与拉丁字形彼此不同、
文字按锚点对齐、绘制类型按 `mode` 分派、每段文字区域都有实际墨迹、
进度条按图片绘制、**与原程序真实落笔位置逐项一致**、日期格式一致。

另加 `tools/check_render.py`（`make check-render`）：把两个包解开，用**包内自带的**
resources 渲染，与 `evidence/rendered_panel.png` 比 sha256 —— 专门防
"工程里渲染正常、打包后字体没带上"。

离线样张改用**固定时刻**（`sample.SAMPLE_NOW`），保证 PNG 逐字节可复现。

### 0.0.1（原 1.4.0，2026-12-25）

由 AOOSTAR-X 1.3.6 官方安装包的只读逆向产物工程化重建。协议、画面格式、
12 条 Web 路由、三语文案与官方版保持一致。

### 工程化

* 源码拆成 `aoostar` 包（protocol / config / sensors / render / web / app /
  i18n / miniweb / serialio / sample），带版本号与 `pyproject.toml` 元数据。
* 一条命令构建两种包：`./build.sh`（或 `make dist`）→ Linux tar.gz + fnOS `.fpk`
  + 工程源码包；`make verify` 跑实现验证，`make check` 校验三个产物的结构。
* 保留逆向工具链与证据（`tools/`、`spec/`），验证脚本迁入工程。

### 修复

* **资源路径相对化导致的三项失败**：`resource_path()` 一律返回绝对路径，
  并新增 `AOOSTAR_RESOURCES`（打包场景）；`AOOSTAR_CARCHIVE` 仍兼容。
  原还原包 README 第 4 步用相对路径会失败 3 项（登录页 / 配置页 / 模板查找），
  现在 44 项验证全部通过。
* 仅后台模式（`AOOSTAR_DISABLE_SERIAL=1`）下服务会立刻退出：补上运行标志位。
* 退出路径 `NameError: fcntl`：`fcntl` 提到模块级导入。
* Linux 包产物名被循环变量覆盖（曾生成 `remove_service.sh.tar.gz`）。
* fnOS 负载里的启动脚本指向不存在的 `server/app/main.py`。
* 产物结构校验脚本的顶层目录判断写错（tar 成员名不带尾斜杠）。
* 安装包内文件权限沿用源目录的 000 模式，非 root 用户读不了：构建时归一化。
* **打包后启动脚本丢掉可执行位**：`_normalize_modes()` 把无扩展名的启动脚本
  （`AOOSTAR-X`、`cmd/*`）降成 0644；现改为保留已有可执行位，fnOS 的 `cmd/*`
  显式 0755（与官方包的 0755 一致）。
* 源码包条目重复 2–5 次且泄漏 `__pycache__`：改为只收文件、排除缓存、
  显式设置权限（14.6 MB → 4.8 MB）。

### 新增能力

* **零依赖 Web 运行时** `miniweb.py`：Flask 不可用时用标准库实现 Flask/Jinja
  子集，保证无 pip / 无外网的 NAS 上后台界面照常可用；装了 Flask 则优先用 Flask。
* **零依赖串口实现** `serialio.py`：pyserial 不可用时用 `termios2` + `BOTHER`
  设置 1 500 000 bps，并按 VID/PID 从 sysfs 找设备节点。
* **采集兜底**：psutil 不可用时改读 `/proc/stat`、`/proc/meminfo`、`/proc/net/dev`。
* **字体兜底**：官方 HarmonyOS 字体不可再分发，改用 Droid Sans Fallback（Apache-2.0），
  并做字体名映射，保证中文正常渲染。
* 离线自检入口：`python3 src/main.py --render out.png`（不连串口渲染样张）。
* `vendor/` 机制：把 Pillow 等依赖随包携带（飞牛以 root 运行，看不到用户 site-packages）。

### 已知未做

* 后台口令仍明文存储与比对；Web 仍监听 `0.0.0.0:5123`，无 TLS/CSRF。
* 整帧仍按 15 360 次 write 下发，未做批量写优化。
* 生成的 `.fpk` **未签名**（官方由天钡用开发者证书签名）。