#!/usr/bin/env python3
"""OSYR — the sync engine (osyr/sync/engine.py, sources.py, state.py) with simulated devices.

Usage: tests/sync_engine_cases.py     prints the cases that fail; exit code 1 if any.
Two and three devices, each with its own temporary home, and one in-memory server with the semantics of
docs/SYNC-PROTOCOL.md section 3 (a seq per space, If-Seq, 409, gone entries). Items are sealed with a fake
sealer (HMAC-checked, readable): keys.py and client.py are tested on their own. The notes and the agenda are
read and written with the real Falken applications: the copy OSYR carries, or $FALKEN (a Falken checkout).
"""
import base64
import contextlib
import hashlib
import hmac
import json
import os
import re
import shutil
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr")
if os.environ.get("FALKEN"):
    os.environ["OSYR_FALKEN"] = os.path.join(os.environ["FALKEN"], "reference", "python")
    os.environ["FALKEN_APPS"] = os.path.join(os.environ["FALKEN"], "apps")
else:
    os.environ.pop("OSYR_FALKEN", None)
    os.environ.pop("FALKEN_APPS", None)
for var in ("NOTES_DIR", "AGENDA_DIR", "DOCUMENTS_DIR", "XDG_DATA_HOME"):
    os.environ.pop(var, None)
TMP = os.path.realpath(tempfile.mkdtemp(prefix="osyr-sync-engine-"))
os.environ["HOME"] = TMP
sys.dont_write_bytecode = True
sys.path.insert(0, LIB)
from osyr.sync import engine, sources, state  # noqa: E402

FAILED = []
TOTAL = 0
DAY = 86400


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {str(detail)[:600]}")


# --- Fakes: the server, the client, the sealer, the clock ------------------------------------------

class Conflict(Exception):
    def __init__(self, seq):
        super().__init__(f"409 (seq {seq})")
        self.seq = seq


class NotFound(Exception):
    pass


class BadData(Exception):
    pass


class Server:
    """One space: {name: [blob, seq]}, gone names with their seq, one seq for the whole space."""

    def __init__(self):
        self.items, self.gone, self.seq = {}, {}, 0
        self.hide = set()   # names held back: not in the changes, 404 on get

    def bump(self):
        self.seq += 1
        return self.seq

    def replay(self, name, blob):
        """The server puts back an old blob it kept (a new seq, as if it had been written again)."""
        self.items[name] = [blob, self.bump()]


class Client:
    Conflict, NotFound = Conflict, NotFound

    def __init__(self, server):
        self.s = server
        self.puts = 0

    def changes(self, since, limit):
        rows = [(seq, n, False) for n, (_, seq) in self.s.items.items() if n not in self.s.hide]
        rows += [(seq, n, True) for n, seq in self.s.gone.items()]
        rows = sorted(r for r in rows if r[0] > since)
        page = rows[:limit]
        return {"seq": self.s.seq, "more": len(rows) > limit,
                "items": [{"name": n, "seq": seq, "size": 0, "gone": g} for seq, n, g in page]}

    def get(self, name):
        if name not in self.s.items or name in self.s.hide:
            raise NotFound(name)
        blob, seq = self.s.items[name]
        return blob, seq

    def put(self, name, data, if_seq):
        # (as the real server: a gone name still exists, recreating it takes the seq of its mark)
        now = self.s.items[name][1] if name in self.s.items else self.s.gone.get(name, 0)
        if now != if_seq:
            raise Conflict(now)
        self.puts += 1
        self.s.items[name] = [data, self.s.bump()]
        self.s.gone.pop(name, None)
        return self.s.seq

    def delete(self, name, if_seq):
        self.deletes = getattr(self, "deletes", 0) + 1
        if name not in self.s.items:
            raise NotFound(name)
        if self.s.items[name][1] != if_seq:
            raise Conflict(self.s.items[name][1])
        del self.s.items[name]
        self.s.gone[name] = self.s.bump()
        return self.s.gone[name]


class Crashing(Client):
    """Cuts the cycle (as a power cut would) after n successful sends."""

    def __init__(self, server, n):
        super().__init__(server)
        self.n = n

    def put(self, name, data, if_seq):
        if self.puts >= self.n:
            raise KeyboardInterrupt("power cut")
        return super().put(name, data, if_seq)


class Sealer:
    BadData = BadData
    KEY = b"k" * 32

    def item_name(self, kind, iid):
        return hmac.new(self.KEY, f"{kind}\0{iid}".encode(), hashlib.sha256).hexdigest()[:32]

    def seal_item(self, name, plaintext):
        return b"FAKE" + hmac.new(self.KEY, name.encode() + plaintext, hashlib.sha256).digest()[:16] + plaintext

    def open_item(self, name, blob):
        tag, pt = blob[4:20], blob[20:]
        if blob[:4] != b"FAKE" or not hmac.compare_digest(
                tag, hmac.new(self.KEY, name.encode() + pt, hashlib.sha256).digest()[:16]):
            raise BadData("does not open")
        return pt


