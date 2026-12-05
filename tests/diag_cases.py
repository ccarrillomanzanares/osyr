#!/usr/bin/env python3
"""OSYR — what osyr-diag puts in the report, shows, asks and deletes (no root, no real receiver)

Usage: tests/diag_cases.py     prints the cases that fail; exit code 1 if any.
Two parts:
  - the logs: osyr-diag names the logs of ~/.local/state/osyr it sends and the ones it never
    sends. This test fails when the tree can write a log (a name in the code) that is in
    neither list, when shell.log could be sent, or when a pattern is used again;
  - the run: osyr-diag runs in a fake home with only a few basic programs on the PATH (none of
    the system's own: the commands it collects just fail), with its own temporary folder, against
    scripts/diag-server.py on a local port. A canary text in the logs that must not leave must never
    reach the bundle or the receiver; with no terminal and no --yes nothing is uploaded; with a terminal,
    n uploads nothing and y uploads; the bundle is gone afterwards, and kept only where it is on purpose.
"""
import base64
import hashlib
import http.client
import importlib.util
import io
import threading
from http.server import ThreadingHTTPServer
import os
import pty
import re
import select
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
DIAG = os.path.join(OVERLAY, "usr", "bin", "osyr-diag")
SERVER = os.path.join(ROOT, "scripts", "diag-server.py")
TMP = tempfile.mkdtemp(prefix="osyr-diag-test-")
HOME = os.path.join(TMP, "home")
BUNDLES = os.path.join(TMP, "tmp")          # where the script puts its work and the bundle
RECEIVED = os.path.join(TMP, "received")
STATE = os.path.join(HOME, ".local", "state", "osyr")
TOKEN = "t" * 32
CANARY = "CANARY-PRIVATE-9f3a"
# Programs the collection needs on its PATH; the system's own tools are left out on purpose
BASIC = "sh hostname date mktemp mkdir timeout cp rm ls head find sort stat tar gzip du cut grep sed wc cat tail env uname curl"
bad = []


def check(name, ok, detail=""):
    if not ok:
        bad.append(name)
        print(f"FAIL {name}: {detail}", file=sys.__stdout__)


# --- the lists in the code --------------------------------------------------------------------

def lists():
    src = open(DIAG).read()
    out = {}
    for var in ("SENT_LOGS", "NEVER_SENT_LOGS"):
        m = re.search(rf'^{var}="([^"]*)"', src, re.M)
        out[var] = m.group(1).split() if m else None
    return src, out["SENT_LOGS"], out["NEVER_SENT_LOGS"]


def log_names_in_tree():
    """Every name ending in .log that a file of the image writes or reads, with where it is."""
    found = {}
    for base, _, files in os.walk(OVERLAY):
        for f in files:
            path = os.path.join(base, f)
            if os.path.islink(path) or path == DIAG:
                continue
            try:
                text = open(path, encoding="utf-8").read()
            except (OSError, UnicodeDecodeError):
                continue
            for m in re.finditer(r"(?<![\w.-])([\w-]+\.log)\b", text):
                found.setdefault(m.group(1), os.path.relpath(path, OVERLAY))
    return found


def logs_cases():
    src, sent, never = lists()
    check("lists-exist", sent and never, "SENT_LOGS and NEVER_SENT_LOGS must be in osyr-diag")
    if not (sent and never):
        return
    code = "\n".join(ln for ln in src.splitlines() if not ln.lstrip().startswith("#"))
    check("no-log-pattern", not re.search(r"\*\.log", code), "osyr-diag copies logs by a pattern")
    check("lists-disjoint", not set(sent) & set(never), sorted(set(sent) & set(never)))
    check("shell-log-never-sent", {"shell.log", "shell.log.old"} <= set(never) and
          not {"shell.log", "shell.log.old"} & set(sent), "shell.log must be in the never-sent list only")
    decided = {n[:-4] if n.endswith(".old") else n for n in sent + never}
    for name, where in sorted(log_names_in_tree().items()):
        check(f"log-decided {name}", name in decided,
              f"{where} names {name}: put it in SENT_LOGS or NEVER_SENT_LOGS of osyr-diag "
              f"(and a name with .old as well, if the log rotates)")
    # A name built in code ('.log' on its own) cannot be seen above: it needs a look by a person
    known = {"usr/lib/osyr/osyr/files.py"}   # the list of text file extensions
    for base, _, files in os.walk(OVERLAY):
        for f in files:
            path = os.path.join(base, f)
            rel = os.path.relpath(path, OVERLAY)
            if os.path.islink(path) or path == DIAG or rel in known:
                continue
            try:
                text = open(path, encoding="utf-8").read()
            except (OSError, UnicodeDecodeError):
                continue
            check(f"log-name-built-in-code {rel}", not re.search(r"""["'}]\.log["']""", text),
                  "a log name built from pieces: list it in osyr-diag and add this file to `known` here")


