#!/usr/bin/env python3
"""OSYR — private group calls on the desktop (osyr call group ..., osyr/call/group.py, groupcli.py; GROUP-CALLS-PLAN G5).

Usage: tests/callgroup_cases.py     prints the cases that fail; exit code 1 if any.

1. Formats and words: group rings (sealed to a card, with a ticket), the words in 7 languages, the call window's
   text and keys, the tokens of the host's yes, what the assistant may see (counts, never names, link or code).
2. The command against the REAL call server (scripts/call-server.py on a free local port): ring asks once for the
   whole list, the rings carry tickets, link never in the result, join refuses a link handed through the chat.
3. With the media helper (scripts/call-rtc-hostbuild.sh) and turnserver: three GroupSessions (host, a rung contact
   with its ticket, a knocker let in through the host's yes) on a local coturn: the same code everywhere, the rung
   one skips the lobby, the knocker waits, the host's yes is a token, remove ends the removed one, hang-up ends all.
   Skipped (said so) without the helper or turnserver.
"""
import argparse
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tmpclean  # noqa: E402,F401

HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-callgroup-"))
RUN = os.path.join(HOME, "run")
os.makedirs(RUN, mode=0o700)
os.environ.update(HOME=HOME, XDG_CONFIG_HOME=os.path.join(HOME, ".config"), XDG_DATA_HOME=os.path.join(HOME, ".local/share"),
                  XDG_STATE_HOME=os.path.join(HOME, ".local/state"), XDG_RUNTIME_DIR=RUN, LANG="en_US.UTF-8")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr.call import cli as ccli, contacts as ct, group as grp, groupcli as gcl, groupcrypto as gc  # noqa: E402
from osyr.call import grouppeer as gp  # noqa: E402
from osyr.call import private as pv, rtc, store  # noqa: E402

HELPER = os.path.join(ROOT, "build", "host", "rtc-build", "osyr-call-rtc")
FAILED = []
TOTAL = 0
CHILDREN = []


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


def free_port(kind=socket.SOCK_STREAM):
    s = socket.socket(socket.AF_INET, kind)
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def server(extra=()):
    p = subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "scripts", "call-server.py"), "serve", "--port", "0",
                          "--pow-bits", "8", *extra], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    CHILDREN.append(p)
    line = p.stdout.readline()
    port = int(line.split(":")[1].split(",")[0]) if "127.0.0.1:" in line else 0
    return f"http://127.0.0.1:{port}/call/api/v1"


def ns(words, **kw):
    d = dict(words=words, account=None, phone=False, json=True, confirm=None, mail=False, ring=False, email=None, ttl=None,
             server=None, user=None, port=None, display=None, stun=None, plain=False, default=False)
    d.update(kw)
    return argparse.Namespace(**d)


