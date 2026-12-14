#!/usr/bin/env python3
"""OSYR — osyr share (osyr/share.py, osyr/lan.py, /usr/lib/osyr/osyr-share-port).

Usage: tests/share_cases.py     prints the cases that fail; exit code 1 if any.
The server runs on 127.0.0.1 (OSYR_SHARE_LAN), the firewall helper is a fake one that records what
it was asked, and the QR window's programs (foot, qrencode) are fakes that record their arguments:
nothing here needs root, a network or a screen.
"""
import http.client
import io
import json
import os
import socket
import stat
import subprocess
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
import threading
import types
import time
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
LIB = os.path.join(OVERLAY, "usr", "lib", "osyr")
TMP = os.path.realpath(tempfile.mkdtemp(prefix="osyr-share-"))
HOME = os.path.join(TMP, "home")
BIN = os.path.join(TMP, "bin")
RUN = os.path.join(TMP, "run")
FW_LOG = os.path.join(TMP, "fw.log")
FOOT_LOG = os.path.join(TMP, "foot.log")
for d in (HOME, BIN, RUN):
    os.makedirs(d, mode=0o700)
os.environ.update(HOME=HOME, XDG_RUNTIME_DIR=RUN, XDG_STATE_HOME=os.path.join(HOME, ".local", "state"),
                  OSYR_SHARE_LAN="127.0.0.1/8", OSYR_SHARE_PORT_CMD=os.path.join(BIN, "fakefw"),
                  PATH=BIN + os.pathsep + os.environ.get("PATH", ""))
os.environ.pop("WAYLAND_DISPLAY", None)
sys.path.insert(0, LIB)
from osyr import lan, share  # noqa: E402

FAILED = []
TOTAL = 0


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


def script(name, body):
    p = os.path.join(BIN, name)
    with open(p, "w") as f:
        f.write("#!/bin/sh\n" + body)
    os.chmod(p, 0o755)


script("fakefw", f'echo "$@" >> {FW_LOG}\necho \'{{"ok": true, "network": "127.0.0.0/8"}}\'\n')
# (the window: what foot was given, the address among it; it stays up until it is ended, as foot --hold)
script("foot", f'for a in "$@"; do printf "%s\\n" "$a"; done >> {FOOT_LOG}\nexec sleep 300\n')
script("qrencode", "exit 0\n")


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    return path


def fw_lines():
    try:
        return open(FW_LOG).read().split("\n")
    except OSError:
        return []


# --- lan.pick: which address, and which networks are refused ----------------------------------------

def iface(name, *addrs, up=True):
    return {"ifname": name, "flags": ["UP"] if up else [],
            "addr_info": [{"family": "inet", "local": a.split("/")[0], "prefixlen": int(a.split("/")[1])}
                          for a in addrs]}


def lan_cases():
    phys = lambda n: n in ("wlan0", "eth0")  # noqa: E731  (wg0, podman0 and lo are not)
    got = lan.pick([{"dev": "wlan0"}], [iface("lo", "127.0.0.1/8"), iface("wlan0", "192.168.1.34/24")], phys)
    check("lan-home-wifi", got == {"iface": "wlan0", "addr": "192.168.1.34", "prefix": 24,
                                   "network": "192.168.1.0/24"}, str(got))
    # A VPN holds the default route: the wifi underneath is still the home network
    got = lan.pick([{"dev": "wg0"}], [iface("wg0", "10.8.0.2/24"), iface("wlan0", "192.168.0.10/24"),
                                      iface("podman0", "10.88.0.1/16")], phys)
    check("lan-vpn-not-chosen", got["iface"] == "wlan0", str(got))

    def refused(name, routes, addrs, code):
        try:
            lan.pick(routes, addrs, phys)
            check(name, False, "not refused")
        except lan.LanError as e:
            check(name, e.code == code, e.code)

    refused("lan-public-refused", [{"dev": "eth0"}], [iface("eth0", "31.220.80.78/24")], "SHARE_PUBLIC_IP")
    refused("lan-cgnat-refused", [{"dev": "eth0"}], [iface("eth0", "100.64.3.4/24")], "SHARE_PUBLIC_IP")
    refused("lan-none", [], [iface("lo", "127.0.0.1/8")], "SHARE_NO_LAN")
    refused("lan-link-local-only", [], [iface("eth0", "169.254.3.3/16")], "SHARE_NO_LAN")
    refused("lan-down-ignored", [{"dev": "wlan0"}], [iface("wlan0", "192.168.1.3/24", up=False)], "SHARE_NO_LAN")
    refused("lan-too-big", [{"dev": "eth0"}], [iface("eth0", "10.1.2.3/8")], "SHARE_BIG_NET")
    refused("lan-two-and-no-route", [], [iface("eth0", "192.168.1.3/24"), iface("wlan0", "192.168.2.3/24")],
            "SHARE_MANY_LANS")
    refused("lan-vpn-only", [{"dev": "wg0"}], [iface("wg0", "10.8.0.2/24")], "SHARE_NO_LAN")
    # The tests' own setting cannot make it serve on a public address either
    old = os.environ["OSYR_SHARE_LAN"]
    os.environ["OSYR_SHARE_LAN"] = "8.8.8.8/24"
    try:
        lan.current()
        check("lan-override-public-refused", False, "not refused")
    except lan.LanError as e:
        check("lan-override-public-refused", e.code == "SHARE_PUBLIC_IP", e.code)
    os.environ["OSYR_SHARE_LAN"] = old


