#!/usr/bin/env python3
"""OSYR — writes release.json from the recipe's .json and stops if it is not about the unpacked tarball.

Usage: release-json.py <recipe's .json> <unpacked osyr-browser folder> <Mozilla version> <number> <out>
"""
import configparser
import json
import os
import sys

KEYS = ("build_id", "mozilla_source_sha512", "mozilla_signature_date", "recipe_commit")


def ini(path, section):
    c = configparser.ConfigParser(interpolation=None, strict=False)
    with open(path, encoding="utf-8") as fh:
        c.read_file(fh)
    return c[section]


def main(argv):
    if len(argv) != 6:
        raise SystemExit(__doc__)
    manifest, app, version, number, out = argv[1:]
    with open(manifest, encoding="utf-8") as fh:
        m = json.load(fh)
    program = ini(os.path.join(app, "application.ini"), "App")
    dist = ini(os.path.join(app, "distribution", "distribution.ini"), "Global")
    for what, got, want in (("the .json's version", m.get("version"), version),
                            ("the .json's file", m.get("file"), f"osyr-browser-{version}-{number}.tar.xz"),
                            ("application.ini's Version", program.get("version"), version.removesuffix("esr")),
                            ("application.ini's BuildID", program.get("buildid"), m.get("build_id")),
                            ("distribution.ini's version", dist.get("version"), f"{version}-{number}")):
        if got != want:
            raise SystemExit(f"release-json.py: {what} is {got!r}, not {want!r}")
    missing = [k for k in KEYS if not m.get(k)]
    if missing:
        raise SystemExit(f"release-json.py: the .json has no {', '.join(missing)}")
    with open(out, "w", encoding="utf-8") as fh:
        json.dump({"name": "OSYR Browser", "version": version, "release": int(number), **{k: m[k] for k in KEYS}},
                  fh, indent=1)
        fh.write("\n")


if __name__ == "__main__":
    main(sys.argv)
