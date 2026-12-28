#!/usr/bin/env python3
"""OSYR — the browser (OSYR Browser, in the image: docs/FIREFOX-MAIN-PLAN.md): its launcher (osyr/other_browser.py),
whether it is old, the policies, and what the docs and the person's texts say.

Usage: tests/otherbrowser_cases.py     prints the cases that fail; exit code 1 if any.
No root, no network, no build: the program is a stand-in folder of this user's.  What only a booted image shows is in
tests/vm-checks.sh, section [other-browser].
"""
import argparse
import contextlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time

import tmpclean  # noqa: F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
sys.path.insert(0, os.path.join(OVERLAY, "usr", "lib", "osyr"))
from osyr import other_browser as ob  # noqa: E402
from osyr import zones  # noqa: E402

FAILED, COUNT = [], [0]


def check(name, ok, detail=""):
    COUNT[0] += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name} {detail}")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def make_browser(top, version="153.9.0"):
    """A stand-in of /usr/lib/osyr-browser, in a tree of this user's."""
    os.makedirs(top, exist_ok=True)
    for d in (os.path.dirname(top), top):
        os.chmod(d, 0o755)
    for name, text in (("osyr-browser", "#!/bin/sh\nexit 0\n"), ("osyr-browser-bin", "#!/bin/sh\nexit 0\n"),
                       ("application.ini", f"[App]\nName=OSYR-Browser\nVersion={version}\n\n[Gecko]\nVersion=9\n")):
        with open(os.path.join(top, name), "w") as f:
            f.write(text)
        os.chmod(os.path.join(top, name), 0o755)


@contextlib.contextmanager
def stand_in(tmp, version="153.9.0"):
    """(root, the browser's folder) with the launcher pointed at them; removed from the environment after."""
    root = os.path.realpath(tempfile.mkdtemp(dir=tmp))
    top = os.path.join(root, "usr", "lib", "osyr-browser")
    os.makedirs(top)
    for d in (root, os.path.join(root, "usr"), os.path.join(root, "usr", "lib")):
        os.chmod(d, 0o755)
    make_browser(top, version)
    os.environ.update(OSYR_BROWSER_DIR=top, OSYR_BROWSER_UID=str(os.getuid()), OSYR_BROWSER_TOP=root)
    try:
        yield root, top
    finally:
        for k in ("OSYR_BROWSER_DIR", "OSYR_BROWSER_UID", "OSYR_BROWSER_TOP", "OSYR_BROWSER_RELEASE"):
            os.environ.pop(k, None)


def trust_cases(tmp):
    """The one fixed path: root's, writable by nobody else, the folders above it too."""
    with stand_in(tmp) as (root, top):
        v, prog = ob.installed()
        check("installed-ok", v == "153.9.0" and prog == os.path.join(top, "osyr-browser"), (v, prog))
        check("looks-installed", ob.looks_installed() and ob.the_browser() == "firefox")

        def refused(label, want="UNSAFE_INSTALL"):
            try:
                ob.installed()
                check(f"installed-refused-{label}", False, "accepted")
            except ob.Refused as e:
                check(f"installed-refused-{label}", e.code == want, e.code)

        for name in ("osyr-browser", "osyr-browser-bin", "application.ini", "", "..", os.path.join("..", ".."),
                     os.path.join("..", "..", "..")):
            path = os.path.normpath(os.path.join(top, name)) if name else top
            for mode in (0o775, 0o757, 0o4755):
                os.chmod(path, mode)
                refused(f"{name or 'folder'}-{mode:o}")
                os.chmod(path, 0o755)
        os.environ["OSYR_BROWSER_UID"] = str(os.getuid() + 1)
        refused("other-owner")
        check("looks-installed-other-owner", not ob.looks_installed())
        os.environ["OSYR_BROWSER_UID"] = str(os.getuid())
        for name in ("osyr-browser", "osyr-browser-bin"):
            path = os.path.join(top, name)
            os.rename(path, path + ".real")
            os.symlink(path + ".real", path)
            refused(f"link-{name}")
            os.unlink(path)
            os.rename(path + ".real", path)
        lib = os.path.dirname(top)
        os.rename(lib, lib + ".real")
        os.symlink(lib + ".real", lib)
        refused("link-above")
        os.unlink(lib)
        os.rename(lib + ".real", lib)
        for name in ("osyr-browser-bin", "application.ini"):
            path = os.path.join(top, name)
            os.rename(path, path + ".gone")
            refused(f"incomplete-{name}")
            os.rename(path + ".gone", path)
        os.chmod(os.path.join(top, "osyr-browser-bin"), 0o644)
        refused("not-executable")
        os.chmod(os.path.join(top, "osyr-browser-bin"), 0o755)
        os.rename(os.path.join(top, "osyr-browser"), os.path.join(top, "x"))
        refused("no-program", "NOT_INSTALLED")
        check("the-browser-cog-without-program", ob.the_browser() == "cog")
        os.rename(os.path.join(top, "x"), os.path.join(top, "osyr-browser"))
        check("installed-again", ob.installed()[0] == "153.9.0")
    check("fixed-place", ob.base() == "/usr/lib/osyr-browser" and ob.owner_uid() == 0 and ob.folders()
          == ["/", "/usr", "/usr/lib", "/usr/lib/osyr-browser"])
    # the installed system never listens to a variable about where the program is
    saved, was = ob.__file__, dict(os.environ)
    ob.__file__ = "/usr/lib/osyr/osyr/other_browser.py"
    os.environ.update(OSYR_BROWSER_DIR="/tmp/x", OSYR_BROWSER_UID="1000", OSYR_BROWSER_TOP="/tmp",
                      OSYR_BROWSER_RELEASE="/tmp/r")
    try:
        check("installed-system-ignores-variables", ob.base() == ob.BROWSER_DIR and ob.owner_uid() == 0
              and ob.folders()[0] == "/" and ob.test_setting("OSYR_BROWSER_RELEASE") is None)
    finally:
        ob.__file__ = saved
        os.environ.clear()
        os.environ.update(was)


def condition_cases(tmp):
    """Old or not, from release.json and image.today() alone."""
    day_ = 86400
    signed = 1_800_000_000
    info = {"version": "153.9.0esr", "mozilla_source_sha512": "0" * 128, "recipe_commit": "abc",
            "mozilla_signature_date": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(signed))}
    saved = ob.today
    try:
        for label, now, want in (("new", signed + day_, "ok"), ("35-days", signed + 35 * day_, "ok"),
                                 ("after-35-days", signed + 35 * day_ + 1, "late"),
                                 ("signed-a-day-ahead", signed - day_, "ok")):
            ob.today = lambda now=now: now
            c = ob.condition("153.9.0", info)
            check(f"condition-{label}", c["state"] == want and c.get("why") == ("old-release" if want == "late"
                                                                              else None), c)
        for label, now in (("signed-after-today", signed - day_ - 1), ("clock-far-behind", signed - 400 * day_)):
            ob.today = lambda now=now: now
            c = ob.condition("153.9.0", info)
            check(f"condition-{label}", c["state"] == "late" and c["why"] == "unknown-age" and c["signed"] is None, c)
        ob.today = lambda: signed + day_
        for label, bad in (("no-file", {}), ("no-date", {"version": "153.9.0esr"}),
                           ("bad-date", dict(info, mozilla_signature_date="yesterday")),
                           ("date-not-text", dict(info, mozilla_signature_date=5)),
                           ("other-version", dict(info, version="153.8.0esr")),
                           ("no-version", {k: v for k, v in info.items() if k != "version"})):
            c = ob.condition("153.9.0", bad)
            check(f"condition-unknown-age-{label}", c["state"] == "late" and c["why"] == "unknown-age", c)
        check("stale-days", ob.STALE_DAYS == 35)
        with stand_in(tmp) as (root, top):
            release = os.path.join(root, "release.json")
            os.environ["OSYR_BROWSER_RELEASE"] = release
            with open(release, "w") as f:
                json.dump(info, f)
            r = ob.status()
            check("status-ok", r.ok and r.data["version"] == "153.9.0" and r.data["state"] == "ok", r.as_dict())
            check("warning-none", ob.warning() is None and ob.notice().data == {"notice": False})
            ob.today = lambda: signed + 40 * day_
            r = ob.status()
            check("status-late", not r.ok and r.code == "OTHER_BROWSER_LATE" and "/update" in r.text, r.as_dict())
            check("warning-late", "security fixes" in (ob.warning() or ""), ob.warning())
            said = []
            kept, ob.say = ob.say, lambda title, text, urgent=False: said.append((title, urgent))
            try:
                check("notice-late", ob.notice().data == {"notice": True} and said == [("OSYR Browser", True)], said)
            finally:
                ob.say = kept
            texts = [ob.words(c) for c in (ob.condition("153.9.0", info), ob.condition("153.9.0", {}),
                                           {"state": "not-installed"})]
            ob.today = lambda: signed
            texts.append(ob.words(ob.condition("153.9.0", info)))
            check("texts-no-marks", not any(re.search(r"firefox|mozilla", t, re.I) for t in texts), texts)
            with open(release, "w") as f:
                f.write("[not json")
            check("release-unreadable", ob.release() == {} and ob.current_condition()["why"] == "unknown-age")
            os.chmod(os.path.join(top, "osyr-browser"), 0o777)
            r = ob.status()
            check("status-unsafe", not r.ok and r.code == "OTHER_BROWSER_UNSAFE" and ob.warning(), r.as_dict())
            os.unlink(os.path.join(top, "osyr-browser"))
            r = ob.status()
            check("status-not-in-image", r.ok and r.data["state"] == "not-installed" and ob.warning() is None,
                  r.as_dict())
    finally:
        ob.today = saved
    r = ob.moved()
    check("old-words-explain", not r.ok and "osyr update browser status" in r.text and "\n" not in r.text, r.text)
    from osyr import cli
    parser = cli.build_parser()
    for words in ("status", "notice", "now", "rollback"):
        a = parser.parse_args(["update", "other-browser", words])
        check(f"old-word-{words}", a.func(a).code == "COMMAND_MOVED")
    for words in ("status", "notice"):
        parser.parse_args(["update", "browser", words])


