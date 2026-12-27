#!/usr/bin/env python3
"""Checks a packaged OSYR Browser, headless, inside the build container. Exit 1 if a required check fails.

    python3 -I check.py <package.tar.xz> <version> <source tree> <object directory> <report folder>
"""
import collections
import hashlib
import http.server
import json
import os
import re
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
package, version, src, obj, report = sys.argv[1:]
failed = []


def say(ok, text):
    print("%s %s" % ({True: "PASS", False: "FAIL", None: "INFO"}[ok], text), flush=True)
    if ok is False:
        failed.append(text)


work = tempfile.mkdtemp(prefix="osyr-check-")
subprocess.run(["tar", "-xJf", package, "-C", work], check=True)
app = os.path.join(work, "osyr-browser")
binary = os.path.join(app, "osyr-browser")


def environment(home, lang="en_US.UTF-8", **extra):
    run = os.path.join(home, "run")
    os.makedirs(run, mode=0o700, exist_ok=True)
    return {"PATH": "/usr/bin:/bin", "HOME": home, "XDG_RUNTIME_DIR": run, "LANG": lang, "MOZ_HEADLESS": "1",
            "DBUS_SESSION_BUS_ADDRESS": "disabled:", "DBUS_SYSTEM_BUS_ADDRESS": "disabled:", **extra}


def new_home():
    return tempfile.mkdtemp(prefix="home-", dir=work)


def run_until(args, env, wanted, seconds=90):
    """Starts the browser, waits for the file `wanted`, stops it. Returns the file's JSON or None."""
    log = open(os.path.join(report, "browser.log"), "a")
    p = subprocess.Popen(args, env=env, stdout=log, stderr=log, start_new_session=True)
    try:
        end = time.time() + seconds
        while time.time() < end and p.poll() is None and not os.path.exists(wanted):
            time.sleep(0.5)
        time.sleep(1)
        if os.path.exists(wanted):
            with open(wanted) as f:
                return json.load(f)
        return None
    finally:
        try:
            os.killpg(p.pid, signal.SIGTERM)   # (only the group this check started)
            p.wait(20)
        except (ProcessLookupError, subprocess.TimeoutExpired):
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        log.close()


# 1. --version
out = subprocess.run([binary, "--version"], env=environment(new_home()), capture_output=True, text=True).stdout.strip()
say(out == "OSYR Browser " + version, "--version: %r" % out)

# 2. file names
names = []
for folder, dirs, files in os.walk(app):
    names += [os.path.relpath(os.path.join(folder, n), app) for n in files + dirs]
# (TwemojiMozilla.ttf is the name of the emoji font, set in the preferences)
odd = sorted(n for n in names if re.search(r"firefox|fox|mozilla", n, re.I) and n != "fonts/TwemojiMozilla.ttf")
say(not odd, "file names with fox/mozilla in the package: %s" % (odd or "none"))

# 3. User-Agent on the wire, and screenshots of fresh profiles
agents = []


class Page(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        agents.append(self.headers.get("User-Agent"))
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(b"<!doctype html><title>check</title><h1>User-Agent</h1><script>document.write(navigator.userAgent)</script>")

    def log_message(self, *a):
        pass


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page)
threading.Thread(target=server.serve_forever, daemon=True).start()
OFFLINE = ('user_pref("network.proxy.type",1);user_pref("network.proxy.http","127.0.0.1");'
           'user_pref("network.proxy.http_port",9);user_pref("network.proxy.ssl","127.0.0.1");'
           'user_pref("network.proxy.ssl_port",9);\n')


def profile(home):
    """A fresh profile that cannot reach the Internet."""
    path = os.path.join(home, "p")
    os.makedirs(path)
    with open(os.path.join(path, "user.js"), "w") as f:
        f.write(OFFLINE)
    return path


shots = [("user-agent", "http://127.0.0.1:%d/" % server.server_address[1], "en_US.UTF-8")]
for lang in ("en_US", "es_ES"):
    for label, url in (("robots", "about:robots"), ("preferences", "about:preferences"),
                       ("about-dialog", "chrome://browser/content/aboutDialog.xhtml")):
        shots.append(("%s-%s" % (label, lang[:2]), url, lang + ".UTF-8"))
shots += [("license-en", "about:license", "en_US.UTF-8"), ("private-en", "about:privatebrowsing", "en_US.UTF-8")]
for label, url, lang in shots:
    home = new_home()
    png = os.path.join(report, label + ".png")
    try:
        subprocess.run([binary, "--headless", "--no-remote", "--profile", profile(home), "--window-size", "1200,900",
                        "--screenshot", png, url], env=environment(home, lang), capture_output=True, timeout=90)
    except subprocess.TimeoutExpired:
        pass
    say(os.path.isfile(png) and os.path.getsize(png) > 1000, "screenshot, fresh profile: %s" % label)