# --- 1. formats and words ---------------------------------------------------------------------------------
def format_cases(srv):
    c = pv.card_create(srv, "Marcos")
    card = pv.parse_card(pv.card_string(c))
    s = os.urandom(32)
    t = os.urandom(32).hex()
    blob = pv.ring_seal(card, s, pv.card_string(c), group={"ticket": t, "n": 2})
    got = pv.ring_open(c, blob)
    check("group-ring-opens", got and got.get("group") and got["s"] == s and got["ticket"] == t and got["n"] == 2
          and pv.parse_card(got["card"]), str(got)[:120])
    check("group-ring-not-via-link", pv.ring_open({"seed": c["seed"]}, blob, link=True) is None or
          not (pv.ring_open({"seed": c["seed"]}, blob, link=True) or {}).get("group"))
    one = pv.ring_open(c, pv.ring_seal(card, s, pv.card_string(c)))
    check("one-to-one-ring-unchanged", one and not one.get("group") and one["s"] == s)
    check("group-link-roundtrip", gc.parse_group_link(gc.group_link_string(s)) == s)
    # the listener: a group ring's notice, and answering starts a guest GroupSession with the ticket
    notes = []
    lst = pv.Listener(server=srv, card=c, notice=lambda t_, b_, tag: notes.append((t_, b_)), answer_s=0.3, speak=lambda *x: None,
                      run=os.path.join(RUN, "listen-test"))
    lst.ring(got)
    check("listener-group-notice", notes and "group call" in notes[0][0] and "(2 invited)" in notes[0][0], str(notes))
    made = []

    class FakeGS:
        def __init__(self, secret, **kw):
            made.append((secret, kw))
            self.reason = "ended"

        def run(self):
            return "ended"
    real, grp.GroupSession = grp.GroupSession, FakeGS
    try:
        threading.Timer(0.1, lst.answer.set).start()
        lst.ring(got)
    finally:
        grp.GroupSession = real
    check("listener-group-answer", made and made[0][0] == s and made[0][1]["ticket"] == t and not made[0][1]["host"], str(made)[:200])
    # words: every language has every key, and the same {fields}
    import string
    keys = set(grp.WORDS["en"])
    for lg, w in grp.WORDS.items():
        check(f"words-{lg}-keys", set(w) == keys, str(keys ^ set(w)))
        for k in keys & set(w):
            f1 = {x[1] for x in string.Formatter().parse(grp.WORDS["en"][k]) if x[1]}
            f2 = {x[1] for x in string.Formatter().parse(w[k]) if x[1]}
            check(f"words-{lg}-{k}-fields", f1 == f2, f"{f1} {f2}")
    check("seven-languages", set(grp.WORDS) == {"es", "en", "fr", "ca", "de", "it", "pt"})
    # the window
    st = {"pid": os.getpid(), "call": {"state": "active", "kind": "group", "locked": False}, "code": [1, 2, 3, 4],
          "group": {"i_host": True, "locked": False, "unadmitted": [2],
                    "members": [{"slot": 0, "you": True, "host": True, "name": "Me"},
                                {"slot": 1, "name": "", "contact": "Ana García"},
                                {"slot": 3, "name": "Pepe <b>", "contact": ""}],
                    "lobby": [{"knock": "k1", "name": "Knocker"}]}}
    for lg in grp.WORDS:
        txt = grp.render(st, lg)
        check(f"window-{lg}", "Ana García" in txt and "Knocker" in txt and "3. " in txt and "⚠" in txt, txt[:200])
    guest = {"call": {"state": "calling", "kind": "group"}, "code": None,
             "group": {"i_host": False, "members": [{"slot": 0, "host": True, "name": "Host"}, {"slot": 1, "you": True, "name": ""}],
                       "lobby": [{"knock": "x", "name": "hidden"}]}}
    txt = grp.render(guest, "en")
    check("window-guest", "Host: says they are \"Host\"" in txt and "hidden" not in txt and "r N" not in txt, txt)
    # tokens of the host's yes
    t = grp.op_token("admit", "k1", 5)
    check("token-ok", grp.token_ok("admit", "k1", 5, t))
    check("token-bound-to-op", not grp.token_ok("deny", "k1", 5, t))
    check("token-bound-to-person", not grp.token_ok("admit", "k2", 5, t))       # (a knock id, never a position)
    check("token-bound-to-call", not grp.token_ok("admit", "k1", 6, t))
    check("token-fresh-each-time", grp.op_token("lock", "", 5) != grp.op_token("lock", "", 5))
    check("token-forged", not grp.token_ok("lock", "", 5, "0" * 32) and not grp.token_ok("lock", "", 5, None))
    # tickets (review G5.1): the knock carries a value the server can check; the proof to the host is another one
    tk = os.urandom(32).hex()
    srv_v, e2e_v = gp.ticket_keys(tk)
    srv_h, e2e_h = gp.ticket_hashes(tk)
    check("ticket-server-value-not-the-proof", srv_v != e2e_v and tk not in (srv_v, e2e_v)
          and hashlib.sha256(bytes.fromhex(srv_v)).hexdigest() == srv_h and srv_h != e2e_h
          and hashlib.sha256(bytes.fromhex(srv_v)).hexdigest() != e2e_h)
    # what the assistant may see
    r = gcl.status_result({"state": "active", "kind": "group", "host": True, "members": 3, "waiting": 1, "muted": False,
                           "names": ["Ana"], "code": [1, 2, 3, 4]})
    blob = json.dumps(r.as_dict()) + r.text
    check("status-counts-only", "3 in the call" in r.text and "1 waiting" in r.text and "Ana" not in blob and "[1, 2, 3, 4]" not in blob, blob)
    # the chat's classes
    for words, act in ((["group", "Ana", "Luis"], "group"), (["group"], "group"), (["group", "link"], "group link"),
                       (["group", "join"], "group join"), (["group", "admit", "2"], "group admit"),
                       (["group", "remove", "2"], "group remove"), (["group", "leave"], "group leave")):
        check(f"action-{' '.join(words)}", ccli.action_of(words)[0] == act, ccli.action_of(words)[0])
    src = open(os.path.join(ROOT, "board/osyr/rootfs-overlay/usr/bin/osyr-chat")).read()
    nq = src.split("CALL_NO_QUESTION = (")[1].split("\n\n")[0]
    check("chat-link-asked", '"group link"' not in nq)
    check("chat-join-asks-itself", '"group join"' in nq)
    check("chat-host-ops-ask-themselves", all(f'"group {x}"' in nq for x in ("admit", "deny", "remove", "lock", "unlock")))


def people(**cards):
    out = []
    for name, card in cards.items():
        out.append({"name": name, "sip": [], "phones": [], "emails": [], "card": card})
    return lambda words: [p for p in out if ct.fold(words) in ct.fold(p["name"])]