# --- running it -------------------------------------------------------------------------------

def make_world():
    for d in (HOME, BUNDLES, RECEIVED, STATE, os.path.join(TMP, "bin")):
        os.makedirs(d, exist_ok=True)
    for t in BASIC.split():
        p = shutil.which(t)
        if p:
            os.symlink(p, os.path.join(TMP, "bin", t))
    src, sent, never = lists()
    for n in (sent or []) + (never or []) + ["unknown.log", "unknown.log.old"]:
        with open(os.path.join(STATE, n), "w") as f:
            f.write(f"{n}\n" + (CANARY if n not in (sent or []) else "fine") + "\n")
    with open(os.path.join(STATE, "notes.txt"), "w") as f:
        f.write(CANARY + "\n")
    with open(os.path.join(TMP, "token"), "w") as f:
        f.write(TOKEN + "\n")


def conf(name, url, token_file=None):
    path = os.path.join(TMP, name)
    with open(path, "w") as f:
        f.write(f'URL="{url}"\nTOKEN_FILE="{token_file or os.path.join(TMP, "token")}"\n')
    return path


def env_for(conf_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("XDG_", "OSYR_"))}
    env.update(HOME=HOME, PATH=os.path.join(TMP, "bin"), TMPDIR=BUNDLES, OSYR_DIAG_CONF=conf_path,
               LC_ALL="C", TERM="xterm")
    return env


