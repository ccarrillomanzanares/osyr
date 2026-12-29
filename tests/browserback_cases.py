#!/usr/bin/env python3
"""OSYR — "back" and "forward" with nothing to go to, in the real OSYR Browser (Firefox ESR's tabs.goBack and
tabs.goForward answer nothing and never reject, so the extension asks the page first: firefox/src/rules.js noHistory).

Usage: OSYR_TEST_BROWSER=<unpacked osyr-browser folder or its .tar.xz> tests/browserback_cases.py
       prints the cases that fail; exit code 1 if any. Without the variable nothing is run and it says so.

The browser runs headless on a copy, with a profile and a HOME made here and local servers only. The extension is the
tree's, packed with pack.py where the image installs it; a stand-in native host (also made here) connects it to this
test, which speaks to the extension's background as the browser's link does.
"""
import http.server
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXT = os.path.join(ROOT, "package", "falken-browser-ext")
ID = "falken-browser@osyr.org"
NAME = "org.osyr.falken_browser"
QUICK = 4.0   # seconds a "nothing there" answer may take here (the app's waits it replaces are 20 s and more)

# The native host: what the browser says goes to the test as lines, what the test writes goes to the browser
HOST = r"""#!/usr/bin/python3 -I
import os, socket, struct, sys, threading
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.connect(%r)
def to_browser():
    for line in s.makefile("rb"):
        data = line.rstrip(b"\n")
        sys.stdout.buffer.write(struct.pack("=I", len(data)) + data)
        sys.stdout.buffer.flush()
    os._exit(0)
threading.Thread(target=to_browser, daemon=True).start()
while True:
    head = sys.stdin.buffer.read(4)
    if len(head) < 4:
        break
    s.sendall(sys.stdin.buffer.read(struct.unpack("=I", head)[0]) + b"\n")
"""

bad = []
TOTAL = 0


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        bad.append(name)
        print(f"FAIL {name}: {str(detail)[:600]}")


class Pages(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = f"<!doctype html><title>{self.path}</title><p id=a>Page {self.path}</p>".encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def site():
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Pages)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{s.server_address[1]}"


class Link:
    """The test's side of the extension: requests with ids, their replies."""

    def __init__(self, conn):
        self.conn, self.n, self.got = conn, 0, {}
        self.came = threading.Condition()
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        for line in self.conn.makefile("rb"):
            msg = json.loads(line)
            if "id" in msg:
                with self.came:
                    self.got[msg["id"]] = msg
                    self.came.notify_all()

    def ask(self, msg, wait=20):
        self.n += 1
        n = self.n
        self.conn.sendall(json.dumps(dict(msg, id=n)).encode() + b"\n")
        with self.came:
            self.came.wait_for(lambda: n in self.got, wait)
            reply = self.got.pop(n, {"error": "NO_REPLY"})
        return reply.get("answer") or reply

    def tab(self, tab):
        for t in self.ask({"tabs": "list"}).get("tabs", []):
            if t["tab"] == tab:
                return t
        return {}

    def shows(self, tab, url, wait=30):
        end = time.monotonic() + wait
        while time.monotonic() < end:
            if self.tab(tab).get("url") == url:
                time.sleep(1.0)   # (the document and its history are in place)
                return True
            time.sleep(0.2)
        return False

    def move(self, tab, op):
        started = time.monotonic()
        a = self.ask({"tabs": op, "tab": tab})
        return ("moved" if a.get("ok") is True else a.get("code") or a.get("error")), time.monotonic() - started

    def grant(self, tab, origin):
        return self.ask({"grant": {"tab": tab, "origin": origin, "fill": False}})


def browser_copy(source, tmp):
    into = os.path.join(tmp, "real")
    os.makedirs(into)
    if os.path.isdir(source):
        shutil.copytree(source, os.path.join(into, "osyr-browser"), symlinks=True)
    else:
        with tarfile.open(source) as t:
            t.extractall(into, filter="data")
    return os.path.join(into, "osyr-browser")


