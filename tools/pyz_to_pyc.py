#!/usr/bin/env python3
"""Write importable .pyc files for every module in a PyInstaller PYZ archive.

Reads PYZ.pyz + its marshalled TOC, decompresses each module and writes a
standard 16-byte pyc header (CPython 3.13 magic) in front of the marshalled
code object, laid out as a normal package tree.
"""
import os
import shutil
import struct
import sys
import zlib

PYC_MAGIC = bytes.fromhex("f30d0d0a")  # CPython 3.13
HEADER = PYC_MAGIC + struct.pack("<III", 0, 0, 0)


def main(pyz_path, outdir):
    data = open(pyz_path, "rb").read()
    assert data[:4] == b"PYZ\x00", "not a PYZ"
    toc_pos, = struct.unpack("!i", data[8:12])
    import marshal
    toc = marshal.loads(data[toc_pos:])
    if isinstance(toc, list):
        toc = dict(toc)

    if os.path.isdir(outdir):
        shutil.rmtree(outdir)
    os.makedirs(outdir, exist_ok=True)

    made = 0
    for name, info in sorted(toc.items()):
        ispkg, offset, length = info
        blob = data[offset: offset + length]
        try:
            blob = zlib.decompress(blob)
        except zlib.error:
            pass
        parts = name.split(".")
        if ispkg:
            base = os.path.join(outdir, *parts, "__init__.pyc")
        else:
            base = os.path.join(outdir, *parts[:-1], parts[-1] + ".pyc")
        os.makedirs(os.path.dirname(base), exist_ok=True)
        with open(base, "wb") as fh:
            fh.write(HEADER + blob)
        made += 1
    print("wrote", made, "pyc files ->", outdir)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