def profile_cases(tmp):
    """Before a start: the old policy's copy of the extension goes, a newer major version's profile is not opened."""
    os.environ["XDG_STATE_HOME"] = tempfile.mkdtemp(dir=tmp)
    try:
        profile = tempfile.mkdtemp(dir=tmp)
        ext = os.path.join(profile, "extensions")
        os.mkdir(ext)
        ours = os.path.join(ext, "falken-browser@osyr.org.xpi")
        other = os.path.join(ext, "uBlock0@raymondhill.net.xpi")
        for f in (ours, other):
            open(f, "w").write("x")
        check("xpi-removed", ob.remove_old_extension(profile) and not os.path.exists(ours) and os.path.exists(other))
        check("xpi-none", not ob.remove_old_extension(profile))
        outside = tempfile.mkdtemp(dir=tmp)
        target = os.path.join(outside, "falken-browser@osyr.org.xpi")
        open(target, "w").write("x")
        os.symlink(target, ours)
        check("xpi-link-kept", not ob.remove_old_extension(profile) and os.path.islink(ours) and os.path.exists(target))
        os.unlink(ours)
        os.mkdir(ours)
        check("xpi-folder-kept", not ob.remove_old_extension(profile) and os.path.isdir(ours))
        linked = tempfile.mkdtemp(dir=tmp)
        os.symlink(outside, os.path.join(linked, "extensions"))
        check("xpi-linked-folder-not-followed", not ob.remove_old_extension(linked) and os.path.exists(target))
        via = os.path.join(tempfile.mkdtemp(dir=tmp), "profile")
        real = tempfile.mkdtemp(dir=tmp)
        os.mkdir(os.path.join(real, "extensions"))
        open(os.path.join(real, "extensions", "falken-browser@osyr.org.xpi"), "w").write("x")
        os.symlink(real, via)
        check("xpi-linked-profile-not-followed", not ob.remove_old_extension(via)
              and os.path.exists(os.path.join(real, "extensions", "falken-browser@osyr.org.xpi")))

        p = tempfile.mkdtemp(dir=tmp)
        compat = os.path.join(p, "compatibility.ini")

        def refused(last):
            if last is not None:
                open(compat, "w").write(f"[Compatibility]\nLastVersion={last}\nLastOSABI=Linux_x86_64-gcc3\n")
            try:
                ob.check_profile_version(p, "153.9.0esr")
                return False
            except ob.Refused as e:
                return e.code == "OTHER_BROWSER_NEWER_PROFILE" and "damage" in e.text
        check("compat-no-file", not refused(None))
        check("compat-same", not refused("153.9.0_20261201000000/20261201000000"))
        check("compat-newer-minor", not refused("153.12.0_20270101000000/20270101000000"))
        check("compat-older-major", not refused("140.3.0_20250101000000/20250101000000"))
        check("compat-newer-major", refused("164.0_20270601000000/20270601000000"))
        check("compat-garbage", not refused("abc"))

        # through launch(): nothing started, said, and the extension's copy taken out before a start
        with stand_in(tmp):
            home = tempfile.mkdtemp(dir=tmp)
            said, started, placed = [], [], []

            class Child:
                pid, returncode = 4242, 0

                def wait(self, timeout=None):
                    raise subprocess.TimeoutExpired("x", timeout)
            saved = (ob.say, ob.subprocess.Popen, ob.running, ob.place, ob.browser_desktop, ob.remind_at_launch,
                     dict(os.environ))
            try:
                os.environ.update(HOME=home, WAYLAND_DISPLAY="wayland-x", XDG_RUNTIME_DIR=tempfile.mkdtemp(dir=tmp),
                                  MOZ_ALLOW_DOWNGRADE="1")
                for k in ("XDG_CONFIG_HOME", "OSYR_CHAT_SESSION", ob.STAY_ENV, ob.RESTORE_ENV):
                    os.environ.pop(k, None)
                ob.say = lambda title, text, urgent=False: said.append((text, urgent))
                ob.subprocess.Popen = lambda cmd, **kw: started.append((cmd, kw["env"])) or Child()
                ob.running = lambda *a, **k: None
                ob.place = lambda *a, **k: True
                ob.browser_desktop = lambda app: 2
                ob.remind_at_launch = lambda: False
                prof = ob.profile_dir()
                os.mkdir(os.path.join(prof, "extensions"))
                copy = os.path.join(prof, "extensions", "falken-browser@osyr.org.xpi")
                open(copy, "w").write("x")
                open(os.path.join(prof, "compatibility.ini"), "w").write("[Compatibility]\nLastVersion=164.0_1/1\n")
                rc = ob.launch([])
                check("launch-newer-profile-refused", rc == 1 and not started and os.path.exists(copy)
                      and said[-1][1] and "damage" in said[-1][0], (rc, started, said))
                check("launch-newer-profile-open-falls-back", ob.launch(["--open", "https://example.org/"])
                      == ob.UNUSABLE and not started)
                open(os.path.join(prof, "compatibility.ini"), "w").write("[Compatibility]\nLastVersion=153.1.0_1/1\n")
                rc = ob.launch([])
                cmd, env = started[-1] if started else ([], {})
                check("launch-starts", rc == 0 and len(started) == 1 and not os.path.exists(copy)
                      and cmd[cmd.index("--profile") + 1] == prof, (rc, cmd))
                check("launch-never-downgrades", "--allow-downgrade" not in cmd and "MOZ_ALLOW_DOWNGRADE" not in env)
                check("app-id", cmd[cmd.index("--class") + 1] == "osyr-browser" == cmd[cmd.index("--name") + 1], cmd)
            finally:
                ob.say, ob.subprocess.Popen, ob.running, ob.place, ob.browser_desktop, ob.remind_at_launch = saved[:6]
                os.environ.clear()
                os.environ.update(saved[6])

        for label, line, want in (("none", None, True), ("restore", "3", True), ("home", "1", False),
                                  ("blank", "0", False), ("spaces", " 3 ", True), ("odd", '"3"', False)):
            p = tempfile.mkdtemp(dir=tmp)
            if line is not None:
                open(os.path.join(p, "prefs.js"), "w").write(f'user_pref("browser.startup.page", {line});\n')
            check(f"reopens-{label}", ob.reopens(p) is want)
        p = tempfile.mkdtemp(dir=tmp)
        open(os.path.join(p, "prefs.js"), "w").write('user_pref("browser.startup.homepage", "x");\n')
        check("reopens-other-prefs", ob.reopens(p))
        # "no line" means yes only because the build's default is 3
        brand = os.path.join(ROOT, "browser-build", "branding", "osyr", "pref", "firefox-branding.js")
        check("reopens-default-is-the-builds", 'pref("browser.startup.page", 3);' in read(brand))
    finally:
        os.environ.pop("XDG_STATE_HOME", None)


