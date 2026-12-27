#!/usr/bin/env python3
"""The SHA-256 of everything the build compiles with, per ESR version, in toolchains.lock.

    python3 -I lock.py has    <lock> <version>
    python3 -I lock.py check  <lock> <version> <mozbuild toolchains folder> <rust toolchain folder> <rust version>
    python3 -I lock.py write  <lock> <version> <mozbuild toolchains folder> <rust toolchain folder> <rust version> <out>

check: exit 1 if a downloaded archive or a file of the Rust toolchain is not the one in the lock. write: the lock with
this version's entry replaced by what is on disk, into <out>.
"""
import hashlib
import json
import os
import sys


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def archives(folder):
    """mach keeps each download as <hash of its address>-public%2Fbuild%2F<name>: the name is the key."""
    found = {}
    for n in sorted(os.listdir(folder)):
        path = os.path.join(folder, n)
        if os.path.isfile(path):
            name = n.split("%2F")[-1]
            if name in found:
                raise SystemExit("toolchains.lock: two downloads named %s" % name)
            found[name] = sha256(path)
    if not found:
        raise SystemExit("toolchains.lock: no downloaded toolchain in %s" % folder)
    return found


def rust_files(folder):
    """The programs and libraries of the toolchain (not rustup's own records, directly in lib/rustlib)."""
    found = {}
    for top, _, names in os.walk(folder):
        for n in names:
            path = os.path.join(top, n)
            rel = os.path.relpath(path, folder)
            if os.path.dirname(rel) == os.path.join("lib", "rustlib"):
                continue
            found[rel] = "-> " + os.readlink(path) if os.path.islink(path) else sha256(path)
    if not any(r == os.path.join("bin", "rustc") for r in found):
        raise SystemExit("toolchains.lock: no Rust toolchain in %s" % folder)
    return found


def differences(locked, found, rust):
    wrong = []
    if locked["rust"]["version"] != rust:
        wrong.append("Rust %s, locked %s" % (rust, locked["rust"]["version"]))
    for label, want, have in (("archive", locked["archives"], found["archives"]),
                              ("Rust file", locked["rust"]["files"], found["rust"]["files"])):
        for name, digest in have.items():
            if name not in want:
                wrong.append("%s not in the lock: %s" % (label, name))
            elif want[name] != digest:
                wrong.append("%s differs: %s" % (label, name))
        missing = sorted(set(want) - set(have))
        if label == "Rust file":
            wrong += ["Rust file missing: %s" % n for n in missing]
        elif missing:
            print("toolchains.lock: locked but not downloaded this time: %s" % ", ".join(missing))
    return wrong


def main(command, lock, version, *rest):
    data = {}
    if os.path.exists(lock):
        with open(lock) as f:
            data = json.load(f)
    if command == "has":
        if version not in data:
            raise SystemExit("toolchains.lock has no entry for %s: run once with UPDATE_LOCK=1 (see README)" % version)
        return
    toolchains, rust_folder, rust = rest[:3]
    found = {"archives": archives(toolchains), "rust": {"version": rust, "files": rust_files(rust_folder)}}
    if command == "write":
        data[version] = found
        with open(rest[3], "w") as f:
            json.dump(data, f, indent=1, sort_keys=True)
            f.write("\n")
    else:
        wrong = differences(data[version], found, rust)
        if wrong:
            raise SystemExit("toolchains.lock: NOT what was locked for %s:\n  %s" % (version, "\n  ".join(wrong[:30])))
    print("toolchains.lock: %s: %d archives, %d Rust files" % (command, len(found["archives"]),
                                                              len(found["rust"]["files"])))


if __name__ == "__main__":
    main(*sys.argv[1:])