SEALER = Sealer()


class Clock:
    def __init__(self):
        self.t = time.time() + 60

    def __call__(self):
        return self.t


NAMES = {}


class Device:
    def __init__(self, label, server, clock):
        self.label = label
        self.home = os.path.join(TMP, label)
        self.notes = os.path.join(self.home, "Notes")
        self.docs = os.path.join(self.home, "Documents")
        self.cal = os.path.join(self.home, "Calendar")
        self.data = os.path.join(self.home, ".local", "share", "osyr")
        for d in (self.notes, self.docs, self.cal, self.data):
            os.makedirs(d, exist_ok=True)
        self.server, self.clock = server, clock
        self.state_path = os.path.join(self.data, "sync", "state.json")
        self.id = hashlib.sha256(label.encode()).hexdigest()[:16]
        self.state = state.State.load(self.state_path, device=self.id)
        NAMES[self.id] = label
        self.client = Client(server)

    def sources(self):
        return {s.kind: s for s in (sources.NotesSource(self.notes), sources.DocumentsSource(self.docs),
                                    sources.EventsSource(self.cal), sources.ChatsSource(os.path.join(self.data, "chats")),
                                    sources.MemorySource(os.path.join(self.data, "memory.json")))}

    def cycle(self, client=None):
        self.state = state.State.load(self.state_path, device=self.id)  # (as a new process would)
        e = engine.Engine(self.state, self.sources(), SEALER, client or self.client, self.label, NAMES.get, self.clock)
        return e.cycle()

    def write(self, rel, text, mtime=None):
        p = os.path.join(self.home, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        if mtime:
            os.utime(p, (mtime, mtime))

    def read(self, rel):
        try:
            with open(os.path.join(self.home, rel), encoding="utf-8", newline="") as f:
                return f.read()
        except OSError:
            return None

    def notes_here(self):
        return sorted(n for n in os.listdir(self.notes) if not n.startswith("."))


def server_items(server):
    """The opened items on the server: {(kind, id): item}."""
    out = {}
    for name, (blob, _) in server.items.items():
        d = json.loads(SEALER.open_item(name, blob))
        out[(d["kind"], d["id"])] = d
    return out


def seal_item(kind, iid, data, by="evil", vv=None, deleted=False):
    item = {"v": 1, "kind": kind, "id": iid, "vv": vv or {by: 1}, "deleted": deleted, "at": int(time.time()),
            "by": by, "meta": {}}
    if not deleted:
        item["data"] = base64.b64encode(data).decode()
    name = SEALER.item_name(kind, iid)
    return name, SEALER.seal_item(name, json.dumps(item).encode())


def client_deletes(dev):
    return getattr(dev.client, "deletes", 0)


def fresh(*labels):
    server, clock = Server(), Clock()
    for label in labels:
        shutil.rmtree(os.path.join(TMP, label), ignore_errors=True)
    return server, clock, [Device(label, server, clock) for label in labels]


CAL_HEAD = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Test//EN\r\nX-WR-CALNAME:Home\r\n"
            "BEGIN:VTIMEZONE\r\nTZID:Europe/Madrid\r\nBEGIN:STANDARD\r\nDTSTART:19701025T030000\r\n"
            "TZOFFSETFROM:+0200\r\nTZOFFSETTO:+0100\r\nEND:STANDARD\r\nEND:VTIMEZONE\r\n")


def vevent(uid, summary, start="20261210T100000", rid=None):
    lines = ["BEGIN:VEVENT", f"UID:{uid}", f"SUMMARY:{summary}", f"DTSTART:{start}"]
    if rid:
        lines.append(f"RECURRENCE-ID:{rid}")
    return "\r\n".join(lines + ["BEGIN:VALARM", "ACTION:DISPLAY", "TRIGGER:-PT15M", "END:VALARM", "END:VEVENT"]) + "\r\n"


def calendar(*events):
    return CAL_HEAD + "".join(events) + "END:VCALENDAR\r\n"


def versions_text(dev):
    folder = os.path.join(dev.cal, ".versions")
    out = ""
    for f in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        with open(os.path.join(folder, f), encoding="utf-8") as fh:
            out += fh.read()
    return out


# --- Cases ----------------------------------------------------------------------------------------