# --- 2. the command against the real server ---------------------------------------------------------------
def command_cases(srv):
    mine = pv.card_load()
    text = pv.card_string(mine)
    look = people(Ana=text, Luis=text, Marta="", Pere=text, Joan=text, Rosa=text, Jordi=text, Nuria=text, Pau=text)
    started, windows = [], []
    start = lambda job: started.append(job)     # noqa: E731
    win = lambda: windows.append(1)             # noqa: E731
    r = gcl.group_cmd(ns(["group", "Ana", "and", "Luis"]), look, srv, start, window=win)
    check("ring-asks-once", r.code == "CONFIRM_REQUIRED" and r.confirm and "Ana" in r.text and "Luis" in r.text and not started, r.code)
    r2 = gcl.group_cmd(ns(["group", "Ana", "Luis"], confirm="0" * 16), look, srv, start, window=win)
    check("ring-wrong-token", r2.code == "CONFIRM_REQUIRED" and not started)
    r3 = gcl.group_cmd(ns(["group", "Ana,", "Luis"], confirm=r.confirm), look, srv, start, window=win)
    check("ring-sent", r3.ok and r3.data["rung"] == ["Ana", "Luis"] and len(started) == 1 and windows, str(r3.as_dict()))
    job = started[0] if started else {}
    check("ring-session-is-host-with-tickets", job.get("host") and len(job.get("tickets") or {}) == 2
          and set(job["tickets"].values()) == {"Ana", "Luis"} and len(job.get("cap", "")) == 32)
    got = srv.call("box.wait", box=mine["box"], key=mine["key"], after=0)
    rings = [pv.ring_open(mine, x["blob"]) for x in got.get("rings") or []]
    check("rings-are-group-rings", len(rings) == 2 and all(x and x.get("group") and x["s"] == job.get("secret") and x["n"] == 2
                                                           for x in rings), str(rings)[:200])
    check("ring-tickets-registered", rings and {gp.ticket_hashes(x["ticket"])[1] for x in rings if x}
          == set((job.get("tickets") or {}).keys()))
    dump = json.dumps(r3.as_dict()) + r3.text
    secret_part = gc.group_link_string(job["secret"]).split(".", 1)[1] if job else "x"
    check("ring-result-has-no-link-or-ticket", secret_part not in dump and "#g1" not in dump
          and all(x["ticket"] not in dump for x in rings if x), dump)
    rn = gcl.group_cmd(ns(["group", "Ana", "Marta"]), look, srv, start, window=win)
    check("ring-needs-cards", rn.code == "CALL_NO_ROUTE" and rn.data["no_card"] == ["Marta"], rn.code)
    check("ring-session-max-of-this-server", job.get("max") == 4, job.get("max"))   # (no forwarder here)
    eight = ["group", "Ana", "Luis", "Pere", "Joan", "Rosa", "Jordi", "Nuria", "Pau"]
    rt = gcl.group_cmd(ns(eight), look, srv, start, window=win)
    check("ring-at-most-seven", rt.code == "CALL_GROUP_TOO_MANY" and rt.data.get("max") == 8 and not rt.confirm, rt.code)
    n0 = len(started)
    rq = gcl.group_cmd(ns(["group", "Ana", "Luis", "Pere", "Joan"]), look, srv, start, window=win)
    rt = gcl.group_cmd(ns(["group", "Ana", "Luis", "Pere", "Joan"], confirm=rq.confirm), look, srv, start, window=win)
    check("ring-four-without-forwarder", rq.code == "CONFIRM_REQUIRED" and rt.code == "CALL_GROUP_TOO_MANY"
          and rt.data.get("max") == 4 and len(started) == n0, (rq.code, rt.code))

    class Stub:            # a call server with a forwarder (G6) answers group.create with "sfu": true
        url = srv.url

        def __init__(self, sfu):
            self.sfu, self.made = sfu, []

        def call(self, op, **kw):
            if op == "pow.challenge":
                return {"r": "ok", "challenge": "c", "bits": 0}
            if op == "group.sfu":        # (the question before making it: is there a forwarder?)
                return {"r": "gone" if self.sfu else "none"}
            self.made.append((kw.get("max"), kw.get("topology")))
            return {"r": "ok", "cap": "a" * 32, "slot": 0, **({"sfu": True} if self.sfu else {})}
    st8, st4 = Stub(True), Stub(False)
    check("group-of-8-with-forwarder", grp.make_group(st8)["max"] == 8 and grp.make_group(st4)["max"] == 4
          and st8.made == [(8, "sfu")] and st4.made == [(8, "mesh")], (st8.made, st4.made))
    ru = gcl.group_cmd(ns(["group", "Nadie"]), look, srv, start, window=win)
    check("ring-unknown", ru.code == "CALL_CONTACT_NOT_FOUND", ru.code)
    # link: shown to the person, never in the result
    started.clear()
    shown = []
    lr = gcl.group_cmd(ns(["group", "link"]), None, srv, start, put=lambda t, w: shown.append(t) or ["clipboard"],
                       qr=lambda t: shown.append(t) or True, window=win)
    dump = json.dumps(lr.as_dict()) + lr.text
    check("link-made", lr.ok and len(started) == 1 and started[0]["host"] and shown and "#g1." in shown[0], str(lr.as_dict()))
    check("link-not-in-result", "#g1" not in dump and shown and shown[0].split("#")[1] not in dump, dump)
    check("link-shown-twice", shown[0] == shown[1] and "qr" in lr.data["shown"])
    check("link-matches-session", started and gc.parse_group_link(shown[0].split("#", 1)[1]) == started[0]["secret"])
    started.clear()
    nl = gcl.group_cmd(ns(["group", "link"]), None, srv, start, put=lambda t, w: [], qr=lambda t: False, window=win)
    check("link-nowhere-nothing-made", nl.code == "CALL_NO_PLACE" and not started, nl.code)
    # join: from the clipboard; a link in the words (the chat's) refused
    jr = gcl.group_cmd(ns(["group", "join", shown[0]]), start=start, paste=lambda: "", window=win)
    check("join-refuses-link-in-chat", jr.code == "CALL_GROUP_LINK_HERE" and not started, jr.code)
    jr = gcl.group_cmd(ns(["group", "join"]), start=start, paste=lambda: "hello", window=win)
    check("join-no-link", jr.code == "CALL_GROUP_NO_LINK", jr.code)
    # (review G5.4) a copy the assistant made is refused; the question says the link comes from the clipboard
    from osyr import clipboard
    clipboard.mark_agent_copy(shown[0])
    jr = gcl.join(ns(["group", "join"]), [], start=start, paste=lambda: shown[0] + "\n", window=win)
    check("join-refuses-assistant-copy", jr.code == "CALL_GROUP_LINK_FROM_ASSISTANT" and not started, jr.code)
    jr = gcl.join(ns(["group", "join"]), [], start=start, paste=lambda: shown[0] + "\n", window=win,
                  agent_copied=lambda t: False)
    check("join-asks-naming-clipboard", jr.code == "CONFIRM_REQUIRED" and "clipboard" in jr.text and "muted" not in jr.text
          and "microphone off" in jr.text and not started, (jr.code, jr.text))
    jr = gcl.join(ns(["group", "join"], confirm=jr.confirm), [], start=start, paste=lambda: shown[0] + "\n", window=win,
                  agent_copied=lambda t: False)
    check("join-starts-muted", jr.ok and started and started[0].get("muted") is True, str(started)[:120])
    check("join-from-clipboard", jr.ok and started and not started[0]["host"] and started[0]["secret"] == gc.parse_group_link(
        shown[0].split("#", 1)[1]), str(jr.as_dict()))
    check("join-result-no-link", "#g1" not in json.dumps(jr.as_dict()))
    # host ops with no call
    for w in (["group", "admit"], ["group", "remove", "2"], ["group", "lock"], ["group", "leave"]):
        x = gcl.group_cmd(ns(w), start=start)
        check(f"no-call-{w[1]}", x.code == "CALL_NO_CALL", x.code)
    x = gcl.group_cmd(ns(["group", "status"]))
    check("status-no-call", x.ok and x.data["call"] is None)