# --- What may be sent ---------------------------------------------------------------------------------

def pick_cases():
    photo = write(os.path.join(HOME, "Pictures", "faro.jpg"), b"\xff\xd8 jpeg")
    key = write(os.path.join(HOME, ".ssh", "id_ed25519"), b"secret")
    os.makedirs(os.path.join(HOME, "Documents"), exist_ok=True)

    def code(names):
        try:
            share.pick_files(names)
            return "OK"
        except share.ShareError as e:
            return e.code

    check("pick-photo", share.pick_files([photo]) == [("faro.jpg", photo, 7)], str(share.pick_files([photo])))
    check("pick-same-twice-once", len(share.pick_files([photo, os.path.join(HOME, "Pictures", "..", "Pictures",
                                                                            "faro.jpg")])) == 1)
    check("pick-key-refused", code([key]) == "SHARE_SECRET", code([key]))
    link = os.path.join(HOME, "Pictures", "innocent.jpg")
    os.symlink(key, link)
    check("pick-link-to-key-refused", code([link]) == "SHARE_SECRET", code([link]))
    check("pick-folder-refused", code([os.path.join(HOME, "Documents")]) == "SHARE_NOT_FILE")
    check("pick-missing", code([os.path.join(HOME, "nope.jpg")]) == "SHARE_NOT_FOUND")
    check("pick-none", code([]) == "USAGE")


# --- The server, on 127.0.0.1 -----------------------------------------------------------------------

def start(kind, files, allowed="127.0.0.0/8", minutes=10):
    s = share.Share(kind, files, allowed, minutes)
    if kind == "receive":
        s.inbox_fd = share.ready_inbox()
    srv = share.Server("127.0.0.1", s)
    out = {}
    t = threading.Thread(target=lambda: out.update(why=share.serve(srv, s, "scan it", False)), daemon=True)
    t.start()
    time.sleep(0.2)
    return s, srv, t, out


def request(srv, method, path, body=None, headers=None):
    host, port = srv.server_address[:2]
    c = http.client.HTTPConnection(host, port, timeout=10)
    try:
        c.request(method, path, body=body, headers=headers or {})
        r = c.getresponse()
        return r.status, dict(r.getheaders()), r.read()
    except OSError as e:
        return None, {}, str(e).encode()
    finally:
        c.close()


