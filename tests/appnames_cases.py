#!/usr/bin/env python3
"""OSYR — the names people say for the browser ("Firefox"): osyr app run/list/stop, and the answer's words.

Usage: tests/appnames_cases.py     prints the cases that fail; exit code 1 if any.
Real failure, 21 Dec 2026 (the first day of v0.69.0): "Abre Firefox" and "is Firefox installed?" found nothing, because
OSYR calls Mozilla's Firefox ESR "Other browser". Stand-in applications (.desktop files in a temporary folder, with
programs that sleep or exit); nothing is started for real and no sway, box or network is used.
"""
import json
import os
import subprocess
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr")
HOME = tempfile.mkdtemp(prefix="osyr-appnames-")
APPS = os.path.join(HOME, "apps")
os.makedirs(APPS)
os.makedirs(os.path.join(HOME, "run"))
FAILED = []


def desktop(name, app_id, exec_line):
    with open(os.path.join(APPS, app_id + ".desktop"), "w") as f:
        f.write(f"[Desktop Entry]\nType=Application\nName={name}\nExec={exec_line}\n")


desktop("OSYR Browser", "osyr-browser", "sleep 3")
desktop("Firefox ESR", "firefox-esr", "sleep 3")      # (what a box could hold: its id is exact, so it is its own)
desktop("Image Viewer", "viewer", "sleep 3")
ENV = {k: v for k, v in os.environ.items() if k not in ("SWAYSOCK", "DISPLAY")}
ENV.update(HOME=HOME, XDG_RUNTIME_DIR=os.path.join(HOME, "run"), PYTHONPATH=LIB, OSYR_APPLICATIONS=APPS,
           WAYLAND_DISPLAY="wayland-test", LANG="en_US.UTF-8", OSYR_PODMAN="/bin/false")


def check(name, ok, detail=""):
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name} {detail}")


def osyr(*args):
    p = subprocess.run([sys.executable, "-B", "-m", "osyr.cli", *args, "--json"], capture_output=True, text=True,
                       env=ENV, cwd=HOME, stdin=subprocess.DEVNULL, timeout=120)
    try:
        return json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"code": "NO_JSON", "data": {"out": p.stdout[-300:], "err": p.stderr[-300:]}}


def said_text(*args):
    """What a person in a terminal reads: the command's text and hint, without --json."""
    p = subprocess.run([sys.executable, "-B", "-m", "osyr.cli", *args], capture_output=True, text=True,
                       env=ENV, cwd=HOME, stdin=subprocess.DEVNULL, timeout=120)
    return p.stdout


# Whatever the person says for it
for said in ("Firefox", "firefox", "FIREFOX", "Mozilla Firefox", "mozilla firefox", "Mozilla",
             "Firefox-ESR-", "Mozilla Firefox ESR", "the browser", "el navegador", "Navegador OSYR", "  firefox  ", "the other browser", "The Other Browser",
             "otro navegador", "el otro navegador", "Other browser", "other-browser"):
    if said in ("Firefox-ESR-",):
        continue   # (not a name: checked below)
    r = osyr("app", "run", said, "--wait", "1")
    check(f"opens-{said!r}", r.get("ok") and r["data"]["id"] == "osyr-browser", r)
    t = said_text("app", "run", said, "--wait", "1")
    if "irefox" in said or "ozilla" in said:
        check(f"says-what-it-is-{said!r}", t.startswith("Firefox is OSYR Browser: it is open"), t)
for said in ("OSYR Browser", "osyr-browser"):
    t = said_text("app", "run", said, "--wait", "1")
    check(f"own-name-as-before-{said}", t.startswith("OSYR Browser is open.") and "Firefox" not in t, t)

# Not names for it
for said in ("firefox beta", "firefox nightly", "chromium", "firefoxes", "mozilla thunderbird"):
    r = osyr("app", "run", said, "--wait", "1")
    check(f"not-it-{said!r}", r.get("code") == "APP_NOT_FOUND", r)
# Chrome is a browser OSYR does not have (the owner's decision, 30 Dec 2026): as v0.76.0 answered, not installed, and
# nothing is opened
for said in ("chrome", "Chrome", "Google Chrome", "google-chrome"):
    r = osyr("app", "run", said, "--wait", "1")
    check(f"chrome-is-foreign-{said!r}", r.get("code") == "APP_NOT_FOUND" and r.get("ok") is False
          and "OSYR Browser" not in json.dumps(r), r)
