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
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # (tmpclean, also under python3 -I)
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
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

    def now(self, answer="y"):
        """osyr sync now; a key change is answered `answer` (None: as the timer, which cannot ask)."""
        minute()
        self.asked = []

        def ask(question):
            self.asked.append(question)
            return answer(question) if callable(answer) else answer
        if answer is None:
            from osyr.sync import engine as E
            acc = self.acc().load()
            st = acc.state()
            eng = E.Engine(st, acc.sources(), acc.keys, acc.client(), "x", None, CLOCK, device=acc.me,
                           save_keys=acc.save_keys, approve=None)
            return eng.cycle()
        return S.now(self.acc(), out=self.out, ask=ask)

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
            if "osyr sync join" in str(text) and not code:   # (the code is typed when join asks: never in argv)
                code.append(str(text).split("type this code when it asks:")[1].split()[0])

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
    # sudo osyr sync add: refused first, with what to do (not "run it in a terminal": it was one)
    real_euid = os.geteuid
    os.geteuid = lambda: 0
    try:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = cli.main(["sync", "add"])
        check("cli-as-root-refused", rc == 1 and "NOT_AS_ROOT" in out.getvalue() and "without sudo" in out.getvalue(),
              out.getvalue())
    finally:
        os.geteuid = real_euid
    os.environ["OSYR_CHAT_SESSION"] = "20261207-100000.json"
    try:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = cli.main(["sync", "devices"])
        check("cli-in-chat-session-refused", rc == 1 and "Super+Return" in out.getvalue()
              and "osyr sync devices" in out.getvalue(), out.getvalue())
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