def send_cases():
    data = os.urandom(700_000)
    photo = write(os.path.join(HOME, "Pictures", "Faro 2025", "IMG 0501.jpg"), data)
    open(FW_LOG, "w").close()
    s, srv, t, out = start("send", share.pick_files([photo]))
    tok = s.token
    check("token-128-bits", len(tok) >= 22 and tok == tok.strip(), tok)
    url = share.url_of(srv, s)
    check("url-has-no-name", "IMG" not in url and url.endswith(f"/{tok}/"), url)
    for bad in ("/", "/etc/passwd", f"/{tok[:-1]}/", f"/{tok}x/", f"/{tok}/../../etc/passwd",
                f"/{tok}/%2e%2e/%2e%2e/etc/passwd", f"/x/../{tok}/../etc/passwd", f"/{tok}/IMG%200501.jpg",
                f"/{tok.upper()}/", f"/{tok}//"):
        st, _, body = request(srv, "GET", bad)
        check(f"refused {bad}", st == 404 and body == b"", f"{st} {body[:40]!r}")
    st, h, _ = request(srv, "HEAD", f"/{tok}/")
    check("head-does-not-end", st == 200 and not s.done.is_set() and h.get("Content-Length") == str(len(data)), st)
    check("not-done-after-probes", not s.done.is_set())
    st, h, body = request(srv, "GET", f"/{tok}/")
    check("download-bytes", st == 200 and body == data, f"{st} {len(body)}")
    check("download-name", "IMG%200501.jpg" in h.get("Content-Disposition", "") and
          h.get("Content-Type") == "application/octet-stream" and h.get("Cache-Control") == "no-store", str(h))
    t.join(5)
    check("ends-after-download", out.get("why") == "DOWNLOADED", str(out))
    st, _, _ = request(srv, "GET", f"/{tok}/")
    check("gone-after-download", st is None, st)
    port = srv.server_address[1]
    check("firewall-closed", f"close {port}" in fw_lines(), fw_lines())
    check("pid-file-gone", not [n for n in os.listdir(share.runtime_dir()) if n.endswith(".pid")])
    # The trace: counts and sizes, never the name, the address or the token
    log = open(os.path.join(HOME, ".local", "state", "osyr", "tools.log")).read()
    last = json.loads(log.strip().splitlines()[-1])
    check("trace-send", last["tool"] == "share send" and last["code"] == "SHARE_DOWNLOADED"
          and f"bytes {len(data)}" in last.get("detail", ""), str(last))
    check("trace-no-name-or-token", all(x not in log for x in ("IMG", "Faro", tok, "127.0.0.1")), log[-300:])

    # Someone not on the home subnet: refused, even with the right token
    s, srv, t, out = start("send", share.pick_files([photo]), allowed="10.0.0.0/8")
    st, _, body = request(srv, "GET", f"/{s.token}/")
    check("other-subnet-refused", st == 403 and body == b"" and not s.done.is_set(), st)
    s.finish("STOPPED")
    t.join(5)

    # Several files: one zip, with both (same names apart)
    a = write(os.path.join(HOME, "A", "same.txt"), b"first")
    b = write(os.path.join(HOME, "B", "same.txt"), b"second")
    s, srv, t, out = start("send", share.pick_files([a, b]))
    st, h, body = request(srv, "GET", f"/{s.token}/")
    try:
        z = zipfile.ZipFile(io.BytesIO(body))
        got = {n: z.read(n) for n in z.namelist()}
    except zipfile.BadZipFile as e:
        got = str(e)
    check("zip-both", got == {"same.txt": b"first", "same (2).txt": b"second"}, str(got)[:200])
    check("zip-type", h.get("Content-Type") == "application/zip", str(h))
    t.join(5)
    check("zip-ends", out.get("why") == "DOWNLOADED", str(out))

    # The time limit
    s, srv, t, out = start("send", share.pick_files([photo]))
    s.deadline = time.monotonic() + 0.3
    t.join(5)
    check("expires", out.get("why") == "EXPIRED", str(out))
    check("expired-firewall-closed", f"close {srv.server_address[1]}" in fw_lines())

    # Guessing addresses: it stops
    s, srv, t, out = start("send", share.pick_files([photo]))
    for i in range(share.BAD_MAX):
        request(srv, "GET", f"/guess{i}/")
    t.join(5)
    check("guessing-stops", out.get("why") == "PROBED", str(out))