def cases(link, a, b):
    end = time.monotonic() + 30
    tabs = []
    while time.monotonic() < end and not tabs:
        tabs = [t for t in link.ask({"tabs": "list"}).get("tabs", []) if t["url"] == f"{a}/one"]
        time.sleep(0.3)
    if not tabs:
        return check("real browser: the first page is open", False, link.ask({"tabs": "list"}))
    tab = tabs[0]["tab"]
    time.sleep(1.0)

    def nothing(what, op, url):
        said, took = link.move(tab, op)
        time.sleep(0.5)
        check(f"real browser: {what}: NO_HISTORY at once, the page stays", said == "NO_HISTORY" and took < QUICK
              and link.tab(tab).get("url") == url, (said, round(took, 2), link.tab(tab).get("url")))

    def moves(what, op, url):
        said, _ = link.move(tab, op)
        check(f"real browser: {what}: it goes", said == "moved" and link.shows(tab, url), (said, link.tab(tab)))

    def granted(origin):
        a_ = link.grant(tab, origin)
        check(f"real browser: granted, the reader has linked when the grant answers ({origin})",
              a_.get("ok") is True and len(a_.get("docs") or []) >= 1, a_)

    def go(url):
        link.ask({"tabs": "go", "tab": tab, "url": url})
        check(f"real browser: go to {url}", link.shows(tab, url), link.tab(tab))

    granted(a)
    nothing("back in a new tab", "back", f"{a}/one")
    nothing("forward in a new tab", "forward", f"{a}/one")
    go(f"{a}/two")
    nothing("forward on the newest page", "forward", f"{a}/two")
    moves("back, same site", "back", f"{a}/one")
    nothing("back on the first page, after going back", "back", f"{a}/one")
    moves("forward, same site", "forward", f"{a}/two")
    nothing("forward again on the newest page", "forward", f"{a}/two")
    go(f"{a}/two#part")
    moves("back within one document", "back", f"{a}/two")
    moves("forward within one document", "forward", f"{a}/two#part")
    # Another origin in the history: never said to be empty while there is somewhere to go
    go(f"{b}/other")
    granted(b)
    moves("back to another origin", "back", f"{a}/two#part")
    granted(a)
    moves("back again", "back", f"{a}/two")
    moves("back to the start", "back", f"{a}/one")
    moves("forward from the start of a mixed history", "forward", f"{a}/two")
    moves("forward once more", "forward", f"{a}/two#part")
    moves("forward to another origin", "forward", f"{b}/other")
    # The known limit (rules.js noHistory): at an end of a history with another origin in it, no page can tell, so the
    # browser is asked and answers nothing: "it goes", and the page stays
    granted(b)
    said, _ = link.move(tab, "forward")
    time.sleep(1.0)
    check("real browser: forward at the end of a mixed history cannot be told (known limit), the page stays",
          said == "moved" and link.tab(tab).get("url") == f"{b}/other", (said, link.tab(tab)))


def main():
    source = os.environ.get("OSYR_TEST_BROWSER")
    if not source:
        print("NOTE nothing run: set OSYR_TEST_BROWSER (the unpacked OSYR Browser or its tarball)")
        return 0
    tmp = os.path.realpath(tempfile.mkdtemp(prefix="osyr-back-"))
    folder = browser_copy(source, tmp)
    home, run, profile = (os.path.join(tmp, n) for n in ("home", "run", "profile"))
    hosts = os.path.join(home, ".mozilla", "native-messaging-hosts")
    for d in (hosts, run, profile, os.path.join(folder, "browser", "extensions")):
        os.makedirs(d, mode=0o700, exist_ok=True)
    subprocess.run([sys.executable, "-I", "-B", os.path.join(EXT, "firefox", "pack.py"),
                    os.path.join(EXT, "firefox", "src"), os.path.join(EXT, "src", "reader.js"),
                    os.path.join(folder, "browser", "extensions", ID + ".xpi")], check=True)
    sock_path = os.path.join(run, "host.sock")
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(sock_path)
    listener.listen(1)
    listener.settimeout(60)
    host = os.path.join(tmp, "fake-host")
    with open(host, "w") as fh:
        fh.write(HOST % sock_path)
    os.chmod(host, 0o755)
    with open(os.path.join(hosts, NAME + ".json"), "w") as fh:
        json.dump({"name": NAME, "description": "test", "path": host, "type": "stdio", "allowed_extensions": [ID]}, fh)
    prefs = {"network.proxy.type": 1, "network.proxy.http": "127.0.0.1", "network.proxy.http_port": 9,
             "network.proxy.ssl": "127.0.0.1", "network.proxy.ssl_port": 9,
             "network.proxy.no_proxies_on": "localhost, 127.0.0.1", "browser.shell.checkDefaultBrowser": False,
             "datareporting.policy.dataSubmissionEnabled": False, "extensions.enabledScopes": 5,
             "extensions.autoDisableScopes": 0}
    with open(os.path.join(profile, "user.js"), "w") as fh:
        fh.writelines(f"user_pref({json.dumps(k)}, {json.dumps(v)});\n" for k, v in prefs.items())
    a, b = site(), site()
    env = {"HOME": home, "XDG_RUNTIME_DIR": run, "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "MOZ_HEADLESS": "1"}
    with open(os.path.join(tmp, "browser.out"), "wb") as out:
        p = subprocess.Popen([os.path.join(folder, "osyr-browser"), "--no-remote", "--profile", profile, f"{a}/one"],
                             env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                             start_new_session=True)
        try:
            try:
                conn, _ = listener.accept()
            except OSError:
                with open(os.path.join(tmp, "browser.out"), errors="replace") as fh:
                    check("real browser: the extension connects its host", False, fh.read()[-600:])
            else:
                cases(Link(conn), a, b)
        finally:
            try:
                os.killpg(p.pid, signal.SIGTERM)    # (the group started just above, and no other)
                p.wait(20)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except OSError:
                    pass
                p.wait()
    print(f"{TOTAL - len(bad)}/{TOTAL} passed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