def bench_cases():
    """bench/wordings/call-group-*: 12 wordings each, es+en trained and fr/ca/de/it/pt measure-only, and the setup gives
    the command what the family expects: a question naming both contacts (ring), the chat's question (link)."""
    sys.path.insert(0, os.path.join(ROOT, "bench"))
    import families
    fams = {f["id"]: f for f in families.load_all(os.path.join(ROOT, "bench", "wordings")) if f["id"].startswith("call-group")}
    for fam in ("call-group", "call-group-link"):
        for lg in ("es", "en", "fr", "ca", "de", "it", "pt"):
            f = fams.get(f"{fam}-{lg}")
            check(f"bench-{fam}-{lg}", f and len(f["turns"][0][lg]) == 12 and bool(f["measure_only"]) == (lg not in ("es", "en")))
    for fid, a, b in (("call-group-es", "Ana", "Luis"), ("call-group-en", "Ann", "Luke")):
        home = tempfile.mkdtemp(prefix="osyr-callgroup-bench-", dir=HOME)
        for spec in fams[fid]["setup"]["files"]:
            path = spec["path"].replace("~", home, 1)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as out:
                out.write(spec["text"] + "\n")
        look = lambda w, h=home: ct.lookup(w, os.path.join(h, "Contacts"))   # noqa: E731
        r = gcl.group_cmd(ns(["group", a, b]), look, start=lambda job: None, window=lambda: None)
        check(f"bench-setup {fid}", r.code == "CONFIRM_REQUIRED" and r.data["to"] and len(r.data["to"]) == 2, (r.code, r.data))
    src = open(os.path.join(ROOT, "board/osyr/rootfs-overlay/usr/bin/osyr-chat")).read()
    check("chat-tool-describes-group", "call group <name> <name>" in src and "call group link" in src)


# --- v0.55.0 test on a laptop (11 Dec 2026): the forwarder's URL, "no media" as a failure, groups on the forwarder from
# the start (the default since 11 Dec 2026) -----------------------------------------------------------------------------------------
class FakeHelper(rtc.RtcHelper):
    def __init__(self):        # (no process: records what it is told)
        import queue
        self.sent, self.events = [], queue.Queue()

    def send(self, m):
        self.sent.append(m)

    def stop(self, timeout=0):
        self.events.put({"ev": "exit"})


