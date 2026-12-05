#!/usr/bin/env python3
"""OSYR — the browser's driver (web.py): OSYR talks only to the one it started, and stops it
when the browser is closed.

Usage: tests/web_cases.py     prints the cases that fail; exit code 1 if any.
The driver here is a stand-in that only listens on the port (the real one, and a real page,
are in tests/vm-checks.sh [browser]).
"""
import os
import socket
import subprocess
import sys
import tempfile
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="osyr-web-")
with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    PORT = s.getsockname()[1]
FAKE = os.path.join(TMP, "FakeWebDriver")
with open(FAKE, "w") as fh:
    fh.write(f"""#!{sys.executable}
import socket, time
s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("127.0.0.1", {PORT})); s.listen(5)
time.sleep(600)
""")
os.chmod(FAKE, 0o755)
os.environ.update(OSYR_WEBDRIVER_PORT=str(PORT), OSYR_WEBDRIVER=FAKE, XDG_RUNTIME_DIR=TMP, WAYLAND_DISPLAY="wayland-test")
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr import web  # noqa: E402

failed, total = [], [0]


def check(name, ok, detail=""):
    total[0] += 1
    if not ok:
        failed.append(name)
        print(f"FAIL {name}: {str(detail)[:300]}")


def main():
    # Someone else listens on the port: OSYR does not take it for its driver
    other = socket.socket()
    other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    other.bind(("127.0.0.1", PORT))
    other.listen(1)
    try:
        web.start_driver()
        check("foreign-listener-refused", False, "no error")
    except web.WebError as e:
        check("foreign-listener-refused", e.args[0] == "WEB_PORT_TAKEN", e.args)
    other.close()

    # The driver OSYR starts is remembered, and is the only one it talks to
    web.start_driver()
    pid = web.load_state().get("driver")
    check("driver-started-and-remembered", web.driver_up() and pid and web.our_driver() == pid, web.load_state())
    web.start_driver()
    check("driver-not-started-twice", web.load_state().get("driver") == pid)

    # A process number that is not the driver's (reused, or written by someone) is not believed
    web.save_state(dict(web.load_state(), driver=os.getpid()))
    check("another-process-is-not-the-driver", web.our_driver() is None)
    web.save_state(dict(web.load_state(), driver=pid))

    # Closing the browser stops the driver: none is left waiting with no browser
    r = web.close(types.SimpleNamespace())
    time.sleep(0.3)
    check("close-stops-the-driver", r.ok and not web.driver_up() and not web.running(pid)
          and web.load_state() == {}, (r.code, web.load_state()))

    # A window closed by hand: the next command that needs it stops the driver and says it is not open
    web.start_driver()
    pid = web.load_state().get("driver")
    try:
        web.session(create=False)
        check("no-window-stops-the-driver", False, "no error")
    except web.WebError as e:
        time.sleep(0.3)
        check("no-window-stops-the-driver", e.args[0] == "WEB_NOT_OPEN" and not web.driver_up(), e.args)
    subprocess.run(["pkill", "-f", FAKE], capture_output=True)
    print(f"{total[0] - len(failed)}/{total[0]} cases pass")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