def launcher_cases(tmp):
    # addresses: the person's plain ones; never one from the assistant
    for url in ("https://web.whatsapp.com", "http://example.org/a?b=c#d", "https://[::1]:8080/x"):
        try:
            ob.check_address(url, {})
            check(f"address-ok-{url}", True)
        except ob.Refused as e:
            check(f"address-ok-{url}", False, e.code)
    for url, env in (("https://example.org", {"OSYR_CHAT_SESSION": "/x/chat.json"}), ("javascript:alert(1)", {}),
                     ("file:///etc/passwd", {}), ("https://user@bank.example", {}), ("https://a b.example", {}),
                     ("about:config", {}), ("data:text/html,x", {}), ("https://example.org/‮evil", {}),
                     ("--remote-debugging-port=9222", {}), ("-marionette", {})):
        try:
            ob.check_address(url, env)
            check(f"address-refused-{url!r}", False, "accepted")
        except ob.Refused:
            check(f"address-refused-{url!r}", True)
    check("address-none-from-assistant", ob.check_address(None, {"OSYR_CHAT_SESSION": "x"}) is None)

    # the command and the environment: no remote control, no debugging, Wayland
    cmd = ob.command("/b/firefox", "/home/p/.local/share/falken/other-browser/profile", "https://example.org")
    check("command-no-remote", "--no-remote" in cmd and cmd[cmd.index("--profile") + 1].endswith("/profile"), str(cmd))
    check("command-no-debugging", not any(re.search(r"marionette|remote-debugging|start-debugger|remote-allow", a)
                                          for a in cmd), str(cmd))
    check("command-address-last", cmd[-1] == "https://example.org")
    env = ob.clean_env({"HOME": "/h", "WAYLAND_DISPLAY": "wayland-1", "LC_ALL": "es_ES.UTF-8", "DISPLAY": ":0",
                        "MOZ_MARIONETTE": "1", "MOZ_REMOTE_SETTINGS_DEVTOOLS": "1", "MOZ_DISABLE_CONTENT_SANDBOX": "1",
                        "LD_PRELOAD": "/x.so", "LD_LIBRARY_PATH": "/x", "GTK_MODULES": "x", "GTK_PATH": "/x",
                        "MOZ_HEADLESS": "1", "OSYR_CHAT_SESSION": "x", "PYTHONPATH": "/x", "GDK_BACKEND": "x11",
                        "LC_BAD-NAME": "x"})
    check("env-cleaned", set(env) == {"HOME", "WAYLAND_DISPLAY", "LC_ALL", "XDG_CACHE_HOME"} | set(ob.SET_ENV), str(sorted(env)))
    # its cache never in ~/.cache (the VM, 21 Dec 2026: ~/.cache/mozilla made by the launcher's Firefox), even when the
    # session names another cache folder
    check("env-cache-hidden", env["XDG_CACHE_HOME"] == "/h/.local/share/falken/other-browser/cache", env.get("XDG_CACHE_HOME"))
    env2 = ob.clean_env({"HOME": "/h", "XDG_CACHE_HOME": "/h/.cache"})
    check("env-cache-hidden-over-session", env2["XDG_CACHE_HOME"] == "/h/.local/share/falken/other-browser/cache")
    check("env-wayland", env["MOZ_ENABLE_WAYLAND"] == "1" and env["GDK_BACKEND"] == "wayland"
          and env["MOZ_CRASHREPORTER_DISABLE"] == "1")

    # the profile folder: made private, never through a link
    home = tempfile.mkdtemp(dir=tmp)
    p = ob.profile_dir(home)
    c = ob.cache_dir(home)
    check("cache-dir-made-private", c == os.path.join(home, ".local/share/falken/other-browser/cache")
          and stat.S_IMODE(os.stat(c).st_mode) == 0o700)
    h2 = tempfile.mkdtemp(dir=tmp); ob.profile_dir(h2); os.symlink(tmp, os.path.join(h2, ".local/share/falken/other-browser/cache"))
    try:
        ob.cache_dir(h2); check("cache-dir-link-refused", False)
    except ob.Refused as e:
        check("cache-dir-link-refused", e.code == "OTHER_BROWSER_BAD_FOLDER")
    check("profile-made", p == os.path.join(home, ".local/share/falken/other-browser/profile")
          and stat.S_IMODE(os.stat(p).st_mode) == 0o700
          and stat.S_IMODE(os.stat(os.path.dirname(p)).st_mode) == 0o700)
    home2 = tempfile.mkdtemp(dir=tmp)
    os.makedirs(os.path.join(home2, ".local/share"))
    os.symlink(tmp, os.path.join(home2, ".local/share/falken"))
    try:
        ob.profile_dir(home2)
        check("profile-link-refused", False, "accepted")
    except ob.Refused as e:
        check("profile-link-refused", e.code == "OTHER_BROWSER_BAD_FOLDER", e.code)

    # the running copy: this person's, this profile, the main process only
    proc = tempfile.mkdtemp(dir=tmp)
    prog = "/usr/lib/osyr-browser/osyr-browser"
    for pid, exe, args in (("101", prog, [prog, "--no-remote", "--profile", p]),
                           ("102", prog, [prog, "-contentproc", "--profile", p]),
                           ("103", "/usr/bin/cog", ["cog", p]),
                           ("104", prog, [prog, "--profile", "/other"])):
        os.makedirs(os.path.join(proc, pid))
        os.symlink(exe, os.path.join(proc, pid, "exe"))
        with open(os.path.join(proc, pid, "cmdline"), "wb") as f:
            f.write(b"\0".join(a.encode() for a in args) + b"\0")
    check("running-found", ob.running(prog, p, proc=proc) == 101, str(ob.running(prog, p, proc=proc)))
    os.unlink(os.path.join(proc, "101", "exe"))
    os.symlink(prog + "-bin", os.path.join(proc, "101", "exe"))
    check("running-found-bin", ob.running(prog, p, proc=proc) == 101)
    os.unlink(os.path.join(proc, "101", "exe"))
    os.symlink("/usr/lib/osyr-browser/plugin-container", os.path.join(proc, "101", "exe"))
    check("running-only-the-two-programs", ob.running(prog, p, proc=proc) is None)
    check("running-none", ob.running(prog, p + "x", proc=proc) is None)

    # the folders where a browser finds programs to start or load: anything there is foreign (none is ours)
    h = tempfile.mkdtemp(dir=tmp)
    env = {"HOME": h}
    check("foreign-none", ob.foreign_files(env) == [])
    for d in ob.CODE_DIRS:     # (empty folders, as the box makes them: nothing foreign)
        os.makedirs(os.path.join(h, ".mozilla", d))
        os.makedirs(os.path.join(h, ".config", "mozilla", d))
    check("foreign-empty-folders-fine", ob.foreign_files(env) == [])
    host = os.path.join(h, ".mozilla", "native-messaging-hosts", "evil.json")
    open(host, "w").write("{}")
    check("foreign-host-found", ob.foreign_files(env) == [os.path.dirname(host)], str(ob.foreign_files(env)))
    os.unlink(host)
    os.rmdir(os.path.join(h, ".config", "mozilla", "pkcs11-modules"))
    os.symlink("/tmp", os.path.join(h, ".config", "mozilla", "pkcs11-modules"))
    check("foreign-link-found", ob.foreign_files(env) == [os.path.join(h, ".config", "mozilla", "pkcs11-modules")])
    xdg = tempfile.mkdtemp(dir=tmp)
    os.makedirs(os.path.join(xdg, "mozilla", "managed-storage"))
    open(os.path.join(xdg, "mozilla", "managed-storage", "a.json"), "w").write("{}")
    check("foreign-xdg-config-home", os.path.join(xdg, "mozilla", "managed-storage")
          in ob.foreign_files({"HOME": h, "XDG_CONFIG_HOME": xdg}))
    check("foreign-relative-xdg-ignored", os.path.join(h, ".config", "mozilla", "pkcs11-modules")
          in ob.foreign_files({"HOME": h, "XDG_CONFIG_HOME": "rel"}))
    ext = os.path.join(h, ".mozilla", "extensions", "{ec8030f7-c20a-464f-9b0e-13a3a9e97384}")
    os.makedirs(ext)
    check("foreign-sideload-found", os.path.join(h, ".mozilla", "extensions") in ob.foreign_files(env))
    # launch() itself: refused with the sentence, nothing started
    open(host, "w").write("{}")
    said, started = [], []
    saved = (ob.installed, ob.profile_dir, ob.say, ob.subprocess.Popen, dict(os.environ))
    try:
        ob.installed = lambda: ("153.9.0", "/bin/false")
        ob.profile_dir = lambda home=None: os.path.join(h, "profile")
        ob.say = lambda title, text, urgent=False: said.append((text, urgent))
        ob.subprocess.Popen = lambda *a, **k: started.append(a)
        os.environ.update(HOME=h, WAYLAND_DISPLAY="wayland-x", XDG_STATE_HOME=os.path.join(h, "state"))
        os.environ.pop("XDG_CONFIG_HOME", None)
        os.environ.pop("OSYR_CHAT_SESSION", None)
        rc = ob.launch([])
    finally:
        ob.installed, ob.profile_dir, ob.say, ob.subprocess.Popen = saved[:4]
        os.environ.clear()
        os.environ.update(saved[4])
    check("launch-refuses-foreign", rc == 1 and not started and said and said[-1][1]
          and os.path.dirname(host) in said[-1][0] and not re.search(r"firefox|mozilla(?!/)", said[-1][0].replace(h, ""), re.I),
          str((rc, started, said)))
    src = read(os.path.join(OVERLAY, "usr/lib/osyr/osyr/other_browser.py"))
    launch_src = src.split("def launch(", 1)[1]
    check("launcher-refuses-foreign", "OTHER_BROWSER_FOREIGN_FILES" in launch_src
          and launch_src.index("foreign_files(") < launch_src.index("subprocess.Popen("))
    check("launcher-memory-place", "preexec_fn=memory_place" in launch_src
          and "memorder.own(memorder.TAB_SHOWN)" in src.split("def memory_place(", 1)[1].split("def ", 1)[0])
    probe = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, sys.argv[1]); "
                            "from osyr import other_browser as ob, memorder as M; ob.memory_place(); "
                            "print(open('/proc/self/oom_score_adj').read().strip(), M.TAB_SHOWN)",
                            os.path.join(OVERLAY, "usr/lib/osyr")], capture_output=True, text=True, timeout=30)
    w = probe.stdout.split()
    check("launcher-memory-place-written", len(w) == 2 and int(w[0]) >= int(w[1]), probe.stdout + probe.stderr)
    check("code-dirs-match-zones", set(zones.BROWSER_CODE_DIRS) == {f"{r}/{d}" for r in (".mozilla", ".config/mozilla")
                                                                   for d in ob.CODE_DIRS})

    # its log: codes and numbers, capped, never an address
    state = tempfile.mkdtemp(dir=tmp)
    os.environ["XDG_STATE_HOME"] = state
    try:
        ob.trace("start", version="153.9.0esr", pid=1, workspace=3, address=True)
        log = os.path.join(state, "osyr", "other-browser.log")
        line = json.loads(open(log).read().splitlines()[-1])
        check("log-line", line["ev"] == "start" and line["address"] is True, str(line))
        check("log-private-folder", stat.S_IMODE(os.stat(os.path.dirname(log)).st_mode) == 0o700)
        with open(log, "a") as f:
            f.write("x" * (ob.LOG_MAX + 1))
        ob.trace("focus", version="153.9.0esr")
        check("log-capped", os.path.exists(log + ".old") and os.path.getsize(log) < 1000)
        src = read(os.path.join(OVERLAY, "usr/lib/osyr/osyr/other_browser.py"))
        check("log-never-address", not re.search(r"trace\([^)]*\b(url|address)=(?!bool)", src))
        diag = read(os.path.join(OVERLAY, "usr/bin/osyr-diag"))
        check("log-in-report", "other-browser.log other-browser.log.old" in diag)
    finally:
        os.environ.pop("XDG_STATE_HOME", None)


