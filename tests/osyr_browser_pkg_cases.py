#!/usr/bin/env python3
"""OSYR — tests of OSYR Browser's packaging (package/osyr-browser, scripts/check-osyr-browser.py, the post-build
step, the policy file). No image, no build and no browser needed: made-up folders, a stand-in for readelf, and two
outputs of the real readelf on the real tarball (tests/osyr_browser_readelf/). Needs find, rsync and sh.

Run: python3 tests/osyr_browser_pkg_cases.py
"""
import glob
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHECK = os.path.join(ROOT, "scripts", "check-osyr-browser.py")
RELEASE_JSON = os.path.join(ROOT, "package", "osyr-browser", "release-json.py")
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
REAL = os.path.join(ROOT, "tests", "osyr_browser_readelf")
EXT_ID = "falken-browser@osyr.org"
APP = "usr/lib/osyr-browser"
XPI = f"{APP}/browser/extensions/{EXT_ID}.xpi"
FAILED, RAN = [], []

_spec = importlib.util.spec_from_file_location("check_osyr_browser", CHECK)
cob = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cob)

# A "library" is the first 20 bytes of an ELF file followed by what readelf would say about it
READELF = """#!/usr/bin/env python3
import sys
sys.stdout.write(open(sys.argv[-1], "rb").read()[20:].decode())
"""


def check(name, ok, detail=""):
    RAN.append(name)
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f": {detail}"))
    if not ok:
        FAILED.append(name)


def write(path, data, mode=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data if isinstance(data, bytes) else data.encode())
    if mode:
        os.chmod(path, mode)


def elf(path, text="", machine=62, mode=0o755):
    head = b"\x7fELF" + bytes([2, 1, 1]) + bytes(9) + (3).to_bytes(2, "little") + machine.to_bytes(2, "little")
    write(path, head + text.encode(), mode)


def needs(*libs, runpath=None, versions=()):
    out = "".join(f" 0x1 (NEEDED) Shared library: [{lib}]\n" for lib in libs)
    if runpath:
        out += f" 0x1d (RUNPATH) Library runpath: [{runpath}]\n"
    if versions:
        out += "Version needs section '.gnu.version_r' contains 1 entry:\n  000000: Version: 1  File: libc.so.6\n"
        out += "".join(f"  0x0010:   Name: {v}  Flags: none  Version: 2\n" for v in versions)
    return out


def package_in(folder):
    """The unpacked tarball."""
    for f in ("osyr-browser", "osyr-browser-bin"):
        elf(os.path.join(folder, f), needs("libc.so.6", versions=("GLIBC_2.34",)))
    elf(os.path.join(folder, "libxul.so"), needs("libown.so", "libc.so.6"))
    elf(os.path.join(folder, "libown.so"))
    write(os.path.join(folder, "dependentlibs.list"), "libown.so\nlibxul.so\n")
    write(os.path.join(folder, "omni.ja"), "omni")
    write(os.path.join(folder, "browser/omni.ja"), "omni")
    write(os.path.join(folder, "application.ini"), "[App]\nVersion=153.9.0\nBuildID=20261228005715\n")
    write(os.path.join(folder, "distribution/distribution.ini"), "[Global]\nversion=153.9.0esr-3\n")