def receive_cases():
    inbox = share.inbox()
    s, srv, t, out = start("receive", [])
    tok = s.token
    st, h, body = request(srv, "GET", f"/{tok}/")
    check("page-served", st == 200 and b"Send files" in body and "nonce-" in h.get("Content-Security-Policy", ""),
          f"{st} {h}")
    st, _, _ = request(srv, "GET", "/nope/")
    check("page-needs-token", st == 404)
    st, _, _ = request(srv, "PUT", "/nope/up?name=x.txt", b"evil")
    check("put-needs-token", st == 404 and not os.listdir(inbox), os.listdir(inbox))
    names = {"../../.bashrc": "bashrc", "..\\..\\evil.sh": "evil.sh", "a/b/c.jpg": "c.jpg", ".hidden": "hidden",
             "ok\x07\x1b[31m.txt": "ok[31m.txt", "": "file", "..": "file", "x" * 400 + ".jpg": None}
    for raw, want in names.items():
        import urllib.parse
        st, _, body = request(srv, "PUT", f"/{tok}/up?name={urllib.parse.quote(raw)}", b"data")
        try:
            got = json.loads(body).get("name")
        except ValueError:
            got = None
        ok = st == 200 and got and os.path.dirname(os.path.realpath(os.path.join(inbox, got))) == inbox
        if want is not None:
            ok = ok and got in (want, want.replace(".", " (2).", 1) if "." in want else want + " (2)")
        else:
            ok = ok and len(got.encode()) <= 150 and got.endswith(".jpg")
        check(f"received-name {raw[:20]!r}", ok, f"{st} {got}")
    check("nothing-outside-inbox", not os.path.exists(os.path.join(HOME, ".bashrc"))
          and not os.path.exists(os.path.join(HOME, "Downloads", "evil.sh")))
    # The same name twice: the first is kept
    request(srv, "PUT", f"/{tok}/up?name=photo.jpg", b"one")
    request(srv, "PUT", f"/{tok}/up?name=photo.jpg", b"two")
    check("never-replaces", open(os.path.join(inbox, "photo.jpg"), "rb").read() == b"one"
          and open(os.path.join(inbox, "photo (2).jpg"), "rb").read() == b"two")
    # Too big: refused, nothing written
    before = set(os.listdir(inbox))
    old = share.RECEIVE_FILE_MAX
    share.RECEIVE_FILE_MAX = 10
    st, _, body = request(srv, "PUT", f"/{tok}/up?name=big.bin", b"x" * 11)
    share.RECEIVE_FILE_MAX = old
    check("too-big-refused", st == 413 and set(os.listdir(inbox)) == before, f"{st} {body}")
    # A file cut short: nothing kept (not even the part)
    host, port = srv.server_address[:2]
    c = socket.create_connection((host, port))
    c.sendall(f"PUT /{tok}/up?name=cut.bin HTTP/1.0\r\nContent-Length: 1000\r\n\r\nshort".encode())
    c.shutdown(socket.SHUT_WR)
    c.recv(1000)
    c.close()
    time.sleep(0.2)
    check("cut-not-kept", set(os.listdir(inbox)) == before, sorted(set(os.listdir(inbox)) - before))
    files = [n for n in os.listdir(inbox)]
    check("received-private", all(stat.S_IMODE(os.stat(os.path.join(inbox, n)).st_mode) == 0o600 for n in files))
    st, _, _ = request(srv, "POST", f"/{tok}/done")
    t.join(5)
    check("finish-ends", out.get("why") == "FINISHED", str(out))
    log = open(os.path.join(HOME, ".local", "state", "osyr", "tools.log")).read()
    last = json.loads(log.strip().splitlines()[-1])
    check("trace-receive", last["tool"] == "share receive" and "received" in last.get("detail", "")
          and "photo" not in log and "bashrc" not in log, str(last))
    # A link in place of the folder: refused
    other = os.path.join(TMP, "elsewhere")
    os.makedirs(other)
    os.rename(inbox, inbox + ".old")
    os.symlink(other, inbox)
    try:
        share.ready_inbox()
        check("inbox-link-refused", False, "not refused")
    except share.ShareError as e:
        check("inbox-link-refused", e.code == "SHARE_INBOX", e.code)
    os.unlink(inbox)
    os.rename(inbox + ".old", inbox)


# --- Receiving: the limits, several uploads at once, and an upload cut off by the end -----------------

def raw_put(srv, tok, name, length, first):
    """An upload that sends its headers and the first bytes only, and waits: (socket)."""
    c = socket.create_connection(srv.server_address[:2], timeout=10)
    c.sendall(f"PUT /{tok}/up?name={name} HTTP/1.0\r\nContent-Length: {length}\r\n\r\n".encode() + first)
    return c


def answer_of(c):
    data = b""
    try:
        while True:
            b = c.recv(65536)
            if not b:
                break
            data += b
    except OSError:
        pass
    c.close()
    head, _, body = data.partition(b"\r\n\r\n")
    return (int(head.split()[1]) if head else None), body


def parts(inbox):
    return [n for n in os.listdir(inbox) if n.endswith(".part")]


