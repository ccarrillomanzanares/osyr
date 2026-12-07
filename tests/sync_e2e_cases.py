#!/usr/bin/env python3
"""OSYR — sync end to end: the real server (scripts/sync-server.py), the real keys and client, three devices.

Usage: tests/sync_e2e_cases.py     prints the cases that fail; exit code 1 if any.
The server runs in a thread of this process on 127.0.0.1 (a random port, a temporary data folder, an injected
clock so its per-minute limits do not need waiting). Three devices, each with its own temporary home, are driven
through the functions of osyr/sync/cli.py: `on` on the first, `add`/`join` twice (both sides of each pairing in
threads, the check digits compared and the yes injected), then notes, agenda, conversations and memory converge;
one device is forgotten: the others change keys and keep syncing, the forgotten one is refused (401) and cannot
open what is written after. Also: an item sealed with an old key and newer than the known one is left out, gone
entries outlive the server's purge, and `osyr sync` is never the assistant's (the command, the chat).
"""
import base64
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr")
LIB = os.path.join(OVERLAY, "lib", "osyr")
for var in ("NOTES_DIR", "AGENDA_DIR", "DOCUMENTS_DIR", "XDG_DATA_HOME", "OSYR_FALKEN", "FALKEN_APPS",
            "OSYR_CHAT_SESSION", "XDG_CONFIG_HOME", "XDG_STATE_HOME", "WAYLAND_DISPLAY"):
    os.environ.pop(var, None)
TMP = os.path.realpath(tempfile.mkdtemp(prefix="osyr-sync-e2e-"))
os.environ["HOME"] = TMP
sys.dont_write_bytecode = True
sys.path.insert(0, LIB)
from osyr.sync import cli as S, client as C, keys as K  # noqa: E402

spec = importlib.util.spec_from_file_location("sync_server", os.path.join(ROOT, "scripts", "sync-server.py"))
SERVER = importlib.util.module_from_spec(spec)
spec.loader.exec_module(SERVER)

FAILED = []
TOTAL = 0
T = [1_000_000.0]   # the server's clock
DAY = 86400


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {str(detail)[:600]}")


class Clock:  # the devices' clock (deletion marks' 30 days)
    def __init__(self):
        self.t = time.time() + 60

    def __call__(self):
        return self.t


CLOCK = Clock()


def minute():
    T[0] += 61  # (120 requests a minute per token: each step in a new minute)


def sleep(_):
    T[0] += 1
    time.sleep(0.01)