# An exact id wins: the box's or the system's own Firefox is opened by its id
r = osyr("app", "run", "firefox-esr", "--wait", "1")
check("exact-id-wins", r.get("ok") and r["data"]["id"] == "firefox-esr" and "OSYR's" not in r.get("text", ""), r)
r = osyr("app", "run", "Firefox ESR", "--wait", "1")
check("exact-name-wins", r.get("ok") and r["data"]["id"] == "firefox-esr", r)
r = osyr("app", "run", "firefox", "--wait", "1")
check("firefox-is-still-the-other-browser", r.get("ok") and r["data"]["id"] == "osyr-browser", r)

# The list says what it is (the model reads this when asked what is installed)
r = osyr("app", "list")
listed = said_text("app", "list")
line = next((x for x in listed.splitlines() if x.startswith("OSYR Browser")), "")
check("list-line", line.startswith("OSYR Browser (osyr-browser) — also called the browser, Firefox"), listed)
ob = next((a for a in r.get("data", {}).get("applications", []) if a["id"] == "osyr-browser"), {})
check("list-data", ob.get("also_called") == "the browser, Firefox", r)
check("list-one-browser", not any(a["id"] == "browser" for a in r["data"].get("built_in", []))
      and r["data"]["applications"][0]["id"] == "osyr-browser", r)
check("list-others-unchanged", all("Firefox" not in x for x in listed.splitlines()
                                   if not x.startswith(("OSYR Browser", "Firefox ESR"))), listed)

# The list says whether the browser is on the computer, from what is there (never a guess: 21 Dec 2026, "Firefox is
# not installed" of a Firefox that was open). The program is the one folder of the image; here a stand-in folder.
FF = os.path.join(os.path.realpath(HOME), "osyr-browser")
ENV.update(OSYR_BROWSER_DIR=FF, OSYR_BROWSER_UID=str(os.getuid()), OSYR_BROWSER_TOP=os.path.realpath(HOME))
os.chmod(HOME, 0o755)


def browser_line():
    return next((x for x in said_text("app", "list").splitlines() if x.startswith("OSYR Browser")), "")


check("list-not-in-the-image", browser_line() == "OSYR Browser (osyr-browser) — also called the browser, Firefox", browser_line())
ob = next((a for a in osyr("app", "list")["data"]["applications"] if a["id"] == "osyr-browser"), {})
check("list-not-in-the-image-data", "state" not in ob and ob.get("running") is False, ob)
os.makedirs(FF)
os.chmod(FF, 0o755)
for name, text in (("osyr-browser", "#!/bin/sh\nexit 0\n"), ("osyr-browser-bin", "#!/bin/sh\nexit 0\n"),
                   ("application.ini", "[App]\nVersion=153.9.0\n")):
    with open(os.path.join(FF, name), "w") as f:
        f.write(text)
    os.chmod(os.path.join(FF, name), 0o755)
check("list-installed", browser_line() == "OSYR Browser (osyr-browser) — also called the browser, Firefox; installed", browser_line())
# one that others could change is not called installed
os.chmod(os.path.join(FF, "osyr-browser"), 0o777)
line = browser_line()
check("list-unsafe", "not safe to open" in line and "installed" not in line.replace("not safe", ""), line)
os.chmod(os.path.join(FF, "osyr-browser"), 0o755)
check("list-makes-no-profile", not os.path.exists(os.path.join(HOME, ".local", "share", "falken", "other-browser")))

# The launcher's old "being downloaded" code means nothing now: a failure like any other
desktop("OSYR Browser", "osyr-browser", 'sh -c "echo refused >&2; exit 75"')
r = osyr("app", "run", "Firefox", "--wait", "2")
check("75-is-a-failure-too", r.get("code") == "APP_FAILED", r)
desktop("OSYR Browser", "osyr-browser", 'sh -c "echo refused >&2; exit 1"')
r = osyr("app", "run", "Firefox", "--wait", "2")
check("a-failure-is-a-failure", r.get("code") == "APP_FAILED", r)
# Another program that exits 75 is a failure: only the browser's launcher uses it that way
desktop("Image Viewer", "viewer", 'sh -c "exit 75"')
r = osyr("app", "run", "viewer", "--wait", "2")
check("75-of-another-program-is-a-failure", r.get("code") == "APP_FAILED", r)

print(f"{'FAILED: ' + ', '.join(FAILED) if FAILED else 'all cases pass'}")
sys.exit(1 if FAILED else 0)