def peer_fix_cases():
    from types import SimpleNamespace as NS
    url = "https://call.example.org/api/v1"
    check("sfu-url-of", gp.sfu_url_of(url) == "https://call.example.org/sfu/v1"
          and gp.sfu_url_of(url + "/") == "https://call.example.org/sfu/v1" and gp.sfu_url_of("https://x/other") is None
          and gp.sfu_url_of(None) is None)

    class Srv:
        def __init__(self, answers):
            self.url, self.answers, self.ops = url, answers, []

        def call(self, op, timeout=35, **kw):
            self.ops.append((op, kw))
            a = self.answers.get(op, {"r": "ok"})
            return a(kw) if callable(a) else a
    # B: a GroupSession's GroupPeer gets a callable api (the session's _api): it must still know the forwarder
    srv = Srv({"group.sfu": {"r": "ok", "ticket": "t" * 40, "max": 8}})
    sess = grp.GroupSession(os.urandom(32), host=True, cap="a" * 32, server=srv, run=RUN, notice=lambda *a: None,
                            speak=lambda *a: None)
    check("session-peer-knows-forwarder", sess.peer.sfu_url == "https://call.example.org/sfu/v1", sess.peer.sfu_url)
    peer = sess.peer
    peer.helper, peer.slot, peer.cap, peer.member = FakeHelper(), 0, "a" * 32, NS(roster=[0, 1, 2, 3, 4], host=0)
    try:
        peer._to_sfu()
        went = peer.sfu_on and any(m.get("op") == "sfu" for m in peer.helper.sent)
    except rtc.CallEnded as e:
        went = e.why
    check("session-goes-to-forwarder-not-no-relay", went is True, went)
    bare = gp.GroupPeer(os.urandom(32), lambda op, **b: {"r": "ok"}, None)
    check("callable-api-without-url-has-no-forwarder", bare.sfu_url is None)

    # C1: a connection opened and none connected within MEDIA_S: the call ends "no_media", never "in the call"
    def ticking(peer, advance, connect=False):
        now = [1000.0]
        peer.clock = lambda: now[0]
        ended = []
        peer.on_event = lambda kind, data: ended.append(data) if kind == "ended" else None
        peer.helper, peer.slot, peer.cap = FakeHelper(), 0, None
        peer.member = NS(roster=[0, 1], host=0)
        peer._open_peer(1)
        if connect:
            peer.first_connected = now[0] + 1
        th = threading.Thread(target=peer._ticker, daemon=True)
        th.start()
        now[0] += advance
        peer.finished.wait(3)
        if not peer.finished.is_set():
            peer.hangup()
        return peer._why
    turn = {"r": "ok", "username": "1:x", "credential": "pw", "urls": ["turn:turn.example.org:3478?transport=udp"]}
    api = lambda op, **b: turn if op == "turn.cred" else {"r": "ok"}   # noqa: E731
    check("no-media-ends-the-call", ticking(gp.GroupPeer(os.urandom(32), api, None), gp.MEDIA_S + 1) == "no_media")
    check("no-media-not-before-time", ticking(gp.GroupPeer(os.urandom(32), api, None), gp.MEDIA_S - 5) == "hangup")
    check("connected-is-not-no-media", ticking(gp.GroupPeer(os.urandom(32), api, None), gp.MEDIA_S + 1, connect=True)
          in ("hangup", "no_frames"))
    pr = gp.GroupPeer(os.urandom(32), api, None)
    pr.helper, pr.slot, pr.cap, pr.member = FakeHelper(), 0, None, NS(roster=[0, 1], host=0)
    pr._open_peer(1)
    t0 = pr.media_since
    pr._close_peer(1)
    check("alone-again-is-not-no-media", t0 and pr.media_since == 0)
    check("no-media-has-a-code", grp.REASONS.get("no_media") == "NO_MEDIA")

    # C3 (option, off by default): groups through the forwarder from the start
    with_fwd = Srv({"group.sfu": {"r": "gone"}, "group.create": {"r": "ok", "cap": "b" * 32, "slot": 0, "sfu": True},
                    "pow.challenge": {"r": "ok", "challenge": "c", "bits": 0}})
    no_fwd = Srv({"group.sfu": {"r": "none"}, "group.create": {"r": "ok", "cap": "b" * 32, "slot": 0},
                  "pow.challenge": {"r": "ok", "challenge": "c", "bits": 0}})
    g1 = grp.make_group(with_fwd, sfu_first=True)
    g2 = grp.make_group(no_fwd, sfu_first=True)
    g0 = grp.make_group(with_fwd, sfu_first=False)
    topo = lambda s: [kw.get("topology") for op, kw in s.ops if op == "group.create"]   # noqa: E731
    check("sfu-first-with-forwarder", g1["topology"] == "sfu" and topo(with_fwd)[0] == "sfu", topo(with_fwd))
    check("sfu-first-without-forwarder-is-mesh", g2["topology"] == "mesh" and topo(no_fwd) == ["mesh"])
    check("sfu-first-can-be-turned-off", g0["topology"] == "mesh" and topo(with_fwd)[1] == "mesh"
          and sum(1 for op, _ in with_fwd.ops if op == "group.sfu") == 1)
    g3 = grp.make_group(with_fwd)
    check("sfu-first-is-the-default", g3["topology"] == "sfu" and topo(with_fwd)[2] == "sfu")
    odd = Srv({"group.sfu": {"r": "gone"}, "group.create": {"r": "ok", "cap": "b" * 32, "slot": 0, "sfu": True},
               "pow.challenge": {"r": "ok", "challenge": "c", "bits": 0}})
    odd.url = "https://call.example.org/elsewhere"     # (OSYR_CALL_SERVER or private.json: no forwarder URL from it)
    g4 = grp.make_group(odd)
    check("sfu-first-needs-a-forwarder-url", g4["topology"] == "mesh" and topo(odd) == ["mesh"]
          and not any(op == "group.sfu" for op, _ in odd.ops))
    hs = grp.GroupSession(os.urandom(32), host=True, cap="a" * 32, server=srv, run=RUN, notice=lambda *a: None,
                          speak=lambda *a: None, topology="sfu")
    hp = hs.peer
    hp.slot, hp.member = 0, NS(roster=[], host=0)
    check("sfu-first-host-alone-waits", hp.topology == "sfu" and not hp._want_sfu())
    hp.member = NS(roster=[0, 1], host=0)
    check("sfu-first-host-goes-with-two", hp._want_sfu())
    gq = gp.GroupPeer(os.urandom(32), api, None, topology="sfu")
    gq.slot, gq.member = 1, NS(roster=[], host=0)
    check("sfu-first-guest-goes-at-once", gq._want_sfu())
    mesh = gp.GroupPeer(os.urandom(32), api, None)
    mesh.slot, mesh.member = 0, NS(roster=[0, 1, 2], host=0)
    check("mesh-stays-mesh-up-to-four", not mesh._want_sfu())
    mesh.member = NS(roster=[0, 1, 2, 3, 4], host=0)
    check("mesh-goes-above-four", mesh._want_sfu())
    # page.video (group video, V6): a page's camera / share state is kept per slot and reported; a bad one is refused
    pv_ = gp.GroupPeer(os.urandom(32), api, None)
    evs = []
    pv_.on_event = lambda kind, data: evs.append((kind, data))
    pv_._on_page(3, {"t": "page.video", "cam": True, "share": False})
    check("page-video-kept", pv_.video == {3: {"cam": True, "share": False}}
          and ("video", {"slot": 3, "cam": True, "share": False}) in evs, evs)
    try:
        pv_._on_page(3, {"t": "page.video", "cam": "yes", "share": False})
        bad = False
    except gp.cc.NotSecure:
        bad = True
    check("page-video-bad-refused", bad)
    try:
        pv_._on_page(3, {"t": "page.other"})
        unk = False
    except gp.cc.NotSecure:
        unk = True
    check("page-unknown-still-refused", unk)
    src = open(os.path.join(ROOT, "board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/groupcli.py")).read()
    check("cli-passes-topology", src.count('"topology": g.get("topology", "mesh")') == 2)


