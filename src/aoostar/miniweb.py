"""零依赖 Web 运行时（Flask / Jinja2 的最小子集实现）。

为什么需要它
------------
原程序用 Flask + Jinja2 打包。飞牛 NAS 上运行的插件无法 `pip install`，
而通用 Linux 包也经常落在没有外网的机器上。为了让本工程产出的安装包
**开箱即用**，这里内置一套只用标准库的等价实现：

* ``Flask``      —— 路由、请求上下文、会话、测试客户端、静态文件；
* ``render_template`` —— Jinja2 子集模板引擎（见下方「支持的语法」）。

``aoostar.web`` 的策略是：**能装 Flask 就用 Flask**（与原程序行为一致），
装不了就自动落到本模块。两套实现共用同一份 ``web.py`` 与同一批模板，
验证脚本的 38 项断言对两者都成立。

支持的模板语法
--------------
``{{ expr }}`` / ``{% if %}{% elif %}{% else %}{% endif %}`` /
``{% for a, b in items %}{% endfor %}`` / ``{% with x = expr %}{% endwith %}`` /
``{% set x = expr %}``；表达式支持字面量、列表、字典、属性/下标访问、
函数调用、过滤器（``tojson`` / ``forceescape`` / ``escape`` / ``default`` /
``length`` / ``upper`` / ``lower`` / ``int`` / ``float`` / ``join`` / ``trim`` /
``replace`` / ``list`` / ``first`` / ``last``）、比较与逻辑运算、
以及 ``{{ a if cond else b }}`` 内联条件表达式。

未定义变量按 Jinja2 的行为处理：渲染成空字符串、布尔值为假、比较为假。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import mimetypes
import os
import re
import socketserver
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from .config import DEFAULT_WEB_PORT

__all__ = [
    "Flask", "Response", "flash", "get_flashed_messages", "jsonify", "redirect",
    "render_template", "request", "send_file", "send_from_directory", "session",
    "serve_unix", "TemplateError",
]


# ======================================================================
# 未定义值（Undefine）
# ======================================================================


class Undefined:
    """Jinja2 风格的未定义值：渲染为空、布尔为假、比较为假。"""

    __slots__ = ("_name",)

    def __init__(self, name: str = "") -> None:
        self._name = name

    def __str__(self) -> str:
        return ""

    def __bool__(self) -> bool:
        return False

    def __len__(self) -> int:
        return 0

    def __iter__(self):
        return iter(())

    def __getattr__(self, item: str) -> "Undefined":
        if item.startswith("__"):
            raise AttributeError(item)
        return Undefined(f"{self._name}.{item}")

    def __getitem__(self, item: Any) -> "Undefined":
        return Undefined(f"{self._name}[{item!r}]")

    def __eq__(self, other: Any) -> bool:
        return isinstance(other, Undefined)

    def __ne__(self, other: Any) -> bool:
        return not isinstance(other, Undefined)

    def __hash__(self) -> int:
        return hash("<undefined>")

    def __call__(self, *args: Any, **kwargs: Any) -> "Undefined":
        return Undefined(self._name)


UNDEFINED = Undefined()


class _SafeString(str):
    """已转义 / 已确认安全的字符串：输出到模板时不再二次转义。

    对应 Jinja2 的 ``Markup``。模板引擎默认对所有 ``{{ expr }}`` 做
    HTML 转义（对齐 Flask/Jinja 的 autoescape），只有过滤器显式返回
    ``_SafeString``（``safe`` / ``escape`` / ``tojson`` 等）才原样输出。
    """


# ======================================================================
# 表达式解析与求值
# ======================================================================

_TOKEN_RE = re.compile(
    r"""
    (?P<space>\s+)
  | (?P<number>\d+\.\d+|\d+)
  | (?P<string>'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*")
  | (?P<name>[A-Za-z_][A-Za-z0-9_]*)
  | (?P<op>==|!=|<=|>=|\|\||&&|//|\*\*|[-+*/%<>()\[\]{}.,:|=])
    """,
    re.VERBOSE,
)

_KEYWORDS = {"and", "or", "not", "in", "if", "else", "true", "false", "none", "True", "False", "None"}


class TemplateError(Exception):
    """模板解析 / 渲染错误。"""


class _Token:
    __slots__ = ("kind", "value", "pos")

    def __init__(self, kind: str, value: Any, pos: int) -> None:
        self.kind = kind
        self.value = value
        self.pos = pos

    def __repr__(self) -> str:  # pragma: no cover - 调试用
        return f"<{self.kind} {self.value!r}>"


def _tokenize_expr(src: str) -> List[_Token]:
    tokens: List[_Token] = []
    i = 0
    n = len(src)
    while i < n:
        m = _TOKEN_RE.match(src, i)
        if not m:
            raise TemplateError(f"无法解析的表达式片段: {src[i:i + 20]!r}")
        i = m.end()
        kind = m.lastgroup
        text = m.group()
        if kind == "space":
            continue
        tokens.append(_Token(kind, text, m.start()))
    return tokens


class _ExprParser:
    """递归下降表达式解析器（求值时直接用 AST，避免 eval）。"""

    def __init__(self, src: str) -> None:
        self.src = src
        self.tokens = _tokenize_expr(src)
        self.pos = 0

    # -- 工具 ---------------------------------------------------------
    def peek(self) -> Optional[_Token]:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def next(self) -> _Token:
        tok = self.peek()
        if tok is None:
            raise TemplateError(f"表达式意外结束: {self.src!r}")
        self.pos += 1
        return tok

    def accept(self, kind: str, value: Optional[str] = None) -> Optional[_Token]:
        tok = self.peek()
        if tok is None or tok.kind != kind:
            return None
        if value is not None and tok.value != value:
            return None
        self.pos += 1
        return tok

    def expect(self, kind: str, value: Optional[str] = None) -> _Token:
        tok = self.accept(kind, value)
        if tok is None:
            raise TemplateError(f"表达式 {self.src!r} 中缺少 {value or kind}")
        return tok

    # -- 文法 ---------------------------------------------------------
    def parse(self) -> Any:
        node = self.parse_cond()
        if self.peek() is not None:
            raise TemplateError(f"表达式 {self.src!r} 结尾有多余内容")
        return node

    def parse_cond(self) -> Any:
        node = self.parse_or()
        if self.accept("name", "if"):
            cond = self.parse_or()
            other = None
            if self.accept("name", "else"):
                other = self.parse_cond()
            return ("cond", node, cond, other)
        return node

    def parse_or(self) -> Any:
        node = self.parse_and()
        while self.accept("name", "or"):
            node = ("or", node, self.parse_and())
        return node

    def parse_and(self) -> Any:
        node = self.parse_not()
        while self.accept("name", "and"):
            node = ("and", node, self.parse_not())
        return node

    def parse_not(self) -> Any:
        if self.accept("name", "not"):
            return ("not", self.parse_not())
        return self.parse_compare()

    def parse_compare(self) -> Any:
        node = self.parse_add()
        while True:
            tok = self.peek()
            if tok is None:
                break
            if tok.kind == "op" and tok.value in ("==", "!=", "<", ">", "<=", ">="):
                self.next()
                node = ("cmp", tok.value, node, self.parse_add())
            elif tok.kind == "name" and tok.value == "in":
                self.next()
                node = ("cmp", "in", node, self.parse_add())
            elif tok.kind == "name" and tok.value == "not":
                save = self.pos
                self.next()
                if self.accept("name", "in"):
                    node = ("cmp", "not in", node, self.parse_add())
                else:
                    self.pos = save
                    break
            else:
                break
        return node

    def parse_add(self) -> Any:
        node = self.parse_mul()
        while True:
            tok = self.peek()
            if tok is not None and tok.kind == "op" and tok.value in ("+", "-"):
                self.next()
                node = ("bin", tok.value, node, self.parse_mul())
            else:
                break
        return node

    def parse_mul(self) -> Any:
        node = self.parse_unary()
        while True:
            tok = self.peek()
            if tok is not None and tok.kind == "op" and tok.value in ("*", "/", "//", "%"):
                self.next()
                node = ("bin", tok.value, node, self.parse_unary())
            else:
                break
        return node

    def parse_unary(self) -> Any:
        if self.accept("op", "-"):
            return ("neg", self.parse_unary())
        if self.accept("op", "+"):
            return self.parse_unary()
        return self.parse_postfix()

    def parse_postfix(self) -> Any:
        node = self.parse_primary()
        while True:
            if self.accept("op", "."):
                name = self.expect("name").value
                node = ("attr", node, name)
            elif self.accept("op", "["):
                key = self.parse_cond()
                self.expect("op", "]")
                node = ("item", node, key)
            elif self.accept("op", "("):
                args, kwargs = self.parse_args()
                node = ("call", node, args, kwargs)
            elif self.accept("op", "|"):
                name = self.expect("name").value
                args: List[Any] = []
                kwargs: Dict[str, Any] = {}
                if self.accept("op", "("):
                    args, kwargs = self.parse_args()
                node = ("filter", name, node, args, kwargs)
            else:
                break
        return node

    def parse_args(self) -> Tuple[List[Any], Dict[str, Any]]:
        args: List[Any] = []
        kwargs: Dict[str, Any] = {}
        if self.accept("op", ")"):
            return args, kwargs
        while True:
            if (tok := self.peek()) is not None and tok.kind == "name" and tok.value not in _KEYWORDS:
                save = self.pos
                self.next()
                if self.accept("op", "="):
                    kwargs[tok.value] = self.parse_cond()
                else:
                    self.pos = save
                    args.append(self.parse_cond())
            else:
                args.append(self.parse_cond())
            if self.accept("op", ","):
                continue
            self.expect("op", ")")
            break
        return args, kwargs

    def parse_primary(self) -> Any:
        tok = self.next()
        if tok.kind == "number":
            return ("lit", float(tok.value) if "." in tok.value else int(tok.value))
        if tok.kind == "string":
            return ("lit", _decode_string(tok.value))
        if tok.kind == "name":
            low = tok.value.lower()
            if low == "true":
                return ("lit", True)
            if low == "false":
                return ("lit", False)
            if low == "none":
                return ("lit", None)
            return ("var", tok.value)
        if tok.kind == "op" and tok.value == "(":
            node = self.parse_cond()
            self.expect("op", ")")
            return node
        if tok.kind == "op" and tok.value == "[":
            items: List[Any] = []
            if not self.accept("op", "]"):
                while True:
                    items.append(self.parse_cond())
                    if self.accept("op", ","):
                        continue
                    self.expect("op", "]")
                    break
            return ("list", items)
        if tok.kind == "op" and tok.value == "{":
            pairs: List[Tuple[Any, Any]] = []
            if not self.accept("op", "}"):
                while True:
                    key = self.parse_cond()
                    self.expect("op", ":")
                    value = self.parse_cond()
                    pairs.append((key, value))
                    if self.accept("op", ","):
                        continue
                    self.expect("op", "}")
                    break
            return ("dict", pairs)
        raise TemplateError(f"表达式 {self.src!r} 中出现意外记号 {tok.value!r}")


def _decode_string(literal: str) -> str:
    body = literal[1:-1]
    return body.encode("utf-8", "surrogateescape").decode("unicode_escape").encode("latin-1", "backslashreplace").decode("utf-8", "replace")


# ---------------------------------------------------------------- 过滤器


def _jsonify_value(value: Any) -> Any:
    if isinstance(value, Undefined):
        return None
    if isinstance(value, dict):
        return {str(k): _jsonify_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonify_value(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _filter_tojson(value: Any) -> _SafeString:
    """序列化为 JSON，并做 HTML 安全转义（对齐 Jinja 的 htmlsafe_json_dumps）。

    输出会被放进 HTML 属性或 ``<script>`` 里，所以 ``< > & '`` 必须转成
    ``\\uXXXX``，否则值里的引号 / 标签可以提前闭合上下文。
    """
    text = json.dumps(_jsonify_value(value), ensure_ascii=False)
    text = (text.replace("&", "\\u0026").replace("<", "\\u003c")
            .replace(">", "\\u003e").replace("'", "\\u0027"))
    return _SafeString(text)


def _filter_forceescape(value: Any) -> _SafeString:
    return _SafeString(html.escape(str(value), quote=True))


def _filter_default(value: Any, default: Any = "", boolean: bool = False) -> Any:
    if isinstance(value, Undefined):
        return default
    if boolean and not value:
        return default
    return value


FILTERS: Dict[str, Callable[..., Any]] = {
    "tojson": _filter_tojson,
    "json": _filter_tojson,
    "forceescape": _filter_forceescape,
    "escape": _filter_forceescape,
    "e": _filter_forceescape,
    "safe": lambda v: _SafeString(str(v)),
    "default": _filter_default,
    "d": _filter_default,
    "length": lambda v: len(v) if hasattr(v, "__len__") else 0,
    "count": lambda v: len(v) if hasattr(v, "__len__") else 0,
    "upper": lambda v: str(v).upper(),
    "lower": lambda v: str(v).lower(),
    "title": lambda v: str(v).title(),
    "trim": lambda v: str(v).strip(),
    "striptags": lambda v: re.sub(r"<[^>]*>", "", str(v)),
    "int": lambda v, default=0: _safe_int(v, default),
    "float": lambda v, default=0.0: _safe_float(v, default),
    "string": lambda v: str(v),
    "list": lambda v: list(v) if isinstance(v, (list, tuple)) else ([] if isinstance(v, Undefined) else [v]),
    "first": lambda v: (list(v)[0] if isinstance(v, (list, tuple)) and v else UNDEFINED),
    "last": lambda v: (list(v)[-1] if isinstance(v, (list, tuple)) and v else UNDEFINED),
    "join": lambda v, sep="": (sep.join(str(x) for x in v) if isinstance(v, (list, tuple)) else str(v)),
    "replace": lambda v, old="", new="": str(v).replace(old, new),
    "abs": lambda v: abs(v) if isinstance(v, (int, float)) else v,
    "round": lambda v, prec=0: round(v, prec) if isinstance(v, (int, float)) else v,
}


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------- 求值


def _eval(node: Any, ctx: Dict[str, Any]) -> Any:
    kind = node[0]
    if kind == "lit":
        return node[1]
    if kind == "var":
        name = node[1]
        if name in ctx:
            return ctx[name]
        return UNDEFINED
    if kind == "list":
        return [_eval(item, ctx) for item in node[1]]
    if kind == "dict":
        return {_eval(k, ctx): _eval(v, ctx) for k, v in node[1]}
    if kind == "attr":
        return _get_attr(_eval(node[1], ctx), node[2])
    if kind == "item":
        return _get_item(_eval(node[1], ctx), _eval(node[2], ctx))
    if kind == "call":
        func = _eval(node[1], ctx)
        args = [_eval(a, ctx) for a in node[2]]
        kwargs = {k: _eval(v, ctx) for k, v in node[3].items()}
        if not callable(func):
            raise TemplateError(f"{node[1]!r} 不可调用")
        return func(*args, **kwargs)
    if kind == "filter":
        func = FILTERS.get(node[1])
        if func is None:
            raise TemplateError(f"未知过滤器 {node[1]!r}")
        args = [_eval(a, ctx) for a in node[3]]
        kwargs = {k: _eval(v, ctx) for k, v in node[4].items()}
        return func(_eval(node[2], ctx), *args, **kwargs)
    if kind == "cond":
        value = _eval(node[1], ctx)
        if _truthy(_eval(node[2], ctx)):
            return value
        if node[3] is not None:
            return _eval(node[3], ctx)
        return UNDEFINED
    if kind == "and":
        left = _eval(node[1], ctx)
        return _eval(node[2], ctx) if _truthy(left) else left
    if kind == "or":
        left = _eval(node[1], ctx)
        return left if _truthy(left) else _eval(node[2], ctx)
    if kind == "not":
        return not _truthy(_eval(node[1], ctx))
    if kind == "neg":
        return -_eval(node[1], ctx)
    if kind == "cmp":
        op, left, right = node[1], _eval(node[2], ctx), _eval(node[3], ctx)
        return _compare(op, left, right)
    if kind == "bin":
        op, left, right = node[1], _eval(node[2], ctx), _eval(node[3], ctx)
        return _binary(op, left, right)
    raise TemplateError(f"未知表达式节点 {kind!r}")


def _truthy(value: Any) -> bool:
    if isinstance(value, Undefined):
        return False
    return bool(value)


def _get_attr(obj: Any, name: str) -> Any:
    if isinstance(obj, Undefined):
        return UNDEFINED
    if isinstance(obj, dict):
        if name in obj:
            return obj[name]
        return UNDEFINED
    value = getattr(obj, name, UNDEFINED)
    return value


def _get_item(obj: Any, key: Any) -> Any:
    if isinstance(obj, Undefined):
        return UNDEFINED
    try:
        return obj[key]
    except (KeyError, IndexError, TypeError):
        return UNDEFINED


def _compare(op: str, left: Any, right: Any) -> bool:
    if op == "==":
        return _eq(left, right)
    if op == "!=":
        return not _eq(left, right)
    try:
        if op == "<":
            return left < right
        if op == ">":
            return left > right
        if op == "<=":
            return left <= right
        if op == ">=":
            return left >= right
    except TypeError:
        return False
    if op == "in":
        try:
            return left in right
        except TypeError:
            return False
    if op == "not in":
        try:
            return left not in right
        except TypeError:
            return True
    return False


def _eq(left: Any, right: Any) -> bool:
    if isinstance(left, Undefined) or isinstance(right, Undefined):
        return isinstance(left, Undefined) and isinstance(right, Undefined)
    try:
        return bool(left == right)
    except Exception:
        return False


def _binary(op: str, left: Any, right: Any) -> Any:
    if isinstance(left, Undefined):
        left = 0 if op != "+" else ""
    if isinstance(right, Undefined):
        right = 0 if op != "+" else ""
    try:
        if op == "+":
            if isinstance(left, str) or isinstance(right, str):
                return f"{left}{right}"
            return left + right
        if op == "-":
            return left - right
        if op == "*":
            return left * right
        if op == "/":
            return left / right
        if op == "//":
            return left // right
        if op == "%":
            return left % right
    except Exception as exc:
        raise TemplateError(f"运算 {op} 失败: {exc}") from exc
    raise TemplateError(f"未知运算符 {op!r}")


# ======================================================================
# 模板引擎
# ======================================================================


def _find_block_end(src: str, start: int, close: str) -> int:
    """在 ``src[start:]`` 中找到与 ``close`` 匹配的结束位置（支持引号与嵌套）。"""
    depth = 0
    i = start
    quote: Optional[str] = None
    while i < len(src):
        ch = src[i]
        if quote:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in "'\"":
            quote = ch
            i += 1
            continue
        # 先判结束标记，再处理括号深度：否则 "}}" 会被当成单个 "}" 吃掉
        if depth <= 0 and src.startswith(close, i):
            return i
        if ch in "{[":
            depth += 1
        elif ch in "}]":
            depth -= 1
        i += 1
    raise TemplateError(f"模板缺少结束标记 {close!r}")


class _Node:
    pass


class _Text(_Node):
    __slots__ = ("text",)

    def __init__(self, text: str) -> None:
        self.text = text


class _Output(_Node):
    __slots__ = ("expr",)

    def __init__(self, expr: Any) -> None:
        self.expr = expr


class _If(_Node):
    __slots__ = ("branches", "orelse")

    def __init__(self, branches: List[Tuple[Any, List[_Node]]], orelse: List[_Node]) -> None:
        self.branches = branches
        self.orelse = orelse


class _For(_Node):
    __slots__ = ("targets", "iter_expr", "body")

    def __init__(self, targets: List[str], iter_expr: Any, body: List[_Node]) -> None:
        self.targets = targets
        self.iter_expr = iter_expr
        self.body = body


class _With(_Node):
    __slots__ = ("assignments", "body")

    def __init__(self, assignments: List[Tuple[str, Any]], body: List[_Node]) -> None:
        self.assignments = assignments
        self.body = body


class _Set(_Node):
    __slots__ = ("name", "expr")

    def __init__(self, name: str, expr: Any) -> None:
        self.name = name
        self.expr = expr


class _Extends(_Node):
    """``{% extends "base.html" %}``：本模板只提供 block 覆写。"""
    __slots__ = ("name",)

    def __init__(self, name: str) -> None:
        self.name = name


class _Block(_Node):
    """``{% block name %}...{% endblock %}``：可被子模板覆写。"""
    __slots__ = ("name", "body")

    def __init__(self, name: str, body: List[_Node]) -> None:
        self.name = name
        self.body = body


class _Include(_Node):
    """``{% include "part.html" %}``：直接把子模板渲染进当前位置。"""
    __slots__ = ("name",)

    def __init__(self, name: str) -> None:
        self.name = name


class Template:
    """编译好的模板。

    支持 Flask/Jinja2 里最常用的组合方式：

    * ``{% extends "base.html" %}`` —— 子模板只写 ``{% block %}``；
    * ``{% block name %}...{% endblock %}`` —— 可在父模板里留空位；
    * ``{% include "part.html" %}`` —— 直接嵌入另一个模板。
    """

    def __init__(self, source: str, name: str = "<template>",
                 loader: Optional[Callable[[str], "Template"]] = None) -> None:
        self.name = name
        self.loader = loader
        self.nodes = _parse_template(source, name)
        self.parent_name: Optional[str] = None
        self.blocks: Dict[str, List[_Node]] = {}
        self._collect()
        if self.parent_name is None:
            # 没有 extends 时，block 就地渲染（与 Jinja 行为一致）
            self.blocks = {}

    def _collect(self) -> None:
        """扫一遍顶层节点，抽出 extends / blocks（block 可以嵌套，这里只认顶层）。"""
        for node in self.nodes:
            if isinstance(node, _Extends):
                self.parent_name = node.name
            elif isinstance(node, _Block):
                self.blocks[node.name] = node.body

    def _root(self) -> "Template":
        seen = set()
        node: Template = self
        while node.parent_name:
            if node.parent_name in seen:
                raise TemplateError(f"{node.name}: extends 出现循环")
            seen.add(node.parent_name)
            if node.loader is None:
                raise TemplateError(f"{node.name}: 没有加载器，无法解析 extends")
            node = node.loader(node.parent_name)
        return node

    def render(self, ctx: Dict[str, Any]) -> str:
        root = self._root()
        out: List[str] = []
        _render_nodes(root.nodes, ctx, out, overlay=self.blocks, template=root,
                      loader=self.loader or root.loader)
        return "".join(out)


def _parse_template(source: str, name: str = "<template>") -> List[_Node]:
    tokens = _split_template(source)
    nodes, _ = _parse_body(tokens, 0, set(), name)
    return nodes


def _split_template(source: str) -> List[Tuple[str, str]]:
    """把模板切成 ``('text'|'expr'|'stmt', 内容)`` 序列。"""
    tokens: List[Tuple[str, str]] = []
    i = 0
    n = len(source)
    while i < n:
        nxt = None
        for marker, kind in (("{{", "expr"), ("{%", "stmt"), ("{#", "comment")):
            pos = source.find(marker, i)
            if pos != -1 and (nxt is None or pos < nxt[0]):
                nxt = (pos, kind, marker)
        if nxt is None:
            tokens.append(("text", source[i:]))
            break
        pos, kind, marker = nxt
        if pos > i:
            tokens.append(("text", source[i:pos]))
        if kind == "comment":
            end = source.find("#}", pos)
            if end == -1:
                raise TemplateError(f"{name}: 注释未闭合")
            i = end + 2
            continue
        close = "}}" if kind == "expr" else "%}"
        end = _find_block_end(source, pos + 2, close)
        tokens.append((kind, source[pos + 2:end].strip()))
        i = end + 2
    return tokens


def _parse_body(tokens: List[Tuple[str, str]], pos: int,
                stop: Iterable[str], name: str) -> Tuple[List[_Node], int]:
    stop_set = set(stop)
    nodes: List[_Node] = []
    while pos < len(tokens):
        kind, content = tokens[pos]
        if kind == "text":
            nodes.append(_Text(content))
            pos += 1
            continue
        if kind == "expr":
            nodes.append(_Output(_ExprParser(content).parse()))
            pos += 1
            continue
        # 语句
        head = content.split(None, 1)
        keyword = head[0] if head else ""
        if keyword in stop_set:
            return nodes, pos
        if keyword == "if":
            branches: List[Tuple[Any, List[_Node]]] = []
            orelse: List[_Node] = []
            cond = _ExprParser(head[1].strip()).parse()
            body, pos = _parse_body(tokens, pos + 1, {"elif", "else", "endif"}, name)
            branches.append((cond, body))
            while pos < len(tokens):
                kind2, content2 = tokens[pos]
                if kind2 != "stmt":
                    break
                head2 = content2.split(None, 1)
                kw2 = head2[0]
                if kw2 == "elif":
                    cond2 = _ExprParser(head2[1].strip()).parse()
                    body2, pos = _parse_body(tokens, pos + 1, {"elif", "else", "endif"}, name)
                    branches.append((cond2, body2))
                    continue
                if kw2 == "else":
                    orelse, pos = _parse_body(tokens, pos + 1, {"endif"}, name)
                    pos += 1  # 吃掉 {% endif %}
                    break
                if kw2 == "endif":
                    pos += 1  # 吃掉 {% endif %}
                    break
                break
            nodes.append(_If(branches, orelse))
            continue
        if keyword == "for":
            expr_src = head[1].strip()
            target_src, _, iter_src = expr_src.partition(" in ")
            targets = [t.strip() for t in target_src.split(",") if t.strip()]
            body, pos = _parse_body(tokens, pos + 1, {"endfor"}, name)
            pos += 1
            nodes.append(_For(targets, _ExprParser(iter_src.strip()).parse(), body))
            continue
        if keyword == "with":
            assignments = _parse_assignments(head[1].strip())
            body, pos = _parse_body(tokens, pos + 1, {"endwith"}, name)
            pos += 1
            nodes.append(_With(assignments, body))
            continue
        if keyword == "set":
            expr_src = head[1].strip()
            name2, _, value_src = expr_src.partition("=")
            nodes.append(_Set(name2.strip(), _ExprParser(value_src.strip()).parse()))
            pos += 1
            continue
        if keyword == "extends":
            nodes.append(_Extends(_literal_name(head, content, name)))
            pos += 1
            continue
        if keyword == "include":
            nodes.append(_Include(_literal_name(head, content, name)))
            pos += 1
            continue
        if keyword == "block":
            block_name = head[1].strip().split()[0] if len(head) > 1 else ""
            body, pos = _parse_body(tokens, pos + 1, {"endblock"}, name)
            pos += 1                      # 吃掉 {% endblock %}
            nodes.append(_Block(block_name, body))
            continue
        raise TemplateError(f"{name}: 不支持的模板标签 {content!r}")
    return nodes, pos


def _literal_name(head: List[str], content: str, name: str) -> str:
    """取 ``{% extends "x.html" %}`` 里的模板名（只认字符串字面量）。"""
    if len(head) < 2:
        raise TemplateError(f"{name}: {content!r} 缺少模板名")
    raw = head[1].strip()
    quote = raw[:1]
    if quote not in ("'", '"') or raw[-1:] != quote or len(raw) < 2:
        raise TemplateError(f"{name}: 模板名必须是字符串字面量，得到 {raw!r}")
    return raw[1:-1]


def _parse_assignments(src: str) -> List[Tuple[str, Any]]:
    out: List[Tuple[str, Any]] = []
    for part in src.split(","):
        if not part.strip():
            continue
        name, _, value = part.partition("=")
        out.append((name.strip(), _ExprParser(value.strip()).parse()))
    return out


def _render_nodes(nodes: List[_Node], ctx: Dict[str, Any], out: List[str],
                  overlay: Optional[Dict[str, List[_Node]]] = None,
                  template: Optional[Template] = None,
                  loader: Optional[Callable[[str], Template]] = None) -> None:
    for node in nodes:
        if isinstance(node, _Text):
            out.append(node.text)
        elif isinstance(node, _Output):
            value = _eval(node.expr, ctx)
            if isinstance(value, Undefined):
                out.append("")
            elif isinstance(value, _SafeString):
                out.append(str(value))
            else:
                # 对齐 Flask/Jinja 的 autoescape：未显式标记安全的输出一律转义
                out.append(html.escape(str(value), quote=True))
        elif isinstance(node, _If):
            for cond, body in node.branches:
                if _truthy(_eval(cond, ctx)):
                    _render_nodes(body, ctx, out, overlay, template, loader)
                    break
            else:
                _render_nodes(node.orelse, ctx, out, overlay, template, loader)
        elif isinstance(node, _For):
            seq = _eval(node.iter_expr, ctx)
            if isinstance(seq, Undefined):
                seq = []
            try:
                items = list(seq)
            except TypeError:
                items = []
            total = len(items)
            for index, item in enumerate(items):
                if len(node.targets) == 1:
                    ctx[node.targets[0]] = item
                else:
                    try:
                        parts = list(item)
                    except TypeError:
                        parts = [item]
                    for idx, target in enumerate(node.targets):
                        ctx[target] = parts[idx] if idx < len(parts) else UNDEFINED
                # loop 变量（与 Jinja 同名同义）：模板里靠它做序号、
                # 首尾判断和「当前项」高亮，少了它这些渲染全是空的。
                ctx["loop"] = {
                    "index": index + 1,
                    "index0": index,
                    "revindex": total - index,
                    "revindex0": total - index - 1,
                    "first": index == 0,
                    "last": index == total - 1,
                    "length": total,
                }
                _render_nodes(node.body, ctx, out, overlay, template, loader)
        elif isinstance(node, _With):
            saved = {k: ctx.get(k, UNDEFINED) for k, _ in node.assignments}
            for name, expr in node.assignments:
                ctx[name] = _eval(expr, ctx)
            _render_nodes(node.body, ctx, out, overlay, template, loader)
            ctx.update(saved)
        elif isinstance(node, _Set):
            ctx[node.name] = _eval(node.expr, ctx)
        elif isinstance(node, _Block):
            # 子模板覆写了就渲染子模板的，否则渲染父模板的默认内容
            overridden = (overlay or {}).get(node.name)
            body = overridden if overridden is not None else node.body
            _render_nodes(body, ctx, out, overlay, template, loader)
        elif isinstance(node, _Include):
            if loader is None:
                raise TemplateError(f"{node.name}: 没有加载器，无法 include")
            child = loader(node.name)
            _render_nodes(child._root().nodes if child.parent_name else child.nodes,
                          ctx, out, child.blocks or None, child, loader)
        elif isinstance(node, (_Extends,)):
            continue          # 块的内容由父模板决定，这里什么都不输出


# ======================================================================
# 请求 / 响应 / 会话
# ======================================================================


class Response:
    """极简响应对象（与 Flask 的用法对齐）。"""

    def __init__(self, response: Any = b"", status: int = 200,
                 headers: Optional[Dict[str, str]] = None,
                 mimetype: Optional[str] = None,
                 content_type: Optional[str] = None) -> None:
        if isinstance(response, str):
            self.data = response.encode("utf-8")
        elif isinstance(response, bytes):
            self.data = response
        else:
            self.data = bytes(response or b"")
        self.status_code = status
        self.headers: Dict[str, str] = {"Content-Type": content_type or mimetype or "text/html; charset=utf-8"}
        if headers:
            self.headers.update(headers)

    # -- 头部访问 ---------------------------------------------------
    def __setitem__(self, key: str, value: str) -> None:
        self.headers[key] = value

    def __getitem__(self, key: str) -> str:
        return self.headers[key]

    def get(self, key: str, default: Any = None) -> Any:
        return self.headers.get(key, default)

    def set_cookie(self, key: str, value: str = "", path: str = "/",
                   max_age: Optional[int] = None, httponly: bool = True,
                   samesite: Optional[str] = "Lax") -> None:
        parts = [f"{key}={value}", f"Path={path}"]
        if max_age is not None:
            parts.append(f"Max-Age={max_age}")
        if httponly:
            parts.append("HttpOnly")
        if samesite:
            parts.append(f"SameSite={samesite}")
        self.headers.setdefault("Set-Cookie", "")
        existing = self.headers.get("Set-Cookie", "")
        cookie = "; ".join(parts)
        self.headers["Set-Cookie"] = (existing + "\n" + cookie) if existing else cookie

    def delete_cookie(self, key: str, path: str = "/") -> None:
        self.set_cookie(key, "", path=path, max_age=0)

    def get_data(self, as_text: bool = False) -> Any:
        return self.data.decode("utf-8", "replace") if as_text else self.data


class FileStorage:
    """``request.files`` 里的一项（够用即可）。

    对齐 werkzeug 的 FileStorage：zipfile / json 之类的库会用到
    ``tell`` / ``readable`` / ``writable`` / ``seekable``，少了会直接抛
    AttributeError（之前导入面板就是这么坏的）。
    """

    def __init__(self, stream: Any, filename: str, content_type: str = "") -> None:
        self._stream = stream
        self.filename = filename
        self.content_type = content_type

    def read(self, size: int = -1) -> bytes:
        return self._stream.read(size)

    def seek(self, *args: Any) -> Any:
        return self._stream.seek(*args)

    def tell(self) -> int:
        return self._stream.tell()

    def readable(self) -> bool:
        return True

    def writable(self) -> bool:
        return False

    def seekable(self) -> bool:
        return True

    def close(self) -> None:
        try:
            self._stream.close()
        except Exception:
            pass


class Request:
    """请求对象。"""

    def __init__(self, method: str, path: str, headers: Optional[Dict[str, str]] = None,
                 body: bytes = b"", query_string: str = "",
                 remote_addr: str = "") -> None:
        self.method = method.upper()
        self.path = path
        self.headers = {k.lower(): v for k, v in (headers or {}).items()}
        self.query_string = query_string
        self.body = body or b""
        #: 对端地址（登录失败按来源计数；网关/测试客户端可能为空或固定值）
        self.remote_addr = remote_addr or ""
        self.form: Dict[str, str] = {}
        self.files: Dict[str, FileStorage] = {}
        self.cookies: Dict[str, str] = {}
        self._json: Any = None
        self._json_parsed = False
        self._parse_cookies()
        self._parse_body()

    # -- 解析 -------------------------------------------------------
    def _parse_cookies(self) -> None:
        raw = self.headers.get("cookie", "")
        for part in raw.split(";"):
            if "=" in part:
                key, _, value = part.partition("=")
                self.cookies[key.strip()] = urllib.parse.unquote(value.strip())

    def _parse_body(self) -> None:
        ctype = self.headers.get("content-type", "")
        if ctype.startswith("application/x-www-form-urlencoded"):
            text = self.body.decode("utf-8", "replace")
            for key, values in urllib.parse.parse_qs(text, keep_blank_values=True).items():
                self.form[key] = values[0]
        elif ctype.startswith("multipart/form-data"):
            self._parse_multipart(ctype)

    def _parse_multipart(self, ctype: str) -> None:
        match = re.search(r"boundary=([^;]+)", ctype)
        if not match:
            return
        boundary = match.group(1).strip('"').encode()
        parts = self.body.split(b"--" + boundary)
        for part in parts:
            if not part or part in (b"--", b"--\r\n"):
                continue
            part = part.lstrip(b"\r\n")
            if b"\r\n\r\n" not in part:
                continue
            head, _, payload = part.partition(b"\r\n\r\n")
            headers = {}
            for line in head.decode("utf-8", "replace").splitlines():
                if ":" in line:
                    k, _, v = line.partition(":")
                    headers[k.strip().lower()] = v.strip()
            disp = headers.get("content-disposition", "")
            name_match = re.search(r'name="([^"]*)"', disp)
            file_match = re.search(r'filename="([^"]*)"', disp)
            payload = payload.rstrip(b"\r\n")
            if file_match and file_match.group(1):
                import io

                self.files[name_match.group(1) if name_match else file_match.group(1)] = FileStorage(
                    io.BytesIO(payload), file_match.group(1), headers.get("content-type", ""))
            elif name_match:
                self.form[name_match.group(1)] = payload.decode("utf-8", "replace")

    # -- 访问器 -----------------------------------------------------
    def get_json(self, silent: bool = False) -> Any:
        if not self._json_parsed:
            self._json_parsed = True
            try:
                self._json = json.loads(self.body.decode("utf-8"))
            except Exception:
                if silent:
                    self._json = None
                else:
                    raise
        return self._json

    @property
    def values(self) -> Dict[str, str]:
        merged = dict(self.form)
        merged.update({k: v[0] for k, v in urllib.parse.parse_qs(self.query_string).items()})
        return merged

    def __repr__(self) -> str:  # pragma: no cover - 调试用
        return f"<Request {self.method} {self.path}>"


class Session(dict):
    """会话（字典语义）。"""


class _Context(threading.local):
    def __init__(self) -> None:
        self.stack: List[Dict[str, Any]] = []

    def push(self, frame: Dict[str, Any]) -> None:
        self.stack.append(frame)

    def pop(self) -> None:
        if self.stack:
            self.stack.pop()

    @property
    def current(self) -> Optional[Dict[str, Any]]:
        return self.stack[-1] if self.stack else None


_ctx = _Context()


def _current_script_name() -> str:
    """当前请求的挂载前缀（飞牛统一网关为 /app/<appname>；直连端口时为空串）。"""
    frame = _ctx.current
    if not frame:
        return ""
    return frame.get("script_name") or ""


class _LocalProxy:
    """把「当前请求/会话」代理给模块级对象（对齐 flask.request / flask.session）。"""

    def __init__(self, getter: Callable[[], Any]) -> None:
        self._getter = getter

    def _target(self) -> Any:
        obj = self._getter()
        if obj is None:
            raise RuntimeError("工作上下文之外（请在请求处理中访问）")
        return obj

    def __getattr__(self, item: str) -> Any:
        return getattr(self._target(), item)

    def __setitem__(self, key: str, value: Any) -> None:
        self._target()[key] = value

    def __delitem__(self, key: str) -> None:
        del self._target()[key]

    def __getitem__(self, key: Any) -> Any:
        return self._target()[key]

    def __contains__(self, item: Any) -> bool:
        return item in self._target()

    def __iter__(self):
        return iter(self._target())

    def __len__(self) -> int:
        return len(self._target())

    def __bool__(self) -> bool:
        return bool(self._target())

    def get(self, *args: Any, **kwargs: Any) -> Any:
        return self._target().get(*args, **kwargs)

    def setdefault(self, *args: Any, **kwargs: Any) -> Any:
        return self._target().setdefault(*args, **kwargs)

    def pop(self, *args: Any, **kwargs: Any) -> Any:
        return self._target().pop(*args, **kwargs)

    def clear(self) -> None:
        self._target().clear()


def _current_request() -> Optional[Request]:
    frame = _ctx.current
    return frame.get("request") if frame else None


def _current_session() -> Optional[Session]:
    frame = _ctx.current
    return frame.get("session") if frame else None


request = _LocalProxy(_current_request)
session = _LocalProxy(_current_session)


# ======================================================================
# 路由
# ======================================================================


class Rule:
    """一条路由规则。"""

    def __init__(self, rule: str, methods: Sequence[str], endpoint: str, view: Callable[..., Any]) -> None:
        self.rule = rule
        self.methods = {m.upper() for m in methods}
        self.endpoint = endpoint
        self.view = view
        self.arguments: List[str] = []
        self.regex = re.compile(self._build_regex(rule))

    @staticmethod
    def _build_regex(rule: str) -> str:
        pattern = "^"
        for part in re.split(r"(<[^>]+>)", rule):
            if part.startswith("<") and part.endswith(">"):
                inner = part[1:-1]
                if ":" in inner:
                    conv, _, name = inner.partition(":")
                    name = re.sub(r"[^A-Za-z0-9_]", "", name)
                else:
                    conv, name = "", re.sub(r"[^A-Za-z0-9_]", "", inner)
                if conv == "path":
                    pattern += f"(?P<{name}>.+)"
                elif conv == "int":
                    pattern += f"(?P<{name}>[0-9]+)"
                elif conv == "float":
                    pattern += f"(?P<{name}>[0-9.]+)"
                else:
                    pattern += f"(?P<{name}>[^/]+)"
            else:
                pattern += re.escape(part)
        pattern += "$"
        return pattern

    def match(self, path: str) -> Optional[Dict[str, str]]:
        m = self.regex.match(path)
        if not m:
            return None
        return m.groupdict()


class _UrlMap:
    def __init__(self) -> None:
        self._rules: List[Rule] = []

    def add(self, rule: Rule) -> None:
        self._rules.append(rule)

    def iter_rules(self):
        return iter(self._rules)

    def __iter__(self):
        return iter(self._rules)


# ======================================================================
# 应用
# ======================================================================


class Flask:
    """Flask 的最小实现（路由 / 请求上下文 / 会话 / 测试客户端）。"""

    def __init__(self, import_name: str, template_folder: Optional[str] = None,
                 static_folder: Optional[str] = None,
                 static_url_path: Optional[str] = "/static",
                 template_folder_: Optional[str] = None) -> None:
        self.import_name = import_name
        self.template_folder = str(Path(template_folder).resolve()) if template_folder else None
        self.static_folder = str(Path(static_folder).resolve()) if static_folder else None
        self.static_url_path = static_url_path or "/static"
        self.secret_key: Optional[str] = None
        self.url_map = _UrlMap()
        self.config: Dict[str, Any] = {}
        self._before_request: List[Callable[[], Any]] = []
        self._after_request: List[Callable[[Any], Any]] = []
        self._context_processors: List[Callable[[], Dict[str, Any]]] = []
        self._error_handlers: Dict[Any, Callable[[Any], Any]] = {}
        self._templates: Dict[str, Template] = {}
        if self.static_folder:
            # Flask 会自动注册 /static/<path:filename>；这里补上同样的行为
            self.url_map.add(Rule(f"{self.static_url_path.rstrip('/')}/<path:filename>",
                                  ("GET",), "static", self._static_view))

    def _static_view(self, filename: str) -> Response:
        return self.send_static_file(filename)

    # -- 装饰器 -----------------------------------------------------
    def route(self, rule: str, methods: Optional[Sequence[str]] = None, **_kwargs: Any):
        def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
            self.url_map.add(Rule(rule, methods or ("GET",), func.__name__, func))
            return func

        return decorator

    def before_request(self, func: Callable[[], Any]) -> Callable[[], Any]:
        self._before_request.append(func)
        return func

    def context_processor(self, func: Callable[[], Dict[str, Any]]) -> Callable[[], Any]:
        """对齐 flask.Flask.context_processor：每个模板渲染前注入公共变量。"""
        self._context_processors.append(func)
        return func

    def after_request(self, func: Callable[[Any], Any]) -> Callable[[Any], Any]:
        self._after_request.append(func)
        return func

    def errorhandler(self, code: Any):
        def decorator(func: Callable[[Any], Any]) -> Callable[[Any], Any]:
            self._error_handlers[code] = func
            return func

        return decorator

    # -- 模板 -------------------------------------------------------
    def get_template(self, name: str) -> Template:
        if name in self._templates:
            return self._templates[name]
        if not self.template_folder:
            raise TemplateError(f"没有配置 template_folder，无法加载 {name}")
        path = Path(self.template_folder) / name
        if not path.exists():
            raise TemplateError(f"模板不存在: {path}")
        template = Template(path.read_text(encoding="utf-8"), name=str(path),
                            loader=self.get_template)
        self._templates[name] = template
        return template

    # -- 请求处理 ---------------------------------------------------
    def _match(self, method: str, path: str) -> Tuple[Optional[Rule], Dict[str, str]]:
        allowed = False
        for rule in self.url_map.iter_rules():
            params = rule.match(path)
            if params is None:
                continue
            if method in rule.methods or "GET" in rule.methods and method == "HEAD":
                return rule, params
            allowed = True
        if allowed:
            raise _HTTPError(405, "Method Not Allowed")
        raise _HTTPError(404, "Not Found")

    def dispatch(self, req: Request, script_name: str = "") -> Response:
        sess = Session()
        cookie = req.cookies.get("aoostar_community_session", "")
        if cookie:
            sess.update(self._decode_session(cookie))
        frame = {"request": req, "session": sess, "app": self,
                 "script_name": (script_name or "").rstrip("/")}
        _ctx.push(frame)
        try:
            rule, params = self._match(req.method, req.path)
            if rule is None:
                raise _HTTPError(404, "Not Found")
            for hook in self._before_request:
                result = hook()
                if result is not None:
                    resp = self._make_response(result)
                    return self._finish(resp, sess)
            resp = self._make_response(rule.view(**params))
            return self._finish(resp, sess)
        except _HTTPError as exc:
            handler = self._error_handlers.get(exc.code)
            if handler:
                resp = self._make_response(handler(exc))
            else:
                resp = Response(f"{exc.code} {exc.reason}", status=exc.code)
            return self._finish(resp, sess)
        finally:
            _ctx.pop()

    @staticmethod
    def _make_response(result: Any) -> Response:
        if isinstance(result, Response):
            return result
        if isinstance(result, tuple):
            body = result[0]
            status = 200
            headers: Dict[str, str] = {}
            if len(result) > 1 and result[1] is not None:
                status = int(result[1])
            if len(result) > 2 and isinstance(result[2], dict):
                headers = result[2]
            resp = Flask._make_response(body)
            resp.status_code = status
            resp.headers.update(headers)
            return resp
        if isinstance(result, (dict, list)):
            resp = Response(json.dumps(result, ensure_ascii=False),
                            mimetype="application/json")
            return resp
        return Response(str(result))

    def _finish(self, resp: Response, sess: Session) -> Response:
        for hook in self._after_request:
            result = hook(resp)
            if isinstance(result, Response):
                resp = result
        if sess:
            token = self._encode_session(sess)
            resp.set_cookie("aoostar_community_session", token)
        else:
            resp.delete_cookie("aoostar_community_session")
        return resp

    # -- 会话签名 ---------------------------------------------------
    def _sign(self, payload: bytes) -> str:
        key = (self.secret_key or "").encode("utf-8")
        mac = hmac.new(key, payload, hashlib.sha256).hexdigest()[:32]
        return f"{mac}.{base64.urlsafe_b64encode(payload).decode('ascii')}"

    def _encode_session(self, sess: Session) -> str:
        payload = json.dumps(dict(sess), ensure_ascii=False).encode("utf-8")
        return self._sign(payload)

    def _decode_session(self, token: str) -> Dict[str, Any]:
        try:
            mac, _, b64 = token.partition(".")
            payload = base64.urlsafe_b64decode(b64.encode("ascii"))
            key = (self.secret_key or "").encode("utf-8")
            expect = hmac.new(key, payload, hashlib.sha256).hexdigest()[:32]
            if not hmac.compare_digest(mac, expect):
                return {}
            data = json.loads(payload.decode("utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    # -- URL 生成 ---------------------------------------------------
    def url_for(self, endpoint: str, **values: Any) -> str:
        # 统一网关把本应用挂在 /app/<appname> 之下，SCRIPT_NAME 决定要不要带前缀。
        # 没挂前缀时（直接访问端口 / 测试客户端）就是空串，行为与原来完全一致。
        prefix = _current_script_name()
        if endpoint == "static":
            filename = values.get("filename", "")
            return f"{prefix}{self.static_url_path.rstrip('/')}/{filename}"
        for rule in self.url_map.iter_rules():
            if rule.endpoint != endpoint:
                continue
            path = rule.rule
            for key, value in values.items():
                path = path.replace(f"<{key}>", str(value))
                path = path.replace(f"<path:{key}>", str(value))
                path = path.replace(f"<int:{key}>", str(value))
            if "<" not in path:
                return prefix + path
        raise TemplateError(f"未知的 url_for 端点: {endpoint}")

    # -- 静态文件 ---------------------------------------------------
    def send_static_file(self, filename: str) -> Response:
        if not self.static_folder:
            raise _HTTPError(404, "Not Found")
        root = Path(self.static_folder).resolve()
        target = (root / filename).resolve()
        if not target.is_relative_to(root) or not target.is_file():
            raise _HTTPError(404, "Not Found")
        ctype, _ = mimetypes.guess_type(str(target))
        return Response(target.read_bytes(), mimetype=ctype or "application/octet-stream")

    # -- 测试客户端 -------------------------------------------------
    def test_client(self) -> "TestClient":
        return TestClient(self)

    # -- 运行 -------------------------------------------------------
    def run(self, host: str = "0.0.0.0", port: int = DEFAULT_WEB_PORT,
            debug: bool = False, threaded: bool = True,
            **_kwargs: Any) -> None:
        server = ThreadingHTTPServer((host, port), _make_handler(self, ""))
        server.daemon_threads = True
        print(f"AOOSTAR-X-Community web 服务已启动: http://{host}:{port}/")
        _serve_forever(server)


def _make_handler(app: Flask, script_name: str):
    """构造 HTTP 请求处理器（直连端口与网关 Socket 共用同一套逻辑）。"""
    script_name = (script_name or "").rstrip("/")

    class Handler(BaseHTTPRequestHandler):
        server_version = "AOOSTAR-X-Community/1.0"

        def log_message(self, fmt: str, *args: Any) -> None:  # 静默
            pass

        def _route_path(self) -> str:
            """去掉网关挂载前缀，得到应用内部路径。"""
            path = urllib.parse.urlsplit(self.path).path
            if script_name:
                if path == script_name:
                    return "/"
                if path.startswith(script_name + "/"):
                    return path[len(script_name):]
            return path

        def _handle(self) -> None:
            parsed = urllib.parse.urlsplit(self.path)
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else b""
            req = Request(self.command, self._route_path(), dict(self.headers),
                          body, parsed.query,
                          remote_addr=self.client_address[0] if self.client_address else "")
            resp = app.dispatch(req, script_name=script_name)
            self.send_response(resp.status_code)
            for key, value in resp.headers.items():
                for line in str(value).split("\n"):
                    self.send_header(key, line)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(resp.data)

        do_GET = _handle
        do_POST = _handle
        do_PUT = _handle
        do_DELETE = _handle
        do_HEAD = _handle

    return Handler


def _serve_forever(server: Any) -> None:
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def serve_unix(app: Flask, sock_path: str, script_name: str = "") -> None:
    """在 Unix Socket 上提供服务（飞牛统一网关）。

    网关以 root 连接该 Socket，并在应用目录下按 ``ui/config`` 的
    ``gatewaySocket`` 找到它；应用本身不监听任何 TCP 端口。
    """
    if not hasattr(socketserver, "UnixStreamServer"):
        raise RuntimeError("当前平台不支持 Unix Socket 监听")

    class _Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
        daemon_threads = True

        def server_bind(self) -> None:
            # 上次异常退出可能留下残留节点，先清掉再绑定，否则 bind 会 EADDRINUSE
            path = str(self.server_address)
            try:
                if os.path.exists(path):
                    os.unlink(path)
            except OSError:
                pass
            socketserver.UnixStreamServer.server_bind(self)
            try:
                os.chmod(path, 0o660)   # 只允许网关/应用用户组连接
            except OSError:
                pass

    server = _Server(sock_path, _make_handler(app, script_name))
    print(f"AOOSTAR-X-Community web 服务已启动: unix:{sock_path} "
          f"(飞牛统一网关，前缀 {script_name or '/'})")
    try:
        _serve_forever(server)
    finally:
        try:
            os.unlink(sock_path)
        except OSError:
            pass


class _HTTPError(Exception):
    def __init__(self, code: int, reason: str) -> None:
        super().__init__(f"{code} {reason}")
        self.code = code
        self.reason = reason


def _is_file_part(value: Any) -> bool:
    """表单值是否是一个文件项：``(bytes, filename)`` 或 ``(file-like, filename)``。

    两种都要认：Flask 的 ``test_client`` 对 bytes 元组会当成普通表单字段，
    只认文件对象；而调用方（含本工程的断言）两种写法都用过。
    """
    if not (isinstance(value, tuple) and len(value) >= 2):
        return False
    first = value[0]
    return isinstance(first, (bytes, bytearray)) or hasattr(first, "read")


def _has_file_tuple(data: Any) -> bool:
    """表单里是否含文件项。"""
    if not isinstance(data, dict):
        return False
    return any(_is_file_part(v) for v in data.values())


def _read_file_content(value: Any) -> bytes:
    """取出文件项的字节内容（bytes 直接用，文件对象读到末尾后复位）。"""
    first = value[0]
    if isinstance(first, (bytes, bytearray)):
        return bytes(first)
    pos = None
    try:
        pos = first.tell()
    except Exception:
        pos = None
    data = first.read()
    if pos is not None:
        try:
            first.seek(pos)
        except Exception:
            pass
    return data if isinstance(data, bytes) else bytes(data)


def _encode_multipart(data: Dict[str, Any]) -> tuple:
    """把含文件项的表单编成 multipart/form-data。返回 (body, boundary)。"""
    boundary = "----aoxBoundary7MA4YWxkTrZu0gW"
    parts = []
    for name, value in data.items():
        if _is_file_part(value):
            filename = value[1]
            content = _read_file_content(value)
            ctype = value[2] if len(value) > 2 else "application/octet-stream"
            parts.append(
                ('--%s\r\nContent-Disposition: form-data; name="%s"; filename="%s"\r\n'
                 'Content-Type: %s\r\n\r\n' % (boundary, name, filename, ctype)).encode("utf-8")
                + content + b"\r\n")
        else:
            parts.append(
                ('--%s\r\nContent-Disposition: form-data; name="%s"\r\n\r\n%s\r\n'
                 % (boundary, name, value)).encode("utf-8"))
    parts.append(("--%s--\r\n" % boundary).encode("utf-8"))
    return b"".join(parts), boundary


class TestClient:
    """Flask 风格的测试客户端（保留 Cookie）。"""

    def __init__(self, app: Flask) -> None:
        self.app = app
        self.cookies: Dict[str, str] = {}

    def _request(self, method: str, path: str, data: Optional[Dict[str, Any]] = None,
                 json_data: Any = None, headers: Optional[Dict[str, str]] = None,
                 content_type: Optional[str] = None) -> Response:
        parsed = urllib.parse.urlsplit(path)
        hdrs = dict(headers or {})
        body = b""
        if json_data is not None:
            body = json.dumps(json_data).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        elif data and _has_file_tuple(data):
            # 模拟 Flask 的 data={"file": (bytes, "name.zip")}：
            # 自动编 multipart/form-data，测试才能覆盖文件上传路径。
            body, boundary = _encode_multipart(data)
            hdrs.setdefault("Content-Type",
                            "multipart/form-data; boundary=%s" % boundary)
        elif data:
            body = urllib.parse.urlencode(data, doseq=True).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/x-www-form-urlencoded")
        if content_type:
            hdrs["Content-Type"] = content_type
        if self.cookies:
            hdrs.setdefault("Cookie", "; ".join(f"{k}={v}" for k, v in self.cookies.items()))
        req = Request(method, parsed.path, hdrs, body, parsed.query,
                      remote_addr="127.0.0.1")
        resp = self.app.dispatch(req)
        raw = resp.headers.get("Set-Cookie", "")
        for line in raw.split("\n"):
            if not line.strip():
                continue
            name, _, rest = line.partition("=")
            value = rest.split(";")[0]
            if "Max-Age=0" in line:
                self.cookies.pop(name.strip(), None)
            else:
                self.cookies[name.strip()] = value
        return resp

    def get(self, path: str, **kwargs: Any) -> Response:
        return self._request("GET", path, **kwargs)

    def post(self, path: str, **kwargs: Any) -> Response:
        return self._request("POST", path, **kwargs)

    def put(self, path: str, **kwargs: Any) -> Response:
        return self._request("PUT", path, **kwargs)

    def delete(self, path: str, **kwargs: Any) -> Response:
        return self._request("DELETE", path, **kwargs)


# ======================================================================
# flask 风格辅助函数
# ======================================================================


def jsonify(obj: Any) -> Response:
    return Response(json.dumps(obj, ensure_ascii=False), mimetype="application/json")


def redirect(location: str, code: int = 302) -> Response:
    # 相对跳转（"/config"、"config"）要带上网关前缀，否则浏览器会跳到网关根目录。
    if location.startswith("/"):
        prefix = _current_script_name()
        if prefix and not location.startswith(prefix + "/") and location != prefix:
            location = prefix + location
    resp = Response("", status=code)
    resp.headers["Location"] = location
    return resp


def send_file(path_or_file: Any, mimetype: Optional[str] = None, as_attachment: bool = False,
              download_name: Optional[str] = None, **_kwargs: Any) -> Response:
    if isinstance(path_or_file, (bytes, bytearray)):
        data = bytes(path_or_file)
    elif hasattr(path_or_file, "read"):
        data = path_or_file.read()
    else:
        data = Path(path_or_file).read_bytes()
    resp = Response(data, mimetype=mimetype or "application/octet-stream")
    if as_attachment:
        name = download_name or Path(str(path_or_file)).name
        resp.headers["Content-Disposition"] = f'attachment; filename="{name}"'
    return resp


def send_from_directory(directory: str, filename: str, **_kwargs: Any) -> Response:
    root = Path(directory).resolve()
    target = (root / filename).resolve()
    if not target.is_relative_to(root) or not target.is_file():
        raise _HTTPError(404, "Not Found")
    ctype, _ = mimetypes.guess_type(str(target))
    return Response(target.read_bytes(), mimetype=ctype or "application/octet-stream")


def flash(message: str, category: str = "message") -> None:
    sess = _current_session()
    if sess is None:
        return
    flashes = sess.setdefault("_flashes", [])
    flashes.append((category, message))


def get_flashed_messages(with_categories: bool = False) -> List[Any]:
    sess = _current_session()
    if sess is None:
        return []
    flashes = sess.pop("_flashes", [])
    if with_categories:
        return list(flashes)
    return [message for _category, message in flashes]


def render_template(template_name: str, **context: Any) -> str:
    frame = _ctx.current
    if frame is None:
        raise RuntimeError("工作上下文之外（请在请求处理中渲染模板）")
    app: Flask = frame["app"]
    template = app.get_template(template_name)
    ctx: Dict[str, Any] = {}
    ctx.update(app.config)
    # 与 Flask 对齐：先合并 context_processor 的结果，显式传进来的变量优先。
    for processor in app._context_processors:
        extra = processor()
        if extra:
            ctx.update(extra)
    ctx.update(context)
    ctx["url_for"] = app.url_for
    ctx["get_flashed_messages"] = get_flashed_messages
    ctx["config"] = app.config
    return template.render(ctx)