def limits_cases():
    inbox = share.inbox()
    os.makedirs(inbox, exist_ok=True)
    # A .part a killed share left behind: removed when the next one starts
    write(os.path.join(inbox, ".incoming-0123456789abcdef.part"), b"old")
    fd = share.ready_inbox()
    os.close(fd)
    check("stale-part-removed", not parts(inbox), os.listdir(inbox))

    saved = share.RECEIVE_TOTAL_MAX, share.RECEIVE_KEEP_FREE
    real_fstatvfs = share.os.fstatvfs
    try:
        # The total of one share
        share.RECEIVE_TOTAL_MAX = 10
        s, srv, t, out = start("receive", [])
        st1, _, _ = request(srv, "PUT", f"/{s.token}/up?name=t1.bin", b"x" * 6)
        st2, _, b2 = request(srv, "PUT", f"/{s.token}/up?name=t2.bin", b"x" * 6)
        check("total-limit", st1 == 200 and st2 == 413 and not os.path.exists(os.path.join(inbox, "t2.bin")),
              f"{st1} {st2} {b2}")
        share.RECEIVE_TOTAL_MAX = saved[0]
        # The free-disk floor: what is left over it is 15 bytes. The disk's free space is a fixed pretend
        # one: the real disk is shared with other programs, and a few bytes written by any of them between
        # the test's statvfs and the server's made these cases fail now and then
        share.os.fstatvfs = lambda fd: types.SimpleNamespace(f_bavail=1000 * 1000, f_frsize=4096)
        share.RECEIVE_KEEP_FREE = 1000 * 1000 * 4096 - 15
        st3, _, _ = request(srv, "PUT", f"/{s.token}/up?name=f1.bin", b"x" * 20)
        check("disk-floor", st3 == 507 and not os.path.exists(os.path.join(inbox, "f1.bin")), st3)
        # Two at once: each fits, both together do not; the one under way counts for the second
        c1 = raw_put(srv, s.token, "p1.bin", 10, b"ab")
        time.sleep(0.3)
        st4, _, _ = request(srv, "PUT", f"/{s.token}/up?name=p2.bin", b"y" * 10)
        c1.sendall(b"x" * 8)
        c1.shutdown(socket.SHUT_WR)
        st5, body5 = answer_of(c1)
        check("parallel-floor", st4 == 507 and st5 == 200 and os.path.exists(os.path.join(inbox, "p1.bin"))
              and not os.path.exists(os.path.join(inbox, "p2.bin")), f"{st4} {st5} {body5}")
        check("pending-back-to-zero", s.pending == 0, s.pending)
        share.os.fstatvfs = real_fstatvfs
        share.RECEIVE_KEEP_FREE = saved[1]
        # An upload under way when the share ends: its .part does not stay
        c2 = raw_put(srv, s.token, "cut.bin", 1000, b"half")
        time.sleep(0.3)
        check("part-while-uploading", len(parts(inbox)) == 1, os.listdir(inbox))
        s.finish("STOPPED")
        t.join(10)
        check("cut-at-end-no-part", not parts(inbox) and not os.path.exists(os.path.join(inbox, "cut.bin")),
              os.listdir(inbox))
        c2.close()
        time.sleep(0.3)
        check("cut-at-end-nothing-later", not parts(inbox) and not os.path.exists(os.path.join(inbox, "cut.bin")),
              os.listdir(inbox))
    finally:
        share.RECEIVE_TOTAL_MAX, share.RECEIVE_KEEP_FREE = saved
        share.os.fstatvfs = real_fstatvfs


# --- The chat: the command's own question, and no consent from the model ---------------------------

def chat_cases():
    import contextlib
    import importlib.machinery
    import importlib.util
    script("osyr", f'exec {sys.executable} -I -c "import sys; sys.path.insert(0, {LIB!r}); '
                   'from osyr.cli import main; sys.exit(main(sys.argv[1:]))" "$@"\n')
    loader = importlib.machinery.SourceFileLoader("osyr_chat_share", os.path.join(OVERLAY, "usr", "bin", "osyr-chat"))
    chat = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat_share", loader))
    loader.exec_module(chat)
    asked, yes_no = [], []
    chat.ask = lambda question, always=None: (asked.append((question, always)), ("yes", ""))[1]
    chat.ask_yes = lambda question: (yes_no.append(question), False)[1]
    photo = write(os.path.join(HOME, "Pictures", "faro.jpg"), b"lighthouse")
    os.environ["WAYLAND_DISPLAY"] = "wayland-test"
    open(FW_LOG, "w").close()
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            res = chat.run_osyr(f"share {photo}")
        check("chat-asks-the-share-question", asked == [] and len(yes_no) == 1 and "faro.jpg" in yes_no[0]
              and "127.0.0.0/8" in yes_no[0] and "trust" in yes_no[0], f"{asked} {yes_no}")
        check("chat-no-declined", res.get("code") == "USER_DECLINED" and not any(fw_lines()), f"{res} {fw_lines()}")
        check("chat-no-token-to-model", "confirm" not in json.dumps(res) or res.get("confirm") in (None, ""), str(res))
        yes_no.clear()
        for cmd in (f"share {photo} --confirm abcdef123456", f"share {photo} --conf=abcdef123456"):
            with contextlib.redirect_stdout(io.StringIO()):
                res = chat.run_osyr(cmd)
            check(f"chat-model-confirm-refused {cmd.split()[-1][:6]}", res.get("code") == "USAGE" and not yes_no
                  and not any(fw_lines()), f"{res} {yes_no}")
        check("chat-share-never-always", all(a is None for _, a in asked), str(asked))
    finally:
        os.environ.pop("WAYLAND_DISPLAY", None)


