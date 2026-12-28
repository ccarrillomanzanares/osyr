#!/usr/bin/env python3
"""OSYR — tests of OSYR Browser's packaging (package/osyr-browser, scripts/check-osyr-browser.py, its policy file).
No image, no build and no browser needed: a made-up target folder and a stand-in for readelf.

Run: python3 tests/osyr_browser_pkg_cases.py
"""
import json
import os
import subprocess
import sys
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHECK = os.path.join(ROOT, "scripts", "check-osyr-browser.py")
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
EXT_ID = "falken-browser@osyr.org"
FAILED = []

# A "library" is an ELF mark followed by what readelf would say about it
READELF = """#!/usr/bin/env python3
import sys
sys.stdout.write(open(sys.argv[-1], "rb").read()[4:].decode())
"""


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f": {detail}"))
    if not ok:
        FAILED.append(name)


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data if isinstance(data, bytes) else data.encode())


def elf(path, text=""):
    write(path, b"\x7fELF" + text.encode())


def target_in(tmp):
    t = os.path.join(tmp, "target")
    app = os.path.join(t, "usr/lib/osyr-browser")
    needs = (" 0x1 (NEEDED) Shared library: [libc.so.6]\n 0x1 (NEEDED) Shared library: [libown.so]\n"
             "Version needs section '.gnu.version_r' contains 1 entry:\n  000000: Version: 1  File: libc.so.6  Cnt: 1\n"
             "  0x0010:   Name: GLIBC_2.34  Flags: none  Version: 2\n")
    for f in ("osyr-browser", "osyr-browser-bin"):
        elf(os.path.join(app, f), needs)
    elf(os.path.join(app, "libxul.so"))
    elf(os.path.join(app, "libown.so"))
    write(os.path.join(app, "omni.ja"), "x")
    write(os.path.join(app, "browser/omni.ja"), "x")
    write(os.path.join(app, "application.ini"), "[App]\nVersion=153.9.0\nBuildID=20261228005715\n")
    write(os.path.join(app, "distribution/distribution.ini"), "[Global]\nversion=153.9.0esr-3\n")
    elf(os.path.join(t, "usr/lib/libc.so.6"), "Version definition section '.gnu.version_d' contains 2 entries:\n"
        "  000000: Rev: 1  Flags: none  Index: 1  Cnt: 1  Name: GLIBC_2.34\n")
    for lib in ("libEGL.so.1", "libpulse.so.0", "libavcodec.so.60"):
        elf(os.path.join(t, "usr/lib", lib))
    os.makedirs(os.path.join(t, "usr/bin"))
    os.symlink("../lib/osyr-browser/osyr-browser", os.path.join(t, "usr/bin/osyr-browser"))
    write(os.path.join(t, "usr/share/osyr/browser/release.json"), json.dumps(
        {"version": "153.9.0esr", "release": 3, "build_id": "20261228005715", "mozilla_source_sha512": "a" * 128,
         "mozilla_signature_date": "2026-12-02T13:13:18Z", "recipe_commit": "b" * 40}))
    xpi = os.path.join(app, "browser/extensions", EXT_ID + ".xpi")
    os.makedirs(os.path.dirname(xpi))
    with zipfile.ZipFile(xpi, "w") as z:
        z.write(os.path.join(ROOT, "package/falken-browser-ext/firefox/src/manifest.json"), "manifest.json")
    for rel in ("etc/osyr-browser/policies/policies.json",
                "usr/lib/mozilla/native-messaging-hosts/org.osyr.falken_browser.json",
                "usr/lib/falken/apps/browser/falken-browser-host"):
        with open(os.path.join(OVERLAY, rel), "rb") as fh:
            write(os.path.join(t, rel), fh.read())
    return t


def run(change=None):
    with tempfile.TemporaryDirectory() as tmp:
        t = target_in(tmp)
        readelf = os.path.join(tmp, "readelf")
        write(readelf, READELF)
        os.chmod(readelf, 0o755)
        if change:
            change(t)
        p = subprocess.run([sys.executable, "-I", "-B", CHECK, t, readelf], capture_output=True, text=True)
        return p.returncode, p.stdout + p.stderr


def edit(rel, old, new):
    def change(t):
        path = os.path.join(t, rel)
        with open(path, "rb") as fh:
            data = fh.read()
        assert old.encode() in data, (rel, old)
        write(path, data.replace(old.encode(), new.encode()))
    return change


def remove(rel):
    return lambda t: os.remove(os.path.join(t, rel))


def main():
    rc, out = run()
    check("a complete target passes", rc == 0, out[-800:])
    cases = [
        ("a needed library is absent", remove("usr/lib/libc.so.6"), "needs libc.so.6"),
        ("a symbol version the image lacks", edit("usr/lib/libc.so.6", "GLIBC_2.34", "GLIBC_2.17"), "GLIBC_2.34"),
        ("no libavcodec", remove("usr/lib/libavcodec.so.60"), "libavcodec"),
        ("no extension", remove(f"usr/lib/osyr-browser/browser/extensions/{EXT_ID}.xpi"), "extensions"),
        ("no release.json", remove("usr/share/osyr/browser/release.json"), "release.json"),
        ("release.json of another version", edit("usr/share/osyr/browser/release.json", "153.9.0esr", "153.8.0esr"),
         "the program is"),
        ("another build id", edit("usr/lib/osyr-browser/application.ini", "005715", "000000"), "the program is"),
        ("no policy file", remove("etc/osyr-browser/policies/policies.json"), "policies.json"),
        ("developer tools on", edit("etc/osyr-browser/policies/policies.json", '"DisableDeveloperTools": true',
                                    '"DisableDeveloperTools": false'), "DisableDeveloperTools"),
    ]
    for name, change, word in cases:
        rc, out = run(change)
        check(f"fails: {name}", rc == 1 and word in out, f"rc {rc}: {out[-400:]}")

    with open(os.path.join(OVERLAY, "etc/firefox/policies/policies.json")) as fh:
        old = json.load(fh)["policies"]
    with open(os.path.join(OVERLAY, "etc/osyr-browser/policies/policies.json")) as fh:
        new = json.load(fh)["policies"]
    old["ExtensionSettings"].pop(EXT_ID)
    old["Preferences"].pop("xpinstall.signatures.required")
    check("the policy file is the old one without our extension and the signature switch", new == old)
    with open(os.path.join(ROOT, "configs/osyr_x86_64_defconfig")) as fh:
        conf = fh.read()
    check("the defconfig has both packages, unstripped, and keeps cog",
          all(f"\n{line}\n" in conf for line in (
              "BR2_PACKAGE_OSYR_BROWSER=y", "BR2_PACKAGE_OSYR_BROWSER_EXT=y",
              'BR2_STRIP_EXCLUDE_DIRS="/usr/lib/osyr-browser"', "BR2_PACKAGE_COG=y", "BR2_PACKAGE_LIBGTK3_X11=y")))
    print(f"{len(FAILED)} failed" if FAILED else "all passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