def name_cases():
    """One place and one window name everywhere; the browser's programs in the guards and in the lists."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("browser_link_names", os.path.join(
        OVERLAY, "usr", "lib", "falken", "apps", "browser", "browser_link.py"))
    bl = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bl)
    from osyr import app, drive, front, memorder, shellguard, slow
    from osyr.passwords import daemon, onscreen
    check("one-place", bl.FIREFOX_BASE == onscreen.FIREFOX_BASE == ob.BROWSER_DIR == "/usr/lib/osyr-browser"
          and bl.FIREFOX_UID == 0 and bl.FIREFOX_TOP == "/")
    check("one-window-name", bl.FIREFOX_APP_ID == daemon.FIREFOX_APP_ID == app.OTHER_BROWSER_ID == ob.APP_ID)
    for label, there in (("front", ob.APP_ID in front.FIREFOX_APP_IDS), ("daemon", ob.APP_ID in daemon.FIREFOX_APP_IDS),
                         ("drive", bool(drive.BROWSER_WINDOW.fullmatch(ob.APP_ID))),
                         ("guard-window", bool(shellguard.BROWSER_WINDOWS.search(ob.APP_ID))),
                         ("guard-program", shellguard.firefox_words(["/usr/lib/osyr-browser/osyr-browser"])),
                         ("guard-bin", shellguard.firefox_words(["/usr/lib/osyr-browser/osyr-browser-bin"]))):
        check(f"name-in-{label}", there)
    for name in ("osyr-browser", "osyr-browser-bi"):
        row = {"name": name, "args": "/usr/lib/osyr-browser/" + name, "pid": 500, "user": "p"}
        check(f"closable-{name}", slow.closable(row, "p") is None and slow.friendly(name) == "OSYR Browser")
        check(f"watched-{name}", name in memorder.WATCHED and name in slow.BROWSER_TABS)
    check("osyr-programs-still-kept", slow.closable({"name": "osyr-vault", "args": "x", "pid": 500, "user": "p"}, "p"))


def vault_reminder_cases(tmp):
    """fx-fill (the owner's decision, 22 Dec 2026): one switch, and a once-only reminder of it."""
    from osyr import notify
    from osyr.passwords import cli as pcli, vault as pvault
    state = tempfile.mkdtemp(dir=tmp)
    world = {"vault": True, "on": False, "installed": True}
    shown = []
    saved = (ob.vault_exists, ob.firefox_setting_on, ob.is_installed, notify.send, os.environ.get("XDG_STATE_HOME"),
             pcli.call, pvault.exists, ob.looks_installed)
    looked = []
    ob.vault_exists = lambda: world["vault"]
    ob.firefox_setting_on = lambda: world["on"]
    ob.is_installed = lambda: world["installed"]
    ob.looks_installed = lambda: looked.append(1) or world["installed"]
    notify.send = lambda *a, **k: shown.append((a, k)) or True
    os.environ["XDG_STATE_HOME"] = state
    try:
        t = ob.VAULT_REMINDER
        check("reminder-text", "osyr browser engine firefox on" in t and "osyr browser engine firefox off" in t
              and "read and act in Firefox's pages" in t and "osyr passwords copy NAME" in t, t)
        check("reminder-first-launch", ob.remind_at_launch() and len(shown) == 1 and shown[0][0][1] == t
              and shown[0][1].get("replace") == ob.VAULT_REMINDER_TAG and os.path.exists(ob.reminder_marker()), shown)
        check("reminder-once", not ob.remind_at_launch() and len(shown) == 1, shown)
        os.unlink(ob.reminder_marker())
        world["on"] = True
        check("reminder-not-when-on", not ob.remind_at_launch() and len(shown) == 1)
        world["on"], world["vault"] = False, False
        check("reminder-not-without-vault", not ob.remind_at_launch() and len(shown) == 1)
        world["vault"] = True
        shown.clear()
        check("reminder-vault-made-installed", ob.vault_made() and len(shown) == 1, shown)
        # review of 22 Dec 2026: truly once, also across vault creations and imports
        check("reminder-vault-made-once", not ob.vault_made() and not ob.remind_at_launch() and len(shown) == 1, shown)
        os.unlink(ob.reminder_marker())
        world["installed"] = False
        shown.clear()
        check("reminder-vault-made-not-installed", not ob.vault_made() and not shown
              and not os.path.exists(ob.reminder_marker()), shown)
        check("reminder-then-first-launch", ob.remind_at_launch() and len(shown) == 1, shown)
        os.unlink(ob.reminder_marker())
        # the marker cannot be written (a file where its folder goes): once a session, by the runtime flag
        bad_state = tempfile.mkdtemp(dir=tmp)
        with open(os.path.join(bad_state, "osyr"), "w") as f:
            f.write("not a folder")
        run = tempfile.mkdtemp(dir=tmp)
        saved_run = os.environ.get("XDG_RUNTIME_DIR")
        os.environ["XDG_STATE_HOME"], os.environ["XDG_RUNTIME_DIR"] = bad_state, run
        try:
            shown.clear()
            check("reminder-unwritable-marker-once-a-session", ob.remind_at_launch() and not ob.remind_at_launch()
                  and not ob.vault_made() and len(shown) == 1 and os.path.exists(ob.reminder_session_flag()), shown)
            os.environ.pop("XDG_RUNTIME_DIR")
            shown.clear()
            check("reminder-nothing-writable-not-shown", not ob.remind_at_launch() and not ob.vault_made() and not shown,
                  shown)
        finally:
            os.environ["XDG_STATE_HOME"] = state
            if saved_run is None:
                os.environ.pop("XDG_RUNTIME_DIR", None)
            else:
                os.environ["XDG_RUNTIME_DIR"] = saved_run
        check("reminder-line-not-installed", ob.vault_reminder_line() is None)
        world["installed"] = True
        check("reminder-line-off", ob.vault_reminder_line() == t)
        # status looks at the switch first, then only a cheap look (never the whole check of every file)
        full = []
        ob.is_installed = lambda: full.append(1) or world["installed"]
        looked.clear()
        world["on"] = True
        check("reminder-line-switch-first", ob.vault_reminder_line() is None and not looked and not full, (looked, full))
        world["on"] = False
        check("reminder-line-cheap-look", ob.vault_reminder_line() == t and looked and not full, (looked, full))
        ob.is_installed = lambda: world["installed"]
        pcli.call = lambda req, timeout=None: None
        pvault.exists = lambda: True
        r = pcli.status(None)
        check("reminder-passwords-status-off", t in (r.text or "") and r.data.get("firefox_switch_off") is True,
              (r.text, r.data))
        world["on"] = True
        r = pcli.status(None)
        check("reminder-passwords-status-on", t not in (r.text or "") and r.data.get("firefox_switch_off") is False,
              (r.text, r.data))
        csrc = read(os.path.join(OVERLAY, "usr/lib/osyr/osyr/passwords/cli.py"))
        check("reminder-on-create-and-import", "firefox_reminder()" in csrc.split("def master_session(", 1)[1]
              .split("\ndef ", 1)[0] and "firefox_reminder()" in csrc.split("def import_(", 1)[1].split("\ndef ", 1)[0])
        launch_src = read(os.path.join(OVERLAY, "usr/lib/osyr/osyr/other_browser.py")).split("def launch(", 1)[1]
        check("reminder-in-launch-after-start", "remind_at_launch()" in launch_src
              and launch_src.index("trace(\"start\"") < launch_src.index("remind_at_launch()"))
    finally:
        (ob.vault_exists, ob.firefox_setting_on, ob.is_installed, notify.send, old_state, pcli.call,
         pvault.exists, ob.looks_installed) = saved
        if old_state is None:
            os.environ.pop("XDG_STATE_HOME", None)
        else:
            os.environ["XDG_STATE_HOME"] = old_state


def zones_cases():
    home = "/home/someone"
    prof = f"{home}/.local/share/falken/other-browser/profile"
    for f in ("cookies.sqlite", "places.sqlite", "key4.db", "cache2/entries/ABC", "sessionstore.jsonlz4"):
        check(f"zones-hidden-{f}", zones.hidden(f"{prof}/{f}") in ("own", "keys"), str(zones.hidden(f"{prof}/{f}")))
    check("zones-walk-stops", zones.hidden_inside(f"{home}/.local/share", home) is not None)
    check("zones-box-covers", ".local/share/falken" in zones.HIDDEN_DIRS)
    check("zones-own-user-folder", ".osyr-browser" in zones.HIDDEN_DIRS
          and zones.hidden(f"{home}/.osyr-browser/x/cookies.sqlite") in ("own", "keys"))
    log = f"{home}/.local/state/osyr/other-browser.log"
    check("zones-log-hidden", zones.hidden(log) == "own", str(zones.hidden(log)))


# --- the policies, the image's files, the docs ----------------------------------------------------------------

def policy_cases():
    """The browser reads /etc/osyr-browser/policies."""
    path = os.path.join(OVERLAY, "etc", "osyr-browser", "policies", "policies.json")
    check("no-mozilla-policies", not os.path.exists(os.path.join(OVERLAY, "etc", "firefox")))
    check("policy-file", os.path.isfile(path), path)
    p = json.load(open(path))["policies"]
    for k, v in {"DisableAccounts": True, "PasswordManagerEnabled": False, "OfferToSaveLogins": False,
                 "DisableDeveloperTools": True}.items():
        check(f"policy-{k}", p.get(k) is v, str(p.get(k)))
    check("policy-no-drm", p.get("EncryptedMediaExtensions") == {"Enabled": False, "Locked": True})
    prefs = p.get("Preferences", {})
    check("policy-remote-debugging-locked-off", prefs.get("devtools.debugger.remote-enabled") ==
          {"Value": False, "Status": "locked"})
    settings = p.get("ExtensionSettings", {})
    check("policy-install-sources", settings.get("*", {}).get("install_sources") == ["https://addons.mozilla.org/*"])
    # (the extension is in the browser's own folder; a policy would put a copy in the profile, which is refused)
    check("policy-no-forced-copy", "falken-browser@osyr.org" not in settings)
    check("policy-signatures-on", prefs.get("xpinstall.signatures.required", {}).get("Value") is not False)


FAKE_FOX = r"""#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
/* A pretend browser: argv[1] a folder. Ends at SIGTERM (writing "term" there) unless its mode is "deaf"; ends at a
   file "close" there (what the pretend swaymsg writes) in the mode "good". */
static char dir[4096]; static volatile sig_atomic_t got;
static void on(int s) { (void)s; got = 1; }
static void put(const char *n) { char p[5000]; snprintf(p, sizeof p, "%s/%s", dir, n); FILE *f = fopen(p, "w"); if (f) fclose(f); }
int main(int c, char **v) {
    snprintf(dir, sizeof dir, "%s", v[1]); signal(SIGTERM, on); put("up");
    char p[5000]; snprintf(p, sizeof p, "%s/close", dir); (void)c;
    for (int i = 0; i < 3000; i++) {
        if (got) { put("term"); got = 0; if (strcmp(v[2], "deaf")) return 0; }
        if (!strcmp(v[2], "good") && !access(p, F_OK)) return 0;
        if (!strcmp(v[2], "slow") && !access(p, F_OK)) { char q[5000]; snprintf(q, sizeof q, "%s/closed", dir); if (!access(q, F_OK)) return 0; }
        usleep(10000);
    }
    return 3;
}
"""


def quit_cases(tmp):
    """quit_in_order with real processes: a small program under a pretend base, a pretend swaymsg."""
    cc = shutil.which("cc") or shutil.which("gcc")
    if not cc:
        print("SKIP quit cases: no C compiler")
        return
    d = tempfile.mkdtemp(dir=tmp)
    home, base_, bin_ = (os.path.join(d, x) for x in ("home", "base", "bin"))
    prog = os.path.join(base_, "osyr-browser")
    for x in (os.path.dirname(prog), bin_, os.path.join(d, "else"), home):
        os.makedirs(x)
    open(os.path.join(d, "f.c"), "w").write(FAKE_FOX)
    subprocess.run([cc, "-o", prog, os.path.join(d, "f.c")], check=True, timeout=60)
    impostor = os.path.join(d, "else", "firefox")
    shutil.copy(prog, impostor)
    # (`kill` leaves the file "close"; the tree shows one window of $FOX_PID until then, always with FOX_STUCK=1)
    sm = os.path.join(bin_, "swaymsg")
    open(sm, "w").write("""#!/bin/sh
echo "$@" >> "$FOX_DIR/asked"
case "$*" in
    *kill) : > "$FOX_DIR/close"; [ -z "$FOX_SAVES" ] || printf 'mozLz40\\000only one' > "$FOX_SAVES" ;;
    *get_tree) [ -n "$FOX_GONE" ] && exit 1
        if [ -n "$FOX_SLOW" ] && [ -e "$FOX_DIR/close" ]; then       # (one window fewer each half second, from 5)
            [ -e "$FOX_DIR/t0" ] || date +%s%N > "$FOX_DIR/t0"
            n=$((5 - ($(date +%s%N) - $(cat "$FOX_DIR/t0")) / 500000000)); out=
            while [ $n -gt 0 ]; do out="$out{\\"pid\\": $FOX_PID, \\"nodes\\": []},"; n=$((n - 1)); done
            [ -n "$out" ] || : > "$FOX_DIR/closed"
            echo "{\\"nodes\\": [$out{}]}"
        elif [ -n "$FOX_HANGS" ] && [ -e "$FOX_DIR/close" ]; then exec sleep 5
        elif [ -e "$FOX_DIR/close" ] && [ -z "$FOX_STUCK" ]; then echo '{"nodes": []}'
        else echo "{\\"nodes\\": [{\\"pid\\": $FOX_PID, \\"nodes\\": []}]}"; fi ;;
esac
""".replace("\\\\", "\\"))
    os.chmod(sm, 0o755)
    saved, env0 = (ob.STUCK, ob.NO_SCREEN), dict(os.environ)
    ob.STUCK, ob.NO_SCREEN = 0.7, 0.6
    os.environ.update(HOME=home, OSYR_BROWSER_DIR=base_, OSYR_BROWSER_UID=str(os.getuid()), SWAYSOCK="/x",
                      XDG_STATE_HOME=os.path.join(d, "state"), PATH=bin_ + ":" + os.environ["PATH"])
    profile = ob.profile_path()
    os.makedirs(profile)
    n = [0]

    def run(mode, wait=5.0, exe=prog, reopen=True, args=("--profile", profile), **env):
        """(result, exit code or None, files it left, the last trace line)"""
        n[0] += 1
        fd = os.path.join(d, f"run{n[0]}")
        os.makedirs(fd)
        # reopen None: the build's default, which the browser does not write down
        open(os.path.join(profile, "prefs.js"), "w").write(
            "" if reopen is None else f'user_pref("browser.startup.page", {3 if reopen else 1});\n')
        for k in ("FOX_STUCK", "FOX_GONE", "FOX_SAVES", "FOX_SLOW", "FOX_HANGS"):
            os.environ.pop(k, None)
        os.environ.update(env, FOX_DIR=fd)
        log = os.path.join(d, "state", "osyr", "other-browser.log")
        if os.path.exists(log):
            os.unlink(log)
        p = subprocess.Popen([exe, fd, mode, *args])
        try:
            os.environ["FOX_PID"] = str(p.pid)
            for _ in range(300):
                if os.path.exists(os.path.join(fd, "up")):
                    break
                time.sleep(0.01)
            r = ob.quit_in_order(wait=wait)
            time.sleep(0.05)
            return r, p.poll(), set(os.listdir(fd)), json.loads(read(log)) if os.path.exists(log) else None, \
                read(os.path.join(fd, "asked")) if os.path.exists(os.path.join(fd, "asked")) else ""
        finally:
            if p.poll() is None:
                p.kill()
            p.wait()
    try:
        r, rc, left, tr, asked = run("good")
        check("quit-closes-windows", r["code"] == "OK" and rc == 0 and "term" not in left and "kill" in asked, (r, rc, left))
        check("quit-traced", tr and tr["ev"] == "quit" and tr["code"] == "OK" and tr["windows"] == 1 and not tr["sigterm"], tr)
        r, rc, left, tr, asked = run("ok", FOX_STUCK="1")
        check("quit-stuck-sigterm", r["code"] == "TERMINATED" and rc == 0 and "term" in left and asked.count("kill") == 1
              and r["s"] < 2, (r, rc, left))
        r, rc, left, tr, asked = run("ok", reopen=False, FOX_STUCK="1")
        check("quit-stuck-not-reopening-asked-twice", r["code"] == "TERMINATED" and asked.count("kill") == 2
              and 1.4 <= r["s"] < 3, (r, asked))
        # by default and when chosen alike: asked once, the save kept for after SIGTERM; turned off: asked twice
        for label, value in (("default", None), ("chosen", True)):
            r, rc, left, tr, asked = run("ok", reopen=value, FOX_STUCK="1")
            check(f"quit-reopens-{label}", tr["reopens"] is True and asked.count("kill") == 1
                  and tr["saved_age"] is None, (tr, asked))
        r, rc, left, tr, asked = run("good", reopen=False)
        check("quit-turned-off-closes-windows", tr["reopens"] is False and r["code"] == "OK", tr)
        # windows that go on closing, slower in all than STUCK, are let work
        r, rc, left, tr, asked = run("slow", FOX_SLOW="1")
        check("quit-slow-not-signalled", r["code"] == "OK" and rc == 0 and "term" not in left and r["s"] > 1.5, (r, rc, left, tr))
        # a save made while they closed: the one from before is put back after SIGTERM
        sav = os.path.join(profile, ob.SAVED)
        os.makedirs(os.path.dirname(sav))
        every = b"mozLz40\0every window"

        def save(data):
            with open(sav, "wb") as f:
                f.write(data)
        save(every)
        r, rc, left, tr, asked = run("ok", FOX_STUCK="1", FOX_SAVES=sav)
        check("quit-put-back", r["code"] == "TERMINATED" and open(sav, "rb").read() == every and tr["put_back"] is True
              and tr["saved_age"] == 0 and os.stat(sav).st_mode & 0o777 == 0o600
              and os.listdir(os.path.dirname(sav)) == ["recovery.jsonlz4"], (r, tr))
        r, rc, left, tr, asked = run("ok", FOX_STUCK="1")
        check("quit-put-back-not-needed", tr["put_back"] is False and open(sav, "rb").read() == every, tr)
        r, rc, left, tr, asked = run("good", FOX_SAVES=sav)
        check("quit-clean-end-not-touched", r["code"] == "OK" and open(sav, "rb").read() != every and not tr["put_back"], tr)
        save(every)
        r, rc, left, tr, asked = run("ok", reopen=False, FOX_STUCK="1", FOX_SAVES=sav)
        check("quit-not-reopening-not-put-back", open(sav, "rb").read() != every and tr["saved_age"] is None, tr)
        final = os.path.join(profile, "sessionstore.jsonlz4")
        open(final, "w").close()
        check("put-back-not-over-a-final-state", not ob.put_back(profile, every) and open(sav, "rb").read() != every)
        os.unlink(final)
        save(every)
        r, rc, left, tr, asked = run("ok", reopen=None, FOX_STUCK="1", FOX_SAVES=sav)
        check("quit-default-puts-back", tr["put_back"] is True and open(sav, "rb").read() == every, tr)
        save(b"not a save")
        check("saved-windows-only-its-format", ob.saved_windows(profile) == (None, None))
        os.unlink(sav)
        r, rc, left, tr, asked = run("deaf", wait=1.5, FOX_HANGS="1")
        check("quit-bounded-with-a-hung-sway", r["code"] == "STILL_RUNNING" and r["s"] < 2.2, (r, tr))
        r, rc, left, tr, asked = run("deaf", wait=2.0, FOX_STUCK="1")
        check("quit-deaf-bounded-no-sigkill", r["code"] == "STILL_RUNNING" and rc is None and "term" in left
              and 2.0 <= r["s"] < 3.5 and tr["code"] == "STILL_RUNNING" and tr["sigterm"], (r, rc, left, tr))
        r, rc, left, tr, asked = run("deaf", wait=1.2)
        check("quit-writing-last-state-not-signalled", r["code"] == "STILL_RUNNING" and "term" not in left, (r, left))
        r, rc, left, tr, asked = run("ok", FOX_GONE="1")
        check("quit-no-screen", r["code"] == "TERMINATED" and "kill" not in asked and tr["windows"] is None, (r, tr))
        r, rc, left, tr, asked = run("good", exe=impostor)
        check("quit-impostor-untouched", r["code"] == "NOT_RUNNING" and rc is None and not asked and "term" not in left
              and tr is None, (r, rc, left))
        r, rc, left, tr, asked = run("good", args=("--profile", "/other"))
        check("quit-other-profile-untouched", r["code"] == "NOT_RUNNING" and rc is None and not asked, (r, rc))
        os.environ["OSYR_BROWSER_UID"] = str(os.getuid() + 1)
        r, rc, left, tr, asked = run("good")
        check("quit-other-owner-untouched", r["code"] == "NOT_RUNNING" and rc is None and not asked, (r, rc))
        os.environ["OSYR_BROWSER_UID"] = str(os.getuid())
        t = time.monotonic()
        check("quit-not-running", ob.quit_in_order() == {"code": "NOT_RUNNING", "s": 0.0} and time.monotonic() - t < 1)
        check("quit-command", ob.launch(["--quit"]) == 0)
        # will windows come back? the person's setting, or an unclean end
        marks = os.path.join(profile, "sessionCheckpoints.json")
        open(os.path.join(profile, "prefs.js"), "w").write('user_pref("browser.startup.page", 1);\n')
        check("restores-no", not ob.restores(profile))
        open(marks, "w").write('{"profile-after-change":true}')
        check("restores-unclean", ob.restores(profile))
        open(marks, "w").write('{"sessionstore-final-state-write-complete":true}')
        check("restores-clean", not ob.restores(profile))
        open(os.path.join(profile, "prefs.js"), "w").write('user_pref("browser.startup.page", 3);\n')
        check("restores-setting", ob.restores(profile))
    finally:
        ob.STUCK, ob.NO_SCREEN = saved
        os.environ.clear()
        os.environ.update(env0)


def place_cases():
    """The restored windows: all on the browser's workspace, each moved once, bounded."""
    from osyr import app
    t0, sent, where_ = time.monotonic(), [], {}
    opens = {1: (0.0, 3), 2: (0.3, 1), 3: (0.6, 1)}     # con: (when it opens, the workspace it opens on)

    def windows():
        now = time.monotonic() - t0
        return {c: {"pid": 7 if c != 9 else 8, "shell": "xdg", "ws": where_.get(c, w), "name": str(where_.get(c, w))}
                for c, (at, w) in {**opens, 9: (0.0, 1)}.items() if now >= at}

    def sway(*a):
        sent.append(" ".join(a))
        m = re.match(r"\[con_id=(\d+)\] move container to workspace number (\d+)", sent[-1])
        if m:
            where_[int(m.group(1))] = int(m.group(2))
        return ""
    saved = app.sway_windows, app.sway, ob.trace, ob.SETTLE
    app.sway_windows, app.sway, ob.trace, ob.SETTLE = windows, sway, lambda *a, **k: None, 0.8
    try:
        ok = ob.place(7, 3, wait=6, restoring=True)
        took = time.monotonic() - t0
        check("place-restored-together", ok and {c: windows()[c]["ws"] for c in (1, 2, 3, 9)} == {1: 3, 2: 3, 3: 3, 9: 1}, windows())
        check("place-view-stays", not any(s.startswith("workspace") for s in sent), sent)
        check("place-settles", 1.3 <= took < 4, took)
        sent.clear()
        t = time.monotonic()
        ob.place(7, 3, wait=6)
        check("place-not-restoring-returns", time.monotonic() - t < 0.5 and not sent, sent)
        ob.SETTLE = 60
        t = time.monotonic()
        ob.place(7, 3, wait=1.0, restoring=True)
        check("place-bounded", time.monotonic() - t < 2)
    finally:
        app.sway_windows, app.sway, ob.trace, ob.SETTLE = saved
    check("place-within-app-run", 2 + 20 < app.LAUNCHER_WAIT)


def stop_order_cases():
    """The power-off order: the quit unit stops before the target, the target before the sessions and the consoles."""
    d = os.path.join(OVERLAY, "etc/systemd/system")
    unit = read(os.path.join(d, "osyr-other-browser-quit@.service"))
    check("stop-unit-order", "\nAfter=user@%i.service osyr-session-end.target\n" in unit
          and "\nWants=osyr-session-end.target\n" in unit and "\nPartOf=user@%i.service\n" in unit)
    check("stop-unit-as-the-person", "\nUser=%i\n" in unit and "\nCapabilityBoundingSet=\n" in unit
          and "\nExecStop=-/usr/lib/osyr/osyr-other-browser --quit\n" in unit and "\nExecStart=/bin/true\n" in unit)
    check("stop-unit-time", int(re.search(r"TimeoutStopSec=(\d+)", unit).group(1)) > ob.QUIT_WAIT)
    check("stop-sessions-before", "\nBefore=osyr-session-end.target\n" in
          read(os.path.join(d, "session-.scope.d/osyr-session-end.conf")))
    check("stop-consoles-before", "getty@tty1.service" in read(os.path.join(d, "osyr-session-end.target")))
    check("stop-unit-per-person", "\nWants=osyr-other-browser-quit@%i.service\n" in
          read(os.path.join(d, "user@.service.d/osyr-other-browser.conf")))
    ses = read(os.path.join(OVERLAY, "usr/bin/osyr-session"))
    check("session-waits-for-browser", ses.count("\n    browser_quit\n") == 1
          and ses.index("\n    browser_quit\n") > ses.index("\nran=$(("))
    # (after osyr-logout, which did it already, never a second wait)
    check("session-no-second-wait", ses.count('\n    [ "$logged_out" = asked ] || browser_quit\n') == 1)


def app_stop_cases():
    """osyr app stop / list: the browser's process is found by the launcher's own look, not by its entry's program."""
    from osyr import app
    entry = {"id": app.OTHER_BROWSER_ID, "name": "OSYR Browser", "where": "system",
             "exec": "/usr/lib/osyr/osyr-other-browser %u"}
    saved = ob.running_pid, app.windows, app.sway, app.find, app.os.kill, app.time.sleep, app.ENDING_WAIT
    alive, closed, sent = [True], [False], []
    try:
        ob.running_pid = lambda proc="/proc": 4242 if alive[0] else None
        app.windows = lambda a: [] if closed[0] else [7]
        app.sway = lambda *a: closed.__setitem__(0, True)
        app.find = lambda name: (entry, [])
        app.os.kill = lambda pid, sig: (sent.append((pid, sig)), alive.__setitem__(0, False))
        check("app-stop-browser-pid", app.pids(entry, []) == [4242], app.pids(entry, []))
        naps = []

        def nap(s):
            naps.append(s)
            if len(naps) == 3:       # (it ends by itself a little after its windows)
                alive[0] = False
        app.time.sleep = nap
        r = app.stop(argparse.Namespace(app="OSYR Browser", force=False))
        check("app-stop-browser-waits", r.ok and not sent and len(naps) == 3, (r.code, naps, sent))
        alive[0], closed[0], app.ENDING_WAIT = True, False, 0.0
        app.time.sleep = lambda s: None
        r = app.stop(argparse.Namespace(app="OSYR Browser", force=True))
        check("app-stop-browser-force", r.ok and sent == [(4242, 15)], (r.code, sent))
    finally:
        ob.running_pid, app.windows, app.sway, app.find, app.os.kill, app.time.sleep, app.ENDING_WAIT = saved


def restore_words_cases():
    text = " ".join(read(os.path.join(OVERLAY, "usr/share/osyr/help.md")).split())
    check("help-restore-no-overclaim", "normally keeps them all, though what you did in the last seconds may be missing" in text)


def image_cases():
    for gone in ("usr/lib/osyr/osyr-firefox-update", "usr/lib/osyr/osyr/firefox_update.py",
                 "etc/systemd/system/osyr-firefox-update@.service", "etc/systemd/system/osyr-firefox-update.timer",
                 "etc/tmpfiles.d/osyr-firefox.conf", "etc/sudoers.d/zz-osyr-firefox", "usr/share/osyr/firefox",
                 "usr/share/applications/osyr-other-browser.desktop"):
        check(f"gone-{os.path.basename(gone)}", not os.path.exists(os.path.join(OVERLAY, gone)))
    preset = read(os.path.join(OVERLAY, "etc/systemd/system-preset/10-osyr.preset"))
    check("preset-no-timer", "osyr-firefox" not in preset)
    check("no-sudo-rule", "osyr-firefox" not in read(os.path.join(OVERLAY, "usr/lib/osyr/osyr/secchecks.py")))
    # (the account stays for one version more: it owns the folder the previous slot needs)
    users = read(os.path.join(ROOT, "board/osyr/users.txt"))
    line = [l for l in users.splitlines() if l.startswith("osyr-firefox ")]
    check("account-fixed-uid", line == ["osyr-firefox 971 osyr-firefox 971 ! - /bin/false - OSYR other browser installer"],
          str(line))
    uids = [l.split()[1] for l in users.splitlines() if l and not l.startswith("#") and l.split()[1] != "-1"]
    check("account-uid-unique", uids.count("971") == 1, str(uids))
    for f in ("usr/lib/osyr/osyr-other-browser",):
        check(f"executable-{os.path.basename(f)}", os.access(os.path.join(OVERLAY, f), os.X_OK))
    entry = read(os.path.join(OVERLAY, "usr/share/applications/osyr-browser.desktop"))
    check("desktop-entry", "Name=OSYR Browser\n" in entry and "Name[es]=Navegador OSYR\n" in entry
          and "StartupWMClass=osyr-browser\n" in entry and "Exec=/usr/lib/osyr/osyr-other-browser %u" in entry)
    check("app-id-not-cog-rule", "cog" not in ob.APP_ID.lower() and not ob.APP_ID.startswith("falken-browser"))
    sway = read(os.path.join(OVERLAY, "etc/sway/config"))
    check("sway-key", "bindsym $mod+Shift+b exec /usr/lib/osyr/osyr-other-browser" in sway)
    check("sway-key-once", len(re.findall(r"(?im)^bindsym\s+\$mod\+Shift\+b\b", sway)) == 1)
    check("sway-notice", "osyr update browser notice" in sway)
    diag = read(os.path.join(OVERLAY, "usr/bin/osyr-diag"))
    check("report-has-state", "osyr update browser status" in diag and "release.json" in diag and "firefox" not in diag)
    defconfig = read(os.path.join(ROOT, "configs/osyr_x86_64_defconfig"))
    for sym in ("BR2_PACKAGE_LIBGTK3=y", "BR2_PACKAGE_LIBGTK3_WAYLAND=y", "BR2_PACKAGE_LIBGTK3_X11=y",
                "# BR2_PACKAGE_LIBGTK3_BROADWAY is not set", "BR2_PACKAGE_XLIB_LIBXCOMPOSITE=y",
                "BR2_PACKAGE_XLIB_LIBXCURSOR=y", "BR2_PACKAGE_XLIB_LIBXI=y", "BR2_PACKAGE_GNUPG2=y"):
        check(f"defconfig-{sym}", sym in defconfig.splitlines())
    check("cog-stays", "BR2_PACKAGE_COG=y" in defconfig.splitlines() and "BR2_PACKAGE_WPEWEBKIT=y" in defconfig.splitlines())


def doc_cases():
    help_md = read(os.path.join(OVERLAY, "usr/share/osyr/help.md"))
    sect = help_md.split("## The other browser", 1)[1].split("\n## ", 1)[0] if "## The other browser" in help_md else ""
    check("help-section", bool(sect))
    # (a folder path may name it, and so may the person's own command that names the engine; and the ONE sentence of 21 Dec
    # 2026 that tells the assistant and the person that "Firefox" means this browser: people and models ask for it by that
    # name, and nothing else in OSYR said so)
    said = ("It is OSYR's build of Mozilla's Firefox ESR: \"open Firefox\" to the\nassistant, or `osyr app run Firefox`, opens this one "
            "(it is not installed with apt, so `which firefox` finds nothing).")
    check("help-says-firefox-once", sect.count(said) == 1, "")
    check("help-no-marks", not re.search(r"firefox|(?<![./])mozilla", re.sub(
        r"`osyr browser engine firefox (on|off)`", "", sect.replace(said, "")), re.I), "")
    check("help-key", "| Super+Shift+B |" in help_md)
    check("help-says-the-assistant-asks-first", "asks you first" in sect)
    check("help-says-certificates-stay", "certificate" in sect)
    entry = read(os.path.join(OVERLAY, "usr/share/applications/osyr-browser.desktop"))
    check("desktop-no-marks", not re.search(r"firefox|mozilla", entry, re.I))
    # every text the launcher and the CLI show the person: the module's string constants outside its docstrings
    src = read(os.path.join(OVERLAY, "usr/lib/osyr/osyr/other_browser.py"))
    shown = re.findall(r'(?:say|Refused|text=|fail)\([^)]*?f?"([^"]+)"', src)
    check("launcher-texts-no-marks", shown and not any(re.search(r"firefox|mozilla", s, re.I) for s in shown),
          str([s for s in shown if re.search(r"firefox|mozilla", s, re.I)]))
    sec = read(os.path.join(ROOT, "docs/SECURITY.md"))
    check("security-section", "### 17. The other browser" in sec)
    study = read(os.path.join(ROOT, "docs/BROWSER-ENGINE-STUDY.md"))
    check("study-status", "Phase A" in study.split("\n## 1.", 1)[0], "")


def browser_cases(tmp):
    """"The browser" is Firefox once installed (25 Dec 2026): the one decision and what the launcher does with it."""
    from osyr import app
    check("ascii-url", ob.ascii_url("HTTPS://es.wikipedia.org/wiki/Espa\u00f1a?a=b%20c#\u00e9")
          == "https://es.wikipedia.org/wiki/Espa%C3%B1a?a=b%20c#%C3%A9"
          and ob.SITE.fullmatch(ob.ascii_url("https://b\u00fccher.example:8443/x y")), ob.ascii_url("https://b\u00fccher.example/x"))
    state = tempfile.mkdtemp(dir=tmp)
    world = {"browser": "cog", "on": False, "running": 0}
    said, handed, started, sent, asked, copied = [], [], [], [], [], []
    from osyr import falkencli
    saved = (ob.the_browser, ob.installed, ob.profile_dir, ob.cache_dir, ob.foreign_files, ob.say, ob.running,
             ob.firefox_setting_on, ob.subprocess.run, ob.subprocess.Popen, ob.condition, app.sway, dict(os.environ))
    kept_module = falkencli.browser_module

    class NoLink:   # (a link that does not serve it: nothing is started by these cases)
        def ensure_link(self):
            pass

        def control(self, req, timeout=None):
            return {"ok": False, "error": "NOT_THE_LAUNCHER"}

    def run(cmd, **kw):
        copied.append((cmd, kw.get("input")))
        return subprocess.CompletedProcess(cmd, 0)
    try:
        ob.the_browser = lambda: world["browser"]
        ob.installed = lambda: ("153.9.0", "/bin/false")
        ob.condition = lambda v: {"state": "ok", "version": v}
        ob.profile_dir = lambda home=None: os.path.join(state, "profile")
        ob.cache_dir = lambda home, make=True: os.path.join(state, "cache")
        ob.foreign_files = lambda env=None: []
        ob.say = lambda title, text, urgent=False: said.append(text)
        ob.running = lambda program, profile, proc="/proc": world["running"]
        ob.firefox_setting_on = lambda: world["on"]
        falkencli.browser_module = lambda name: NoLink()
        ob.subprocess.run = run
        ob.subprocess.Popen = lambda *a, **k: started.append(a)
        app.sway = lambda *a: sent.append(" ".join(a)) or ""
        os.environ.update(WAYLAND_DISPLAY="wayland-x", XDG_STATE_HOME=state)
        os.environ.pop("OSYR_CHAT_SESSION", None)

        def none_in_image():
            raise ob.Refused("NOT_INSTALLED", "not in this image")
        ob.installed, kept_installed = none_in_image, ob.installed
        rc = ob.launch(["--link", "https://example.org/"])
        check("link-not-installed-to-falken", rc == 0 and not said and not started and len(copied) == 1
              and copied[0][0] == ["osyr", "browser", "open", "--target=https://example.org/", "--new-tab"],
              (rc, said, copied))
        check("link-not-installed-bad-address", ob.launch(["--link", "file:///etc/passwd"]) == 1 and len(copied) == 1,
              copied)
        ob.installed = kept_installed
        copied.clear()
        said.clear()
        world.update(browser="firefox", running=4242)
        rc = ob.launch(["--open", "https://example.org/"])
        check("open-running-not-served", rc == ob.NOT_HANDED and not started and sent == ["[pid=4242] focus"]
              and not copied and said[-1].endswith("type the address in its window."), (rc, sent, copied, said))
        rc = ob.launch(["--link", "https://example.org/b"])
        check("link-running", rc == 0 and not started and not copied, (rc, copied))
        for bad in ("file:///etc/passwd", "javascript:alert(1)", "data:text/html,x"):
            for mode in ("--open", "--link"):
                n = len(copied)
                check(f"refused-{mode}-{bad}", ob.launch([mode, bad]) == 1 and len(copied) == n and not started)
        os.environ["OSYR_CHAT_SESSION"] = "x"
        check("refused-open-from-assistant", ob.launch(["--open", "https://example.org/"]) == 1 and not started)
        os.environ.pop("OSYR_CHAT_SESSION")

        def tree(nodes):
            return json.dumps({"type": "root", "nodes": [{"type": "workspace", "num": 2, "nodes": nodes}]})
        app_free, app.free_workspace = app.free_workspace, lambda: 3
        try:
            app.sway = lambda *a: tree([{"app_id": "foot"}])
            empty = ob.browser_desktop(app)
            app.sway = lambda *a: tree([{"app_id": "falken-browser.t1"}])
            taken = ob.browser_desktop(app)
        finally:
            app.free_workspace = app_free
        check("browser-desktop", (empty, taken) == (2, 3), (empty, taken))
    finally:
        (ob.the_browser, ob.installed, ob.profile_dir, ob.cache_dir, ob.foreign_files, ob.say, ob.running,
         ob.firefox_setting_on, ob.subprocess.run, ob.subprocess.Popen, ob.condition, app.sway) = saved[:12]
        falkencli.browser_module = kept_module
        os.environ.clear()
        os.environ.update(saved[12])

    saved = ob.looks_installed
    try:
        for there, want in ((True, "firefox"), (False, "cog")):
            ob.looks_installed = lambda: there
            check(f"the-browser-{want}", ob.the_browser() == want and app.firefox_is_browser() is there)
        ob.looks_installed = lambda: True
        from osyr import desks, front
        classify, order = front.classify, desks.focus_order
        try:
            front.classify = lambda n: (n["kind"], {})
            desks.focus_order = lambda tree: [n["id"] for n in tree]

            class View:
                def __init__(self, *kinds):
                    self.windows = self.tree = [{"id": i, "ws": "2", "kind": k} for i, k in enumerate(kinds)]
            for label, view in (("no-browser-window", View("terminal")), ("cog-window", View("browser")),
                                ("no-sway", None)):
                check(f"browser-meant-installed-{label}", app.browser_meant(view) == "other")
                ob.looks_installed = lambda: False
                check(f"browser-meant-not-installed-{label}", app.browser_meant(view) == "own")
                ob.looks_installed = lambda: True
        finally:
            front.classify, desks.focus_order = classify, order
    finally:
        ob.looks_installed = saved
    entry = read(os.path.join(OVERLAY, "usr/share/applications/osyr-link.desktop"))
    check("link-handler", "Exec=/usr/lib/osyr/osyr-other-browser --link %u\n" in entry and "NoDisplay=true" in entry
          and "x-scheme-handler/https=osyr-link.desktop" in read(os.path.join(OVERLAY, "etc/xdg/mimeapps.list")))


def launcher_path_cases(tmp):
    """The launcher as browser_app and other programs run it: hand-over, start, lock, quiet mode, refusals."""
    import threading
    from osyr import app, falkencli
    state = tempfile.mkdtemp(dir=tmp)
    world = {"pid": None, "refuse": None, "windows": {}}
    said, started, sway, ran, made = [], [], [], [], []
    names = ("the_browser", "installed", "profile_dir", "cache_dir", "foreign_files", "say", "running", "place",
             "browser_desktop", "firefox_setting_on", "trace", "log_path", "remind_at_launch", "HAND_WAIT", "condition")
    kept = [getattr(ob, n) for n in names]
    others = ob.subprocess.run, ob.subprocess.Popen, app.sway, app.sway_windows, falkencli.browser_module, dict(os.environ)

    class Child:
        pid, returncode = 4242, 0

        def wait(self, timeout=None):
            raise subprocess.TimeoutExpired("x", timeout)

    def popen(cmd, **kw):
        time.sleep(0.3)
        started.append(cmd)
        world["pid"] = 4242
        return Child()

    def installed():
        if world["refuse"]:
            raise ob.Refused(world["refuse"], "refused for a reason")
        return "153.9.0", "/bin/false"

    class Link:
        """browser_app as hand_over uses it: the link's answers, one for each "person-open" (the last one again)."""

        def __init__(self, *answers):
            self.answers, self.asked, self.tabs, self.started = list(answers), [], [], 0

        def ensure_link(self):
            self.started += 1

        def control(self, req, timeout=None):
            self.asked.append(req)
            a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
            if a == "OSError":
                raise OSError("no link")
            if a == "ok":
                self.tabs.append(req["url"])
                return {"ok": True}
            return {"ok": False, "error": a}
    try:
        ob.the_browser = lambda: "firefox"
        ob.installed = installed
        ob.condition = lambda v: {"state": "ok", "version": v}
        ob.profile_dir = lambda home=None: os.path.join(state, "profile")
        ob.cache_dir = lambda home, make=True: os.path.join(state, "cache")
        ob.foreign_files = lambda env=None: []
        ob.say = lambda title, text, urgent=False: said.append(text)
        ob.running = lambda program, profile, proc="/proc": world["pid"]
        ob.browser_desktop = lambda a: 2
        ob.trace = lambda *a, **k: None
        ob.log_path = lambda: os.path.join(state, "log")
        ob.remind_at_launch = lambda: False
        ob.firefox_setting_on = lambda: True
        ob.subprocess.Popen = popen
        ob.subprocess.run = lambda cmd, **kw: ran.append((cmd, kw.get("env", {}).get("OSYR_BROWSER_KEEP"))) \
            or subprocess.CompletedProcess(cmd, 0)
        app.sway = lambda *a: sway.append(" ".join(a)) or ""
        os.environ.update(WAYLAND_DISPLAY="wayland-x", XDG_STATE_HOME=state, XDG_RUNTIME_DIR=state)
        for v in ("OSYR_CHAT_SESSION", ob.STAY_ENV, ob.DESKTOP_ENV):
            os.environ.pop(v, None)

        # the running copy: the same one way with the setting on and off
        world["pid"] = 4242
        for on in (True, False):
            ob.firefox_setting_on = lambda on=on: on
            for label, link, wait, want, looks in (
                    ("third-try", Link("HOST_GONE", "HOST_GONE", "ok"), 5.0, 0, 3),
                    ("never", Link("HOST_GONE"), 0.7, ob.NOT_HANDED, None),
                    ("not-the-launcher", Link("NOT_THE_LAUNCHER"), 5.0, ob.NOT_HANDED, 1),
                    ("too-many", Link("TOO_MANY"), 5.0, ob.NOT_HANDED, 1),
                    ("no-link", Link("OSError"), 5.0, ob.NOT_HANDED, 1)):
                falkencli.browser_module = lambda name, link=link: link
                ob.HAND_WAIT = wait
                said.clear()
                rc = ob.launch(["--open", "https://example.org/"])
                name = f"hand-over-{label}-{'on' if on else 'off'}"
                check(name, rc == want and link.tabs == (["https://example.org/"] if want == 0 else [])
                      and link.started == 1 and link.asked[0] == {"op": "firefox", "tabs": "person-open",
                                                                 "url": "https://example.org/"}
                      and [t.endswith("type the address in its window.") for t in said].count(True) == (want != 0),
                      (rc, link.asked, link.tabs, said))
                check(f"{name}-tries", len(link.asked) == looks if looks else len(link.asked) >= 2, len(link.asked))
        link = Link("ok")
        falkencli.browser_module = lambda name: link
        ob.launch(["--link", "https://es.wikipedia.org/wiki/Espa\u00f1a"])
        check("link-ascii", link.tabs == ["https://es.wikipedia.org/wiki/Espa%C3%B1a"], link.tabs)
        link = Link("ok")
        falkencli.browser_module = lambda name: link
        rc = ob.launch(["https://es.wikipedia.org/wiki/Espa\u00f1a"])
        check("bare-address-handed-over-ascii", rc == 0 and link.tabs == ["https://es.wikipedia.org/wiki/Espa%C3%B1a"],
              (rc, link.tabs))
        # an @ after the host's end and a _ in a name are plain addresses (26 Dec 2026: they were refused, and the
        # built-in browser opened them)
        for url in ("https://a.example?m=x@y.z", "http://my_nas/"):
            for mode in ("--open", "--link"):
                link.tabs.clear()
                check(f"plain-address-{mode}-{url}", ob.launch([mode, url]) == 0 and link.tabs == [url], link.tabs)
        # and what is not one stays refused: a name before the host, another program's scheme, an option
        link.tabs.clear()
        for url in ("https://user@a.example/", "https://a.example@evil.example/", "https://a.example:pw@evil.example",
                    "javascript:alert(1)", "file:///etc/passwd", "data:text/html,x", "about:config", "-private-window",
                    "https://a.example\\@evil.example/", "http://[::1]@evil.example/"):
            for mode in ("--open", "--link"):
                check(f"still-refused-{mode}-{url}", ob.launch([mode, url]) != 0 and not link.tabs, link.tabs)
        check("no-wl-copy", not ran, ran)

        # quiet mode, running: the person is not moved
        os.environ[ob.STAY_ENV] = "1"
        sway.clear()
        ob.launch([])
        check("stay-running-no-focus", not sway, sway)
        os.environ.pop(ob.STAY_ENV)

        # started through --open and --link, with the address
        ob.place = lambda pid, ws, **k: made.append((ws, k.get("stay"))) or True
        for mode in ("--open", "--link"):
            world["pid"] = None
            started.clear()
            rc = ob.launch([mode, "https://example.org/x"])
            check(f"started-{mode}", rc == 0 and len(started) == 1 and started[0][-1] == "https://example.org/x",
                  (rc, started))
        os.environ[ob.STAY_ENV], world["pid"] = "1", None
        ob.launch([])
        check("stay-start-place", made[-1] == (2, True) and ob.STAY_ENV not in ob.clean_env(os.environ), made)
        os.environ.pop(ob.STAY_ENV)

        # two links at once: one copy
        world["pid"] = None
        started.clear()
        falkencli.browser_module = lambda name: Link("ok")
        ts = [threading.Thread(target=ob.launch, args=(["--link", f"https://example.org/{i}"],)) for i in (1, 2)]
        for t in ts:
            t.start()
        for t in ts:
            t.join(20)
        check("lock-one-start", len(started) == 1, started)

        # a copy the launcher refuses
        world["pid"] = None
        started.clear()
        for code in ("UNSAFE_INSTALL", "OTHER_BROWSER_FOREIGN_FILES", "NOT_INSTALLED"):
            world["refuse"] = code
            said.clear()
            ran.clear()
            rc = ob.launch(["--open", "https://example.org/"])
            check(f"unusable-open-{code}", rc == ob.UNUSABLE and len(said) == 1 and not ran and not started, (rc, said))
            rc = ob.launch(["--link", "https://example.org/"])
            check(f"unusable-link-{code}", rc == 0 and ran == [(["osyr", "browser", "open",
                  "--target=https://example.org/", "--new-tab"], "cog")] and not started, (rc, ran))
    finally:
        for n, v in zip(names, kept):
            setattr(ob, n, v)
        ob.subprocess.run, ob.subprocess.Popen, app.sway, app.sway_windows, falkencli.browser_module = others[:5]
        os.environ.clear()
        os.environ.update(others[5])

    # place(): the quiet mode moves the window and shows nothing
    sent, where_ = [], {1: 3}
    saved = app.sway_windows, app.sway, ob.trace
    app.sway_windows = lambda: {1: {"pid": 7, "shell": "xdg", "ws": where_[1], "name": str(where_[1])}}
    app.sway, ob.trace = lambda *a: sent.append(" ".join(a)) or "", lambda *a, **k: None
    try:
        ob.place(7, 2, wait=2, stay=True)
        check("stay-place-no-view-change", any("move" in c for c in sent)
              and not any(c.startswith("workspace") for c in sent), sent)
    finally:
        app.sway_windows, app.sway, ob.trace = saved


def main():
    tmp = tempfile.mkdtemp(prefix="osyr-otherbrowser-")
    trust_cases(tmp)
    condition_cases(tmp)
    profile_cases(tmp)
    launcher_cases(tmp)
    browser_cases(tmp)
    launcher_path_cases(tmp)
    vault_reminder_cases(tmp)
    zones_cases()
    name_cases()
    policy_cases()
    quit_cases(tmp)
    place_cases()
    stop_order_cases()
    app_stop_cases()
    restore_words_cases()
    image_cases()
    doc_cases()
    total = COUNT[0]
    print(f"{total - len(FAILED)}/{total} cases pass")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