def notes_travel():
    server, clock, (a, b) = fresh("a1", "b1")
    a.write("Notes/shopping.md", "# Shopping\n\nmilk\n")
    r = a.cycle()
    check("new-note-sent", r["sent"] >= 1 and not r["warnings"], r)
    r = b.cycle()
    check("new-note-travels", b.read("Notes/shopping.md") == "# Shopping\n\nmilk\n" and r["received"] == 1, r)
    check("server-sees-no-names", all(len(n) == 32 for n in server.items)
          and all(b"shopping" not in name.encode() for name in server.items), list(server.items))
    check("state-file-private", oct(os.stat(b.state_path).st_mode & 0o777) == "0o600"
          and oct(os.stat(os.path.dirname(b.state_path)).st_mode & 0o777) == "0o700")
    b.write("Notes/shopping.md", "# Shopping\n\nmilk\nbread\n")
    b.cycle()
    r = a.cycle()
    check("edit-travels", a.read("Notes/shopping.md") == "# Shopping\n\nmilk\nbread\n" and not r["conflicts"], r)
    kept = os.listdir(os.path.join(a.notes, ".versions", "shopping"))
    check("edit-keeps-version-before", len(kept) == 1, kept)
    r1, r2 = a.cycle(), b.cycle()
    check("quiet-when-nothing-changed", r1["sent"] == r2["sent"] == r1["received"] == r2["received"] == 0
          and not r1["warnings"] and not r2["warnings"], (r1, r2))
    # A document in a folder of its own
    a.write("Documents/Work/report.md", "report")
    a.cycle()
    b.cycle()
    check("document-travels", b.read("Documents/Work/report.md") == "report")


def same_note_both():
    server, clock, (a, b) = fresh("a2", "b2")
    a.write("Notes/plan.md", "# Plan\n\nstart\n")
    a.cycle()
    b.cycle()
    a.write("Notes/plan.md", "# Plan\n\nfrom A\n")
    b.write("Notes/plan.md", "# Plan\n\nfrom B\n")
    a.cycle()
    rb = b.cycle()
    a.cycle()
    b.cycle()
    copy = "plan (from a2).md"
    check("conflict-both-kept-b", b.read("Notes/plan.md") == "# Plan\n\nfrom B\n"
          and b.read(f"Notes/{copy}") == "# Plan\n\nfrom A\n", b.notes_here())
    check("conflict-both-kept-a", a.read("Notes/plan.md") == "# Plan\n\nfrom B\n"
          and a.read(f"Notes/{copy}") == "# Plan\n\nfrom A\n", a.notes_here())
    check("conflict-reported", [c["copy"] for c in rb["conflicts"]] == [copy]
          and state.State.load(b.state_path).notices[0]["from"] == "a2", rb)
    check("conflict-a-version-kept", len(os.listdir(os.path.join(a.notes, ".versions", "plan"))) == 1)
    r1, r2 = a.cycle(), b.cycle()
    check("conflict-settles", not r1["conflicts"] and not r2["conflicts"] and r1["sent"] == r2["sent"] == 0, (r1, r2))


def deletions():
    server, clock, (a, b, c) = fresh("a3", "b3", "c3")
    a.write("Notes/old.md", "# Old\n")
    a.write("Notes/keep.md", "# Keep\n")
    for d in (a, b, c):
        d.cycle()
    os.remove(os.path.join(a.notes, "old.md"))
    r = a.cycle()
    check("deletion-sent", r["sent"] == 1, r)
    r = b.cycle()
    check("deletion-travels", b.read("Notes/old.md") is None and b.read("Notes/.trash/old.md") == "# Old\n"
          and r["deleted"] == 1, r)
    r = c.cycle()  # away all this time
    check("away-device-no-resurrection", c.read("Notes/old.md") is None and c.read("Notes/keep.md") == "# Keep\n"
          and ("note", "old.md") in server_items(server) and server_items(server)[("note", "old.md")]["deleted"], r)
    # Deletion marks are kept for ever (no DELETE on the server): a device away a year does not bring it back
    a.write("Notes/gone.md", "# Gone\n")
    for d in (a, b, c):
        d.cycle()
    os.remove(os.path.join(a.notes, "gone.md"))
    a.cycle()
    clock.t += 400 * DAY
    a.cycle()
    name = SEALER.item_name("note", "gone.md")
    check("tombstone-kept-for-ever", server_items(server)[("note", "gone.md")]["deleted"] and name not in server.gone
          and client_deletes(a) == 0)
    r = c.cycle()
    check("away-year-no-resurrection", c.read("Notes/gone.md") is None and c.read("Notes/.trash/gone.md") == "# Gone\n", r)
    # Changed on the away device after it was deleted elsewhere: the change is kept and sent again
    b.write("Notes/gone2.md", "# Gone2\n")
    for d in (a, b, c):
        d.cycle()
    os.remove(os.path.join(b.notes, "gone2.md"))
    b.cycle()
    c.write("Notes/gone2.md", "# Gone2\n\nedited while away\n")
    c.cycle()
    a.cycle()
    check("edit-beats-delete", a.read("Notes/gone2.md") == "# Gone2\n\nedited while away\n", a.notes_here())


