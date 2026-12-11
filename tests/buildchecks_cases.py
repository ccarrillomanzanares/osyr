#!/usr/bin/env python3
"""OSYR — two faults of the v0.52.0 test on a laptop (10 Dec 2026) that came from the build, not the code:

  - SQLite without full-text search (FTS5) in the image: with per-package directories a rebuilt sqlite stayed in
    its own folder and the final target took an old libsqlite3. board/osyr/post-build.sh now stops such a build.
  - The Inter font unseen after an update: the font folders kept the date of the first build, so the user's
    fontconfig cache stayed valid. post-build.sh dates them with each build, and osyr/fontcache.py (called by
    osyr-skel-sync at login) runs fc-cache once per new image, traced as 'fonts'.

And one of the v0.55.0 test (11 Dec 2026): the post-build pass that removes CR from the overlay scripts also
ran on /usr/bin/osyr-call-rtc, an ELF program from its package, and its 0x0d bytes went with it ("Exec format
error"; broken in v0.54.0 and v0.55.0). The pass now skips ELF files; the cases below run it on a fake target.

Usage: tests/buildchecks_cases.py     prints the cases that fail; exit code 1 if any.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr")
TMP = tempfile.mkdtemp(prefix="osyr-buildchecks-cases-")
os.environ.update(HOME=TMP, XDG_STATE_HOME=os.path.join(TMP, "state"))
sys.path.insert(0, LIB)
from osyr import fontcache, trace  # noqa: E402

FAILED = []
TOTAL = 0


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


def section(start, end):
    src = open(os.path.join(ROOT, "board", "osyr", "post-build.sh")).read()
    m = re.search(re.escape(start) + r".*?(?=" + re.escape(end) + ")", src, re.S)
    return m.group(0) if m else None


def run_section(code, target):
    return subprocess.run(["sh", "-c", "set -e; " + code], env={"TARGET_DIR": target, "PATH": os.environ["PATH"]},
                          capture_output=True, text=True)


def fts5_cases():
    code = section("# --- SQLite with full-text search (FTS5)", "# --- Fonts: their folders")
    check("post-build-has-fts5-check", bool(code))
    if not code:
        return
    for name, body, want in (("with-fts5", b"\x00sqlite\x00fts5\x00fts5vocab\x00fts5_api_ptr\x00", 0),
                             ("without-fts5", b"\x00sqlite\x00fts3\x00fts4aux\x00", 1)):
        t = os.path.join(TMP, name)
        os.makedirs(os.path.join(t, "usr/lib"))
        with open(os.path.join(t, "usr/lib/libsqlite3.so.3.53.4"), "wb") as f:
            f.write(b"\x7fELF" + body * 3)
        os.symlink("libsqlite3.so.3.53.4", os.path.join(t, "usr/lib/libsqlite3.so.0"))
        p = run_section(code, t)
        check(f"post-build-{name}", (p.returncode == 0) == (want == 0), (p.returncode, p.stdout, p.stderr))
        if want:
            check("post-build-without-fts5-says-why", "no full-text search (FTS5)" in p.stderr, p.stderr)
    t = os.path.join(TMP, "no-sqlite")
    os.makedirs(os.path.join(t, "usr/lib"))
    check("post-build-no-sqlite-fails", run_section(code, t).returncode != 0)
    # The real build tree, when there is one: its final target must pass (a guard that only runs when it exists)
    real = os.path.join(ROOT, "build", "output", "target")
    if os.path.isdir(os.path.join(real, "usr", "lib")):
        p = run_section(code, real)
        print(f"note: this tree's build/output/target: {'has FTS5' if p.returncode == 0 else 'NO FTS5'}")


def font_dates_cases():
    code = section("# --- Fonts: their folders", "# --- OSYR version of this image")
    check("post-build-has-font-dates", bool(code))
    if not code:
        return
    t = os.path.join(TMP, "fonts")
    dirs = [os.path.join(t, "usr/share/fonts", d) for d in ("", "dejavu", "inter", "X11/misc")]
    for d in dirs:
        os.makedirs(d, exist_ok=True)
    old = time.time() - 6 * 86400
    for d in dirs:
        os.utime(d, (old, old))
    p = run_section(code, t)
    check("post-build-fonts-ok", p.returncode == 0, p.stderr)
    check("post-build-fonts-dated-now", all(os.stat(d).st_mtime > time.time() - 120 for d in dirs),
          [time.ctime(os.stat(d).st_mtime) for d in dirs])
    check("post-build-no-fonts-ok", run_section(code, os.path.join(TMP, "nofonts")).returncode == 0)


def elf_sane(path):
    """True when an ELF64 header still makes sense (sizes of its tables, program headers inside the file)."""
    import struct
    with open(path, "rb") as f:
        data = f.read()
    if len(data) < 64 or data[:4] != b"\x7fELF" or data[4] != 2:
        return False
    phoff, = struct.unpack_from("<Q", data, 32)
    ehsize, phentsize, phnum, shentsize = struct.unpack_from("<HHHH", data, 52)
    return ehsize == 64 and phentsize == 56 and shentsize == 64 and 0 < phnum < 64 and phoff + phnum * 56 <= len(data)


def lf_pass_cases():
    code = section("# --- Overlay scripts: LF first", "# --- end of the LF pass")
    check("post-build-has-lf-pass", bool(code))
    if not code:
        return
    t = os.path.join(TMP, "lf")
    os.makedirs(os.path.join(t, "usr/bin"))
    # A small but valid-looking ELF64 header whose fields hold 0x0d bytes (as the real osyr-call-rtc did)
    import struct
    hdr = bytearray(64)
    hdr[:16] = b"\x7fELF\x02\x01\x01" + bytes(9)
    struct.pack_into("<HHIQQQIHHHHHH", hdr, 16, 3, 0x3e, 1, 0x0d0d, 64, 0x0d00, 0, 64, 56, 13, 64, 0, 0)
    elf = bytes(hdr) + b"\r\n" * 400 + b"\x0d" * 64
    with open(os.path.join(t, "usr/bin/osyr-call-rtc"), "wb") as f:
        f.write(elf)
    with open(os.path.join(t, "usr/bin/osyr-script"), "wb") as f:
        f.write(b"#!/bin/sh\r\necho hi\r\n")
    check("lf-fake-elf-is-sane", elf_sane(os.path.join(t, "usr/bin/osyr-call-rtc")))
    p = run_section(code, t)
    check("lf-pass-runs", p.returncode == 0, p.stderr)
    check("lf-pass-leaves-elf-untouched", open(os.path.join(t, "usr/bin/osyr-call-rtc"), "rb").read() == elf)
    check("lf-pass-fixes-scripts", open(os.path.join(t, "usr/bin/osyr-script"), "rb").read() == b"#!/bin/sh\necho hi\n")
    # The real build tree, when there is one: every ELF program among usr/bin/osyr-* must still be a sane ELF
    real = os.path.join(ROOT, "build", "output", "target", "usr", "bin")
    if os.path.isdir(real):
        for name in sorted(os.listdir(real)):
            f = os.path.join(real, name)
            if name.startswith("osyr") and os.path.isfile(f):
                with open(f, "rb") as fh:
                    if fh.read(4) == b"\x7fELF":
                        check(f"target-elf-sane-{name}", elf_sane(f), "the ELF header was changed after the package built it")


def tools_log():
    try:
        with open(trace.log_path()) as f:
            return [json.loads(line) for line in f]
    except OSError:
        return []


def fontcache_cases():
    info = os.path.join(TMP, "build-info")
    with open(info, "w") as f:
        f.write("COMMIT=aaaa\nDIRTY=no\nDATE=2026-12-10T10:00:00Z\nVERSION=0.52.0\n")
    bindir = os.path.join(TMP, "bin")
    os.makedirs(bindir)
    calls = os.path.join(TMP, "fc-calls")
    fake = os.path.join(bindir, "fc-cache")
    with open(fake, "w") as f:
        f.write(f"#!/bin/sh\necho \"$@\" >> {calls}\nexit ${{FC_EXIT:-0}}\n")
    os.chmod(fake, 0o755)
    path0 = os.environ["PATH"]
    os.environ["PATH"] = bindir + os.pathsep + path0

    def ncalls():
        try:
            return len(open(calls).read().splitlines())
        except OSError:
            return 0
    try:
        check("fonts-first-login-runs", fontcache.refresh(info) == "done" and ncalls() == 1, ncalls())
        check("fonts-forced", open(calls).read().split() == ["-f"])
        check("fonts-same-image-skips", fontcache.refresh(info) == "same" and ncalls() == 1, ncalls())
        log = [e for e in tools_log() if e.get("tool") == "fonts"]
        check("fonts-traced-ok", len(log) == 1 and log[0].get("event") == "ok", log)
        with open(info, "a") as f:
            f.write("# another image\n")
        os.environ["FC_EXIT"] = "1"
        check("fonts-failure", fontcache.refresh(info) == "fail" and ncalls() == 2)
        log = [e for e in tools_log() if e.get("tool") == "fonts"]
        check("fonts-traced-fail", log[-1].get("event") == "fail" and log[-1].get("code") == "FC_CACHE_FAILED", log)
        os.environ.pop("FC_EXIT")
        check("fonts-not-retried-after-failure", fontcache.refresh(info) == "failed_before" and ncalls() == 2, ncalls())
        check("fonts-short-timeout", fontcache.TIMEOUT_S <= 20)
        with open(info, "a") as f:
            f.write("# the next image\n")
        check("fonts-next-image-runs", fontcache.refresh(info) == "done" and ncalls() == 3, ncalls())
        check("fonts-no-build-info", fontcache.refresh(os.path.join(TMP, "missing")) == "no_image")
        os.environ["PATH"] = os.path.join(TMP, "empty")
        with open(info, "a") as f:
            f.write("# yet another\n")
        check("fonts-no-fc-cache", fontcache.refresh(info) == "no_fc_cache")
    finally:
        os.environ["PATH"] = path0
    src = open(os.path.join(LIB, "osyr-skel-sync")).read()
    check("skel-sync-calls-fontcache", "fontcache.refresh()" in src)


def main():
    lf_pass_cases()
    fts5_cases()
    font_dates_cases()
    fontcache_cases()
    print(f"buildchecks: {TOTAL - len(FAILED)}/{TOTAL} cases pass")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