class Dev:
    def __init__(self, label):
        self.label = label
        self.home = os.path.join(TMP, label)
        for d in ("Notes", "Documents", "Calendar", ".local/share/osyr/chats"):
            os.makedirs(os.path.join(self.home, d), exist_ok=True)
        self.dir = os.path.join(self.home, ".local", "share", "osyr", "sync")
        self.said = []

    def acc(self):
        return S.Account(self.dir, self.home, CLOCK)

    def out(self, text):
        self.said.append(str(text))

    def now(self):
        minute()
        return S.now(self.acc(), out=self.out)

    def write(self, rel, text):
        p = os.path.join(self.home, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8", newline="") as f:
            f.write(text)

    def read(self, rel):
        try:
            with open(os.path.join(self.home, rel), encoding="utf-8", newline="") as f:
                return f.read()
        except OSError:
            return None

    def notes(self):
        return sorted(n for n in os.listdir(os.path.join(self.home, "Notes")) if not n.startswith("."))


def digits_of(said):
    for line in said:
        if "Check digits:" in line:
            return line.split("Check digits:")[1].split("\n")[0].strip()
    return None


def pair(url, a, b, answer="y"):
    """`osyr sync add` on a and `osyr sync join` on b at the same time; the code goes from a's screen to b."""
    minute()
    errors, asked, code = [], [], []

    def inviter():
        def out(text):
            a.out(text)
            if "osyr sync join" in str(text) and not code:
                code.append(str(text).split("osyr sync join")[1].split()[1])

        def ask(question):
            asked.append(question)
            return answer
        try:
            S.add(a.acc(), out=out, ask=ask, sleep=sleep, wait=30, show_qr=False)
        except Exception as e:  # noqa: BLE001
            errors.append(("add", e))

    def joiner():
        end = time.monotonic() + 10
        while not code and time.monotonic() < end:
            time.sleep(0.01)
        try:
            S.join(url, code[0], b.label, b.acc(), out=b.out, sleep=sleep, wait=30, settle=10)
        except Exception as e:  # noqa: BLE001
            errors.append(("join", e))
    a.said.clear()
    b.said.clear()
    ta, tb = threading.Thread(target=inviter), threading.Thread(target=joiner)
    ta.start()
    tb.start()
    ta.join(60)
    tb.join(60)
    return errors, asked


def gate_cases():
    """osyr sync is the person's: not with --json, not inside a chat session, not from the chat's tool."""
    from osyr import cli
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = cli.main(["sync", "now", "--json"])
    r = json.loads(out.getvalue().strip().splitlines()[-1])
    check("cli-json-refused", rc == 1 and r["code"] == "USER_ONLY", r)
    os.environ["OSYR_CHAT_SESSION"] = "20261207-100000.json"
    try:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = cli.main(["sync", "devices"])
        check("cli-in-chat-session-refused", rc == 1 and "never by the assistant" in out.getvalue(), out.getvalue())
    finally:
        os.environ.pop("OSYR_CHAT_SESSION", None)
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        rc = cli.main(["sync", "forget", "phone"])  # (no terminal here)
    check("cli-no-terminal-refused", rc == 1 and "terminal" in out.getvalue(), out.getvalue())
    # The chat's osyr tool
    loader = importlib.machinery.SourceFileLoader("osyr_chat", os.path.join(OVERLAY, "bin", "osyr-chat"))
    chat = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat", loader))
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            loader.exec_module(chat)
            got = [chat._run_osyr_args(a, None) for a in (["sync", "now"], ["osyr", "sync", "add", "--json"])]
        check("chat-refuses-osyr-sync", all(g.get("code") == "USER_ONLY" for g in got), got)
    except Exception as e:  # noqa: BLE001
        check("chat-refuses-osyr-sync", False, repr(e))
    from osyr import shellguard
    check("shell-refuses-osyr-sync", shellguard.classify("osyr sync now")["class"] == "block"
          and shellguard.classify("python3 -m osyr.sync.cli now")["class"] == "block")


def main():
    gate_cases()
    app = SERVER.App(os.path.join(TMP, "server"), clock=lambda: T[0])
    srv = SERVER.make_server(app, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    setup = app.add_space("carlos", SERVER.parse_quota("2G"))
    a, b, c = Dev("laptop"), Dev("phone"), Dev("tablet")

    # --- On, add, join --------------------------------------------------------------------------
    a.write("Notes/shopping.md", "# Shopping\n\nmilk\n")
    S.on(url, setup, "laptop", a.acc(), out=a.out)
    ka, da = K.load_state(a.dir)
    check("on-made-keys", ka is not None and ka.epoch == 1 and da.token and da.server == url)
    check("on-keys-private", oct(os.stat(os.path.join(a.dir, "keys.json")).st_mode & 0o777) == "0o600"
          and oct(os.stat(a.dir).st_mode & 0o777) == "0o700")
    errors, asked = pair(url, a, b)
    check("pair-b-ran", not errors, errors)
    check("pair-b-same-digits", digits_of(a.said) and digits_of(a.said) == digits_of(b.said), (a.said, b.said))
    check("pair-b-asked-once", len(asked) == 1 and "6 digits" in asked[0], asked)
    check("pair-b-same-keys", K.load_state(b.dir)[0].export() == ka.export())
    check("pair-b-got-note", b.read("Notes/shopping.md") == "# Shopping\n\nmilk\n", b.notes())
    errors, _ = pair(url, b, c)  # (the second device adds the third)
    check("pair-c-ran", not errors, errors)
    # A "no" to the digits hands nothing over
    d = Dev("stranger")
    errors, _ = pair(url, a, d, answer="n")
    check("pair-declined", any(w == "add" and getattr(e, "code", "") == "SYNC_PAIR_DECLINED" for w, e in errors)
          and K.load_state(d.dir)[0] is None, errors)
    try:
        C.Client(url, K.load_state(d.dir)[1].token).changes()
        check("pair-declined-token-refused", False)
    except C.Refused:
        check("pair-declined-token-refused", True)
    a.now()
    names = sorted(e["name"] for e in a.acc().load().state().devices)
    check("devices-item", names == ["laptop", "phone", "tablet"], names)

    # --- Everything converges ---------------------------------------------------------------------
    a.write("Calendar/agenda.ics", "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//T//EN\r\nBEGIN:VEVENT\r\nUID:d1@x\r\n"
                                   "SUMMARY:Dentist\r\nDTSTART:20261210T100000\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
    b.write(".local/share/osyr/chats/20261207-100000.json", json.dumps([{"role": "user", "content": "hola"}]))
    c.write(".local/share/osyr/memory.json", json.dumps([{"text": "my sister is called Ana", "date": "2026-12-01"}]))
    c.write("Notes/ideas.md", "# Ideas\n")
    for _ in range(2):
        for dev in (a, b, c):
            dev.now()
    for dev in (a, b, c):
        check(f"converge-notes-{dev.label}", dev.notes() == ["ideas.md", "shopping.md"], dev.notes())
        check(f"converge-agenda-{dev.label}", "SUMMARY:Dentist" in (dev.read("Calendar/agenda.ics") or ""))
        check(f"converge-chat-{dev.label}", dev.read(".local/share/osyr/chats/20261207-100000.json") is not None)
        check(f"converge-memory-{dev.label}", "sister" in (dev.read(".local/share/osyr/memory.json") or ""))
    on_server = [n for n, _, _, g in app.db().execute("SELECT name, seq, size, gone FROM items")]
    check("server-sees-only-names", all(len(n) == 32 for n in on_server), on_server)

    # --- Forget the tablet: the others change keys ----------------------------------------------------
    old_keys = K.load_state(c.dir)[0]
    S.forget("tablet", a.acc(), out=a.out, ask=lambda q: "y")
    ka = K.load_state(a.dir)[0]
    check("forget-rotated", ka.epoch == 2, ka.epoch)
    rb = b.now()
    check("forget-b-took-key", K.load_state(b.dir)[0].epoch == 2 and rb.get("rotated", {}).get("from") == "laptop", rb)
    names = sorted(e["name"] for e in b.acc().load().state().devices)
    check("forget-devices-item", names == ["laptop", "phone"], names)
    a.write("Notes/after.md", "# After\n\nwritten after the tablet was forgotten\n")
    a.now()
    b.now()
    check("forget-others-keep-syncing", b.read("Notes/after.md") == "# After\n\nwritten after the tablet was forgotten\n")
    try:
        c.now()
        check("forget-tablet-refused", False, "no error")
    except C.Refused as e:
        check("forget-tablet-refused", e.status == 401, e.status)
    name = ka.item_name("note", "after.md")
    blob = C.Client(url, K.load_state(b.dir)[1].token).get(name)[0]
    try:
        old_keys.open_item(name, blob)
        check("forget-tablet-cannot-open", False)
    except K.BadData:
        check("forget-tablet-cannot-open", True)
    every = app.db().execute("SELECT name FROM items WHERE gone=0").fetchall()
    tb = C.Client(url, K.load_state(b.dir)[1].token)
    check("everything-resealed", all(K.blob_epoch(tb.get(n)[0]) == 2 for (n,) in every), every)
    # The forgotten device (with the server's help) plants an item sealed with the old key, newer than known
    plain = {"v": 1, "kind": "note", "id": "after.md", "vv": {"tablet-x": 99, **json.loads(
        ka.open_item(name, blob))["vv"]}, "deleted": False, "at": int(time.time()), "by": "tablet-x", "meta": {},
        "data": base64.b64encode(b"# After\n\nplanted\n").decode()}
    seq = tb.get(name)[1]
    tb.put(name, old_keys.seal_item(name, json.dumps(plain).encode()), seq)
    rb = b.now()
    check("old-epoch-newer-refused", "planted" not in b.read("Notes/after.md")
          and any("old key" in w for w in rb["warnings"]), rb)

    # --- Deletion marks: 30 days, then gone entries the server never purges -----------------------------
    os.remove(os.path.join(a.home, "Notes", "ideas.md"))
    a.now()
    b.now()
    check("deletion-travels", b.read("Notes/ideas.md") is None)
    CLOCK.t += 31 * DAY
    a.now()
    T[0] += 365 * DAY
    app.purge()
    gone = [n for n, g in app.db().execute("SELECT name, gone FROM items").fetchall() if g]
    check("gone-kept-after-purge", ka.item_name("note", "ideas.md") in gone, gone)
    b.now()
    check("gone-no-resurrection", b.read("Notes/ideas.md") is None and a.read("Notes/ideas.md") is None)

    # --- Off ------------------------------------------------------------------------------------
    S.off(b.acc(), out=b.out, ask=lambda q: "y")
    check("off-forgets-keys", not os.path.exists(os.path.join(b.dir, "keys.json"))
          and b.read("Notes/shopping.md") is not None)
    srv.shutdown()
    shutil.rmtree(TMP, ignore_errors=True)
    print(f"sync e2e cases: {TOTAL - len(FAILED)}/{TOTAL} passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