def agenda():
    server, clock, (a, b) = fresh("a4", "b4")
    a.write("Calendar/agenda.ics", calendar(vevent("e1@x", "Dentist"), vevent("e2@x", "Meeting"),
                                            vevent("e2@x", "Meeting moved", "20261211T100000", "20261210T100000")))
    a.cycle()
    b.cycle()
    have = b.sources()["event"].list()
    check("events-travel", set(have) == {"e1@x", "e2@x", "e2@x;RECURRENCE-ID=20261210T100000"}, list(have))
    # Two different events changed on two devices
    text_a = a.read("Calendar/agenda.ics").replace("SUMMARY:Dentist", "SUMMARY:Dentist at five")
    text_b = b.read("Calendar/agenda.ics").replace("SUMMARY:Meeting\r\n", "SUMMARY:Meeting with Ana\r\n")
    a.write("Calendar/agenda.ics", text_a)
    b.write("Calendar/agenda.ics", text_b)
    a.cycle()
    b.cycle()
    a.cycle()
    for d in (a, b):
        t = d.read("Calendar/agenda.ics")
        check(f"two-events-both-survive-{d.label}", "Dentist at five" in t and "Meeting with Ana" in t
              and "Meeting moved" in t and t.count("BEGIN:VEVENT") == 3, t)
    t = a.read("Calendar/agenda.ics")  # (the calendar's own parts are A's: B never had them)
    check("calendar-other-parts-kept", "TZID:Europe/Madrid" in t and "X-WR-CALNAME:Home" in t
          and t.index("X-WR-CALNAME") < t.index("BEGIN:VTIMEZONE") < t.index("UID:e1@x") < t.index("UID:e2@x"), t)
    ea, eb = a.sources()["event"].list(), b.sources()["event"].list()
    check("two-events-same-on-both", {k: v.content for k, v in ea.items()} == {k: v.content for k, v in eb.items()})
    # The same event changed on both: the later change wins, the other in .versions
    now = time.time()
    a.write("Calendar/agenda.ics", a.read("Calendar/agenda.ics").replace("Dentist at five", "Dentist A"), now - 100)
    b.write("Calendar/agenda.ics", b.read("Calendar/agenda.ics").replace("Dentist at five", "Dentist B"), now - 50)
    a.cycle()
    rb = b.cycle()
    a.cycle()
    for d in (a, b):
        t = d.read("Calendar/agenda.ics")
        check(f"same-event-later-wins-{d.label}", "Dentist B" in t and "Dentist A" not in t
              and "Meeting with Ana" in t, t)
        check(f"same-event-loser-in-versions-{d.label}", "Dentist A" in versions_text(d))
    check("same-event-conflict-reported", [c["kind"] for c in rb["conflicts"]] == ["event"], rb)
    # The event's own LAST-MODIFIED says which change is later, not the file's time
    lm = "LAST-MODIFIED:{}\r\nSUMMARY:Meeting with Ana"
    a.write("Calendar/agenda.ics", a.read("Calendar/agenda.ics").replace("SUMMARY:Meeting with Ana",
            lm.format("20261207T120000Z").replace("Ana", "Ana at noon")), now - 10)
    b.write("Calendar/agenda.ics", b.read("Calendar/agenda.ics").replace("SUMMARY:Meeting with Ana",
            lm.format("20261207T090000Z").replace("Ana", "Ana at nine")), now - 1)
    a.cycle()
    b.cycle()
    a.cycle()
    for d in (a, b):
        t = d.read("Calendar/agenda.ics")
        check(f"event-last-modified-wins-{d.label}", "Ana at noon" in t and "Ana at nine" not in t, t)
    # Deleting an event elsewhere takes out only that one
    t = b.read("Calendar/agenda.ics")
    start = t.index("BEGIN:VEVENT\r\nUID:e1@x")
    b.write("Calendar/agenda.ics", t[:start] + t[t.index("END:VEVENT\r\n", start) + 12:])
    b.cycle()
    a.cycle()
    t = a.read("Calendar/agenda.ics")
    check("event-deletion-travels", "Dentist" not in t and t.count("BEGIN:VEVENT") == 2 and "TZID" in t, t)


def replay_and_holdback():
    server, clock, (a, b) = fresh("a5", "b5")
    a.write("Notes/n.md", "# N\n\nv1\n")
    a.cycle()
    name = SEALER.item_name("note", "n.md")
    old = server.items[name][0]
    b.cycle()
    a.write("Notes/n.md", "# N\n\nv2\n")
    a.cycle()
    b.cycle()
    server.replay(name, old)
    r = b.cycle()
    check("replay-ignored", b.read("Notes/n.md") == "# N\n\nv2\n" and r["received"] == 0
          and any("older version" in w for w in r["warnings"]), r)
    b.cycle()  # b sends its version again over the replayed one
    check("replay-repaired", json.loads(SEALER.open_item(name, server.items[name][0]))["data"]
          == base64.b64encode(b"# N\n\nv2\n").decode())
    # A blob moved to another name does not open
    other = SEALER.item_name("note", "other.md")
    server.items[other] = [old, server.bump()]
    r = b.cycle()
    check("moved-blob-refused", b.read("Notes/other.md") is None
          and any("could not be opened" in w for w in r["warnings"]), r)
    del server.items[other]
    # Held back: the server leaves a note out of the changes and answers 404
    a.write("Notes/secret-plan.md", "# Plan\n")
    a.cycle()
    server.hide.add(SEALER.item_name("note", "secret-plan.md"))
    r = b.cycle()
    check("held-back-warning", any("holding back" in w and "a5" in w for w in r["warnings"])
          and b.read("Notes/secret-plan.md") is None, r)
    server.hide.clear()
    b.cycle()
    r = b.cycle()
    check("held-back-cleared", b.read("Notes/secret-plan.md") == "# Plan\n"
          and not any("holding back" in w for w in r["warnings"]), r)