wire = agents[0] if agents else None
major = version.split(".")[0]
standard = "Mozilla/5.0 (X11; Linux x86_64; rv:%s.0) Gecko/20100101 Firefox/%s.0" % (major, major)
say(wire == standard, "User-Agent sent to a web server: %r" % wire)

# 4. what the browser says about itself (autoconfig probe, in a copy)
probe_app = os.path.join(work, "probe")
shutil.copytree(app, probe_app, symlinks=True)
os.makedirs(os.path.join(probe_app, "defaults", "pref"), exist_ok=True)
with open(os.path.join(probe_app, "defaults", "pref", "autoconfig.js"), "w") as f:
    f.write('pref("general.config.filename", "probe.cfg");\npref("general.config.obscure_value", 0);\n'
            'pref("general.config.sandbox_enabled", false);\n')
shutil.copy(os.path.join(HERE, "probe.js"), os.path.join(probe_app, "probe.cfg"))


def policies(path, value):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump({"policies": value}, f)


def probe(lang, **extra):
    home = new_home()
    result = os.path.join(home, "probe.json")
    return run_until([os.path.join(probe_app, "osyr-browser"), "--headless", "--no-remote", "--profile", profile(home),
                      "about:blank"], environment(home, lang, OSYR_PROBE=result, **extra), result)


def policy_pref(value):
    return {"Preferences": {"browser.tabs.warnOnClose": {"Value": value, "Status": "locked"}}}


policies(os.path.join(probe_app, "distribution", "policies.json"), policy_pref(False))
newtab = os.path.join(report, "new-tab.png")
first = probe("en_US.UTF-8", OSYR_SHOT=newtab) or {}
with open(os.path.join(report, "probe.json"), "w") as f:
    json.dump(first, f, indent=1)
say(bool(first) and "error" not in first, "probe ran: %s" % first.get("error", "ok" if first else "no answer"))
# Only that it loads: headless, its picture (new-tab.png) stays blank, with Mozilla's own build too
say(bool(first.get("newtab", {}).get("title")), "new-tab page of a fresh profile loads: %s" % first.get("newtab"))
say(None, "appinfo: %s" % first.get("appinfo"))
say(None, "build constants: %s" % first.get("build"))
say(None, "directories: %s" % first.get("dirs"))
say(None, "preferences: %s" % first.get("prefs"))
b, p = first.get("build", {}), first.get("prefs", {})
say(not any(b.get(k) for k in ("MOZ_OFFICIAL_BRANDING", "MOZ_TELEMETRY_REPORTING",
                               "MOZ_DATA_REPORTING", "MOZ_CRASHREPORTER", "MOZ_UPDATER", "MOZ_NORMANDY",
                               "MOZ_SERVICES_HEALTHREPORT")) and bool(b), "build: no official branding, "
    "telemetry, data reporting, crash reporter, updater, Normandy, health report")
say(p.get("browser.preferences.moreFromMozilla") is False and p.get("browser.aboutwelcome.enabled") is False
    and p.get("xpinstall.signatures.required") is True and p.get("browser.startup.page") == 3,
    "our default preferences are the ones in force")
say(p.get("browser.tabs.warnOnClose") is False, "distribution/policies.json honoured (locked preference)")
policies("/etc/osyr-browser/policies/policies.json", policy_pref(True))
system = probe("en_US.UTF-8") or {}
say(system.get("prefs", {}).get("browser.tabs.warnOnClose") is True, "/etc/osyr-browser/policies/policies.json honoured")
shutil.rmtree("/etc/osyr-browser")
say(None, "available languages: %s" % first.get("locales", {}).get("available"))
for lang in ("en_US", "es_ES", "fr_FR", "ca_ES", "de_DE", "it_IT", "pt_PT"):
    r = probe(lang + ".UTF-8") or {}
    got = (r.get("locales", {}).get("app") or [""])[0]
    say(got.split("-")[0] == lang.split("_")[0], "LANG=%s: interface %s, %s" % (lang, got, r.get("strings")))

# 5. extensions: unsigned ones load only from the browser's own folder, and talk to a native messaging host
ID = "build-check@osyr.org"
xpi = os.path.join(work, ID + ".xpi")
with zipfile.ZipFile(xpi, "w") as z:
    for n in ("manifest.json", "background.js"):
        z.write(os.path.join(HERE, "ext", n), n)