# --- the helper alone (review G5.5, G5.6) ------------------------------------------------------------------
def helper_cases():
    if not os.path.exists(HELPER):
        print("(helper cases skipped: no helper at build/host)")
        return
    from osyr.call import rtc
    import queue

    def wait(h, kind, t=10, pred=lambda e: True):
        end = time.time() + t
        while time.time() < end:
            try:
                e = h.events.get(timeout=max(0.05, end - time.time()))
            except queue.Empty:
                break
            if e.get("ev") == kind and pred(e):
                return e
        return None

    key = lambda: (os.urandom(32).hex(), os.urandom(12).hex())   # noqa: E731
    # hold above E: a late own key of E or older does not end it; a key above E does
    h = rtc.RtcHelper(["--audio", "file", "--tone", "440"], binary=HELPER)
    try:
        h.send({"op": "group", "slot": 0})
        k, s = key()
        h.send({"op": "sender_key", "slot": 0, "epoch": 1, "key": k, "salt": s})
        h.send({"op": "hold", "above": 3})
        k, s = key()
        h.send({"op": "sender_key", "slot": 0, "epoch": 2, "key": k, "salt": s})
        h.send({"op": "stats"})
        st = wait(h, "stats") or {}
        check("helper-hold-ignores-old-own-key", st.get("holding") is True and st.get("epoch") == 1, str(st)[:200])
        k, s = key()
        h.send({"op": "sender_key", "slot": 0, "epoch": 4, "key": k, "salt": s})
        h.send({"op": "stats"})
        st = wait(h, "stats") or {}
        check("helper-hold-ends-with-newer-key", st.get("holding") is False and st.get("epoch") == 4, str(st)[:200])
    finally:
        h.stop()
    # the microphone guard needs a frame that OPENS: b holds a wrong key for a, so all of a's frames drop at b
    a = rtc.RtcHelper(["--audio", "file", "--tone", "440"], binary=HELPER)
    b = rtc.RtcHelper(["--audio", "file", "--tone", "660"], binary=HELPER)
    try:
        ka, kb = key(), key()
        for x, me, other in ((a, 0, 1), (b, 1, 0)):
            x.send({"op": "group", "slot": me})
        a.send({"op": "sender_key", "slot": 0, "epoch": 1, "key": ka[0], "salt": ka[1]})
        a.send({"op": "sender_key", "slot": 1, "epoch": 1, "key": kb[0], "salt": kb[1]})
        b.send({"op": "sender_key", "slot": 1, "epoch": 1, "key": kb[0], "salt": kb[1]})
        wrong = key()
        b.send({"op": "sender_key", "slot": 0, "epoch": 1, "key": wrong[0], "salt": wrong[1]})
        a.send({"op": "peer", "id": 1, "role": "answer", "ice": [], "relay": False})
        b.send({"op": "peer", "id": 0, "role": "offer", "ice": [], "relay": False})
        got = {"a": [], "b": []}
        end = time.time() + 8
        while time.time() < end:
            for name, x, y, other in (("a", a, b, 0), ("b", b, a, 1)):
                try:
                    e = x.events.get(timeout=0.05)
                except queue.Empty:
                    continue
                got[name].append(e.get("ev"))
                if e.get("ev") == "signal":
                    y.send({"op": "signal", "id": other, "m": e["m"]})
        a.send({"op": "stats"})
        b.send({"op": "stats"})
        sa, sb = wait(a, "stats") or {}, wait(b, "stats") or {}
        check("helper-guard-on-opened-frames", "guard" in got["a"] and (sa.get("opened") or 0) > 0, f"{got['a'][-6:]} {str(sa)[:150]}")
        check("helper-no-guard-on-dropped-frames", "guard" not in got["b"] and (sb.get("dropped") or 0) > 0
              and not sb.get("opened"), f"{got['b'][-6:]} {str(sb)[:150]}")
    finally:
        a.stop()
        b.stop()