def xpi_at(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        z.write(os.path.join(ROOT, "package/falken-browser-ext/firefox/src/manifest.json"), "manifest.json")
    os.chmod(path, 0o644)


RELEASE = {"version": "153.9.0esr", "release": 3, "build_id": "20261228005715", "mozilla_source_sha512": "a" * 128,
           "mozilla_signature_date": "2026-12-02T13:13:18Z", "recipe_commit": "b" * 40}


def rest_of_the_target(t):
    """What the image has beside the browser's folder."""
    elf(os.path.join(t, "usr/lib/libc.so.6"), "Version definition section '.gnu.version_d' contains 1 entry:\n"
        "  000000: Rev: 1  Flags: none  Index: 1  Cnt: 1  Name: GLIBC_2.34\n")
    for lib in ("libEGL.so.1", "libpulse.so.0", "libavcodec.so.60"):
        elf(os.path.join(t, "usr/lib", lib))
    os.makedirs(os.path.join(t, "usr/bin"), exist_ok=True)
    write(os.path.join(t, "usr/share/osyr/browser/release.json"), json.dumps(RELEASE))
    elf(os.path.join(t, "usr/lib/osyr/libosyr-vault-pkcs11.so"), mode=0o644)
    for rel in ("etc/osyr-browser/policies/policies.json", "etc/osyr-browser/defaults/pref/osyr.js",
                "usr/lib/mozilla/native-messaging-hosts/org.osyr.falken_browser.json",
                "usr/lib/falken/apps/browser/falken-browser-host"):
        with open(os.path.join(OVERLAY, rel), "rb") as fh:
            write(os.path.join(t, rel), fh.read())


def world(tmp):
    """(target, unpacked package, built XPI, readelf) as a finished, correct build has them."""
    pkg, built = os.path.join(tmp, "pkg"), os.path.join(tmp, "built.xpi")
    t = os.path.join(tmp, "target")
    package_in(pkg)
    xpi_at(built)
    shutil.copytree(pkg, os.path.join(t, APP))
    os.makedirs(os.path.dirname(os.path.join(t, XPI)))
    shutil.copy2(built, os.path.join(t, XPI))
    rest_of_the_target(t)
    readelf = os.path.join(tmp, "readelf")
    write(readelf, READELF, 0o755)
    for d, _, files in os.walk(tmp):   # (the modes the install gives, whatever the umask here)
        os.chmod(d, 0o755)
        for f in files:
            path = os.path.join(d, f)
            if not os.path.islink(path):
                os.chmod(path, 0o755 if os.stat(path).st_mode & 0o111 else 0o644)
    return t, pkg, built, readelf


def run(change=None):
    with tempfile.TemporaryDirectory() as tmp:
        t, pkg, built, readelf = world(tmp)
        if change:
            change(t, pkg, built, readelf)
        p = subprocess.run([sys.executable, "-I", "-B", CHECK, t, readelf, pkg, built], capture_output=True,
                           text=True)
        return p.returncode, p.stdout + p.stderr


def edit(rel, old, new):
    def change(t, *_):
        path = os.path.join(t, rel)
        with open(path, "rb") as fh:
            data = fh.read()
        assert old.encode() in data, (rel, old)
        write(path, data.replace(old.encode(), new.encode(), 1))
    return change


def remove(rel):
    return lambda t, *_: os.remove(os.path.join(t, rel))


def both(rel, maker):
    """The same file in the package and in the image: the two stay equal, and another check must object."""
    def change(t, pkg, *_):
        maker(os.path.join(pkg, rel))
        maker(os.path.join(t, APP, rel))
    return change


def check_cases():
    rc, out = run()
    check("a complete target passes", rc == 0, out[-800:])
    system = os.path.join("usr/lib")
    cases = [
        # the image's folder is the package and nothing else (M1)
        ("a junk library", lambda t, *_: elf(os.path.join(t, APP, "libjunk.so")), "libjunk.so: not part"),
        ("an extra preference file", lambda t, *_: write(os.path.join(t, APP, "defaults/pref/x.js"), "x", 0o644),
         "defaults/pref/x.js: not part"),
        ("a second XPI", lambda t, *_: xpi_at(os.path.join(t, APP, "browser/extensions/other@x.org.xpi")),
         "other@x.org.xpi: not part"),
        ("one byte of omni.ja", edit(f"{APP}/omni.ja", "omni", "omnj"), "omni.ja: not the package's (contents"),
        ("a file of the package missing", remove(f"{APP}/browser/omni.ja"), "browser/omni.ja: missing"),
        ("a program without its exec bit", lambda t, *_: os.chmod(os.path.join(t, APP, "libxul.so"), 0o644),
         "libxul.so: not the package's (kind or mode"),
        ("a link in place of a file",
         lambda t, *_: (os.remove(os.path.join(t, APP, "omni.ja")),
                        os.symlink("browser/omni.ja", os.path.join(t, APP, "omni.ja"))), "omni.ja: not the package's"),
        ("an XPI that is not the one built", lambda t, pkg, built, *_: write(built, "other"), "falken-browser"),
        # libraries
        ("a needed library is absent", remove("usr/lib/libc.so.6"), "needs libc.so.6"),
        ("a symbol version the image lacks", edit("usr/lib/libc.so.6", "GLIBC_2.34", "GLIBC_2.17"), "GLIBC_2.34"),
        ("a library of another architecture", lambda t, *_: elf(os.path.join(t, system, "libc.so.6"), machine=3),
         "needs libc.so.6"),
        ("a file of the browser of another architecture", both("libown.so", lambda p: elf(p, machine=3)),
         "not a 64-bit x86-64"),
        ("a program that needs a library of the browser's folder with no RUNPATH",
         both("osyr-browser-bin", lambda p: elf(p, needs("libown.so"))), "osyr-browser-bin needs libown.so"),
        ("a library that needs one the program does not preload",
         both("dependentlibs.list", lambda p: write(p, "libxul.so\n", 0o644)), "libxul.so needs libown.so"),
        ("no libavcodec", remove("usr/lib/libavcodec.so.60"), "libavcodec"),
        ("no program or library at all",
         lambda t, *_: [write(os.path.join(t, APP, f), "text") for f in
                        ("osyr-browser", "osyr-browser-bin", "libxul.so", "libown.so")], "no program in"),
        ("a readelf that fails", lambda t, pkg, built, readelf: write(readelf, "#!/bin/sh\nexit 1\n", 0o755),
         "failed on"),
        # the certificate bridge (stage 4b)
        ("no vault module", remove("usr/lib/osyr/libosyr-vault-pkcs11.so"), "module is not in the image"),
        ("the policy does not load the vault module",
         edit("etc/osyr-browser/policies/policies.json", "libosyr-vault-pkcs11.so", "libother.so"), "SecurityDevices"),
        ("the certificate question not locked",
         edit("etc/osyr-browser/policies/policies.json", "Ask Every Time", "Select Automatically"),
         "default_personal_cert"),
        ("a pref the policy engine refuses",
         edit("etc/osyr-browser/policies/policies.json", '"security.default_personal_cert"',
              '"security.utility_pkcs11_module_process.enabled": {"Value": false, "Status": "locked"},\n      '
              '"security.default_personal_cert"'), "utility_pkcs11_module_process"),
        ("the remember box not off", remove("etc/osyr-browser/defaults/pref/osyr.js"), "remember box"),
        ("the remember line commented out",
         edit("etc/osyr-browser/defaults/pref/osyr.js", 'pref("security.client_auth', '// pref("security.client_auth'),
         "remember box"),
        ("the remember line inside a block comment",
         edit("etc/osyr-browser/defaults/pref/osyr.js", 'pref("security.client_auth_certificate_default_remember_setting", 0);',
              '/*\npref("security.client_auth_certificate_default_remember_setting", 0);\n*/'), "remember box"),
        ("modules not locked into the main process",
         edit("etc/osyr-browser/defaults/pref/osyr.js", "false, locked);", "false);"), "locked into the main process"),
        ("a browser series not checked for the bridge",
         edit("usr/share/osyr/browser/release.json", "153.9.0esr", "166.0.0esr"), "certificate bridge was checked"),
        # the parts agree
        ("no extension", remove(XPI), "extensions"),
        ("no release.json", remove("usr/share/osyr/browser/release.json"), "release.json"),
        ("release.json of another version",
         edit("usr/share/osyr/browser/release.json", "153.9.0esr", "153.8.0esr"), "the program is"),
        ("another build id", edit(f"{APP}/application.ini", "005715", "000000"), "the program is"),
        ("no policy file", remove("etc/osyr-browser/policies/policies.json"), "policies.json"),
        ("a link in usr/bin", lambda t, *_: os.symlink("../lib/osyr-browser/osyr-browser",
                                                      os.path.join(t, "usr/bin/osyr-browser")), "only by its launcher"),
        ("a copy of the XPI for Mozilla's program",
         lambda t, *_: xpi_at(os.path.join(t, "usr/share/osyr/firefox/falken-browser.xpi")), "folder only"),
        ("developer tools on", edit("etc/osyr-browser/policies/policies.json", '"DisableDeveloperTools": true',
                                    '"DisableDeveloperTools": false'), "DisableDeveloperTools"),
    ]
    for name, change, word in cases:
        rc, out = run(change)
        check(f"fails: {name}", rc == 1 and word in out and "Traceback" not in out, f"rc {rc}: {out[-500:]}")
    rc, out = run(both("osyr-browser-bin", lambda p: elf(p, needs("libown.so", runpath="$ORIGIN"))))
    check("a program finds a library of its folder by $ORIGIN", rc == 0, out[-400:])
    if os.getuid():
        def closed(t, *_):
            write(os.path.join(t, APP, "shut/x"), "x")
            os.chmod(os.path.join(t, APP, "shut"), 0)
        with tempfile.TemporaryDirectory() as tmp:
            t, pkg, built, readelf = world(tmp)
            closed(t)
            p = subprocess.run([sys.executable, "-I", "-B", CHECK, t, readelf, pkg, built], capture_output=True,
                               text=True)
            os.chmod(os.path.join(t, APP, "shut"), 0o755)
        check("fails: a folder that cannot be read", p.returncode == 1 and "cannot read" in p.stderr, p.stderr[-300:])


def real_readelf_cases():
    """What the real readelf says about two files of the real tarball is read right."""
    with tempfile.TemporaryDirectory() as tmp:
        say = os.path.join(tmp, "readelf")

        def of(name):
            write(say, f"#!/bin/sh\ncat '{os.path.join(REAL, name)}.txt'\n", 0o755)
            return cob.elf_info(say, "x")

        needed, wanted, defined, search = of("libmozgtk.so")
        check("real readelf: needed libraries and versions of libmozgtk.so",
              needed == ["libgtk-3.so.0", "libgdk-3.so.0", "libpthread.so.0", "libc.so.6"]
              and wanted == {"libc.so.6": {"GLIBC_2.2.5"}} and not defined and not search,
              (needed, wanted, defined, search))
        needed, wanted, defined, search = of("libonnxruntime.so")
        check("real readelf: the broken RUNPATH of libonnxruntime.so names no folder",
              search == ["$"] and cob.search_path(search, APP) == ["usr/lib", "lib"] and "libc.so.6" in needed
              and defined and "libstdc++.so.6" in wanted, (search, needed, sorted(defined)[:3]))
    check("$ORIGIN is the file's folder", cob.search_path(["$ORIGIN", "${ORIGIN}/sub", "/opt/x", "rel"], APP)
          == [APP, APP + "/sub", "opt/x", "usr/lib", "lib"], cob.search_path(["$ORIGIN"], APP))


def strip_cases():
    """Buildroot's strip walks `find $(TARGET_DIR) \\( -path '$(TARGET_DIR)/<dir>' \\) -prune -o ...`
    (support/misc/utils.mk finddirclauses, Makefile STRIP_FIND_COMMON_CMD)."""
    with open(os.path.join(ROOT, "configs/osyr_x86_64_defconfig")) as fh:
        dirs = re.search(r'^BR2_STRIP_EXCLUDE_DIRS="(.*)"$', fh.read(), re.M).group(1).split()

    def found(t, names):
        clause = []
        for d in names:
            clause += (["-o"] if clause else []) + ["-path", f"{t}/{d}"]
        out = subprocess.run(["find", t, "(", *clause, ")", "-prune", "-o", "-type", "f", "-print"],
                             capture_output=True, text=True, check=True).stdout.split()
        return sorted(os.path.relpath(p, t) for p in out)

    with tempfile.TemporaryDirectory() as t:
        for rel in (f"{APP}/libxul.so", f"{APP}/browser/omni.ja", "usr/lib/libc.so.6"):
            write(os.path.join(t, rel), "x")
        check("strip: the defconfig's folder is left out", found(t, dirs) == ["usr/lib/libc.so.6"], found(t, dirs))
        check("strip: with a leading slash nothing would be left out", len(found(t, ["/" + APP])) == 3,
              found(t, ["/" + APP]))


def release_json_cases():
    manifest = {**RELEASE, "file": "osyr-browser-153.9.0esr-3.tar.xz"}
    del manifest["release"]

    def made(change):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = os.path.join(tmp, "pkg")
            package_in(pkg)
            m, out = os.path.join(tmp, "m.json"), os.path.join(tmp, "release.json")
            write(m, json.dumps({**manifest, **change}))
            p = subprocess.run([sys.executable, "-I", "-B", RELEASE_JSON, m, pkg, "153.9.0esr", "3", out],
                               capture_output=True, text=True)
            data = json.load(open(out)) if os.path.exists(out) else None
        return p.returncode, data, p.stderr

    rc, data, err = made({})
    check("release.json is made from the recipe's .json", rc == 0 and data == {"name": "OSYR Browser", **RELEASE},
          (rc, data, err))
    for name, change in (("another version", {"version": "153.8.0esr"}), ("another build id", {"build_id": "1"}),
                         ("another file", {"file": "osyr-browser-153.9.0esr-2.tar.xz"}),
                         ("no recipe commit", {"recipe_commit": ""})):
        rc, data, err = made(change)
        check(f"release.json: stops on {name}", rc != 0 and data is None and "release-json.py" in err, (rc, data, err))


def post_build_cases():
    """post-build.sh's own block: leftovers go, a rewritten library comes back, our XPI stays, the check passes."""
    with open(os.path.join(ROOT, "board/osyr/post-build.sh")) as fh:
        post = fh.read()
    block = post[post.index("# --- OSYR Browser:"):post.index("# --- /home holds only osyr")]
    with tempfile.TemporaryDirectory() as tmp:
        t, pkg, built, readelf = world(tmp)
        build = os.path.join(tmp, "build")
        with open(os.path.join(ROOT, "package/osyr-browser/osyr-browser.mk")) as fh:   # (the folder the .mk names)
            mk = dict(l.split(" = ", 1) for l in fh.read().splitlines() if l.startswith("OSYR_BROWSER_") and " = " in l)
        folder = "osyr-browser-%s-%s" % (mk["OSYR_BROWSER_MOZILLA_VERSION"], mk["OSYR_BROWSER_RELEASE"])
        shutil.copytree(pkg, os.path.join(build, folder, "osyr-browser"))
        os.makedirs(os.path.join(build, "osyr-browser-ext-0.1.0"))
        shutil.copy2(built, os.path.join(build, "osyr-browser-ext-0.1.0", "falken-browser.xpi"))
        os.makedirs(os.path.join(tmp, "host/bin"))
        shutil.copy2(readelf, os.path.join(tmp, "host/bin/x86_64-linux-readelf"))
        write(os.path.join(tmp, "config"), "BR2_PACKAGE_OSYR_BROWSER=y\n")
        write(os.path.join(t, APP, "old-version.so"), "left over")
        os.symlink("../lib/osyr-browser/osyr-browser", os.path.join(t, "usr/bin/osyr-browser"))
        xpi_at(os.path.join(t, "usr/share/osyr/firefox/falken-browser.xpi"))
        with open(os.path.join(t, APP, "libown.so"), "ab") as fh:
            fh.write(b"rewritten")
        env = {**os.environ, "BR2_CONFIG": os.path.join(tmp, "config"), "BUILD_DIR": build, "TARGET_DIR": t,
               "ROOT_DIR": ROOT, "HOST_DIR": os.path.join(tmp, "host")}
        p = subprocess.run(["sh", "-c", "set -e\n" + block], env=env, capture_output=True, text=True)
        check("post-build: the folder is made the package again and passes",
              p.returncode == 0 and not os.path.exists(os.path.join(t, APP, "old-version.so"))
              and os.path.exists(os.path.join(t, XPI)), (p.returncode, p.stdout[-300:], p.stderr[-500:]))
        shutil.rmtree(os.path.join(build, folder))
        p = subprocess.run(["sh", "-c", "set -e\n" + block], env=env, capture_output=True, text=True)
        check("post-build: stops, and deletes nothing, without the unpacked package",
              p.returncode != 0 and os.path.exists(os.path.join(t, APP, "libxul.so")), (p.returncode, p.stderr[-300:]))


def tree_cases():
    check("no policy of Mozilla's program is left", not os.path.exists(os.path.join(OVERLAY, "etc/firefox")))
    with open(os.path.join(ROOT, "configs/osyr_x86_64_defconfig")) as fh:
        conf = fh.read()
    check("the defconfig has both packages and not cog",
          all(f"\n{line}\n" in conf for line in (
              "BR2_PACKAGE_OSYR_BROWSER=y", "BR2_PACKAGE_OSYR_BROWSER_EXT=y",
              "BR2_PACKAGE_LIBGTK3_X11=y"))
          and "\nBR2_PACKAGE_COG=y" not in conf and "\nBR2_PACKAGE_WPEWEBKIT=y" not in conf)
    # (Buildroot passes these strings to the shell in quotes)
    bad = [(os.path.basename(mk), line.strip()) for mk in glob.glob(os.path.join(ROOT, "package", "*", "*.mk"))
           for line in open(mk) if re.match(r"\w+_(LICENSE|LICENSE_FILES|VERSION|SITE|SOURCE)\s*\+?=", line)
           and re.search(r"['\"`]", line)]
    check("no package string has a quote", not bad, bad)


def publish_cases():
    """scripts/publish.sh's browser functions alone, a git repository as the image's commit, with a pretend sudo (nothing) and curl (the file)."""
    text = open(os.path.join(ROOT, "scripts", "publish.sh")).read()
    fn = "".join(re.search(rf"^{n}\(\) \{{\n.*?^\}}\n", text, re.M | re.S).group(0)
                 for n in ("browser_check", "browser_pin", "browser_publish"))
    img = text[text.index("\nimg)\n"):text.index("\nmanifest)\n")]
    check("publish: looked at in the first run too, before the signature is asked for",
          0 < img.find("browser_check ") < img.find("manifest_build"))
    check("publish: the browser goes up once signed, before the image",
          img.index("manifest_build") < img.index("browser_publish") < img.index('publish "$upd"'))
    with tempfile.TemporaryDirectory() as d:
        root, rel, dl, stubs = (os.path.join(d, x) for x in ("root", "releases", "dl", "stubs"))
        names = ["osyr-browser-1.2esr-3.tar.xz", "osyr-browser-1.2esr-3.json"]
        for n in names:
            write(os.path.join(dl, n), f"contents of {n}")
        write(f"{root}/package/osyr-browser/osyr-browser.mk",
              "OSYR_BROWSER_MOZILLA_VERSION = 1.2esr\nOSYR_BROWSER_RELEASE = 3\n")
        sums = "".join(f"sha256  {hashlib.sha256(open(os.path.join(dl, n), 'rb').read()).hexdigest()}  {n}\n"
                       for n in names)
        write(f"{root}/package/osyr-browser/osyr-browser.hash", "# pinned\n" + sums)
        os.makedirs(rel)

        def git(*args):
            return subprocess.run(["git", "-C", root, "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                                  check=True, capture_output=True, text=True).stdout.strip()
        git("init", "-q")
        git("add", "package")
        git("-c", "commit.gpgsign=false", "commit", "-qm", "image")
        full = git("rev-parse", "HEAD")
        # the checkout moves on: what counts is the image's commit
        write(f"{root}/package/osyr-browser/osyr-browser.mk",
              "OSYR_BROWSER_MOZILLA_VERSION = 9.9esr\nOSYR_BROWSER_RELEASE = 1\n")
        write(f"{root}/package/osyr-browser/osyr-browser.hash", "")
        write(f"{stubs}/sudo", '#!/bin/sh\nexec "$@"\n', 0o755)
        write(f"{stubs}/curl", '#!/bin/sh\nfor a; do u=$a; done\ncat "$RELEASES/${u#https://x/}"\n', 0o755)

        def run(what="browser_publish"):
            return subprocess.run(["sh", "-c", "set -e\n" + fn + what + "\necho END"], capture_output=True,
                                  text=True, env={"PATH": stubs + ":" + os.environ["PATH"], "ROOT": root,
                                                  "RELEASES": rel, "URL": "https://x", "OSYR_BROWSER_DL": dl, "FULL": full})
        p = run("browser_check")
        check("publish: the first run's look changes nothing", p.returncode == 0 and not os.path.exists(f"{rel}/browser"),
              p.stderr)
        p = run()
        check("publish: both files", p.returncode == 0 and sorted(os.listdir(f"{rel}/browser")) == sorted(names),
              p.stdout + p.stderr)
        p = run()
        check("publish: again is fine", p.returncode == 0 and "END" in p.stdout, p.stderr)
        write(f"{rel}/browser/{names[1]}", "another")
        p = run()
        check("publish: a published name never changes", p.returncode != 0 and "another file" in p.stderr
              and open(f"{rel}/browser/{names[1]}").read() == "another", p.stderr)
        shutil.rmtree(f"{rel}/browser")
        write(os.path.join(dl, names[1]), "not the pinned one")
        p = run()
        check("publish: only the pinned files, and nothing if one is not", p.returncode != 0
              and not os.path.exists(f"{rel}/browser"), p.stdout + p.stderr)


def main():
    publish_cases()
    check_cases()
    real_readelf_cases()
    strip_cases()
    release_json_cases()
    post_build_cases()
    tree_cases()
    print(f"{len(RAN) - len(FAILED)}/{len(RAN)} passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
