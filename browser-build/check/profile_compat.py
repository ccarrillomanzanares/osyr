#!/usr/bin/env python3
"""A profile made with Mozilla's own Firefox ESR, opened by OSYR Browser. Run by hand inside the build container, for
a new major version or after a change of the recipe (it downloads uBlock Origin, a signed extension, from Mozilla):

    python3 -I -B profile_compat.py <Mozilla's unpacked "firefox" folder> <osyr-browser tar.xz> <report folder>

The profile gets a bookmark, a history entry, a cookie, a saved password, two tabs, a signed extension and an unsigned
one (installed as OSYR's image installs its own today: by policy, into the profile).
"""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
official, package, report = sys.argv[1:]
os.makedirs(report, exist_ok=True)
work = tempfile.mkdtemp(prefix="osyr-compat-")
OWN = "build-check@osyr.org"
UBLOCK = "uBlock0@raymondhill.net"

subprocess.run(["tar", "-xJf", package, "-C", work], check=True)
ours = os.path.join(work, "osyr-browser")
theirs = os.path.join(work, "firefox")
shutil.copytree(official, theirs, symlinks=True)
ublock = os.path.join(work, "ublock.xpi")
urllib.request.urlretrieve("https://addons.mozilla.org/firefox/downloads/latest/ublock-origin/latest.xpi", ublock)
own = os.path.join(work, OWN + ".xpi")
with zipfile.ZipFile(own, "w") as z:
    for n in ("manifest.json", "background.js"):
        z.write(os.path.join(HERE, "ext", n), n)
profile = os.path.join(work, "profile")
os.makedirs(profile)
with open(os.path.join(profile, "user.js"), "w") as f:
    f.write('user_pref("browser.startup.page", 3);\n')
home = os.path.join(work, "home")
os.makedirs(os.path.join(home, "run"), mode=0o700)


def autoconfig(app, script):
    os.makedirs(os.path.join(app, "defaults", "pref"), exist_ok=True)
    with open(os.path.join(app, "defaults", "pref", "autoconfig.js"), "w") as f:
        f.write('pref("general.config.filename", "osyr.cfg");\npref("general.config.obscure_value", 0);\n'
                'pref("general.config.sandbox_enabled", false);\n')
    shutil.copy(os.path.join(HERE, script), os.path.join(app, "osyr.cfg"))


def policies(app, value):
    os.makedirs(os.path.join(app, "distribution"), exist_ok=True)
    with open(os.path.join(app, "distribution", "policies.json"), "w") as f:
        json.dump({"policies": value}, f)


def run(binary, label, **extra):
    result = os.path.join(report, label + ".json")
    env = {"PATH": "/usr/bin:/bin", "HOME": home, "XDG_RUNTIME_DIR": os.path.join(home, "run"), "LANG": "en_US.UTF-8",
           "MOZ_HEADLESS": "1", "DBUS_SESSION_BUS_ADDRESS": "disabled:", "DBUS_SYSTEM_BUS_ADDRESS": "disabled:",
           "OSYR_PROBE": result, **extra}
    if os.path.exists(result):
        os.remove(result)
    with open(os.path.join(report, label + ".log"), "w") as log:
        p = subprocess.Popen([binary, "--headless", "--no-remote", "--profile", profile], env=env, stdout=log,
                             stderr=log, start_new_session=True)
        try:
            code = p.wait(150)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)   # (only the group this check started)
            code = "timeout"
    ini = os.path.join(profile, "compatibility.ini")
    version = ""
    if os.path.exists(ini):
        with open(ini) as f:
            version = next((l.strip() for l in f if l.startswith("LastVersion=")), "")
    data = None
    if os.path.exists(result):
        with open(result) as f:
            data = json.load(f)
    print("%s: exit %s, %s\n  %s" % (label, code, version, json.dumps(data)))
    return data


autoconfig(theirs, "seed.js")
policies(theirs, {"DisableAppUpdate": True, "PasswordManagerEnabled": True,
                  "Preferences": {"xpinstall.signatures.required": {"Value": False, "Status": "locked"}},
                  "ExtensionSettings": {
                      OWN: {"installation_mode": "force_installed", "install_url": "file://" + own},
                      UBLOCK: {"installation_mode": "normal_installed", "install_url": "file://" + ublock}}})
seeded = run(os.path.join(theirs, "firefox"), "1-mozilla-build")
shutil.copytree(profile, profile + ".seeded", symlinks=True)

# OSYR Browser: no policy; our own extension in its folder, as the image will ship it
autoconfig(ours, "reopen.js")
os.makedirs(os.path.join(ours, "browser", "extensions"), exist_ok=True)
shutil.copy(own, os.path.join(ours, "browser", "extensions"))
first = run(os.path.join(ours, "osyr-browser"), "2-osyr-browser")
second = run(os.path.join(ours, "osyr-browser"), "3-osyr-browser-again")
verified = run(os.path.join(ours, "osyr-browser"), "4-after-signature-check", OSYR_VERIFY="1")
# what the image has to do when it moves to the new build: take its old unsigned copy out of the profile
os.remove(os.path.join(profile, "extensions", OWN + ".xpi"))
cleaned = run(os.path.join(ours, "osyr-browser"), "5-old-copy-removed")

ok = True


def check(value, text):
    global ok
    ok = ok and bool(value)
    print("%s %s" % ("PASS" if value else "FAIL", text))


check(seeded and not seeded.get("error") and len(seeded.get("addons", [])) == 2, "Mozilla's build seeded the profile")
for label, r in (("first start", first), ("second start", second)):
    r = r or {}
    check(r and not r.get("error"), label + ": OSYR Browser opens the profile")
    for key in ("bookmark", "history", "cookie", "login"):
        check(r.get(key), "%s: %s kept" % (label, key))
    check({"about:license", "about:robots"} <= set(r.get("tabs", [])), "%s: tabs back %s" % (label, r.get("tabs")))
    by = {a["id"]: a for a in r.get("addons", [])}
    check(by.get(UBLOCK, {}).get("active"), "%s: signed extension active %s" % (label, by.get(UBLOCK)))
    check(by.get(OWN, {}).get("active"), "%s: our own (unsigned) extension active %s" % (label, by.get(OWN)))
def own_state(r):
    return next((a for a in (r or {}).get("addons", []) if a["id"] == OWN), None)


print("INFO after the daily signature check: the old unsigned copy in the profile is %s" % own_state(verified))
check({a["id"]: a for a in (verified or {}).get("addons", [])}.get(UBLOCK, {}).get("active"),
      "signed extension still active after the signature check")
state = own_state(cleaned)
check(state and state["active"] and state["scope"] == 4, "with the old copy removed, the one in the browser's folder "
      "is used: %s" % state)
sys.exit(0 if ok else 1)
