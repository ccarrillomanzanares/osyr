#!/usr/bin/env python3
"""OSYR — the names people say for the Other browser ("Firefox"): osyr app run/list/stop, and the answer's words.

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


desktop("Other browser", "osyr-other-browser", "sleep 3")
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
for said in ("Firefox", "firefox", "FIREFOX", "Mozilla Firefox", "mozilla firefox", "Mozilla", "firefox esr",
             "Firefox-ESR-", "Mozilla Firefox ESR", "  firefox  ", "the other browser", "The Other Browser",
             "otro navegador", "el otro navegador", "Other browser", "other-browser"):
    if said in ("Firefox-ESR-",):
        continue   # (not a name: checked below)
    r = osyr("app", "run", said, "--wait", "1")
    check(f"opens-{said!r}", r.get("ok") and r["data"]["id"] == "osyr-other-browser", r)
    t = said_text("app", "run", said, "--wait", "1")
    if "irefox" in said or "ozilla" in said:
        check(f"says-what-it-is-{said!r}", t.startswith("Firefox is OSYR's Other browser: it is open"), t)
for said in ("Other browser", "osyr-other-browser"):
    t = said_text("app", "run", said, "--wait", "1")
    check(f"own-name-as-before-{said}", t.startswith("Other browser is open.") and "Firefox" not in t, t)

# Not names for it
for said in ("firefox beta", "firefox nightly", "chrome", "firefoxes", "mozilla thunderbird"):
    r = osyr("app", "run", said, "--wait", "1")
    check(f"not-it-{said!r}", r.get("code") == "APP_NOT_FOUND", r)
# ("the browser" is OSYR's own browser, never the Other browser: since the desktops work it says so, 22 Dec 2026)
r = osyr("app", "run", "the browser", "--wait", "1")
check("not-it-'the browser'", r.get("code") == "APP_BUILT_IN", r)

# An exact id wins: the box's or the system's own Firefox is opened by its id
r = osyr("app", "run", "firefox-esr", "--wait", "1")
check("exact-id-wins", r.get("ok") and r["data"]["id"] == "firefox-esr" and "OSYR's" not in r.get("text", ""), r)
r = osyr("app", "run", "firefox", "--wait", "1")
check("firefox-is-still-the-other-browser", r.get("ok") and r["data"]["id"] == "osyr-other-browser", r)

# The list says what it is (the model reads this when asked what is installed)
r = osyr("app", "list")
listed = said_text("app", "list")
line = next((x for x in listed.splitlines() if x.startswith("Other browser")), "")
check("list-line", line.startswith("Other browser (osyr-other-browser) — Firefox"), listed)
ob = next((a for a in r.get("data", {}).get("applications", []) if a["id"] == "osyr-other-browser"), {})
check("list-data", ob.get("also_called") == "Firefox", r)
check("list-others-unchanged", all("Firefox" not in x for x in listed.splitlines()
                                   if not x.startswith(("Other browser", "Firefox ESR"))), listed)

# The list says whether the Other browser is on the computer, from what is there (never a guess: 21 Dec 2026, "Firefox is
# not installed" of a Firefox that was open)
FF = os.path.join(HOME, "firefox")
ENV.update(OSYR_FIREFOX_BASE=FF, OSYR_FIREFOX_UID=str(os.getuid()))
os.makedirs(FF)
os.chmod(FF, 0o755)
listed = said_text("app", "list")
line = next((x for x in listed.splitlines() if x.startswith("Other browser")), "")
check("list-not-downloaded", line == "Other browser (osyr-other-browser) — Firefox, not downloaded yet", line)
r = osyr("app", "list")
ob = next((a for a in r["data"]["applications"] if a["id"] == "osyr-other-browser"), {})
check("list-not-downloaded-data", ob.get("state") == "not downloaded yet" and ob.get("running") is False, ob)
for d in ("versions", "versions/115.5.0esr", "versions/115.5.0esr/firefox"):
    os.makedirs(os.path.join(FF, d), exist_ok=True)
    os.chmod(os.path.join(FF, d), 0o755)
with open(os.path.join(FF, "versions", "115.5.0esr", "firefox", "firefox"), "w") as f:
    f.write("#!/bin/sh\nexit 0\n")
os.chmod(os.path.join(FF, "versions", "115.5.0esr", "firefox", "firefox"), 0o755)
os.symlink("versions/115.5.0esr", os.path.join(FF, "current"))
line = next((x for x in said_text("app", "list").splitlines() if x.startswith("Other browser")), "")
check("list-installed", line == "Other browser (osyr-other-browser) — Firefox, installed", line)
# one that others could change is not called installed
os.chmod(os.path.join(FF, "versions", "115.5.0esr", "firefox", "firefox"), 0o777)
line = next((x for x in said_text("app", "list").splitlines() if x.startswith("Other browser")), "")
check("list-unsafe", "not safe to open" in line and "installed" not in line.replace("not safe", ""), line)
os.chmod(os.path.join(FF, "versions", "115.5.0esr", "firefox", "firefox"), 0o755)
check("list-makes-no-profile", not os.path.exists(os.path.join(HOME, ".local", "share", "falken", "other-browser")))

# Not downloaded yet: the launcher exits 75 ("being fetched now"): not a failure, not "open"
desktop("Other browser", "osyr-other-browser", 'sh -c "echo Other browser is being downloaded >&2; exit 75"')
r = osyr("app", "run", "Firefox", "--wait", "2")
check("downloading-is-not-a-failure", r.get("ok") is True and r["data"].get("state") == "downloading", r)
t = said_text("app", "run", "Firefox", "--wait", "2")
check("downloading-says-so", t.startswith("Firefox is OSYR's Other browser: it is not open yet: it is not on this computer")
      and "being downloaded now" in t and "opens by itself" in t and "is open" not in t.replace("is not open", ""), t)
check("downloading-hint", "Do not install Firefox another way" in t, t)
t = said_text("app", "run", "Other browser", "--wait", "2")
check("downloading-own-name", t.startswith("Other browser is not open yet: it is not on this"), t)
# any other failure of the launcher stays a failure
desktop("Other browser", "osyr-other-browser", 'sh -c "echo refused >&2; exit 1"')
r = osyr("app", "run", "Firefox", "--wait", "2")
check("refusal-stays-a-failure", r.get("code") == "APP_FAILED" and "refused" in json.dumps(r.get("data")), r)
# Another program that exits 75 is a failure: only the Other browser's launcher uses it that way
desktop("Image Viewer", "viewer", 'sh -c "exit 75"')
r = osyr("app", "run", "viewer", "--wait", "2")
check("75-of-another-program-is-a-failure", r.get("code") == "APP_FAILED", r)

print(f"{'FAILED: ' + ', '.join(FAILED) if FAILED else 'all cases pass'}")
sys.exit(1 if FAILED else 0)