host = os.path.join(work, "host.py")
shutil.copy(os.path.join(HERE, "host.py"), host)
os.chmod(host, 0o755)
manifest = {"name": "osyr_build_check", "description": "build check", "path": host, "type": "stdio",
            "allowed_extensions": [ID]}
say(b.get("MOZ_REQUIRE_SIGNING") is True, "build: extension signatures required")


def native(where, home, seconds=40):
    """One start with the host's manifest in `where`; returns what the host heard (None: nothing)."""
    folder = os.path.join(home, ".mozilla" if where == "user" else where, "native-messaging-hosts")
    os.makedirs(folder, exist_ok=True)
    entry = os.path.join(folder, "osyr_build_check.json")
    with open(entry, "w") as f:
        json.dump(manifest, f)
    result = os.path.join(home, "native.json")
    path = os.path.join(home, "p") if os.path.isdir(os.path.join(home, "p")) else profile(home)
    heard = run_until([binary, "--headless", "--no-remote", "--profile", path, "about:blank"],
                      environment(home, OSYR_CHECK_RESULT=result), result, seconds)
    os.remove(entry)
    return heard


def addon_state(home):
    """What the browser (the probe copy, same build) says about our check extension in this home's profile."""
    result = os.path.join(home, "probe.json")
    r = run_until([os.path.join(probe_app, "osyr-browser"), "--headless", "--no-remote", "--profile",
                   os.path.join(home, "p"), "about:blank"], environment(home, OSYR_PROBE=result), result) or {}
    return next((a for a in r.get("addons", []) if a["id"] == ID), None)


# a) unsigned, in the profile: refused
home = new_home()
path = profile(home)
os.makedirs(os.path.join(path, "extensions"))
shutil.copy(xpi, os.path.join(path, "extensions"))
heard = native("user", home, seconds=25)
state = addon_state(home)
say(heard is None and not (state or {}).get("active"), "unsigned extension placed in the profile is refused "
    "(listed as %s, host heard %s)" % (state, heard))
# b) unsigned, force-installed by policy (it goes into the profile): refused too
policies(os.path.join(app, "distribution", "policies.json"), {"ExtensionSettings": {
    ID: {"installation_mode": "force_installed", "install_url": "file://" + xpi}}})
heard = native("user", new_home(), seconds=25)
say(None, "unsigned extension force-installed by policy from a file: %s" % ("LOADS" if heard else "refused"))
os.remove(os.path.join(app, "distribution", "policies.json"))
# c) unsigned, inside the application folder: loads, enabled, and the native message goes and comes back
for copy in (app, probe_app):
    os.makedirs(os.path.join(copy, "browser", "extensions"), exist_ok=True)
    shutil.copy(xpi, os.path.join(copy, "browser", "extensions"))
system_read = []
for where in ("user", "/usr/lib/mozilla", "/usr/lib64/mozilla"):
    home = new_home()
    heard = native(where, home)
    ok = bool(heard) and heard["ack"]["got"] == {"pong": 42}
    label = "~/.mozilla" if where == "user" else where
    if where == "user":
        say(ok, "unsigned extension in browser/extensions/ starts enabled on a fresh profile; native message round "
            "trip, manifest in %s/native-messaging-hosts" % label)
        say(None, "extension saw: %s" % (heard or {}).get("hello"))
        state = addon_state(home)
        say(bool(state) and state["active"], "browser reports it: %s" % state)
    else:
        say(None, "manifest in %s/native-messaging-hosts: %s" % (where, "read" if ok else "not read"))
        if ok:
            system_read.append(where)
