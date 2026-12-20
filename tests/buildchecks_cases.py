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

And one of the v0.60.0 test image (15 Dec 2026): systemd rebuilt with ACL (uaccess, the only way people reach the
sound card, camera and GPU since v0.60) stayed in its own per-package folder, and the image got 59 dependents' old
copies built without it: no sound card for the person on screen. post-build.sh now stops a target whose systemd
lacks ACL or the uaccess rule, and any per-package folder holding an old copy of a rebuilt package
(scripts/per-package-stale.py, which --fix replaces); the cases below run both on fake trees.

Usage: tests/buildchecks_cases.py     prints the cases that fail; exit code 1 if any.
"""
import json
import os
import re
import stat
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
    code = section("# --- SQLite with full-text search (FTS5)", "# --- systemd with access lists (uaccess)")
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


def uaccess_cases():
    code = section("# --- systemd with access lists (uaccess)", "# --- /home holds only osyr")
    check("post-build-has-uaccess-check", bool(code))
    if not code:
        return
    rule = 'TAG=="uaccess", ENV{MAJOR}!="", RUN{builtin}+="uaccess"\n'
    for name, feats, rules, want, says in (
            ("with-acl", b"+PAM +SECCOMP +OPENSSL +ACL +BLKID", rule, 0, ""),
            ("without-acl", b"+PAM +SECCOMP +OPENSSL -ACL +BLKID", rule, 1, "built without ACL"),
            ("without-uaccess-rule", b"+PAM +OPENSSL +ACL +BLKID", 'ENV{ID_SEAT}!="", TAG+="$env{ID_SEAT}"\n', 1,
             "uaccess builtin")):
        t = os.path.join(TMP, "sd-" + name)
        os.makedirs(os.path.join(t, "usr/lib/systemd"))
        os.makedirs(os.path.join(t, "usr/lib/udev/rules.d"))
        with open(os.path.join(t, "usr/lib/systemd/libsystemd-shared-258.so"), "wb") as f:
            f.write(b"\x7fELF\x00" + feats + b" -UTMP\x00")
        with open(os.path.join(t, "usr/lib/udev/rules.d/73-seat-late.rules"), "w") as f:
            f.write(rules)
        p = run_section(code, t)
        check(f"post-build-{name}", (p.returncode == 0) == (want == 0), (p.returncode, p.stdout, p.stderr))
        if says:
            check(f"post-build-{name}-says-why", says in p.stderr, p.stderr)
    t = os.path.join(TMP, "sd-none")
    os.makedirs(os.path.join(t, "usr/lib"))
    check("post-build-no-systemd-fails", run_section(code, t).returncode != 0)
    real = os.path.join(ROOT, "build", "output", "target")
    if os.path.isdir(os.path.join(real, "usr", "lib", "systemd")):
        p = run_section(code.split("# Any other rebuilt package")[0], real)
        print(f"note: this tree's build/output/target: {'systemd has ACL' if p.returncode == 0 else 'systemd WITHOUT ACL'}")


def per_package_stale_cases():
    """A fake per-package tree: sd (rebuilt) and two packages that depend on it, one with the old copy."""
    out = os.path.join(TMP, "pp-out")
    pp = os.path.join(out, "per-package")

    def put(path, data, link=None):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if link:
            os.symlink(link, path)
        else:
            open(path, "w").write(data)

    for pkg, files in (("sd", ["./usr/lib/libshared.so", "./usr/lib/libshared.so.1", "./usr/lib/rules"]),
                       ("app", ["./usr/bin/app", "./usr/lib/rules"]), ("other", ["./usr/bin/other"])):
        os.makedirs(os.path.join(out, "build", pkg + "-1.0"))
        open(os.path.join(out, "build", pkg + "-1.0", ".files-list.txt"), "w").write(
            "".join(f"{pkg},{f}\n" for f in files))
    put(f"{pp}/sd/target/usr/lib/libshared.so", "new +ACL")
    put(f"{pp}/sd/target/usr/lib/libshared.so.1", "", link="libshared.so")
    put(f"{pp}/sd/target/usr/lib/rules", "new rule")
    # app: an old copy of the library and of its link, and its own changed rules (it installed them: not old)
    put(f"{pp}/app/target/usr/lib/libshared.so", "old -ACL")
    put(f"{pp}/app/target/usr/lib/libshared.so.1", "", link="libshared.so.0")
    put(f"{pp}/app/target/usr/lib/rules", "app's own rule")
    put(f"{pp}/app/target/usr/bin/app", "app")
    # other: the same file by a hard link, as Buildroot's rsync leaves it
    os.makedirs(f"{pp}/other/target/usr/lib")
    os.link(f"{pp}/sd/target/usr/lib/libshared.so", f"{pp}/other/target/usr/lib/libshared.so")
    put(f"{pp}/other/target/usr/bin/other", "other")
    tool = [sys.executable, "-B", os.path.join(ROOT, "scripts", "per-package-stale.py"), "--out", out]
    p = subprocess.run(tool, capture_output=True, text=True)
    check("pp-stale-found", p.returncode == 1 and "sd's target files are old in 1 packages: app" in p.stdout,
          (p.returncode, p.stdout))
    check("pp-stale-names-files", "per-package/app/target/usr/lib/libshared.so" in p.stdout
          and "per-package/app/target/usr/lib/libshared.so.1" in p.stdout and "other" not in p.stdout
          and "usr/lib/rules" not in p.stdout, p.stdout)
    p = subprocess.run(tool + ["--fix"], capture_output=True, text=True)
    check("pp-stale-fix-runs", p.returncode == 0 and "2 files replaced" in p.stdout, (p.returncode, p.stdout))
    check("pp-stale-fixed-file", open(f"{pp}/app/target/usr/lib/libshared.so").read() == "new +ACL")
    check("pp-stale-fixed-link", os.readlink(f"{pp}/app/target/usr/lib/libshared.so.1") == "libshared.so")
    check("pp-stale-own-file-kept", open(f"{pp}/app/target/usr/lib/rules").read() == "app's own rule")
    check("pp-stale-hard-link-kept", os.stat(f"{pp}/other/target/usr/lib/libshared.so").st_ino
          == os.stat(f"{pp}/sd/target/usr/lib/libshared.so").st_ino)
    p = subprocess.run(tool, capture_output=True, text=True)
    check("pp-stale-clean-after-fix", p.returncode == 0 and "no old copies" in p.stdout, (p.returncode, p.stdout))
    p = subprocess.run(tool[:-2] + ["--out", os.path.join(TMP, "no-such-out")], capture_output=True, text=True)
    check("pp-stale-no-per-package-ok", p.returncode == 0, (p.returncode, p.stdout))
    per_package_fix_cases(put)


def per_package_fix_cases(put):
    """--fix on the awkward cases: the owner's hard links, a folder or a link where the owner has something else, a
    read-only folder; and no staging/ pass (a per-package folder has none: its sysroot is under host/)."""
    out = os.path.join(TMP, "pp-out2")
    pp = os.path.join(out, "per-package")
    files = ["./usr/bin/tool", "./usr/bin/tool-alias", "./usr/lib/sd-link", "./usr/lib/plugins/p.so",
             "./usr/share/sd/ro/data", "./usr/lib/other.so"]
    os.makedirs(os.path.join(out, "build", "sd-2.0"))
    open(os.path.join(out, "build", "sd-2.0", ".files-list.txt"), "w").write("".join(f"sd,{f}\n" for f in files))
    open(os.path.join(out, "build", "sd-2.0", ".files-list-staging.txt"), "w").write("sd,./usr/include/sd.h\n")
    put(f"{pp}/sd/target/usr/bin/tool", "new tool")
    os.link(f"{pp}/sd/target/usr/bin/tool", f"{pp}/sd/target/usr/bin/tool-alias")   # one program, two names
    put(f"{pp}/sd/target/usr/lib/sd-link", "", link="other.so")
    put(f"{pp}/sd/target/usr/lib/plugins/p.so", "new plugin")
    put(f"{pp}/sd/target/usr/share/sd/ro/data", "new data")
    put(f"{pp}/sd/target/usr/lib/other.so", "new other")
    put(f"{pp}/sd/host/x86_64-buildroot-linux-gnu/sysroot/usr/include/sd.h", "new header")
    # dep: old copies of all; a folder where sd has a link; a link where sd has a folder; a read-only folder
    put(f"{pp}/dep/target/usr/bin/tool", "old tool")
    put(f"{pp}/dep/target/usr/bin/tool-alias", "old tool")
    os.makedirs(f"{pp}/dep/target/usr/lib/sd-link")
    put(f"{pp}/dep/target/usr/lib/sd-link/inside", "a folder of the old build")
    put(f"{TMP}/pp-elsewhere/p.so", "outside the per-package folder")
    os.symlink(f"{TMP}/pp-elsewhere", f"{pp}/dep/target/usr/lib/plugins")
    put(f"{pp}/dep/target/usr/share/sd/ro/data", "old data")
    os.chmod(f"{pp}/dep/target/usr/share/sd/ro", 0o555)
    put(f"{pp}/dep/target/usr/lib/other.so", "old other")
    put(f"{pp}/dep/host/x86_64-buildroot-linux-gnu/sysroot/usr/include/sd.h", "old header (per-package paths rewritten)")
    tool = [sys.executable, "-B", os.path.join(ROOT, "scripts", "per-package-stale.py"), "--out", out]
    try:
        p = subprocess.run(tool, capture_output=True, text=True)
        check("pp-kind-found", p.returncode == 1 and "usr/lib/sd-link: a folder there, a link in sd's" in p.stdout
              and "usr/lib/plugins/p.so: usr/lib/plugins is a link there, a folder in sd's" in p.stdout, p.stdout)
        check("pp-no-staging-pass", "sd.h" not in p.stdout and "staging" not in p.stdout, p.stdout)
        p = subprocess.run(tool + ["--fix"], capture_output=True, text=True)
        check("pp-fix-goes-on-and-fails", p.returncode == 1 and "4 files replaced" in p.stdout
              and "2 paths left as they are" in p.stdout and "  per-package/dep/target/usr/lib/sd-link: " in p.stdout,
              (p.returncode, p.stdout))
        t, a = os.stat(f"{pp}/dep/target/usr/bin/tool"), os.stat(f"{pp}/dep/target/usr/bin/tool-alias")
        check("pp-fix-hard-links-kept", (t.st_ino == a.st_ino and t.st_nlink == 2
                                         and t.st_ino != os.stat(f"{pp}/sd/target/usr/bin/tool").st_ino
                                         and open(f"{pp}/dep/target/usr/bin/tool").read() == "new tool"), (t, a))
        check("pp-fix-read-only-folder", open(f"{pp}/dep/target/usr/share/sd/ro/data").read() == "new data"
              and stat.S_IMODE(os.stat(f"{pp}/dep/target/usr/share/sd/ro").st_mode) == 0o555)
        check("pp-fix-kind-left", os.path.isdir(f"{pp}/dep/target/usr/lib/sd-link")
              and open(f"{TMP}/pp-elsewhere/p.so").read() == "outside the per-package folder"
              and open(f"{pp}/dep/target/usr/lib/other.so").read() == "new other")
    finally:
        os.chmod(f"{pp}/dep/target/usr/share/sd/ro", 0o755)
    per_package_escape_cases(put)


def per_package_escape_cases(put):
    """A link on the way that both have, but the dependent's leads out of its per-package folder (an absolute one, or
    ../.. past it): never compared nor written through, listed, exit 1. One that stays inside is fixed as before."""
    out = os.path.join(TMP, "pp-out3")
    pp = os.path.join(out, "per-package")
    os.makedirs(os.path.join(out, "build", "sd-3.0"))
    open(os.path.join(out, "build", "sd-3.0", ".files-list.txt"), "w").write(
        "sd,./usr/lib64/q.so\nsd,./usr/libx/r.so\n")
    put(f"{pp}/sd/target/usr/lib/q.so", "new q")
    put(f"{pp}/sd/target/usr/lib64", "", link="lib")
    put(f"{pp}/sd/target/usr/lib/r.so", "new r")
    put(f"{pp}/sd/target/usr/libx", "", link="lib")
    put(f"{TMP}/pp-outside/q.so", "the build machine's own")
    put(f"{pp}/dep/target/usr/lib64", "", link=f"{TMP}/pp-outside")          # absolute: out of per-package/dep
    put(f"{pp}/dep/target/usr/lib/r.so", "old r")
    put(f"{pp}/dep/target/usr/libx", "", link="lib")                          # relative: stays inside
    tool = [sys.executable, "-B", os.path.join(ROOT, "scripts", "per-package-stale.py"), "--out", out]
    p = subprocess.run(tool + ["--fix"], capture_output=True, text=True)
    check("pp-link-out-listed", p.returncode == 1 and "usr/lib64/q.so: usr/lib64 is a link there that leads out of "
          "per-package/dep" in p.stdout and "1 files replaced" in p.stdout, (p.returncode, p.stdout))
    check("pp-link-out-untouched", open(f"{TMP}/pp-outside/q.so").read() == "the build machine's own"
          and open(f"{pp}/dep/target/usr/lib/r.so").read() == "new r", p.stdout)


def home_only_osyr_cases():
    code = section("# --- /home holds only osyr", "# --- Fonts: their folders")
    check("post-build-has-home-check", bool(code))
    if not code:
        return
    for name, entries, want in (("home-osyr-only", ["osyr"], 0), ("home-empty", [], 0), ("home-stray", ["osyr", "builder"], 1),
                                ("home-stray-only", ["builder"], 1), ("home-stray-file", ["osyr", ".x"], 1)):
        t = os.path.join(TMP, name)
        os.makedirs(os.path.join(t, "home"))
        for e in entries:
            os.makedirs(os.path.join(t, "home", e))
        p = run_section(code, t)
        check(f"post-build-{name}", (p.returncode == 0) == (want == 0), (p.returncode, p.stderr))
        if want:
            check(f"post-build-{name}-says-which", entries[-1] in p.stderr, p.stderr)
        # the check only looks: nothing in the target changes
        check(f"post-build-{name}-unchanged", sorted(os.listdir(os.path.join(t, "home"))) == sorted(entries))
    check("post-build-no-home-ok", run_section(code, os.path.join(TMP, "nohome")).returncode == 0)
    # the top folder and /run/user: a clean target passes; a stray or hidden top entry and /run/user each stop it
    for name, entries, want in (("top-clean", ["usr", "etc", "run"], 0),
                                ("top-stray-folder", ["usr", "h"], 1), ("top-hidden", ["usr", ".cache"], 1),
                                ("top-run-user", ["usr", "run/user/1000"], 1)):
        t = os.path.join(TMP, name)
        os.makedirs(os.path.join(t, "home"))
        for e in entries:
            os.makedirs(os.path.join(t, e))
        p = run_section(code, t)
        check(f"post-build-{name}", (p.returncode == 0) == (want == 0), (p.returncode, p.stderr))
        if want:
            check(f"post-build-{name}-says-which", ("run/user" if "run" in name else entries[-1]) in p.stderr, p.stderr)
        check(f"post-build-{name}-unchanged", all(os.path.isdir(os.path.join(t, e)) for e in entries))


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


def hyperv_cases():
    """v0.61.0: the kernel fragment keeps the Hyper-V guest drivers (the root disk's built in: no initramfs), and
    the publishing script has the hyperv part that makes the VHDX."""
    frag = open(os.path.join(ROOT, "board", "osyr", "kernel", "osyr.fragment")).read()
    for opt in ("CONFIG_HYPERV=y", "CONFIG_HYPERV_VMBUS=y", "CONFIG_HYPERV_STORAGE=y", "CONFIG_SCSI_FC_ATTRS=y",
                "CONFIG_HYPERV_NET=m", "CONFIG_HYPERV_KEYBOARD=m", "CONFIG_HID_HYPERV_MOUSE=m",
                "CONFIG_DRM_HYPERV=m", "CONFIG_HYPERV_UTILS=m", "CONFIG_HYPERV_BALLOON=m"):
        check(f"hyperv-kernel-{opt}", re.search(rf"^{re.escape(opt)}$", frag, re.M) is not None)
    check("hyperv-kernel-no-fb", re.search(r"^# CONFIG_FB_HYPERV is not set$", frag, re.M) is not None)
    pub = open(os.path.join(ROOT, "scripts", "publish.sh")).read()
    check("hyperv-publish-part", "\nhyperv)\n" in pub and "-O vhdx -o subformat=dynamic" in pub
          and "osyr.vhdx.zip" in pub and "tests/run.py\" boot" in pub)
    sh = subprocess.run(["sh", "-n", os.path.join(ROOT, "scripts", "publish.sh")], capture_output=True, text=True)
    check("hyperv-publish-syntax", sh.returncode == 0, sh.stderr)
    for page in ("web/index.html", "web/releases/index.html"):
        check(f"hyperv-web-{page}", "@HV_SIZE@" in open(os.path.join(ROOT, page)).read())
    check("hyperv-changelog", "<h2>v0.61.0 " in open(os.path.join(ROOT, "web", "changelog.html")).read())


def test_only_cases():
    """tests/imagecrypto (the suites' image libcrypto, by a .pth in a throwaway venv) stays out of the image: no file
    the image is made from names it or its variable, and none is a sitecustomize or a .pth (18 Dec 2026)."""
    words = ("imagecrypto", "OSYR_TEST_IMAGE_LIBCRYPTO", "sitecustomize", "OSYR_TEST_LIBCRYPTO")
    found = []
    for top in ("board", "package", "configs"):
        for d, _, files in os.walk(os.path.join(ROOT, top)):
            for f in files:
                path = os.path.join(d, f)
                if f == "sitecustomize.py" or f.endswith(".pth"):
                    found.append(path)
                    continue
                try:
                    with open(path, "rb") as fh:
                        data = fh.read()
                except OSError:
                    continue
                if any(w.encode() in data for w in words):
                    found.append(path)
    check("test-only-libcrypto-not-in-image", not found and os.path.exists(
        os.path.join(ROOT, "tests", "imagecrypto", "osyr_imagecrypto.py")), found[:5])


def main():
    test_only_cases()
    hyperv_cases()
    lf_pass_cases()
    fts5_cases()
    uaccess_cases()
    per_package_stale_cases()
    home_only_osyr_cases()
    font_dates_cases()
    fontcache_cases()
    print(f"buildchecks: {TOTAL - len(FAILED)}/{TOTAL} cases pass")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