def safety():
    server, clock, (a, b) = fresh("a6", "b6")
    outside = os.path.join(TMP, "outside-secret.txt")
    with open(outside, "w") as f:
        f.write("secret")
    os.symlink(outside, os.path.join(a.notes, "link.md"))
    os.symlink(TMP, os.path.join(a.docs, "linked-folder"))
    a.write("Notes/.hidden.md", "hidden")
    a.write("Notes/real.md", "# Real\n")
    a.cycle()
    ids = {i for _, i in server_items(server)}
    check("symlink-not-followed", "link.md" not in ids and not any("linked-folder" in i for i in ids)
          and ".hidden.md" not in ids and "real.md" in ids, ids)
    # A remote item onto a name that is a link here: refused, the link's target untouched
    os.symlink(outside, os.path.join(b.notes, "real.md"))
    r = b.cycle()
    check("no-write-through-link", open(outside).read() == "secret" and os.path.islink(os.path.join(b.notes, "real.md"))
          and r["warnings"], r)
    # Unsafe ids from a remote device
    bad = [("note", "../evil.md"), ("note", "sub/evil.md"), ("note", ".evil.md"), ("doc", "../evil.odt"),
           ("doc", "a/../../evil.odt"), ("doc", "/tmp/evil.odt"), ("doc", "x/.versions/evil.odt"),
           ("chat", "../../evil.json"), ("event", "x\r\nBEGIN:VTODO"), ("memory", "../m")]
    for kind, iid in bad:
        name, blob = seal_item(kind, iid, b"[]" if kind == "chat" else b"evil")
        server.items[name] = [blob, server.bump()]
    r = b.cycle()
    found = [p for p in os.listdir(TMP) if "evil" in p] + [p for p in os.listdir(b.home) if "evil" in p]
    for root, dirs, files in os.walk(TMP):
        found += [f for f in files if "evil" in f]
    check("unsafe-ids-refused", not found and all(any(f"{k} with an unsafe name" in w for w in r["warnings"])
                                                  for k in ("note", "doc", "chat", "event", "memory")), (found, r))
    check("refused-not-held-back", not any("holding back" in w for w in r["warnings"]), r)
    # An event whose content holds more than one event, or another id
    name, blob = seal_item("event", "e9@x", (vevent("e9@x", "ok") + vevent("other@x", "smuggled")).encode())
    server.items[name] = [blob, server.bump()]
    name, blob = seal_item("event", "e8@x", vevent("e7@x", "wrong id").encode())
    server.items[name] = [blob, server.bump()]
    r = b.cycle()
    t = b.read("Calendar/agenda.ics") or ""
    check("event-content-checked", "smuggled" not in t and "wrong id" not in t, (t, r))
    # A memory note with a password is not saved
    text = "my bank password is hunter2"
    name, blob = seal_item("memory", sources.MemorySource.id_of(text),
                           json.dumps({"text": text, "date": "2026-12-07"}).encode())
    server.items[name] = [blob, server.bump()]
    b.cycle()
    check("memory-password-refused", "hunter2" not in (b.read(".local/share/osyr/memory.json") or ""))