say(bool(system_read), "system folders of native messaging manifests that are read: %s" % system_read)
os.remove(os.path.join(app, "browser", "extensions", ID + ".xpi"))
# the profile of a run without --profile
home = new_home()
p_ = subprocess.Popen([binary, "--headless", "--no-remote", "about:blank"], env=environment(home),
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
time.sleep(12)
os.killpg(p_.pid, signal.SIGTERM)
p_.wait(30)
made = sorted(os.listdir(home))
say(".osyr-browser" in made and ".mozilla" not in made and "osyr-browser" not in made,
    "profile directory of a normal start: HOME holds %s; .osyr-browser holds %s"
    % (made, sorted(os.listdir(os.path.join(home, ".osyr-browser"))) if ".osyr-browser" in made else "-"))

# 6. resources: official artwork, the marks in the texts
tree = os.path.join(work, "resources")


def unpack_omni(jar, target):
    """omni.ja is a zip; after a PGO build it is in Mozilla's own order (central directory first), which zipfile
    does not read: modules/libjar/nsZipArchive.cpp. Layout: 4 bytes, central directory, end record, local headers
    and data."""
    with open(jar, "rb") as f:
        blob = f.read()
    if blob[:4] == b"PK\x03\x04":   # an ordinary zip
        with zipfile.ZipFile(jar) as z:
            z.extractall(target)
            return len(z.namelist())
    at, count = 4, 0
    while blob[at:at + 4] == b"PK\x01\x02":
        method, = struct.unpack_from("<H", blob, at + 10)
        csize, = struct.unpack_from("<I", blob, at + 20)
        name_len, extra_len, comment_len = struct.unpack_from("<HHH", blob, at + 28)
        local, = struct.unpack_from("<I", blob, at + 42)
        name = blob[at + 46:at + 46 + name_len].decode()
        at += 46 + name_len + extra_len + comment_len
        if name.endswith("/") or name.startswith("/") or ".." in name.split("/"):
            continue
        local_name, local_extra = struct.unpack_from("<HH", blob, local + 26)
        start = local + 30 + local_name + local_extra
        data = blob[start:start + csize]
        if method == 8:
            data = zlib.decompress(data, -15)
        path = os.path.join(target, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
        count += 1
    return count


entries = [unpack_omni(os.path.join(app, jar), os.path.join(tree, jar + ".d")) for jar in ("omni.ja", "browser/omni.ja")]
say(min(entries) > 1000, "resources unpacked: %d and %d files of omni.ja and browser/omni.ja" % tuple(entries))


def files_under(root):
    for folder, _, files in os.walk(root):
        for n in files:
            path = os.path.join(folder, n)
            if not os.path.islink(path):
                yield path


def digest(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


official = {}
for channel in ("official", "aurora", "nightly", "unofficial"):
    for path in files_under(os.path.join(src, "browser", "branding", channel)):
        if re.search(r"\.(png|svg|ico|webp|gif|jpg|bmp|icns)$", path):
            official[digest(path)] = os.path.relpath(path, src)
everything = list(files_under(app)) + list(files_under(tree))
say(None, "%d files in the package and inside its omni.ja" % len(everything))
logos = [(os.path.relpath(p, work), official[digest(p)]) for p in everything if digest(p) in official]
say(not logos and len(official) > 20, "Mozilla branding artwork (%d files of official/aurora/nightly/unofficial) found "
    "in the package: %d %s" % (len(official), len(logos), logos[:10]))

brand_bad, counts, lines = [], collections.Counter(), []
for path in files_under(tree):
    rel = os.path.relpath(path, tree)
    if not rel.endswith((".ftl", ".properties")):
        continue
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.startswith("#"):
                continue
            value = re.sub(r"^-?[\w.-]+\s*=", "", line)
            for word in ("Firefox", "Mozilla"):
                if re.search(r"\b%s\b" % word, value):
                    brand_file = "/branding/" in rel and os.path.basename(rel).startswith("brand.")
                    if brand_file and not line.startswith("trademarkInfo"):
                        brand_bad.append((rel, line.strip()))
                    counts[word, os.path.basename(rel)] += 1
                    lines.append("%s\t%s" % (rel, line.strip()))
with open(os.path.join(report, "marks.txt"), "w", encoding="utf-8") as f:
    f.write("\n".join(sorted(lines)) + "\n")
say(not brand_bad, "Firefox/Mozilla in our branding locale files (besides the disclaimer): %d %s" % (len(brand_bad), brand_bad[:5]))
for word in ("Firefox", "Mozilla"):
    per = {n: c for (w, n), c in counts.items() if w == word}
    say(None, "lines of translated text with %r: %d, in %s" % (word, sum(per.values()),
                                                               dict(collections.Counter(per).most_common(14))))
for name in ("libxul.so", "osyr-browser", "application.ini", "platform.ini"):
    with open(os.path.join(app, name), "rb") as f:
        data = f.read()
    say(None, "strings in %s: Firefox %d, Mozilla %d" % (name, data.count(b"Firefox"), data.count(b"Mozilla")))
with open(os.path.join(app, "application.ini")) as f:
    say(None, "application.ini: " + " | ".join(l.strip() for l in f if l.strip() and not l.startswith(";")))

# 7. what the build configured
with open(os.path.join(obj, "config.status.json")) as f:
    config = json.load(f)
config = config.get("substs", config)
wasm = sorted(k for k in config if k.startswith("MOZ_WASM_SANDBOXING_"))
say(bool(config.get("MOZ_USING_WASM_SANDBOXING")), "WASM sandbox on: %s" % wasm)
say(bool(config.get("MOZ_SANDBOX")), "process sandbox on")

shutil.rmtree(work, ignore_errors=True)
print("\n%d failed check(s)" % len(failed))
for f in failed:
    print("  " + f)
sys.exit(1 if failed else 0)
