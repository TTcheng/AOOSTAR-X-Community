#!/usr/bin/env python3
"""Static analysis of the AOOSTAR-X main script's compiled code object.

Runs under the bundle's own CPython 3.13 (see py313run.c). Loads the marshalled
code object WITHOUT executing it, then emits:
  * a structural outline (classes, functions, signatures, source file/line)
  * the full disassembly
  * a catalogue of every string/number constant
"""
import dis
import marshal
import os
import sys
import types

MAGIC = bytes.fromhex("f30d0d0a")


def load_code(path):
    raw = open(path, "rb").read()
    if raw[:4] == MAGIC:
        raw = raw[16:]
    return marshal.loads(raw)


def walk(code, prefix=""):
    """Yield (qualname, code) for every nested code object."""
    yield prefix + code.co_name, code
    for const in code.co_consts:
        if isinstance(const, types.CodeType):
            yield from walk(const, prefix + code.co_name + ".")


def outline(code):
    lines = []
    lines.append("=" * 100)
    lines.append(f"MODULE  name={code.co_name!r}  file={code.co_filename!r}  firstlineno={code.co_firstlineno}")
    lines.append(f"  co_argcount={code.co_argcount} co_kwonly={code.co_kwonlyargcount} "
                 f"co_nlocals={code.co_nlocals} co_stacksize={code.co_stacksize} flags={code.co_flags:#x}")
    lines.append(f"  co_names    ({len(code.co_names)}): {list(code.co_names)}")
    lines.append(f"  co_varnames ({len(code.co_varnames)}): {list(code.co_varnames)}")
    lines.append("=" * 100)
    for qual, c in walk(code):
        args = list(c.co_varnames[: c.co_argcount + c.co_kwonlyargcount])
        flags = []
        if c.co_flags & 0x80:
            flags.append("GENERATOR")
        if c.co_flags & 0x20:
            flags.append("ASYNC")
        if c.co_flags & 0x04:
            flags.append("NESTED")
        lines.append("")
        lines.append(f"---- {qual}  (file={c.co_filename!r} line={c.co_firstlineno}) "
                     f"args={args} flags={'|'.join(flags) or '-'} "
                     f"varnames={list(c.co_varnames)}")
        strs = [x for x in c.co_consts if isinstance(x, str)]
        if strs:
            lines.append(f"     const-strings: {strs!r}")
        nums = [x for x in c.co_consts if isinstance(x, (int, float, complex, bytes))]
        if nums:
            lines.append(f"     const-numbers: {nums!r}")
        nested = [x.co_name for x in c.co_consts if isinstance(x, types.CodeType)]
        if nested:
            lines.append(f"     nested-defs: {nested}")
    return "\n".join(lines)


def disasm(code):
    import io
    buf = io.StringIO()
    buf.write("=" * 100 + "\n")
    buf.write(f"DISASSEMBLY {code.co_name} ({code.co_filename})\n")
    buf.write("=" * 100 + "\n")
    dis.dis(code, file=buf, depth=None, show_caches=False, adaptive=False)
    return buf.getvalue()


def main():
    src = sys.argv[1]
    outdir = sys.argv[2]
    os.makedirs(outdir, exist_ok=True)
    code = load_code(src)

    with open(os.path.join(outdir, "outline.txt"), "w") as fh:
        fh.write(outline(code))
    with open(os.path.join(outdir, "disassembly.txt"), "w") as fh:
        fh.write(disasm(code))

    # every string constant in the whole tree, deduplicated, with location
    seen = {}
    for qual, c in walk(code):
        for const in c.co_consts:
            if isinstance(const, str) and len(const) > 1:
                seen.setdefault(const, []).append(qual)
    with open(os.path.join(outdir, "strings.txt"), "w") as fh:
        for s, where in sorted(seen.items(), key=lambda kv: (-len(kv[0]), kv[0])):
            fh.write(f"{len(s):6d}  {s!r}\n        used in: {sorted(set(where))[:6]}\n")
    print(f"code objects: {sum(1 for _ in walk(code))}  unique strings: {len(seen)}")
    print("wrote outline.txt, disassembly.txt, strings.txt ->", outdir)


if __name__ == "__main__":
    main()