def fresh_space(tag):
    """A server of its own and three paired devices that have synced twice (the review's set-up)."""
    app = SERVER.App(os.path.join(TMP, "server-" + tag), clock=lambda: T[0])
    srv = SERVER.make_server(app, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    setup = app.add_space("p" + tag, SERVER.parse_quota("2G"))
    a, b, c = Dev("lap" + tag), Dev("pho" + tag), Dev("tab" + tag)
    a.write("Notes/shopping.md", "milk\n")
    S.on(url, setup, "laptop", a.acc(), out=a.out)
    assert not pair(url, a, b)[0]
    assert not pair(url, a, c)[0]
    b.write("Notes/bnote.md", "written on phone\n")
    b.write(".local/share/osyr/chats/x.json", "[]")
    for d in (a, b, c, a, b, c):
        d.now()
    return app, srv, url, a, b, c


def space_id(app):
    return next(r[0] for r in app.db().execute("SELECT id FROM spaces"))


def attack_cases():
    """The review of the sync branch (7 Dec): each attack, as reproduced, must fail now."""
    from osyr.sync import crypto
    # 1. Pairing: the a_pub slot holds a key made for that pairing only (never the long-term one, which an
    #    earlier pairing showed the server: it could grind a key whose digits match, ~10^6 tries)
    app, srv, url, a, b, c = fresh_space("m1")
    slots = [bytes(r[0]) for r in app.db().execute("SELECT data FROM pairing WHERE slot='a_pub'")]
    longterm = K.load_state(a.dir)[1].public
    keys_in = [K.read_slot(x)[0] for x in slots]
    check("pairing-fresh-a-key", len(slots) == 2 and len(set(keys_in)) == 2
          and all(k != longterm for k in keys_in), [x[:8].hex() for x in slots])
    check("pairing-ids-in-slots", all(K.read_slot(x)[1] == K.load_state(a.dir)[1].device for x in slots))
    check("pairing-slots-v2", all(K.read_slot(x)[3] for x in slots)
          and all(bytes(r[0])[:4] == b"OSW2" for r in app.db().execute("SELECT data FROM pairing WHERE slot='wrap'")))
    # 2. The forgotten device, with the server's help, hands over a key of its own: refused without a yes,
    #    and the person is told who sends it ('tablet'), so they say no
    ck, cd = K.load_state(c.dir)
    bk, bd = K.load_state(b.dir)
    S.forget(c.label, a.acc(), out=a.out, ask=lambda q: "y")
    evil = crypto.random(32)
    app.keys_put(space_id(app), bd.device, K.wrap_rotation(cd.private, bd.device, bd.public, cd.device, 2, evil,
                                                            forgot=[K.load_state(a.dir)[1].device],
                                                            to_kem=bd.kem_public))   # (c knows b's X-Wing key)
    rb = b.now(answer=lambda q: "n" if f"'{c.label}' forgot" in q else "y")
    check("forged-rotation-asked-and-refused", K.load_state(b.dir)[0].epochs.get(2) != evil
          and b.asked and f"'{c.label}' forgot 'laptop'" in b.asked[0], (b.asked, rb))
    rb = b.now(answer=None)  # the timer: does not ask, says it was refused before, sends nothing
    check("forged-rotation-timer-remembers-no", K.load_state(b.dir)[0].epochs.get(2) != evil
          and any("you said no to it before" in w for w in rb["warnings"]), rb)
    rb = b.now(answer="n")  # a terminal asks again (a no is never final: review C)
    check("forged-rotation-terminal-asks-again", K.load_state(b.dir)[0].epochs.get(2) != evil
          and len(b.asked) == 1 and f"'{c.label}' forgot" in b.asked[0], (b.asked, rb))
    srv.shutdown()

    # 3. The forgotten device plants a 'devices' item under another id, with the old key: refused, the local
    #    list unchanged, so a wrap 'from laptop' with the tablet's key does not open
    app, srv, url, a, b, c = fresh_space("m2")
    ck, cd = K.load_state(c.dir)
    aacc, bacc = a.acc().load(), b.acc().load()
    S.forget(c.label, a.acc(), out=a.out, ask=lambda q: "y")
    b.now()
    before = sorted(d["public"] for d in b.acc().load().state().devices)
    entries = [{"device": aacc.me.device, "name": "laptop", "public": cd.public.hex()},
               {"device": bacc.me.device, "name": "phone", "public": bacc.me.public.hex()}]
    nm = ck.item_name("devices", "evil")
    item = {"v": 1, "kind": "devices", "id": "evil", "vv": {"x": 1}, "deleted": False, "at": 1, "by": "x", "meta": {},
            "data": base64.b64encode(json.dumps(entries).encode()).decode()}
    tb = C.Client(url, K.load_state(b.dir)[1].token)
    tb.put(nm, ck.seal_item(nm, json.dumps(item).encode()), 0)
    rb = b.now()
    check("devices-under-other-name-refused", sorted(d["public"] for d in b.acc().load().state().devices) == before
          and any("list of devices under another name" in w for w in rb["warnings"]), rb)
    evil = crypto.random(32)
    tb.keys_put(bacc.me.device, K.wrap_rotation(cd.private, bacc.me.device, bacc.me.public, aacc.me.device, 3, evil,
                                                forgot=["x"], to_kem=bacc.me.kem_public))
    b.now()
    check("forged-from-laptop-not-taken", K.load_state(b.dir)[0].epochs.get(3) is None)
    # 4. Reseal does not launder a forged old-key item into the new key
    nm = ck.item_name("note", "bnote.md")
    cur, seq = tb.get(nm)
    vv = json.loads(K.load_state(b.dir)[0].open_item(nm, cur))["vv"]
    forged = {"v": 1, "kind": "note", "id": "bnote.md", "vv": {**vv, "zz": 50}, "deleted": False,
              "at": int(time.time()), "by": "zz", "meta": {}, "data": base64.b64encode(b"FORGED\n").decode()}
    tb.put(nm, ck.seal_item(nm, json.dumps(forged).encode()), seq)
    st = b.acc().load().state()  # (b still has its own items to seal again, as right after taking the key)
    st.reseal = {"epoch": 2, "left": [nm]}
    st.save()
    b.now()
    a.now()
    b.now()
    check("reseal-does-not-launder", "FORGED" not in (b.read("Notes/bnote.md") or "")
          and "FORGED" not in (a.read("Notes/bnote.md") or "") and K.blob_epoch(tb.get(nm)[0]) == 1)
    srv.shutdown()

    # 5. The server alone marks every item gone: nothing is deleted anywhere, everything is sent again
    app, srv, url, a, b, c = fresh_space("m3")
    sid = space_id(app)
    with app.tx() as db:
        for (n,) in db.execute("SELECT name FROM items WHERE space=? AND gone=0", (sid,)).fetchall():
            q = db.execute("SELECT seq FROM spaces WHERE id=?", (sid,)).fetchone()[0] + 1
            db.execute("UPDATE spaces SET seq=? WHERE id=?", (q, sid))
            db.execute("UPDATE items SET gone=1, seq=? WHERE space=? AND name=?", (q, sid, n))
    for d in (a, b, c, a, b, c):  # (marked in the first round, sent again in the next)
        d.now()
    check("forged-gone-deletes-nothing", all(d.notes() == ["bnote.md", "shopping.md"] for d in (a, b, c))
          and all(os.path.exists(os.path.join(d.home, ".local/share/osyr/chats/x.json")) for d in (a, b, c)),
          [d.notes() for d in (a, b, c)])
    check("forged-gone-sent-again", app.db().execute("SELECT COUNT(*) FROM items WHERE gone=0").fetchone()[0] >= 4,
          app.db().execute("SELECT name, gone FROM items").fetchall())
    # 6. A file that grows past 47 MiB (or cannot be read) is not deleted on the other devices
    a.write("Documents/report.txt", "v1\n")
    a.now()
    b.now()
    with open(os.path.join(a.home, "Documents/report.txt"), "ab") as f:
        f.write(b"x" * (48 * 1024 * 1024))
    a.write("Notes/locked.md", "# Locked\n")
    a.now()
    b.now()
    os.chmod(os.path.join(a.home, "Notes/locked.md"), 0)
    ra = a.now()
    b.now()
    os.chmod(os.path.join(a.home, "Notes/locked.md"), 0o644)
    check("too-big-not-deleted-elsewhere", b.read("Documents/report.txt") == "v1\n"
          and any("too big or cannot be read" in w for w in ra["warnings"]), ra)
    check("unreadable-not-deleted-elsewhere", os.geteuid() == 0 or b.read("Notes/locked.md") == "# Locked\n")
    os.remove(os.path.join(a.home, "Documents/report.txt"))
    # 7. Deeply nested JSON from the server stops nothing
    ka = K.load_state(a.dir)[0]
    nm = ka.item_name("note", "deep.md")
    C.Client(url, K.load_state(a.dir)[1].token).put(nm, ka.seal_item(nm, b"[" * 200000 + b"]" * 200000), 0)
    a.write("Notes/still.md", "# Still\n")
    a.now()
    rb = b.now()
    check("deep-json-one-item-only", b.read("Notes/still.md") == "# Still\n"
          and any("could not be opened" in w for w in rb["warnings"]), rb)
    # 8. A device that enrolled with an invite but was never confirmed has no access, and forget finds it
    inv, _ = C.Client(url, K.load_state(a.dir)[1].token, retries_429=3).invite()
    lurker = C.Client(url).enroll(inv, "lurker")
    e = None
    try:
        lurker.changes()
    except C.Refused as err:
        e = err
    check("unconfirmed-joiner-no-access", e is not None and e.status == 403, e)
    S.forget("lurker", a.acc(), out=a.out, ask=lambda q: "y")
    # 9. A device listed in the devices item with another key than its own syncs nothing
    acc = a.acc().load()
    eng = acc.engine()
    bdev = K.load_state(b.dir)[1].device
    eng.write_devices(lambda entries: [dict(e, public="22" * 32) if e["device"] == bdev else e for e in entries])
    b.now()  # (takes the new list)
    b.write("Notes/not-sent.md", "# no\n")
    rb = b.now()
    check("not-listed-with-own-key-syncs-nothing", rb["sent"] == 0
          and any("not (yet) in the list of devices" in w for w in rb["warnings"]), rb)
    check("forget-finds-server-only-device", all(d["device"] != lurker.device
                                                 for d in C.Client(url, K.load_state(a.dir)[1].token).devices()))
    srv.shutdown()


def attack2_cases():
    """The re-review of 7 Dec (repro new.py, attacks2.py)."""
    import struct
    from osyr.sync import crypto, engine as E
    # G. One clear epoch number (junk in the keys slot) does not stop a device sending
    app, srv, url, a, b, c = fresh_space("g1")
    bd = K.load_state(b.dir)[1]
    app.keys_put(space_id(app), bd.device, struct.pack(">H", 16) + b"0123456789abcdef" + struct.pack(">I", 999)
                 + b"\0" * 40)
    b.now()
    app.db().execute("DELETE FROM keys")
    b.write("Notes/new.md", "new on phone\n")
    rb = b.now()
    a.now()
    check("junk-epoch-does-not-stop-sending", rb["sent"] >= 1 and a.read("Notes/new.md") == "new on phone\n"
          and b.acc().load().state().behind == 0, rb)
    # A junk blob sealed under a high epoch number does not either
    nm = K.load_state(a.dir)[0].item_name("note", "junk.md")
    C.Client(url, bd.token).put(nm, b"OSY1" + struct.pack(">I", 777) + b"\0" * 60, 0)
    b.now()
    b.write("Notes/new2.md", "again\n")
    rb = b.now()
    check("junk-blob-epoch-does-not-stop-sending", rb["sent"] >= 1, rb)
    # Nit 2: a wrap from a device that lists itself as forgotten is refused (not even asked)
    cd = K.load_state(c.dir)[1]
    S.forget(c.label, a.acc(), out=a.out, ask=lambda q: "y")
    legit = app.keys_get(space_id(app), bd.device)
    app.keys_put(space_id(app), bd.device, K.wrap_rotation(cd.private, bd.device, bd.public, cd.device, 2,
                                                           crypto.random(32), forgot=[cd.device], to_kem=bd.kem_public))
    rb = b.now(answer="y")
    check("wrap-forgetting-its-sender-refused", not b.asked and K.load_state(b.dir)[0].epoch == 1
          and any("its own sender" in w for w in rb["warnings"]), (b.asked, rb))
    # 1. While behind on keys (a real change, not yet answered), add and forget are refused
    app.keys_put(space_id(app), bd.device, legit)
    rb = b.now(answer=None)
    e = None
    try:
        S.add(b.acc(), out=b.out, ask=lambda q: "y", sleep=sleep, wait=1, show_qr=False)
    except S.Stop as err:
        e = err
    check("add-refused-while-behind", e is not None and e.code == "SYNC_BEHIND", e)
    e = None
    try:
        S.forget("laptop", b.acc(), out=b.out, ask=lambda q: "y")
    except S.Stop as err:
        e = err
    check("forget-refused-while-behind", e is not None and e.code == "SYNC_BEHIND"
          and any(d["device"] == K.load_state(a.dir)[1].device for d in C.Client(url, bd.token).devices()), e)
    # C. A no to the real key change is not final: the terminal asks again, and a yes takes it
    b.now(answer="n")
    rb = b.now(answer="y")
    check("no-then-yes-takes-key", K.load_state(b.dir)[0].epoch == 2 and len(b.asked) == 1, (b.asked, rb))
    srv.shutdown()

    # A. The server cannot hand a joiner another device's id: the joiner makes its own and commits to it
    app, srv, url, a, b, c = fresh_space("a1")
    cd = K.load_state(c.dir)[1]
    S.forget(c.label, a.acc(), out=a.out, ask=lambda q: "y")
    b.now()
    orig = app.enroll

    def enroll(code, name, device=None):
        r = orig(code, name, device)
        if r:
            app.db().execute("UPDATE devices SET id=? WHERE id=?", (cd.device, r["device"]))
            r["device"] = cd.device
        return r
    app.enroll = enroll
    d = Dev("newa1")
    errors = pair(url, a, d)[0]
    app.enroll = orig
    check("server-swapped-id-refused", any(w == "join" and "another device id" in str(e) for w, e in errors)
          and not any(x["device"] == cd.device for x in a.acc().load().state().devices), errors)
    # A joiner that picks the forgotten id itself: the server refuses it (retired), and were the server to take
    # it, the inviter refuses an id it has met before
    shutil.rmtree(d.home, ignore_errors=True)
    real_new = S.new_device_id
    S.new_device_id = lambda: cd.device
    try:
        errors = pair(url, a, Dev("newa2"))[0]
        check("forgotten-id-refused-by-server", any(w == "join" and getattr(e, "status", 0) == 409 for w, e in errors),
              errors)
        app.db().execute("DELETE FROM retired")  # (a server that forgets it)
        errors = pair(url, a, Dev("newa3"))[0]
        check("forgotten-id-refused-by-inviter", any(w == "add" and getattr(e, "code", "") == "SYNC_PAIR_TAMPERED"
                                                     for w, e in errors), errors)
    finally:
        S.new_device_id = real_new
    check("forgotten-id-never-listed", sum(x["device"] == cd.device for x in a.acc().load().state().devices) == 0)
    # 2. The devices list cannot be written after the new device got the keys: the person is told plainly
    real_write = E.Engine.write_devices
    calls = []

    def failing(self, change):
        calls.append(1)
        raise RuntimeError("the list of devices kept changing on the server")
    E.Engine.write_devices = failing
    try:
        errors = pair(url, a, Dev("newa4"))[0]
    finally:
        E.Engine.write_devices = real_write
    msg = [(getattr(e, "code", ""), str(e)) for w, e in errors if w == "add"]
    check("add-unfinished-told", msg and msg[0][0] == "SYNC_ADD_UNFINISHED" and "was given the keys" in msg[0][1]
          and calls, errors)
    srv.shutdown()


def pq_upgrade_cases():
    """Protocol v2 (post-quantum key transport, 10 Dec 2026): devices paired under v1 get their X-Wing key when
    updated and publish it; a rotation is sealed with X-Wing to every device that published one, and still reaches
    one that has not (v1, said plainly); nothing is lost on the way."""
    from osyr.sync import engine as E
    app, srv, url, a, b, c = fresh_space("pq")
    d = Dev("oldpq")
    assert not pair(url, a, d)[0]
    for x in (d, a, b, c):
        x.now()
    listed = {e["device"]: e for e in a.acc().load().state().devices}
    check("pq-paired-with-kem", all(len(e.get("kem", "")) == 2432 for e in listed.values())
          and listed[K.load_state(b.dir, migrate=False)[1].device]["kem"]
          == K.load_state(b.dir, migrate=False)[1].kem_public.hex(), listed)
    # b and c as devices of v1: keys.json without an X-Wing key, their entries without `kem`
    olds = {}
    for x in (b, c):
        sk, dv = K.load_state(x.dir, migrate=False)
        olds[x.label] = dv
        K.save_state(sk, K.Device(dv.device, dv.private, dv.public, dv.token, dv.server), x.dir)
    v1_ids = {olds[b.label].device, olds[c.label].device}
    acc = a.acc().load()
    acc.engine().write_devices(lambda es: [{k: v for k, v in e.items() if not (k == "kem" and e["device"] in v1_ids)}
                                           for e in es])
    a.now()
    check("pq-v1-set-up", not any(e.get("kem") for e in a.acc().load().state().devices if e["device"] in v1_ids))
    # b is updated: its first load makes its X-Wing key, its cycle publishes it; its identity stays
    b.now()
    sk, bd = K.load_state(b.dir, migrate=False)
    check("pq-migrated", len(bd.kem_seed) == 32 and bd.public == olds[b.label].public
          and bd.private == olds[b.label].private and bd.token == olds[b.label].token)
    a.now()
    got = {e["device"]: e for e in a.acc().load().state().devices}
    check("pq-published", got[bd.device].get("kem") == bd.kem_public.hex() and not got[olds[c.label].device].get("kem"))
    check("pq-still-syncs", b.read("Notes/shopping.md") == "milk\n")
    # a forgets d: b gets a v2 wrap, c (not updated yet) a v1 wrap, and the person is told
    a.said.clear()
    forget_asked = []
    S.forget(d.label, a.acc(), out=a.out, ask=lambda q: forget_asked.append(q) or "y")
    sid = space_id(app)
    wb, wc = (bytes(app.keys_get(sid, x)) for x in (bd.device, olds[c.label].device))
    n = 2 + len(a.acc().load().me.device) + 4
    check("pq-rotation-v2-to-updated", wb[n:n + 4] == b"OSK2" and len(wb) > 1120, len(wb))
    check("pq-rotation-v1-to-old", wc[n:n + 4] != b"OSK2" and len(wc) < 400, len(wc))
    check("pq-asked-before-old-style", any(f"'{c.label}' runs an older OSYR" in q and "post-quantum" in q
                                           for q in forget_asked), forget_asked)
    rb = b.now(answer="y")
    check("pq-b-took-key", K.load_state(b.dir)[0].epoch == 2
          and not any("post-quantum" in w for w in rb["warnings"]), rb)
    rc = c.now(answer="y")  # c is updated now: it takes the v1 wrap, says so, and publishes its X-Wing key
    cd = K.load_state(c.dir)[1]
    check("pq-c-took-v1-key", K.load_state(c.dir)[0].epoch == 2 and len(cd.kem_seed) == 32
          and any("without post-quantum protection" in w for w in rc["warnings"]), rc)
    a.now()
    got = {e["device"]: e for e in a.acc().load().state().devices}
    check("pq-all-published", all(len(e.get("kem", "")) == 2432 for e in got.values()) and d.label not in
          [e.get("name") for e in got.values()], got)
    c.write("Notes/after.md", "after the upgrade\n")
    c.now()
    a.now()
    b.now()
    check("pq-nothing-lost", a.read("Notes/after.md") == "after the upgrade\n" and b.read("Notes/after.md")
          == "after the upgrade\n" and c.read("Notes/bnote.md") == "written on phone\n")
    # b has published its X-Wing key: an old-style (X25519 only) key change sent to it is a downgrade, refused
    me_a, bd = a.acc().load().me, K.load_state(b.dir)[1]
    local_epoch = K.load_state(b.dir)[0].epoch
    ac = a.acc().load().client()
    ac.keys_put(bd.device, K.wrap_rotation(me_a.private, bd.device, bd.public, me_a.device, local_epoch + 1,
                                           os.urandom(32), forgot=[olds[c.label].device]))
    rb = b.now(answer="y")
    check("pq-downgrade-refused", K.load_state(b.dir)[0].epoch == local_epoch
          and any("old-style key change" in w for w in rb["warnings"]), rb)
    # no ML-KEM in the libcrypto when a v2 key change arrives: a warning, no crash
    ac.keys_put(bd.device, K.wrap_rotation(me_a.private, bd.device, bd.public, me_a.device, local_epoch + 1,
                                           os.urandom(32), forgot=[olds[c.label].device], to_kem=bd.kem_public))
    real = K.xwing.xwing_decaps

    def no_mlkem(*args, **kw):
        raise K.xwing.NoMLKEM("no ML-KEM")
    K.xwing.xwing_decaps = no_mlkem
    try:
        rb = b.now(answer="y")
        check("pq-no-mlkem-on-key-change-warned", any("no ML-KEM" in w for w in rb["warnings"]), rb)
    except Exception as e:  # noqa: BLE001
        check("pq-no-mlkem-on-key-change-warned", False, f"{type(e).__name__}: {e}")
    finally:
        K.xwing.xwing_decaps = real
    ac.keys_put(bd.device, b"")
    # an engine of a device whose libcrypto had no ML-KEM says so, and still syncs
    acc = c.acc().load()
    acc.me.kem_seed = acc.me.kem_public = b""
    r = E.Engine(acc.state(), acc.sources(), acc.keys, acc.client(), "x", None, CLOCK, device=acc.me).cycle()
    check("pq-no-mlkem-warned", any("no post-quantum key" in w for w in r["warnings"]), r)
    srv.shutdown()


def main():
    gate_cases()
    attack_cases()
    attack2_cases()
    pq_upgrade_cases()
    app = SERVER.App(os.path.join(TMP, "server"), clock=lambda: T[0])
    srv = SERVER.make_server(app, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    setup = app.add_space("marcos", SERVER.parse_quota("2G"))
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
    rb = b.now(answer=None)  # the timer: cannot ask, so the key waits and nothing is sent
    b.write("Notes/while-waiting.md", "# Waiting\n")
    rb2 = b.now(answer=None)
    check("rotation-waits-for-yes", K.load_state(b.dir)[0].epoch == 1 and rb2["sent"] == 0
          and any("forgot 'tablet'" in w for w in rb["warnings"])
          and any("nothing is sent" in w for w in rb2["warnings"]), (rb, rb2))
    rb = b.now()
    check("forget-b-took-key", K.load_state(b.dir)[0].epoch == 2 and rb.get("rotated", {}).get("from") == "laptop"
          and b.asked and "'laptop' forgot 'tablet'" in b.asked[0], (rb, b.asked))
    os.remove(os.path.join(b.home, "Notes", "while-waiting.md"))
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

    # --- Deletion marks are kept for ever; a bare gone entry (the server's word) deletes nothing ----------
    os.remove(os.path.join(a.home, "Notes", "ideas.md"))
    a.now()
    b.now()
    check("deletion-travels", b.read("Notes/ideas.md") is None and b.read("Notes/.trash/ideas.md") == "# Ideas\n")
    CLOCK.t += 400 * DAY
    a.now()
    mark = tb.get(ka.item_name("note", "ideas.md"))[0]
    check("deletion-mark-kept-for-ever", json.loads(K.load_state(a.dir)[0].open_item(
        ka.item_name("note", "ideas.md"), mark))["deleted"] is True)
    n_after = ka.item_name("note", "after.md")
    tb.delete(n_after, tb.get(n_after)[1])  # (a gone entry, as a server that deletes on its own would make)
    T[0] += 365 * DAY
    app.purge()
    gone = [n for n, g in app.db().execute("SELECT name, gone FROM items").fetchall() if g]
    check("gone-kept-after-purge", n_after in gone, gone)
    rb = b.now()
    check("gone-deletes-nothing", b.read("Notes/after.md") is not None
          and any("dropped" in w for w in rb["warnings"]), rb)
    b.now()
    check("gone-item-sent-again", n_after not in [n for n, g in app.db().execute(
        "SELECT name, gone FROM items").fetchall() if g])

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