def chats_and_memory():
    server, clock, (a, b) = fresh("a7", "b7")
    chat = json.dumps([{"role": "user", "content": "hola"}, {"role": "assistant", "content": "Hola."}])
    a.write(".local/share/osyr/chats/20261207-100000.json", chat)
    a.write(".local/share/osyr/memory.json", json.dumps([{"text": "my sister is called Ana", "date": "2026-12-01"}]))
    b.write(".local/share/osyr/memory.json", json.dumps([{"text": "I live in Madrid", "date": "2026-12-02"}]))
    a.cycle()
    b.cycle()
    a.cycle()
    check("chat-travels", b.read(".local/share/osyr/chats/20261207-100000.json") == chat)
    check("chat-file-private", oct(os.stat(os.path.join(b.data, "chats", "20261207-100000.json")).st_mode & 0o777)
          == "0o600")
    for d in (a, b):
        mem = json.loads(d.read(".local/share/osyr/memory.json"))
        check(f"memory-merged-{d.label}", sorted(m["text"] for m in mem) == ["I live in Madrid", "my sister is called Ana"],
              mem)
    # The same note added on both, another day: kept once
    for d, day in ((a, "2026-12-03"), (b, "2026-12-04")):
        mem = json.loads(d.read(".local/share/osyr/memory.json"))
        d.write(".local/share/osyr/memory.json", json.dumps(mem + [{"text": "I like tea", "date": day}]))
    a.cycle()
    b.cycle()
    a.cycle()
    for d in (a, b):
        mem = json.loads(d.read(".local/share/osyr/memory.json"))
        check(f"memory-same-note-once-{d.label}", [m["text"] for m in mem].count("I like tea") == 1, mem)
    # Forgotten on one: forgotten on the other
    mem = [m for m in json.loads(a.read(".local/share/osyr/memory.json")) if m["text"] != "I live in Madrid"]
    a.write(".local/share/osyr/memory.json", json.dumps(mem))
    a.cycle()
    b.cycle()
    check("memory-forget-travels", "Madrid" not in b.read(".local/share/osyr/memory.json"))
    # The same conversation changed on both (should not happen): both kept
    a.write(".local/share/osyr/chats/20261207-100000.json", chat[:-1] + ', {"role": "user", "content": "A"}]')
    b.write(".local/share/osyr/chats/20261207-100000.json", chat[:-1] + ', {"role": "user", "content": "B"}]')
    a.cycle()
    b.cycle()
    a.cycle()
    names = sorted(os.listdir(os.path.join(a.data, "chats")))
    check("chat-conflict-both-kept", names == ["20261207-100000 (from a7).json", "20261207-100000.json"]
          and sorted(os.listdir(os.path.join(b.data, "chats"))) == names, names)


def crash():
    server, clock, (a, b) = fresh("a8", "b8")
    for k in range(6):
        a.write(f"Notes/n{k}.md", f"# N{k}\n")
    try:
        a.cycle(Crashing(server, 2))
        check("crash-injected", False)
    except KeyboardInterrupt:
        pass
    st = state.State.load(a.state_path)
    check("crash-state-consistent", len(st.of_kind("note")) <= 2 and st.counter >= 2, st.items)
    a.write("Notes/n0.md", "# N0\n\nchanged after the crash\n")
    r = a.cycle()
    check("crash-cycle-again", not r["conflicts"] and r["sent"] in (4, 5)
          and server_items(server)[("note", "n0.md")]["data"] == base64.b64encode(b"# N0\n\nchanged after the crash\n").decode()
          and len([k for k in server_items(server) if k[0] == "note"]) == 6, r)
    # Crash in the middle of the down phase (after writing some, before the state is saved)
    real = sources.NotesSource.write
    calls = {"n": 0}

    def cut(self, iid, content, meta=None):
        calls["n"] += 1
        if calls["n"] == 3:
            real(self, iid, content, meta)
            raise KeyboardInterrupt("power cut after the file, before the state")
        return real(self, iid, content, meta)
    sources.NotesSource.write = cut
    try:
        b.cycle()
        check("crash-down-injected", False)
    except KeyboardInterrupt:
        pass
    finally:
        sources.NotesSource.write = real
    r = b.cycle()
    r2 = a.cycle()
    check("crash-converges", a.notes_here() == b.notes_here() == [f"n{k}.md" for k in range(6)]
          and all(a.read(f"Notes/n{k}.md") == b.read(f"Notes/n{k}.md") for k in range(6))
          and not r["conflicts"] and not r2["conflicts"] and not r2["received"], (r, r2, b.notes_here()))


def three_devices():
    server, clock, devs = fresh("a9", "b9", "c9")
    a, b, c = devs
    a.write("Notes/shared.md", "# Shared\n")
    for d in devs:
        d.cycle()
    for d in devs:
        d.write(f"Notes/from-{d.label}.md", f"# From {d.label}\n")
    a.write("Notes/shared.md", "# Shared\n\nA\n")
    c.write("Notes/shared.md", "# Shared\n\nC\n")
    for _ in range(2):
        for d in devs:
            d.cycle()
    listing = [d.notes_here() for d in devs]
    check("three-same-notes", listing[0] == listing[1] == listing[2] and len(listing[0]) == 5, listing)
    check("three-same-contents", all(a.read(f"Notes/{n}") == b.read(f"Notes/{n}") == c.read(f"Notes/{n}")
                                     for n in listing[0]))
    check("three-both-versions-kept", sorted(a.read(f"Notes/{n}") for n in listing[0] if n.startswith("shared"))
          == ["# Shared\n\nA\n", "# Shared\n\nC\n"], listing[0])
    rs = [d.cycle() for d in devs]
    check("three-quiet", all(r["sent"] == r["received"] == 0 and not r["warnings"] for r in rs), rs)


