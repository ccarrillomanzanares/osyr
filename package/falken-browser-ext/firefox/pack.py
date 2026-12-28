#!/usr/bin/env python3
"""OSYR — packs the other browser's Falken extension (docs/OTHER-BROWSER-PHASE-B.md section 1.1) into an XPI.

Usage: pack.py <firefox/src folder> <reader.js> <out.xpi>

The XPI holds manifest.json, the scripts it names (the background's) and those the background injects, each
taken from the src folder except reader.js, which is the Falken browser's own file (package/falken-browser-ext/src),
so both browsers read pages with the same code. Reproducible: the same sources give the same bytes on any machine
(files in a fixed order, stored uncompressed, one fixed date, fixed modes, no extra fields), so a test can check that
the image's XPI is the tree's sources and nothing else.
"""
import json
import os
import sys
import zipfile

DATE = (1980, 1, 1, 0, 0, 0)
INJECTED = ("policy.js", "reader.js", "content.js")   # = rules.js INJECT (the tests tie them)


def members(src, reader):
    """[(name in the XPI, path on disk)], manifest first, then the scripts in the order the manifest gives them."""
    with open(os.path.join(src, "manifest.json"), encoding="utf-8") as fh:
        m = json.load(fh)
    names = list(m.get("background", {}).get("scripts", []))
    names += [n for n in INJECTED if n not in names]   # (the content script's: injected, never declared)
    out = [("manifest.json", os.path.join(src, "manifest.json"))]
    for n in names:
        if n != os.path.basename(n) or not n.endswith(".js"):
            raise SystemExit(f"pack.py: {n!r} is not a plain script name")
        out.append((n, reader if n == "reader.js" else os.path.join(src, n)))
    return out


def pack(src, reader, out):
    tmp = out + ".tmp"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as z:
        for name, path in members(src, reader):
            with open(path, "rb") as fh:
                data = fh.read()
            info = zipfile.ZipInfo(name, DATE)
            info.compress_type = zipfile.ZIP_STORED
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            z.writestr(info, data)
    os.replace(tmp, out)


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    pack(*sys.argv[1:])