# --- 3. three sessions with the media helper --------------------------------------------------------------
class Watch:
    def __init__(self, name):
        self.name, self.ev, self.notes = name, [], []
        self.cv = threading.Condition()

    def notice(self, title, body, tag):
        with self.cv:
            self.notes.append((title, body))
            self.cv.notify_all()

    def until(self, f, t=40):
        end = time.time() + t
        while time.time() < end:
            if f():
                return True
            time.sleep(0.2)
        return False


def hear(path, freqs, seconds=2.0, rate=48000):
    """Goertzel power of each frequency over the last `seconds` of a mono s16 file."""
    import array
    import math
    a = array.array("h")
    with open(path, "rb") as f:
        a.frombytes(f.read())
    x = a[-int(seconds * rate):]
    out = []
    for hz in freqs:
        k = 2 * math.cos(2 * math.pi * hz / rate)
        s1 = s2 = 0.0
        for v in x:
            s1, s2 = v + k * s1 - s2, s1
        out.append((s1 * s1 + s2 * s2 - k * s1 * s2) / max(len(x), 1))
    return out


def session(name, secret, run, before=None, **kw):
    w = Watch(name)
    out = os.path.join(run, "out.s16")
    os.makedirs(run, mode=0o700, exist_ok=True)
    s = grp.GroupSession(secret, name=name, run=run, notice=w.notice, speak=lambda *a: None,
                         helper=[HELPER, "--audio", "file", "--tone", str(kw.pop("tone")), "--out", out], **kw)
    inner = s.on_event

    def on(kind, data):
        w.ev.append((kind, data))
        inner(kind, data)
    s.on_event = on
    if before:
        before(s)
    th = threading.Thread(target=s.run, daemon=True)
    th.start()
    return s, w, th


