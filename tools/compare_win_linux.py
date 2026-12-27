#!/usr/bin/env python3
"""对比 Windows 与 Linux 两个 PyInstaller 包里主脚本的源码结构。

思路：把两边的 `AOOSTAR-X` 脚本代码对象取出来，比较
  * 代码对象数量
  * 每个代码对象的 (名字, 起始行号, 参数列表)
若完全一致 → 两者来自同一份 AOOSTAR-X.py 源码。
"""
import marshal
import struct
import sys
import types

MAGIC = bytes.fromhex("f30d0d0a")


def extract_script(exe_path):
    """从 PyInstaller 可执行文件里取出主脚本的 marshalled 代码对象。"""
    d = open(exe_path, "rb").read()
    me = d.rfind(b"MEI\x0c\x0b\x0a\x0b\x0e")
    pkg, tocoff, toclen, pyvers = struct.unpack("!iiii", d[me + 8:me + 24])
    astart = me + 88 - pkg
    pos = astart + tocoff
    end = pos + toclen
    while pos < end:
        el, = struct.unpack("!i", d[pos:pos + 4])
        if el <= 0:
            break
        o, cl, ul = struct.unpack("!iii", d[pos + 4:pos + 16])
        flag = d[pos + 16:pos + 17]
        tc = d[pos + 17:pos + 18].decode("latin-1")
        name = d[pos + 18:pos + el].split(b"\x00", 1)[0].decode("utf-8", "replace")
        if tc == "s" and name == "AOOSTAR-X":
            blob = d[astart + o: astart + o + cl]
            if flag in (b"\x01", b"z"):
                import zlib
                blob = zlib.decompress(blob)
            return marshal.loads(blob), pyvers
        pos += el
    raise SystemExit("main script not found in " + exe_path)


def walk(code, prefix=""):
    yield prefix + code.co_name, code
    for c in code.co_consts:
        if isinstance(c, types.CodeType):
            yield from walk(c, prefix + code.co_name + ".")


def signature(code):
    return (code.co_name, code.co_firstlineno, code.co_argcount,
            code.co_kwonlyargcount, code.co_nlocals, code.co_stacksize, code.co_flags)


def main():
    win_exe = sys.argv[1]
    lin_exe = sys.argv[2]

    win_code, win_py = extract_script(win_exe)
    lin_code, lin_py = extract_script(lin_exe)
    print(f"Windows: python {win_py/100:.1f}  code objects {sum(1 for _ in walk(win_code))}")
    print(f"Linux  : python {lin_py/100:.1f}  code objects {sum(1 for _ in walk(lin_code))}")

    ws = list(walk(win_code))
    ls = list(walk(lin_code))
    print(f"Windows script bytes-ish: co_code len {len(win_code.co_code)}")
    print(f"Linux   script bytes-ish: co_code len {len(lin_code.co_code)}")

    wmap = {n: signature(c) for n, c in ws}
    lmap = {n: signature(c) for n, c in ls}

    only_win = sorted(set(wmap) - set(lmap))
    only_lin = sorted(set(lmap) - set(wmap))
    print(f"仅 Windows 有的代码对象 ({len(only_win)}): {only_win[:12]}")
    print(f"仅 Linux 有的代码对象 ({len(only_lin)}): {only_lin[:12]}")

    common = sorted(set(wmap) & set(lmap))
    same = [n for n in common if wmap[n] == lmap[n]]
    diff = [n for n in common if wmap[n] != lmap[n]]
    print(f"同名代码对象 {len(common)} 个：签名完全一致 {len(same)}，有差异 {len(diff)}")
    for n in diff[:15]:
        print("   DIFF", n)
        print("        win:", wmap[n])
        print("        lin:", lmap[n])

    # 顶层常量字符串集合对比
    wstr = {c for c in win_code.co_consts if isinstance(c, str)}
    lstr = {c for c in lin_code.co_consts if isinstance(c, str)}
    print(f"模块级字符串常量: Windows {len(wstr)} / Linux {len(lstr)}")
    print("  仅 Windows 有:", sorted(wstr - lstr)[:10])
    print("  仅 Linux 有  :", sorted(lstr - wstr)[:10])


if __name__ == "__main__":
    main()