class BusyAgenda:
    """The Agenda application with a lock() that is always taken by someone else (Falken b8bba24's Busy)."""

    class Busy(Exception):
        pass

    def __init__(self, real):
        self._real = real

    def __getattr__(self, name):
        return getattr(self._real, name)

    @contextlib.contextmanager
    def lock(self):
        raise BusyAgenda.Busy("locked for 10 s")
        yield


def review():
    """The review of 7 Dec: each attack as reproduced, now harmless (fake sealer: no keys, no epochs)."""
    server, clock, (a, b) = fresh("a10", "b10")
    a.write("Notes/one.md", "# One\n")
    a.write("Notes/two.md", "# Two\n")
    a.write(".local/share/osyr/chats/c1.json", "[]")
    a.write(".local/share/osyr/memory.json", json.dumps([{"text": "my dog is Rex", "date": "2026-12-01"}]))
    a.write("Documents/report.txt", "v1\n")
    a.write("Calendar/agenda.ics", calendar(vevent("e1@x", "Dentist"), vevent("e2@x", "Gym")))
    for d in (a, b, a, b):
        d.cycle()
    # 5. The server alone turns every item into a bare gone entry: nothing is deleted, all is sent again
    for name in list(server.items):
        del server.items[name]
        server.gone[name] = server.bump()
    rb = b.cycle()
    ra = a.cycle()
    check("forged-gone-deletes-nothing", a.notes_here() == b.notes_here() == ["one.md", "two.md"]
          and rb["deleted"] == ra["deleted"] == 0 and b.read(".local/share/osyr/chats/c1.json") == "[]"
          and "Rex" in b.read(".local/share/osyr/memory.json") and "Dentist" in b.read("Calendar/agenda.ics")
          and any("dropped" in w for w in rb["warnings"]), (rb, ra))
    b.cycle()
    a.cycle()
    check("forged-gone-sent-again", ("note", "one.md") in server_items(server) and len(server.gone) == 0,
          len(server.gone))
    # 3. A 'devices' item under another id (or any id but its own name) is refused
    b.state.devices = [{"device": b.id, "name": "b10", "public": "00" * 32}]
    b.state.save()
    name, blob = seal_item("devices", "evil", json.dumps([{"device": "x", "name": "evil", "public": "11" * 32}]).encode())
    server.items[name] = [blob, server.bump()]
    rb = b.cycle()
    check("devices-under-other-name-refused", [d["name"] for d in state.State.load(b.state_path).devices] == ["b10"]
          and any("list of devices under another name" in w for w in rb["warnings"]), rb)
    # 7. Deeply nested JSON (and a non-object) stops nothing: only that item is left out
    for iid, pt in (("deep.md", b"[" * 200000 + b"]" * 200000), ("list.md", b"[1, 2]")):
        name = SEALER.item_name("note", iid)
        server.items[name] = [SEALER.seal_item(name, pt), server.bump()]
    a.write("Notes/three.md", "# Three\n")
    a.cycle()
    rb = b.cycle()
    check("deep-json-one-item-only", b.read("Notes/three.md") == "# Three\n"
          and any("could not be opened" in w for w in rb["warnings"]), rb)
    for iid in ("deep.md", "list.md"):
        server.items.pop(SEALER.item_name("note", iid))
    # 6. A file grown past 47 MiB, or that cannot be read, is not deleted on the other devices
    with open(os.path.join(a.docs, "report.txt"), "ab") as f:
        f.write(b"x" * (sources.MAX_CONTENT + 10))
    os.chmod(os.path.join(a.notes, "two.md"), 0)
    ra = a.cycle()
    b.cycle()
    os.chmod(os.path.join(a.notes, "two.md"), 0o644)
    check("too-big-not-deleted-elsewhere", b.read("Documents/report.txt") == "v1\n"
          and server_items(server)[("doc", "report.txt")].get("deleted") is False
          and any("report.txt: too big" in w for w in ra["warnings"]), ra)
    check("unreadable-not-deleted-elsewhere", os.geteuid() == 0 or b.read("Notes/two.md") == "# Two\n")
    os.remove(os.path.join(a.docs, "report.txt"))
    a.cycle()
    b.cycle()
    # 11. Agenda: an edit beats a delete, whichever side syncs first
    for first, second in ((a, b), (b, a)):
        t = first.read("Calendar/agenda.ics")
        start = t.index("BEGIN:VEVENT\r\nUID:e1@x")
        first.write("Calendar/agenda.ics", t[:start] + t[t.index("END:VEVENT\r\n", start) + 12:])
        t2 = second.read("Calendar/agenda.ics")
        word = "Dentist edited by " + second.label
        second.write("Calendar/agenda.ics", re.sub(r"SUMMARY:Dentist[^\r]*", "SUMMARY:" + word, t2), time.time() + 5)
        first.cycle()
        second.cycle()
        first.cycle()
        check(f"agenda-edit-beats-delete-{first.label}-first", all(word in d.read("Calendar/agenda.ics") for d in (a, b)),
              [d.read("Calendar/agenda.ics") for d in (a, b)])
    # The Agenda's own lock taken by someone else: its Busy becomes the sync's Busy (tried again next time)
    real = sources.falken_app("agenda")
    sources._APPS["agenda"] = BusyAgenda(real)
    try:
        a.write("Calendar/agenda.ics", a.read("Calendar/agenda.ics").replace("SUMMARY:Gym", "SUMMARY:Gym at six"))
        a.cycle()
        rb = b.cycle()
        held = "Gym at six" not in b.read("Calendar/agenda.ics") and any("busy" in w for w in rb["warnings"])
    finally:
        sources._APPS["agenda"] = real
    b.cycle()
    check("agenda-busy-mapped", held and "Gym at six" in b.read("Calendar/agenda.ics"), rb)
    # Chats and memory notes deleted elsewhere are kept in a trash
    os.remove(os.path.join(a.data, "chats", "c1.json"))
    a.write(".local/share/osyr/memory.json", "[]")
    a.cycle()
    b.cycle()
    check("chat-deleted-to-trash", not os.path.exists(os.path.join(b.data, "chats", "c1.json"))
          and b.read(".local/share/osyr/chats/.trash/c1.json") == "[]")
    check("memory-deleted-kept", "Rex" not in b.read(".local/share/osyr/memory.json")
          and "Rex" in (b.read(".local/share/osyr/memory-trash.json") or "")
          and oct(os.stat(os.path.join(b.data, "memory-trash.json")).st_mode & 0o777) == "0o600")
    # 10. A device that saw a newer key than its own stops sending (its changes wait)
    st = state.State.load(b.state_path, device=b.id)
    st.behind = 2
    st.save()
    b.write("Notes/late.md", "# Late\n")
    rb = b.cycle()
    check("behind-sends-nothing", rb["sent"] == 0 and ("note", "late.md") not in server_items(server)
          and any("newer key" in w for w in rb["warnings"]), rb)
    # A device whose state is lost (a new state, the same id) never reuses a counter the others have seen
    st = state.State.load(b.state_path, device=b.id)
    st.behind = 0
    st.save()
    b.cycle()
    for k in range(3):
        b.write("Notes/one.md", f"# One {k}\n")
        b.cycle()
    before = server_items(server)[("note", "one.md")]["vv"][b.id]
    os.remove(b.state_path)
    b.cycle()
    b.write("Notes/one.md", "# One after the state was lost\n")
    b.cycle()
    a.cycle()
    check("counter-above-seen-after-state-lost", server_items(server)[("note", "one.md")]["vv"][b.id] > before
          and a.read("Notes/one.md") == "# One after the state was lost\n", (before, a.read("Notes/one.md")))
    # memory-trash.json past 4 MiB: the oldest are dropped, the new note kept; one that is not a list is moved
    # aside, never overwritten
    trash = os.path.join(b.data, "memory-trash.json")
    old = [{"text": f"old note {i} " + "x" * 900, "date": "2026-01-01", "deleted": i} for i in range(5000)]
    with open(trash, "w") as f:
        json.dump(old, f)
    for text in ("my cat is Tom", "my bike is red"):
        a.write(".local/share/osyr/memory.json", json.dumps([{"text": text, "date": "2026-12-07"}]))
        a.cycle()
        b.cycle()
        a.write(".local/share/osyr/memory.json", "[]")
        a.cycle()
        b.cycle()
        if text == "my cat is Tom":
            kept = json.load(open(trash))
            check("memory-trash-trimmed", os.path.getsize(trash) <= 4 * 1024 * 1024 and kept[-1]["text"] == text
                  and kept[0]["text"] != "old note 0 " + "x" * 900 and len(kept) > 1000, len(kept))
            with open(trash, "w") as f:
                f.write("{not json")
    aside = [n for n in os.listdir(b.data) if n.startswith("memory-trash.json.old-")]
    check("memory-trash-unreadable-moved-aside", len(aside) == 1 and open(os.path.join(b.data, aside[0])).read()
          == "{not json" and json.load(open(trash))[-1]["text"] == "my bike is red", aside)
    # Device names in notices: no direction or control characters, at most 40 characters
    check("names-cleaned", engine.clean_name("pho\u202ene\x1b[2J" + "x" * 80) == "phone[2J" + "x" * 31 + "\u2026",
          engine.clean_name("pho\u202ene\x1b[2J" + "x" * 80))


def main():
    for case in (notes_travel, same_note_both, deletions, agenda, replay_and_holdback, safety, chats_and_memory,
                 crash, three_devices, review):
        try:
            case()
        except Exception as e:  # a case that breaks is a failure, the others still run
            import traceback
            traceback.print_exc()
            check(f"{case.__name__}-ran", False, repr(e))
    shutil.rmtree(TMP, ignore_errors=True)
    print(f"sync engine cases: {TOTAL - len(FAILED)}/{TOTAL} passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
