#!/usr/bin/env python3
"""Minimal, dependency-free PyInstaller CArchive/PYZ extractor.

Written for the AOOSTAR-X read-only analysis task. Reads a PyInstaller onefile
executable and writes the embedded archive members to an output directory.
Implements the documented CArchive cookie + TOC layout and the PYZ layout
directly; no third-party packages are used or installed.

Layout (PyInstaller 5.x/6.x):
  [bootloader ELF/PE][CArchive payload][cookie(88 bytes)]
  cookie = magic(8) 'MEI\\x0c\\x0b\\x0a\\x0b\\x0e'
           | pkg_length(4) toc_offset(4) toc_length(4) pyvers(4)
           | pylibname(64)   -- all big-endian
  TOC entry = entry_length(4) offset(4) compressed_length(4) uncompressed_length(4)
               compression_flag(1) typecode(1) name(nul-terminated)
"""

import json
import marshal
import os
import struct
import sys
import zlib

MEI_MAGIC = b"MEI\x0c\x0b\x0a\x0b\x0e"
COOKIE_SIZE = 88


def find_cookie(data: bytes):
    off = data.rfind(MEI_MAGIC)
    if off < 0:
        raise SystemExit("no PyInstaller MEI magic found")
    if off + COOKIE_SIZE > len(data):
        raise SystemExit("truncated cookie")
    pkg_len, toc_off, toc_len, pyvers = struct.unpack("!iiii", data[off + 8:off + 24])
    pylib = data[off + 24:off + 88].split(b"\x00", 1)[0].decode("utf-8", "replace")
    return {
        "magic_offset": off,
        "pkg_length": pkg_len,
        "toc_offset": toc_off,
        "toc_length": toc_len,
        "python_version": pyvers,
        "python_library": pylib,
        "archive_start": off + COOKIE_SIZE - pkg_len,
        "trailing_bytes": len(data) - (off + COOKIE_SIZE),
    }


def parse_toc(data: bytes, archive_start: int, toc_off: int, toc_len: int):
    toc = []
    pos = archive_start + toc_off
    end = pos + toc_len
    while pos < end:
        entry_len, = struct.unpack("!i", data[pos:pos + 4])
        if entry_len <= 0:
            break
        off, clen, ulen = struct.unpack("!iii", data[pos + 4:pos + 16])
        cflag = data[pos + 16:pos + 17]
        tcode = data[pos + 17:pos + 18]
        name = data[pos + 18:pos + entry_len].split(b"\x00", 1)[0].decode("utf-8", "replace")
        toc.append({
            "name": name,
            "offset": off,
            "compressed_length": clen,
            "uncompressed_length": ulen,
            "compressed": (cflag == b"\x01") or (cflag == b"z"),
            "typecode": tcode.decode("latin-1"),
        })
        pos += entry_len
    return toc


def extract_entry(data: bytes, archive_start: int, entry: dict) -> bytes:
    start = archive_start + entry["offset"]
    raw = data[start:start + entry["compressed_length"]]
    if entry["compressed"]:
        return zlib.decompress(raw)
    return raw


def safe_target(outdir: str, name: str) -> str:
    parts = [p for p in name.replace("\\", "/").split("/") if p not in ("", ".", "..")]
    path = os.path.join(outdir, *parts)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    return path


def dump_pyz(pyz_bytes: bytes, outdir: str):
    """Parse PYZ archive TOC. Returns (toc_dict, list of extracted module files)."""
    if pyz_bytes[:4] != b"PYZ\x00":
        raise SystemExit("not a PYZ archive")
    pyc_magic = pyz_bytes[4:8]
    toc_pos, = struct.unpack("!i", pyz_bytes[8:12])
    toc = marshal.loads(pyz_bytes[toc_pos:])
    if isinstance(toc, list):            # PyInstaller 6.x stores a list of (name, info)
        toc = dict(toc)
    written = []
    mod_dir = os.path.join(outdir, "PYZ_modules")
    os.makedirs(mod_dir, exist_ok=True)
    for name, info in sorted(toc.items()):
        ispkg, offset, length = info
        blob = pyz_bytes[12 + offset:12 + offset + length]
        try:
            blob = zlib.decompress(blob)
        except zlib.error:
            pass
        out = os.path.join(mod_dir, name.replace(".", "__") + ".marshal")
        with open(out, "wb") as fh:
            fh.write(blob)
        written.append({"name": name, "ispkg": ispkg, "length": length, "out": out})
    return {"pyc_magic": pyc_magic.hex(), "module_count": len(toc), "modules": written}, toc


def main():
    exe, outdir = sys.argv[1], sys.argv[2]
    data = open(exe, "rb").read()
    cookie = find_cookie(data)
    toc = parse_toc(data, cookie["archive_start"], cookie["toc_offset"], cookie["toc_length"])
    os.makedirs(outdir, exist_ok=True)

    report = {"cookie": cookie, "toc_entry_count": len(toc), "entries": [], "pyz": None}
    for e in toc:
        rec = dict(e)
        try:
            blob = extract_entry(data, cookie["archive_start"], e)
            if e["typecode"] in ("s", "m", "x", "b", "d", "z"):
                path = safe_target(os.path.join(outdir, "carchive"), e["name"])
                with open(path, "wb") as fh:
                    fh.write(blob)
                rec["extracted_to"] = path
            elif e["typecode"] == "o":
                rec["value"] = blob.decode("utf-8", "replace")
            if e["typecode"] == "z":
                info, raw_toc = dump_pyz(blob, outdir)
                report["pyz"] = info
                with open(os.path.join(outdir, "pyz_toc.json"), "w") as fh:
                    json.dump({k: list(v) for k, v in raw_toc.items()}, fh, indent=1)
        except Exception as exc:  # keep going, record the failure
            rec["error"] = repr(exc)
        report["entries"].append(rec)

    with open(os.path.join(outdir, "carchive_report.json"), "w") as fh:
        json.dump(report, fh, indent=1)
    print(json.dumps({"cookie": cookie, "entries": len(toc),
                      "pyz_modules": (report["pyz"] or {}).get("module_count")}, indent=1))


if __name__ == "__main__":
    main()