def live_cases():
    if not os.path.exists(HELPER) or not shutil.which("turnserver"):
        print("(3. skipped: no helper at build/host or no turnserver)")
        return
    tmp = tempfile.mkdtemp(prefix="osyr-callgroup-live-", dir=HOME)
    secret = os.urandom(40).hex()
    with open(os.path.join(tmp, "turn-secret"), "w") as f:
        f.write(secret + "\n")
    port, lo = free_port(socket.SOCK_DGRAM), 40000 + int.from_bytes(os.urandom(2), "big") % 20000
    t = subprocess.Popen(["turnserver", "-n", "--listening-ip=127.0.0.1", "--relay-ip=127.0.0.1", f"--listening-port={port}",
                          f"--min-port={lo}", f"--max-port={lo + 300}", "--use-auth-secret", f"--static-auth-secret={secret}",
                          "--realm=osyr-test", "--allow-loopback-peers", "--no-cli", "--no-tls", "--no-dtls",
                          "--log-file=stdout", "--simple-log", "--no-tcp-relay", f"--pidfile={tmp}/turn.pid"],
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    CHILDREN.append(t)
    end = time.time() + 20
    while time.time() < end:
        line = t.stdout.readline()
        if not line or "Relay ports initialization done" in line:
            break
    threading.Thread(target=lambda: [None for _ in t.stdout], daemon=True).start()
    time.sleep(0.5)
    url = server(["--turn-secret-file", os.path.join(tmp, "turn-secret"), "--turn-url", f"turn:127.0.0.1:{port}?transport=udp"])
    srv = pv.Server(url)
    g = grp.make_group(srv)
    ticket = grp.invite(srv, g)
    ticket2 = grp.invite(srv, g)
    H, hw, hth = session("Host", g["s"], os.path.join(tmp, "h"), host=True, cap=g["cap"],
                         tickets={gp.ticket_hashes(ticket)[1]: "Ana García", gp.ticket_hashes(ticket2)[1]: "Luis"},
                         server=srv, tone=440)
    A, aw, ath = session("Ana", g["s"], os.path.join(tmp, "a"), ticket=ticket, server=srv, tone=660)
    ok = hw.until(lambda: H.code and A.code and H.code == A.code, 40)
    check("live-rung-joins-without-lobby", ok and not any(k == "lobby" and d for k, d in hw.ev), f"{H.code} {A.code}")
    v = H.peer.view()
    check("live-rung-marked-as-contact", any(m.get("contact") == "Ana García" for m in v["members"]), str(v["members"]))
    st = store.read_private(os.path.join(tmp, "h"))
    check("live-state-file", (st.get("call") or {}).get("kind") == "group" and st["call"]["members"] == 2 and st.get("code") == H.code,
          str(st)[:200])
    check("live-code-notice", any("4 pictures" in b for _, b in hw.notes), str(hw.notes))
    # a knocker through the link: waits until the host says yes (a token)
    K, kw_, kth = session("Knocker", g["s"], os.path.join(tmp, "k"), server=srv, tone=880)
    check("live-knock-noticed", hw.until(lambda: any(k == "lobby" and d for k, d in hw.ev), 30)
          and any("Knocker" in b for _, b in hw.notes), str(hw.notes)[-200:])
    pid = os.getpid()
    knock = next(d for k, d in reversed(hw.ev) if k == "lobby" and d)[0]["knock"]
    r = H.handle("admit", knock=knock, token="0" * 32)
    check("live-admit-needs-yes", not r["ok"] and r["code"] == "CALL_GROUP_NO_YES", str(r))
    r = H.handle("admit", knock=knock, token=grp.op_token("admit", "f" * 32, pid))
    check("live-yes-bound-to-the-person", not r["ok"] and r["code"] == "CALL_GROUP_NO_YES", str(r))
    r = A.handle("admit", knock=knock, token=grp.op_token("admit", knock, pid))
    check("live-guest-cannot-admit", not r["ok"] and r["code"] == "CALL_GROUP_NOT_HOST", str(r))
    t = grp.op_token("admit", knock, pid)
    r = H.handle("admit", knock=knock, token=t)
    check("live-admit", r["ok"], str(r))
    r = H.handle("admit", knock=knock, token=t)
    check("live-token-used-once", not r["ok"], str(r))
    ok = hw.until(lambda: H.code and H.code == A.code == K.code and H.codes_seen >= 2, 40)
    check("live-same-code-three", ok, f"{H.code} {A.code} {K.code}")
    check("live-code-change-noticed", any("changed" in t_ for t_, _ in aw.notes), str(aw.notes))
    check("live-status-counts", H.handle("status")["data"]["call"]["members"] == 3)
    # remove the knocker (number 3 in the window: host, Ana, knocker by slot)
    three = list(H.code)
    time.sleep(4)
    for X, w_, me, others in ((H, hw, "h", (660, 880)), (A, aw, "a", (440, 880)), (K, kw_, "k", (440, 660))):
        p = hear(os.path.join(tmp, me, "out.s16"), others + (1150, 1350))
        floor = max(p[-2:])
        check(f"live-{me}-hears-the-others", all(p[i] > 20 * floor and p[i] > 1e4 for i in range(2)),
              f"{dict(zip(others + (1150, 1350), [round(x) for x in p]))}")
    check("live-helper-stats", sum(1 for k, _ in hw.ev if k == "stats") >= 3 and (H.peer.stats.get("sent") or 0) > 50,
          str(H.peer.stats)[:300])
    # (review G5.7) every yes is fresh: lock, unlock, lock again all work
    oks = [H.handle(op, token=grp.op_token(op, "", pid))["ok"] for op in ("lock", "unlock", "lock", "unlock")]
    check("live-repeated-host-yes", oks == [True] * 4, str(oks))
    r = H.handle("remove", slot=K.peer.slot, token=grp.op_token("remove", K.peer.slot, pid))
    check("live-remove", r["ok"], str(r))
    kth.join(30)
    check("live-removed-ends", K.reason == "REMOVED", str(K.reason))
    check("live-new-code-after-removal", hw.until(lambda: H.code == A.code and A.code != three, 30), f"{three} {A.code}")
    r = H.handle("remove", slot=H.peer.slot, token=grp.op_token("remove", H.peer.slot, pid))
    check("live-cannot-remove-self", not r["ok"] and r["code"] == "CALL_GROUP_NO_SUCH_MEMBER", str(r))
    # (review G5.1, G5.2) whoever saw the knock (the server) holds the server value of Luis's ticket, not the proof:
    # it gets past the lobby but the host never lets it in, never connects to it, and the call goes on
    M, mw, mth = session("Mallory", g["s"], os.path.join(tmp, "m"), ticket=ticket2, server=srv, tone=990,
                         before=lambda s: setattr(s.peer, "ticket_e2e", gp.ticket_keys(ticket2)[0]))
    check("live-server-value-gets-past-lobby", hw.until(lambda: M.peer.slot is not None, 20), str(M.peer.slot))
    code_before, seen_before = list(H.code), H.codes_seen
    check("live-server-value-not-admitted", hw.until(lambda: any(k == "unadmitted" for k, _ in hw.ev), 20)
          and M.peer.slot not in H.peer.admitted, str([k for k, _ in hw.ev][-8:]))
    time.sleep(10)      # (past the helper's 8 s no_frames guard and the 10 s hold)
    v = H.peer.view()
    check("live-unadmitted-no-media", M.peer.slot not in H.peer.peers and all(m["slot"] != M.peer.slot for m in v["members"])
          and M.peer.slot not in H.peer.members_now(), f"{list(H.peer.peers)} {v['members']}")
    check("live-unadmitted-does-not-end-call", H.reason is None and A.reason is None and H.codes_seen == seen_before
          and H.code == code_before, f"{H.reason} {A.reason}")
    check("live-unadmitted-warned", any("did not let in" in b for _, b in hw.notes), str(hw.notes)[-300:])
    M.handle("hangup")
    mth.join(30)
    # the guest leaves; the host hangs up
    A.handle("hangup")
    ath.join(30)
    check("live-guest-left", A.reason == "ended", str(A.reason))
    H.handle("hangup")
    hth.join(30)
    check("live-host-ended", H.reason in ("ended", "GROUP_ENDED"), str(H.reason))



def main():
    try:
        url = server()
        os.environ["OSYR_CALL_SERVER"] = url
        srv = pv.Server(url)
        pv.set_say_code(False)
        print("1. formats and words")
        format_cases(srv)
        print("2. the command")
        command_cases(srv)
        bench_cases()
        peer_fix_cases()
        helper_cases()
        print("3. three sessions with the media helper")
        live_cases()
    finally:
        for p in CHILDREN:
            p.terminate()
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                p.kill()
    print(f"{TOTAL - len(FAILED)}/{TOTAL} passed" if FAILED else f"all {TOTAL} passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