class Receiver:
    def __init__(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        shutil.rmtree(RECEIVED, ignore_errors=True)
        self.proc = subprocess.Popen([sys.executable, "-B", SERVER, "--port", str(self.port), "--dir", RECEIVED,
                                      "--token-file", os.path.join(TMP, "token")],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        end = time.time() + 15
        while time.time() < end:
            try:
                socket.create_connection(("127.0.0.1", self.port), timeout=0.5).close()
                return
            except OSError:
                time.sleep(0.1)
        raise RuntimeError("the receiver did not start")

    def url(self):
        return f"http://127.0.0.1:{self.port}/osyr-diag/upload"

    def uploads(self):
        return sorted(f for f in os.listdir(RECEIVED) if f.endswith(".tar.gz")) if os.path.isdir(RECEIVED) else []

    def stop(self):
        self.proc.terminate()
        self.proc.wait()


def leftovers():
    return sorted(f for f in os.listdir(BUNDLES))


def clean_bundles():
    for f in os.listdir(BUNDLES):
        p = os.path.join(BUNDLES, f)
        shutil.rmtree(p) if os.path.isdir(p) else os.unlink(p)


def run(args, conf_path, stdin=subprocess.DEVNULL):
    p = subprocess.run(["/bin/sh", DIAG, "--quick", "--no-screenshots", "--no-chats", *args], env=env_for(conf_path),
                       stdin=stdin, capture_output=True, text=True, timeout=120)
    return p.returncode, p.stdout + p.stderr


def run_on_terminal(args, conf_path, answer):
    """osyr-diag on a pseudo-terminal; types the answer when it asks. Returns (exit code, output)."""
    pid, fd = pty.fork()
    if pid == 0:
        os.execve("/bin/sh", ["/bin/sh", DIAG, "--quick", "--no-screenshots", "--no-chats", *args], env_for(conf_path))
    out, sent, end = b"", False, time.time() + 60
    while time.time() < end:
        if select.select([fd], [], [], 0.2)[0]:
            try:
                data = os.read(fd, 4096)
            except OSError:
                break
            if not data:
                break
            out += data
        if not sent and b"[y/N] " in out:
            time.sleep(0.2)
            os.write(fd, answer.encode() + b"\r")
            sent = True
    _, status = os.waitpid(pid, 0)
    return os.waitstatus_to_exitcode(status), out.decode(errors="replace")


def members(path):
    with tarfile.open(path) as t:
        return [m.name.split("/", 1)[1] for m in t.getmembers() if m.isfile()]


def whole_text(path):
    out = b""
    with tarfile.open(path) as t:
        for m in t.getmembers():
            if m.isfile():
                out += t.extractfile(m).read()
    return out


def run_cases():
    src, sent, never = lists()
    if not (sent and never):
        return
    make_world()
    sent_names = set(sent)

    # --- the bundle: only the closed list, nothing of the others, nothing private --------------
    clean_bundles()
    rc, out = run(["--local", "--message", "it breaks"], conf("none.conf", ""))
    tars = [f for f in leftovers() if f.endswith(".tar.gz")]
    check("local-keeps-the-bundle", rc == 0 and len(tars) == 1, f"{rc} {leftovers()} {out[-200:]}")
    if tars:
        path = os.path.join(BUNDLES, tars[0])
        names = members(path)
        check("local-sent-logs-present", sent_names <= set(names), sorted(sent_names - set(names)))
        check("local-no-shell-log", not any(n.startswith("shell.log") for n in names), names)
        check("local-no-unlisted-file", not any(n in ("unknown.log", "unknown.log.old", "notes.txt") for n in names), names)
        check("local-no-canary", CANARY.encode() not in whole_text(path), "private text reached the bundle")
        check("local-description-in", "description.txt" in names, names)
        check("local-private-mode", (os.stat(path).st_mode & 0o077) == 0, oct(os.stat(path).st_mode))
        check("local-says-where", path in out, out[-200:])
    clean_bundles()

    # --- upload with no terminal -------------------------------------------------------------
    rx = Receiver()
    try:
        rc, out = run([], conf("up.conf", rx.url()))
        check("no-terminal-no-yes-not-uploaded", rc != 0 and not rx.uploads() and "--yes" in out, f"{rc} {rx.uploads()} {out[-300:]}")
        check("no-terminal-no-yes-deleted", leftovers() == [], leftovers())
        check("no-terminal-shows-list", "chat.log" in out and "KB" in out, out[-300:])
        rc, out = run(["--yes"], conf("up.conf", rx.url()))
        got = rx.uploads()
        check("yes-uploads", rc == 0 and len(got) == 1, f"{rc} {got} {out[-300:]}")
        check("yes-deleted", leftovers() == [], leftovers())
        check("yes-listed-files", "chat.log" in out and "shell.log" not in out, out[-400:])
        if got:
            body = whole_text(os.path.join(RECEIVED, got[0]))
            names = members(os.path.join(RECEIVED, got[0]))
            check("yes-received-no-shell-log", not any(n.startswith("shell.log") for n in names) and
                  CANARY.encode() not in body, names)
    finally:
        rx.stop()
    clean_bundles()

    # --- upload with a terminal: n and y -----------------------------------------------------
    rx = Receiver()
    try:
        rc, out = run_on_terminal([], conf("up.conf", rx.url()), "n")
        check("terminal-n-not-uploaded", rc == 0 and not rx.uploads() and "chat.log" in out, f"{rc} {rx.uploads()} {out[-300:]}")
        check("terminal-n-deleted", leftovers() == [], leftovers())
        rc, out = run_on_terminal([], conf("up.conf", rx.url()), "")   # Enter alone is no
        check("terminal-enter-not-uploaded", rc == 0 and not rx.uploads(), f"{rc} {rx.uploads()}")
        rc, out = run_on_terminal([], conf("up.conf", rx.url()), "y")
        check("terminal-y-uploaded", rc == 0 and len(rx.uploads()) == 1, f"{rc} {rx.uploads()} {out[-300:]}")
        check("terminal-y-deleted", leftovers() == [], leftovers())
    finally:
        rx.stop()
    clean_bundles()

    # --- when the bundle stays: the upload fails, or none is configured (copy by hand) ---------
    rx = Receiver()
    try:
        wrong = os.path.join(TMP, "wrong-token")
        with open(wrong, "w") as f:
            f.write("w" * 32 + "\n")
        rc, out = run(["--yes"], conf("bad.conf", rx.url(), wrong))
        kept = [f for f in leftovers() if f.endswith(".tar.gz")]
        check("failed-upload-keeps-bundle", rc == 1 and len(kept) == 1 and not rx.uploads() and "by hand" in out,
              f"{rc} {leftovers()} {out[-300:]}")
    finally:
        rx.stop()
    clean_bundles()
    rc, out = run(["--yes"], conf("none.conf", ""))
    check("no-upload-configured-keeps-bundle", rc == 1 and len([f for f in leftovers() if f.endswith(".tar.gz")]) == 1
          and "by hand" in out, f"{rc} {leftovers()} {out[-300:]}")
    clean_bundles()

    # --- the options keep their meaning -------------------------------------------------------
    rc, out = run(["--bogus"], conf("none.conf", ""))
    check("unknown-option", rc == 2 and "usage:" in out, f"{rc} {out[-200:]}")
    check("nothing-left-at-the-end", leftovers() == [], leftovers())


# --- the receiver's own functions (scripts/diag-server.py loaded as a module, nothing listening) ----------

def load_receiver():
    spec = importlib.util.spec_from_file_location("diag_server_under_test", SERVER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def receiver_cases():
    r = load_receiver()

    # pairing: the limit counts a visitor, not a text
    r.hits.clear()
    refused = [r.limited(f"2001:db8:1:2:{i:x}::1", "guess") for i in range(100)]
    check("limit-ipv6-64-is-one", refused.count(False) == r.LIMITS["guess"][0] and refused[-1],
          f"{refused.count(False)} allowed")
    check("limit-other-64-is-another", not r.limited("2001:db8:1:3::1", "guess"))
    check("limit-v4-mapped-is-v4", r.bucket("::ffff:192.0.2.7") == "192.0.2.7" == r.bucket("192.0.2.7"))
    r.hits.clear()
    for _ in range(500):
        r.limited("192.0.2.9", "guess")
    check("limit-refused-not-stored", len(r.hits[("192.0.2.9", "guess")]) == r.LIMITS["guess"][0],
          len(r.hits[("192.0.2.9", "guess")]))

    # pairing: wrong codes from everybody together have a ceiling
    r.wrong_times.clear()
    check("wrong-codes-open", not r.wrong_codes_blocked())
    for _ in range(r.WRONG_MAX * 2):
        r.note_wrong_code()
    check("wrong-codes-ceiling", r.wrong_codes_blocked() and len(r.wrong_times) == r.WRONG_MAX, len(r.wrong_times))
    r.wrong_times[:] = [-1000.0] * r.WRONG_MAX
    check("wrong-codes-reopen", not r.wrong_codes_blocked())

    # pairing: the code is 8 characters, shown 4-4
    check("code-length", r.CODE_LEN == 8 and r.show_code("ABCDEFGH") == "ABCD-EFGH" and r.clean_code("abcd-efgh") == "ABCDEFGH")


def upload(port, body=b"x" * 100, forwarded=None, token=TOKEN):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    h = {"Authorization": "Bearer " + token, "X-OSYR-Host": "cases"}
    if forwarded:
        h["X-Forwarded-For"] = forwarded
    c.request("POST", "/osyr-diag/upload", body=body, headers=h)
    resp = c.getresponse()
    out = resp.status, resp.read().decode().strip()
    c.close()
    return out


def store_cases():
    """The store: one real address per upload, a ceiling that counts uploads in flight, old reports expire."""
    r = load_receiver()
    d = os.path.join(TMP, "store")
    os.makedirs(d)
    r.args = type("A", (), {"dir": d})()
    r.token = TOKEN.encode()
    r.MIN_INTERVAL = 0
    srv = ThreadingHTTPServer(("127.0.0.1", 0), r.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    log = io.StringIO()
    keep, sys.stdout = sys.stdout, log   # what the receiver prints is its journal
    try:
        st, name = upload(port, forwarded="203.0.113.50, 198.51.100.7")
        check("upload-saved", st == 200 and os.path.isfile(os.path.join(d, name)), (st, name))
        check("client-address-is-the-last-one", ("198.51.100.7", "upload") in r.hits and ("203.0.113.50", "upload") not in r.hits,
              list(r.hits))
        check("journal-has-no-address", "received" in log.getvalue() and "198.51.100" not in log.getvalue()
              and "203.0.113" not in log.getvalue() and "127.0.0.1" not in log.getvalue(), log.getvalue())

        # the pairing page: a policy of its own, by hash, with nothing inline allowed through
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        c.request("GET", "/osyr-diag/pair")
        resp = c.getresponse()
        page = resp.read().decode()
        csp = resp.getheader("Content-Security-Policy") or ""
        c.close()
        hashes = re.findall(r"'sha256-([^']+)'", csp)
        want = [base64.b64encode(hashlib.sha256(m.encode()).digest()).decode()
                for m in re.findall(r"<(?:script|style)>(.*?)</(?:script|style)>", page, re.S)]
        check("pair-policy-by-hash", "unsafe-inline" not in csp and sorted(hashes) == sorted(want) and len(want) == 2, csp)
        check("pair-policy-closed", "default-src 'none'" in csp and "connect-src 'self'" in csp
              and "base-uri 'none'" in csp and "frame-ancestors 'none'" in csp, csp)
        check("pair-page-nothing-inline", not re.search(r"\sstyle=|\son[a-z]+=", page), "style attribute or event handler")
        check("pair-headers", resp.getheader("X-Content-Type-Options") == "nosniff"
              and resp.getheader("Referrer-Policy") == "no-referrer", dict(resp.getheaders()))

        # a forwarded value that is not an address is not used
        r.hits.clear()
        upload(port, forwarded="not-an-address")
        check("forwarded-not-an-address", list(r.hits) == [("127.0.0.1", "upload")], list(r.hits))

        # a limit per real address, and an IPv6 /64 is one address
        r.hits.clear()
        r.LIMITS["upload"] = (3, 86400)
        codes = [upload(port, forwarded=f"2001:db8:5:5:{i}::1")[0] for i in range(5)]
        check("upload-limit-per-address", codes == [200, 200, 200, 429, 429], codes)
        check("upload-limit-other-address", upload(port, forwarded="198.51.100.9")[0] == 200)
        r.LIMITS["upload"] = (10_000, 86400)

        # the ceiling counts what is being read now, not only what is on disk
        r.MAX_TOTAL = 1000
        r.inflight = 950
        check("ceiling-counts-in-flight", upload(port, body=b"x" * 100, forwarded="192.0.2.1")[0] == 507)
        r.inflight = 0
        check("ceiling-lets-room-through", upload(port, body=b"x" * 10, forwarded="192.0.2.2")[0] == 200)
        check("in-flight-released", r.inflight == 0, r.inflight)
        r.MAX_TOTAL = 2 * 1024 ** 3
    finally:
        sys.stdout = keep
        srv.shutdown()

    # old reports expire; a fresh one and files that are not reports stay
    d2 = os.path.join(TMP, "expire")
    os.makedirs(d2)
    now = time.time()
    names = {"20260101-000000-old-abcdef.tar.gz": 40, "20261205-000000-new-abcdef.tar.gz": 1,
             "20261120-000000-edge-abcdef.tar.gz": 29, "notes.tar.gz": 400, ".20260101-000000-x-abcdef.tar.gz.part": 400}
    for n, age in names.items():
        f = os.path.join(d2, n)
        open(f, "w").close()
        os.utime(f, (now - age * 86400, now - age * 86400))
    os.symlink("/nonexistent", os.path.join(d2, "20260101-000000-link-abcdef.tar.gz"))
    check("expire-count", r.expire_reports(d2, 30, now) == 1)
    left = set(os.listdir(d2))
    check("expire-removes-old", "20260101-000000-old-abcdef.tar.gz" not in left, left)
    check("expire-keeps-fresh", {"20261205-000000-new-abcdef.tar.gz", "20261120-000000-edge-abcdef.tar.gz"} <= left, left)
    check("expire-keeps-others", {"notes.tar.gz", ".20260101-000000-x-abcdef.tar.gz.part"} <= left, left)
    check("expire-zero-keeps-all", r.expire_reports(d2, 0, now + 10**9) == 0)


def main():
    logs_cases()
    receiver_cases()
    store_cases()
    try:
        run_cases()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    print(f"diag cases: {'%d failed' % len(bad) if bad else 'all passed'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
