#!/usr/bin/env python3
"""Extract the disassembly of named code objects from a dis.dis() dump."""
import re
import sys

BLOCK = re.compile(r"^Disassembly of <code object (.+?) at 0x[0-9a-f]+, file \"(.*?)\", line (\d+)>:$", re.M)


def main(path, names):
    txt = open(path).read()
    starts = [(m.start(), m.group(1), m.group(2), int(m.group(3)))
              for m in BLOCK.finditer(txt)]
    for i, (pos, name, fname, line) in enumerate(starts):
        end = starts[i + 1][0] if i + 1 < len(starts) else len(txt)
        short = name.split()[-1] if name.startswith("get_config_path") else name
        if name in names or any(name.startswith(n + " ") for n in names):
            print("=" * 96)
            print(f"# {name}   [{fname}:{line}]")
            print(txt[pos:end].rstrip())


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:])