# --- The command, as the chat runs it (no terminal: the question comes back, then it detaches) -------

def osyr(*args, env=None):
    p = subprocess.run([sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, {LIB!r})\n"
                        "from osyr.cli import main; sys.exit(main(sys.argv[1:]))", *args, "--json"],
                       capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL,
                       env=dict(os.environ, **(env or {})))
    try:
        return json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"output": p.stdout + p.stderr}


def command_cases():
    photo = write(os.path.join(HOME, "Pictures", "faro.jpg"), b"lighthouse")
    open(FW_LOG, "w").close()
    r = osyr("share", photo)
    check("no-screen-refused", r.get("code") == "SHARE_NO_SCREEN", str(r))
    screen = {"WAYLAND_DISPLAY": "wayland-test"}
    r = osyr("share", photo, env=screen)
    check("asks-first", r.get("code") == "CONFIRM_REQUIRED" and r.get("confirm"), str(r))
    q = r.get("hint") or ""
    check("question-names-file-and-network", "faro.jpg" in q and "127.0.0.0/8" in q and "trust" in q, q)
    check("nothing-opened-before-yes", fw_lines() == [""] or not any(fw_lines()), fw_lines())
    r2 = osyr("share", photo, "--confirm", "0000", env=screen)
    check("wrong-token-asks-again", r2.get("code") == "CONFIRM_REQUIRED", str(r2))
    r3 = osyr("share", photo, "--minutes", "99", env=screen)
    check("minutes-limit", r3.get("code") == "USAGE", str(r3))
    r4 = osyr("share", photo, env=dict(screen, OSYR_SHARE_LAN="31.220.80.78/24"))
    check("public-ip-refused-before-asking", r4.get("code") == "SHARE_PUBLIC_IP", str(r4))
    open(FOOT_LOG, "w").close()
    r = osyr("share", photo, "--confirm", r["confirm"], env=screen)
    check("started", r.get("code") == "SHARE_STARTED" and r.get("data", {}).get("files") == 1, str(r))
    check("model-gets-no-address", "http" not in json.dumps(r.get("data")), str(r))
    time.sleep(0.5)
    shown = open(FOOT_LOG).read().split("\n")
    # The address is never on a command line (ps shows it to every program): the window reads it from a
    # file of the person's own, 0600
    check("url-not-in-argv", not any("http" in x for x in shown), shown)
    carrier = next((x for x in shown if x.startswith(RUN) and os.path.isfile(x)), "")
    url = open(carrier).read() if carrier else ""
    check("window-shows-url", url.startswith("http://127.0.0.1:") and "--title" in shown
          and stat.S_IMODE(os.stat(carrier).st_mode) == 0o600, f"{carrier} {url} {shown[:6]}")
    check("window-closes-by-itself", "sleep" in " ".join(shown) and "infinity" not in " ".join(shown)
          and any(x.isdigit() and 600 <= int(x) <= 700 for x in shown), shown)
    opened = [x for x in fw_lines() if x.startswith("open ")]
    check("firewall-opened-for-minutes", len(opened) == 1 and opened[0].endswith(" 10"), fw_lines())
    if url:
        import urllib.request
        with urllib.request.urlopen(url, timeout=10) as resp:
            check("download-from-detached", resp.read() == b"lighthouse")
        time.sleep(1)
        check("detached-closes-port", any(x.startswith("close ") for x in fw_lines()), fw_lines())
        check("url-file-removed", not os.path.exists(carrier), carrier)
    # Started again, then stopped from another command
    r = osyr("share", photo, env=screen)
    r = osyr("share", photo, "--confirm", r.get("confirm") or "", env=screen)
    time.sleep(0.5)
    st = osyr("share", "stop")
    check("stop-stops", st.get("code") == "OK" and st.get("data", {}).get("stopped") == 1, str(st))
    time.sleep(1)
    st = osyr("share", "stop")
    check("stop-nothing-left", st.get("code") == "SHARE_NONE", str(st))
    check("stop-closes-port", len([x for x in fw_lines() if x.startswith("close ")]) == 2, fw_lines())
    subprocess.run(["pkill", "-f", FOOT_LOG], capture_output=True)  # (the fake windows' sleep)


# --- The helper and its sudo rule ---------------------------------------------------------------------

def helper_open_cases(helper):
    """open and close for real, against a pretend /proc and a pretend nft that keeps the set."""
    import importlib.machinery
    import importlib.util
    loader = importlib.machinery.SourceFileLoader("osyr_share_port", helper)
    hp = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_share_port", loader))
    loader.exec_module(hp)
    proc = os.path.join(TMP, "proc")
    home_net = {"iface": "wlan0", "addr": "192.168.1.34", "prefix": 24, "network": "192.168.1.0/24"}
    hp.PROC, hp.home_network = proc, lambda: home_net
    elems, calls = [], []

    def nft(*args):
        calls.append(list(args))
        if args[:2] == ("-j", "list"):
            return 0, json.dumps({"nftables": [{"set": {"name": "share4", "elem": [
                {"elem": {"val": {"concat": [{"prefix": {"addr": n.split("/")[0], "len": int(n.split("/")[1])}}, p]},
                          "timeout": 660}} for n, p in elems]}}]}), ""
        text = args[-1]
        net, port = text.strip("{} ").split(" timeout")[0].split(" . ")
        if args[0] == "add":
            elems.append((net, int(port)))
        elif args[0] == "delete":
            elems.remove((net, int(port)))
        return 0, "", ""
    hp.nft = nft

    def pretend(port, uid=1000, addr="192.168.1.34", argv=(b"/usr/bin/osyr", b"share", b"x.jpg"), proc_uid=None):
        import shutil
        shutil.rmtree(proc, ignore_errors=True)
        os.makedirs(os.path.join(proc, "net"))
        host = "%08X" % int.from_bytes(socket.inet_aton(addr), "little")
        with open(os.path.join(proc, "net", "tcp"), "w") as f:
            f.write("  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n")
            f.write(f"   0: {host}:{port:04X} 00000000:0000 0A 00000000:00000000 00:00000000 00000000  {uid}"
                    f"        0 99999 1 0000000000000000 100 0 0 10 0\n")
        pid = os.path.join(proc, "4321")
        os.makedirs(os.path.join(pid, "fd"))
        u = proc_uid if proc_uid is not None else uid
        open(os.path.join(pid, "status"), "w").write(f"Name:\tosyr\nUid:\t{u}\t{u}\t{u}\t{u}\n")
        open(os.path.join(pid, "cmdline"), "wb").write(b"\0".join(argv) + b"\0\0\0")
        os.symlink("socket:[99999]", os.path.join(pid, "fd", "5"))

    def run(*argv, sudo_uid="1000"):
        os.environ.pop("SUDO_UID", None)
        if sudo_uid is not None:
            os.environ["SUDO_UID"] = sudo_uid
        buf = io.StringIO()
        import contextlib
        try:
            with contextlib.redirect_stdout(buf):
                code = hp.main(list(argv))
        except SystemExit as e:
            code = e.code
        finally:
            os.environ.pop("SUDO_UID", None)
        return code, buf.getvalue()

    pretend(40123)
    code, out = run("open", "40123", "10")
    check("helper-opens", code == 0 and elems == [("192.168.1.0/24", 40123)]
          and ["add", "element", "inet", "osyr", "share4", "{ 192.168.1.0/24 . 40123 timeout 660s }"] in calls,
          f"{code} {out} {calls[-1:]}")
    code, out = run("close", "40123")
    check("helper-closes", code == 0 and elems == [], f"{code} {out} {elems}")
    for name, kw, sudo in (("other-user", {"uid": 1001}, "1000"), ("not-share", {"argv": (b"/usr/bin/python3", b"-m", b"http.server")}, "1000"),
                           ("not-osyr", {"argv": (b"/tmp/osyr-fake", b"serve")}, "1000"),
                           ("process-of-another", {"proc_uid": 1001}, "1000"),
                           ("all-addresses", {"addr": "0.0.0.0"}, "1000"), ("no-sudo-uid", {}, None), ("root", {}, "0")):
        pretend(40123, **kw)
        code, out = run("open", "40123", "10", sudo_uid=sudo)
        check(f"helper-refuses-{name}", code in (2, 7) and elems == [], f"{code} {out}")
    pretend(40124)
    code, _ = run("open", "40123", "10")
    check("helper-refuses-port-not-listening", code == 7 and elems == [], code)
    # At most two at once
    elems[:] = [("192.168.1.0/24", 50001), ("192.168.1.0/24", 50002)]
    pretend(40123)
    code, out = run("open", "40123", "10")
    check("helper-two-at-most", code == 6 and len(elems) == 2, f"{code} {out}")
    code, _ = run("close", "50001")
    code, out = run("open", "40123", "10")
    check("helper-after-one-closed", code == 0 and ("192.168.1.0/24", 40123) in elems, f"{code} {out}")
    check("helper-close-only-its-port", run("close", "40123")[0] == 0 and elems == [("192.168.1.0/24", 50002)], elems)


def helper_cases():
    helper = os.path.join(LIB, "osyr-share-port")
    check("helper-isolated-python", open(helper).readline().strip() == "#!/usr/bin/python3 -I")
    check("helper-executable", os.access(helper, os.X_OK))
    for args in (["open", "80", "10"], ["open", "5000", "61"], ["open", "5000", "0"], ["open", "x", "10"],
                 ["open", "5000"], ["close"], ["close", "-1"], ["open", "5000", "10", "192.168.0.0/16"],
                 ["flush"], [], ["open", "070000", "10"]):
        # (run from the source tree: /usr/lib/osyr is not on this machine, the tree's copy stands for it)
        p = subprocess.run([sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, {LIB!r}); "
                            f"sys.argv = [{helper!r}] + sys.argv[1:]; "
                            f"exec(compile(open({helper!r}).read(), {helper!r}, 'exec'), {{'__name__': '__main__'}})",
                            *args], capture_output=True, text=True, timeout=30)
        check(f"helper-refuses {' '.join(args)}", p.returncode == 2 and '"ok": false' in p.stdout,
              f"{p.returncode} {p.stdout} {p.stderr[-200:]}")
    helper_open_cases(helper)
    rule = [x.strip() for x in open(os.path.join(OVERLAY, "etc", "sudoers.d", "zz-osyr-share"))
            if x.strip() and not x.startswith("#")]
    check("sudo-rule-exact", rule == ["%osyr-people ALL=(root) NOPASSWD: /usr/lib/osyr/osyr-share-port open *, "
                                      "/usr/lib/osyr/osyr-share-port close *"], str(rule))
    conf = open(os.path.join(OVERLAY, "etc", "nftables.conf")).read()
    check("nft-set-with-timeout", "set share4" in conf and "flags interval, timeout" in conf
          and "ip saddr . tcp dport @share4 accept" in conf)
    from osyr import net
    kind, what = net.describe_rule("ip saddr . tcp dport @share4 accept")
    check("firewall-says-share", kind == "allow" and "osyr share" in what, f"{kind} {what}")
    summary = net.firewall_summary(net.parse_ruleset(conf))
    check("firewall-no-open-port-by-default", summary["incoming"]["open_ports"] == []
          and summary["incoming"]["default"] == "blocked", str(summary))
    live = conf.replace("flags interval, timeout\n", "flags interval, timeout\n        elements = { 192.168.1.0/24 . 40123 "
                        "timeout 11m expires 9m58s,\n                     192.168.1.0/24 . 40999 timeout 2m }\n")
    check("firewall-lists-shared", net.shared_ports(live) == [
        {"proto": "tcp", "port": "40123", "from": "192.168.1.0/24", "by": "osyr share"},
        {"proto": "tcp", "port": "40999", "from": "192.168.1.0/24", "by": "osyr share"}]
        and net.shared_ports(conf) == [], str(net.shared_ports(live)))


def main():
    try:
        lan_cases()
        pick_cases()
        send_cases()
        receive_cases()
        limits_cases()
        chat_cases()
        command_cases()
        helper_cases()
    finally:
        subprocess.run(["pkill", "-f", FOOT_LOG], capture_output=True)
    print(f"{TOTAL - len(FAILED)}/{TOTAL} share cases pass")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
