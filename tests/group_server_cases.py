#!/usr/bin/env python3
"""OSYR — the group-call ops of the call server (scripts/call-server.py), docs/GROUP-CALLS-PLAN.md section 7

Usage: tests/group_server_cases.py     prints the cases that fail; exit code 1 if any.
Same method as call_server_cases.py: the server in a thread on a random port, an injected clock, a short long
poll; one case starts the real `serve` command as a child process to read its log and files. Covers: create,
knock/lobby, admit/deny/remove/lock/unlock caps (only the host's), lobby limit, full, tickets, relay of sealed
blobs by slot (one slot each; "*" refused), host hand-over, end and a spent link, expiry, proof of work, limits (knocks,
sends, queue, waits, bytes), 1:1 still working next to it, nothing on disk, no ids or addresses in the log.
"""
import hashlib
import importlib.util
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import call_server_cases as C  # noqa: E402  (its helpers: start, post, blob; importing runs nothing)

S, post, blob = C.S, C.post, C.blob
bad, total = [], [0]


def check(name, ok, detail=""):
    total[0] += 1
    if not ok:
        bad.append(f"{name}  {detail}")


def new_group(srv, ip=None, mx=4, ttl=3600, topo="mesh"):
    room, join = secrets.token_hex(16), secrets.token_bytes(32)
    st, r = post(srv, {"op": "group.create", "room": room, "join_hash": hashlib.sha256(join).hexdigest(),
                       "max": mx, "topology": topo, "ttl": ttl, "pow": "x"}, ip)
    return room, join.hex(), st, r


def knock(srv, room, join, ip=None, **kw):
    return post(srv, {"op": "group.knock", "room": room, "join": join, "pow": "x", **kw}, ip)


def admit_one(srv, room, join, hcap, ip=None):
    """A guest knocks and the host admits: returns (slot, cap)."""
    st, k = knock(srv, room, join, ip)
    assert k.get("r") == "ok", k
    st, a = post(srv, {"op": "group.admit", "room": room, "cap": hcap, "knock": k["knock"]})
    assert a.get("r") == "ok", a
    st, w = post(srv, {"op": "group.wait", "room": room, "knock": k["knock"], "cap": k["cap"]})
    assert w.get("state") == "admitted" and w["slot"] == a["slot"], w
    return w["slot"], w["cap"]


def send(srv, room, slot, cap, to, b=None, seq=0):
    return post(srv, {"op": "group.send", "room": room, "slot": slot, "cap": cap, "to": to, "seq": seq,
                      "blob": b or blob()})


def recv(srv, room, slot, cap, after=0):
    return post(srv, {"op": "group.recv", "room": room, "slot": slot, "cap": cap, "after": after})


def data(r):
    """The messages of a group.recv answer without the leave/removal events."""
    return [m for m in r.get("msgs", []) if not m.get("gone")]


def hop(srv, op, room, cap, **kw):
    return post(srv, {"op": op, "room": room, "cap": cap, **kw})


def main():
    app, srv = C.start()
    T = C.T
    # -- create ------------------------------------------------------------------------------
    room, join, st, r = new_group(srv)
    check("create ok", st == 200 and r.get("r") == "ok" and len(r.get("cap", "")) == 32 and r.get("slot") == 0, (st, r))
    host = r["cap"]
    st, r = post(srv, {"op": "group.create", "room": room, "join_hash": "0" * 64, "max": 4, "topology": "mesh",
                       "ttl": 3600, "pow": "x"})
    check("create same id -> exists", r == {"r": "exists"}, r)
    for mx in (1, 9, 25, "4", True):
        st, r = new_group(srv, mx=mx)[2:]
        check(f"max {mx!r} refused (default server cap is 8)", st == 400, (st, r))
    check("max 8 ok", new_group(srv, mx=8)[2] == 200)
    check("topology checked", new_group(srv, topo="star")[2] == 400)
    check("ttl checked", new_group(srv, ttl=5)[2] == 400)
    appb, srvb = C.start(group_max=25)
    check("--group-max 25 allows 25", new_group(srvb, mx=25)[2] == 200 and new_group(srvb, mx=26)[2] == 400)
    appc, srvc = C.start(group_max=99)
    check("group max never passes the hard 25", appc.group_max == 25)
    # -- knock, lobby, admit / deny --------------------------------------------------------------
    st, r = knock(srv, room, "1" * 64)
    check("knock with a wrong proof -> gone", r == {"r": "gone"}, r)
    st, r = knock(srv, "f" * 32, join)
    check("knock on an unknown room -> gone (same answer)", r == {"r": "gone"}, r)
    hello = blob(30)
    st, k1 = knock(srv, room, join, blob=hello)
    check("knock ok, waits", k1.get("r") == "ok" and k1["state"] == "waiting" and len(k1["cap"]) == 32
          and k1["max"] == 4 and k1["topology"] == "mesh", k1)
    t0 = time.monotonic()
    st, w = post(srv, {"op": "group.wait", "room": room, "knock": k1["knock"], "cap": k1["cap"]})
    check("wait while waiting answers 'waiting' after the long poll", w.get("state") == "waiting"
          and time.monotonic() - t0 >= 0.25, w)
    st, w = post(srv, {"op": "group.wait", "room": room, "knock": k1["knock"], "cap": "0" * 32})
    check("wait with a wrong cap -> gone", w == {"r": "gone"}, w)
    st, m = hop(srv, "group.members", room, host, after=0)
    check("host sees the lobby with its opaque hello and no more", m.get("lobby") and
          m["lobby"][0]["blob"] == hello and m["lobby"][0]["knock"] == k1["knock"] and m["members"] == [0]
          and m["host"] == 0 and m["locked"] is False and set(m["lobby"][0]) == {"knock", "age", "blob"}, m)
    v = m["v"]
    st, m2 = hop(srv, "group.members", room, k1["cap"], after=0)
    check("a knocker's cap is not the host's", m2 == {"r": "gone"}, m2)
    st, a = hop(srv, "group.admit", room, k1["cap"], knock=k1["knock"])
    check("a guest cannot admit itself", a == {"r": "gone"}, a)
    st, a = hop(srv, "group.admit", room, host, knock=k1["knock"])
    check("host admits: slot 1", a == {"r": "ok", "slot": 1}, a)
    st, w = post(srv, {"op": "group.wait", "room": room, "knock": k1["knock"], "cap": k1["cap"]})
    check("guest learns slot and cap", w.get("state") == "admitted" and w["slot"] == 1 and len(w["cap"]) == 32
          and w["cap"] != k1["cap"] and w["host"] == 0, w)
    cap1 = w["cap"]
    st, m = hop(srv, "group.members", room, host, after=v)
    check("host's member list changed (opaque slots only)", m["members"] == [0, 1] and m["lobby"] == []
          and m["v"] > v, m)
    st, a = hop(srv, "group.admit", room, host, knock=k1["knock"])
    check("admit again -> gone", a == {"r": "gone"}, a)
    st, k2 = knock(srv, room, join)
    st, d = hop(srv, "group.deny", room, host, knock=k2["knock"])
    check("deny ok", d == {"r": "ok"}, d)
    st, w = post(srv, {"op": "group.wait", "room": room, "knock": k2["knock"], "cap": k2["cap"]})
    check("denied guest is told", w.get("state") == "denied" and "slot" not in w, w)
    st, k = knock(srv, room, join)
    check("the same link knocks again (multi-use)", k.get("r") == "ok", k)
    hop(srv, "group.deny", room, host, knock=k["knock"])
    st, d = hop(srv, "group.deny", room, cap1, knock=k["knock"])
    check("a member is not the host: deny -> gone", d == {"r": "gone"}, d)
    # -- lobby limit ---------------------------------------------------------------------------
    lobby = [knock(srv, room, join, ip=f"198.51.100.{i}")[1] for i in range(S.LOBBY_MAX + 1)]
    check("lobby holds 4 waiting, the 5th gets limit", [x.get("r") for x in lobby] == ["ok"] * 4 + ["limit"], lobby)
    st, m = hop(srv, "group.members", room, host, after=0)
    check("host sees exactly 4 waiting", len(m["lobby"]) == 4, m)
    for x in lobby[:4]:
        hop(srv, "group.deny", room, host, knock=x["knock"])
    # -- full ----------------------------------------------------------------------------------
    s2, cap2 = admit_one(srv, room, join, host)
    s3, cap3 = admit_one(srv, room, join, host)
    check("slots 2 and 3, never reused", (s2, s3) == (2, 3))
    st, k = knock(srv, room, join)
    check("knock on a full group -> full", k == {"r": "full"}, k)
    st, k5 = knock(srv, room, join)
    # remove frees a place but not the slot
    st, rm = hop(srv, "group.remove", room, host, slot=2)
    check("remove ok", rm == {"r": "ok"}, rm)
    st, r = recv(srv, room, 2, cap2)
    check("removed member's cap dies at once", r == {"r": "gone"}, r)
    st, r = send(srv, room, 2, cap2, 0)
    check("removed member cannot send", r == {"r": "gone"}, r)
    st, rm = hop(srv, "group.remove", room, host, slot=0)
    check("the host cannot remove itself", rm == {"r": "gone"}, rm)
    st, rm = hop(srv, "group.remove", room, cap1, slot=3)
    check("a member cannot remove", rm == {"r": "gone"}, rm)
    st, rm = hop(srv, "group.remove", room, host, slot=77)
    check("remove an absent slot -> gone", rm == {"r": "gone"}, rm)
    s4, cap4 = admit_one(srv, room, join, host)
    check("new member gets a fresh slot number", s4 == 4, s4)
    app.hits.pop("wrong", None)      # the checks above are deliberate wrong guesses from one address
    app.hits.pop("knocks", None)
    # -- lock ----------------------------------------------------------------------------------
    st, l = hop(srv, "group.lock", room, cap1)
    check("a member cannot lock", l == {"r": "gone"}, l)
    st, l = hop(srv, "group.lock", room, host)
    check("host locks", l == {"r": "ok"}, l)
    hop(srv, "group.remove", room, host, slot=4)
    st, k = knock(srv, room, join)
    check("knock while locked -> locked", k == {"r": "locked"}, k)
    st, m = hop(srv, "group.members", room, host, after=0)
    check("host sees the lock", m["locked"] is True, m)
    st, l = hop(srv, "group.unlock", room, host)
    st, k = knock(srv, room, join)
    check("unlocked: knock ok again", k.get("r") == "ok", k)
    hop(srv, "group.deny", room, host, knock=k["knock"])
    app.hits.pop("wrong", None)
    # -- relay of sealed blobs by slot -------------------------------------------------------------
    s5, cap5 = admit_one(srv, room, join, host)
    b1 = blob(40)
    st, r = send(srv, room, 1, cap1, 3, b1, seq=7)
    check("direct send", r == {"r": "ok", "to": 1}, r)
    st, r = recv(srv, room, 3, cap3)
    d3 = data(r)
    check("addressee gets it with the sender's slot", [(m["from"], m["seq"], m["blob"]) for m in d3] == [(1, 7, b1)]
          and r["ended"] is False and r["host"] == 0, r)
    st, r = recv(srv, room, 5, cap5)
    check("another member does not", data(r) == [], r)
    st, r = recv(srv, room, 1, cap1)
    check("not even the sender", data(r) == [], r)
    st, r = recv(srv, room, 3, cap1)
    check("slot with another member's cap -> gone", r == {"r": "gone"}, r)
    st, r = send(srv, room, 1, cap1, "*", blob(10))
    check("no broadcast: to \"*\" refused (review G4.5)", st == 400, (st, r))
    send(srv, room, 1, cap1, 3, blob(10))
    st, r = recv(srv, room, 3, cap3, after=d3[0]["n"])
    check("after drops what was read; the next is next", [(m["n"], m["from"]) for m in r["msgs"]]
          == [(d3[0]["n"] + 1, 1)], r)
    # a retried send (CALLS-PLAN 5.8: its answer was lost in a network change): same seq and blob, queued once
    n0 = len(data(recv(srv, room, 3, cap3, after=0)[1]))
    bd = blob(11)
    st1, r1 = send(srv, room, 1, cap1, 3, bd, seq=7)
    st2, r2 = send(srv, room, 1, cap1, 3, bd, seq=7)
    check("a retried send is ok and queued once", st1 == st2 == 200 and r1 == r2 == {"r": "ok", "to": 1}
          and len(data(recv(srv, room, 3, cap3, after=0)[1])) == n0 + 1, (r1, r2))
    st, r = send(srv, room, 1, cap1, 1)
    check("send to self refused", st == 400, (st, r))
    st, r = send(srv, room, 1, cap1, 2)
    check("send to a removed slot -> absent", r == {"r": "absent"}, r)
    st, r = send(srv, room, 1, "0" * 32, 3)
    check("send with a wrong cap -> gone", r == {"r": "gone"}, r)
    st, r = post(srv, {"op": "group.send", "room": room, "slot": 1, "cap": cap1, "to": 3, "seq": 0, "blob": "!!!"})
    check("send needs a base64 blob", st == 400, (st, r))
    st, r = post(srv, {"op": "group.send", "room": room, "slot": 1, "cap": cap1, "to": 3, "seq": 0,
                       "blob": "A" * (S.MAX_BLOB + 1)})
    check("send over 8 KB refused", st == 400, (st, r))
    check("held bytes are counted", app.bytes > 0, app.bytes)
    # long poll wakes on a send
    got = []
    last = max((m["n"] for m in recv(srv, room, 5, cap5, after=0)[1]["msgs"]), default=0)
    th = threading.Thread(target=lambda: got.append(recv(srv, room, 5, cap5, after=last)[1]))
    app.wait_s = 5
    th.start()
    time.sleep(0.3)
    send(srv, room, 3, cap3, 5, b1)
    th.join(4)
    check("recv wakes as soon as something arrives", got and any(m["from"] == 3 for m in got[0]["msgs"]), got)
    app.wait_s = 0.3
    # a newer wait of the same slot takes over
    app.wait_s = 3
    got = []
    th = threading.Thread(target=lambda: got.append(recv(srv, room, 5, cap5, after=9)[1]))
    th.start()
    time.sleep(0.3)
    t0 = time.monotonic()
    recv(srv, room, 5, cap5, after=9)
    th.join(5)
    app.wait_s = 0.3
    check("one wait per slot: the older answers empty at once", got and got[0]["msgs"] == []
          and time.monotonic() - t0 < 4, got)
    app.hits.pop("wrong", None)
    # -- host leaves: the lowest slot takes over -----------------------------------------------------
    st, r = hop(srv, "group.leave", room, host, slot=0)
    check("host leaves", r == {"r": "ok"}, r)
    st, r = recv(srv, room, 1, cap1)
    check("the lowest remaining slot is host now", r["host"] == 1, r)
    st, m = hop(srv, "group.members", room, host, after=0)
    check("the old host cap is dead", m == {"r": "gone"}, m)
    st, m = hop(srv, "group.members", room, cap1, after=0)
    check("the new host reads the member list", m.get("members") == [1, 3, 5] and m["host"] == 1, m)
    st, l = hop(srv, "group.lock", room, cap1)
    check("and has the host rights", l == {"r": "ok"}, l)
    hop(srv, "group.unlock", room, cap1)
    app.hits.pop("wrong", None)
    # -- end: the link is spent ------------------------------------------------------------------
    st, e = hop(srv, "group.end", room, cap3)
    check("a member cannot end it", e == {"r": "gone"}, e)
    st, e = hop(srv, "group.end", room, cap1)
    check("host ends", e == {"r": "ok"}, e)
    st, r = recv(srv, room, 3, cap3)
    check("members see 'ended'", r.get("ended") is True and r["msgs"] == [], r)
    st, r = send(srv, room, 3, cap3, 5)
    check("no sends after the end", r == {"r": "gone"}, r)
    st, k = knock(srv, room, join)
    check("link does not open after the end", k == {"r": "gone"}, k)
    check("the end drops queued messages", app.bytes == 0 or all(not g.q.get(s) for g in app.groups.values()
          for s in g.q if g.ended_at is not None))
    T[0] += S.FORGET_AFTER_END + 1
    app.purge()
    check("room forgotten 10 s after the end", room not in app.groups)
    st, r = post(srv, {"op": "group.create", "room": room, "join_hash": "0" * 64, "max": 4, "topology": "mesh",
                       "ttl": 3600, "pow": "x"})
    check("its id is a spent mark: create -> exists", r == {"r": "exists"}, r)
    st, r = post(srv, {"op": "room.create", "room": room, "join_hash": "0" * 64, "ttl": 3600, "pow": "x"})
    check("also for 1:1 create", r == {"r": "exists"}, r)
    # last leave ends it
    room2, join2, st, r = new_group(srv, mx=3)
    h2 = r["cap"]
    sl, cl = admit_one(srv, room2, join2, h2)
    hop(srv, "group.leave", room2, h2, slot=0)
    st, r = hop(srv, "group.leave", room2, cl, slot=sl)
    check("the last one out ends the group", app.groups[room2].ended_at is not None and r == {"r": "ok"}, r)
    # -- tickets (rung contacts) -------------------------------------------------------------------
    room3, join3, st, r = new_group(srv, mx=3)
    h3 = r["cap"]
    tk = secrets.token_bytes(32)
    st, i = hop(srv, "group.invite", room3, h3, invite_hash=hashlib.sha256(tk).hexdigest())
    check("invite ok", i == {"r": "ok"}, i)
    st, i = hop(srv, "group.invite", room3, "0" * 32, invite_hash="1" * 64)
    check("invite by a non-host -> gone", i == {"r": "gone"}, i)
    st, k = knock(srv, room3, join3, ticket=secrets.token_hex(32))
    check("a wrong ticket waits like any guest", k.get("state") == "waiting", k)
    hop(srv, "group.deny", room3, h3, knock=k["knock"])
    st, k = knock(srv, room3, "2" * 64, ticket=tk.hex())
    check("a ticket does not replace the link proof", k == {"r": "gone"}, k)
    st, k = knock(srv, room3, join3, ticket=tk.hex())
    check("a ticket is admitted without the lobby", k.get("state") == "admitted", k)
    st, w = post(srv, {"op": "group.wait", "room": room3, "knock": k["knock"], "cap": k["cap"]})
    check("and gets its slot", w.get("state") == "admitted" and w["slot"] == 1, w)
    st, k = knock(srv, room3, join3, ticket=tk.hex())
    check("a ticket works once", k.get("state") == "waiting", k)
    hop(srv, "group.lock", room3, h3)
    app.hits.pop("knocks", None)
    app.hits.pop("wrong", None)
    # -- expiry --------------------------------------------------------------------------------
    room4, join4, st, r = new_group(srv, ttl=60)
    T[0] += 61
    st, k = knock(srv, room4, join4)
    check("an unjoined group dies at its ttl", k == {"r": "gone"}, k)
    app.purge()
    st, r = post(srv, {"op": "group.create", "room": room4, "join_hash": "0" * 64, "max": 4, "topology": "mesh",
                       "ttl": 600, "pow": "x"})
    check("an unstarted group leaves no mark", r.get("r") == "ok", r)
    room5, join5, st, r = new_group(srv, ttl=60)
    h5 = r["cap"]
    admit_one(srv, room5, join5, h5)
    T[0] += 3600
    check("once started it outlives the ttl (4 h)", knock(srv, room5, join5)[1].get("r") == "ok")
    T[0] += 4 * 3600
    app.purge()
    check("but not 4 hours", room5 not in app.groups)
    # a stale knock leaves the lobby
    app.hits.pop("knocks", None)
    room6, join6, st, r = new_group(srv)
    h6 = r["cap"]
    for i in range(S.LOBBY_MAX):
        knock(srv, room6, join6, ip=f"198.51.101.{i}")
    T[0] += S.KNOCK_TTL + 1
    st, k = knock(srv, room6, join6, ip="198.51.101.50")
    check("stale knocks free their lobby places", k.get("r") == "ok", k)
    # -- proof of work ---------------------------------------------------------------------------
    appp, srvp = C.start(pow_bits=8)
    rm = secrets.token_hex(16)
    st, r = post(srvp, {"op": "group.create", "room": rm, "join_hash": "0" * 64, "max": 4, "topology": "mesh",
                        "ttl": 600, "pow": "x"})
    check("create without work -> 400", st == 400, (st, r))
    st, ch = post(srvp, {"op": "pow.challenge"})
    n = 0
    while not S.pow_ok(rm, str(n), 8, ch["challenge"]):
        n += 1
    st, r = post(srvp, {"op": "group.create", "room": rm, "join_hash": hashlib.sha256(b"\1" * 32).hexdigest(),
                        "max": 4, "topology": "mesh", "ttl": 600, "challenge": ch["challenge"], "pow": str(n)})
    check("create with work ok", r.get("r") == "ok", r)
    st, r = knock(srvp, rm, (b"\1" * 32).hex())
    check("knock without work -> 400", st == 400, (st, r))
    st, ch = post(srvp, {"op": "pow.challenge"})
    n = 0
    while not S.pow_ok(rm, str(n), 8, ch["challenge"]):
        n += 1
    st, r = post(srvp, {"op": "group.knock", "room": rm, "join": (b"\1" * 32).hex(), "challenge": ch["challenge"],
                        "pow": str(n)})
    check("knock with work ok", r.get("r") == "ok", r)
    # -- limits ---------------------------------------------------------------------------------
    app2, srv2 = C.start()
    rl, jl, st, r = new_group(srv2, mx=3)
    hl = r["cap"]
    codes = [knock(srv2, rl, "3" * 64, ip="192.0.2.50")[0] for _ in range(12)]
    check("wrong join proofs lock a visitor out", codes[-1] == 429 and 200 in codes, codes)
    app2.hits.clear()
    for i in range(S.LIM_KNOCKS[0] + 1):
        st, k = knock(srv2, rl, jl, ip="192.0.2.51")
        if k.get("r") == "ok" and i % 3 == 2:
            hop(srv2, "group.deny", rl, hl, knock=k["knock"])
    check("knocks per visitor per hour", st == 429, (st, k))
    codes = [new_group(srv2, ip="192.0.2.52")[2] for _ in range(S.LIM_ROOMS[0] + 1)]
    check("rooms per visitor per hour (shared with 1:1)", codes[-1] == 429 and codes[0] == 200, codes[-3:])
    # sends per member and queue
    app3, srv3 = C.start()
    r3, j3, st, r = new_group(srv3, mx=8)
    h3, (s1, c1) = r["cap"], admit_one(srv3, r3, j3, r["cap"])
    out = [send(srv3, r3, 0, h3, 1, blob(8))[0] for _ in range(S.GROUP_QUEUE + 1)]
    check("unread messages per member are capped", out[-1] == 429 and out[0] == 200, out[-2:])
    r3, j3, st, r = new_group(srv3, mx=2)
    h3, (s1, c1) = r["cap"], admit_one(srv3, r3, j3, r["cap"])
    out = []
    for _ in range(S.GROUP_SENDS_PER_MEMBER * 2 + 1):
        out.append(send(srv3, r3, 0, h3, 1, blob(8))[0])
        recv(srv3, r3, 1, c1, after=10 ** 6)
    check("sends per member are capped", out[-1] == 429 and out[0] == 200, out[-2:])
    C.T[0] += S.GROUP_WINDOW + 1
    check("the send budget is per window: a long call goes on (review G4.6)",
          send(srv3, r3, 0, h3, 1, blob(8))[0] == 200)
    app4, srv4 = C.start()
    r4, j4, st, r = new_group(srv4, mx=2)
    h4, (s1, c1) = r["cap"], admit_one(srv4, r4, j4, r["cap"])
    big = blob(5000)
    n = 0
    while True:
        st, r = send(srv4, r4, 0, h4, 1, big, seq=n)   # (a new seq each: the same seq and blob is a retry)
        if st != 200:
            break
        n += 1
        recv(srv4, r4, 1, c1, after=10 ** 6)
        if n > 100:
            break
    check("bytes per member and window are capped", st == 429 and 5 < n <= 40, (st, n))
    st, r = send(srv4, r4, 1, c1, 0, big)
    check("each member has its own share", st == 200, (st, r))
    C.T[0] += S.GROUP_WINDOW + 1
    check("the byte budget is per window", send(srv4, r4, 0, h4, 1, big)[0] == 200)
    old = S.LIM_GROUP_VISITOR_BYTES
    S.LIM_GROUP_VISITOR_BYTES = (30000, 600)
    try:
        r4b, j4b, st, r = new_group(srv4, mx=2, ip="10.9.9.9")
        h4b, (s1b, c1b) = r["cap"], admit_one(srv4, r4b, j4b, r["cap"], ip="10.9.9.9")
        sts = [post(srv4, {"op": "group.send", "room": r4b, "slot": 0, "cap": h4b, "to": 1, "seq": i, "blob": big},
                    "10.9.9.9")[0] for i in range(6)]
        check("bytes per visitor into groups are capped", sts[0] == 200 and sts[-1] == 429, sts)
        st, r = post(srv4, {"op": "group.send", "room": r4b, "slot": 1, "cap": c1b, "to": 0, "seq": 0, "blob": big},
                     "10.9.9.10")
        check("another visitor is not charged for it", st == 200, (st, r))
    finally:
        S.LIM_GROUP_VISITOR_BYTES = old
    # the whole-service byte budget
    app5, srv5 = C.start()
    r5, j5, st, r = new_group(srv5, mx=3)
    h5, (s1, c1) = r["cap"], admit_one(srv5, r5, j5, r["cap"])
    app5.bytes = S.MAX_BYTES - 100
    st, r = send(srv5, r5, 0, h5, 1, blob(200))
    check("whole-service byte budget", st == 429, (st, r))
    # broadcast counts one copy per addressee
    app6, srv6 = C.start()
    r6, j6, st, r = new_group(srv6, mx=4)
    h6 = r["cap"]
    for _ in range(3):
        admit_one(srv6, r6, j6, h6)
    b0 = app6.bytes
    st, r = send(srv6, r6, 0, h6, "*", blob(100))
    check("no broadcast fan-out held in RAM", st == 400 and app6.bytes == b0, (st, app6.bytes - b0))
    # waits: per visitor and in all, shared with 1:1
    app7, srv7 = C.start()
    app7.wait_s = 2
    r7, j7, st, r = new_group(srv7, mx=8)
    h7 = r["cap"]
    members = [(0, h7)] + [admit_one(srv7, r7, j7, h7) for _ in range(S.MAX_WAITS_PER_BUCKET - 1)]
    res = []
    ths = [threading.Thread(target=lambda s=s, c=c: res.append(recv(srv7, r7, s, c, after=10 ** 6)[0]))
           for s, c in members]
    for t in ths:
        t.start()
        time.sleep(0.05)
    st = post(srv7, {"op": "group.members", "room": r7, "cap": h7, "after": 10 ** 6})[0]
    check("long polls are capped per visitor", st == 429, st)
    for t in ths:
        t.join(5)
    check("the others were answered", res.count(200) == S.MAX_WAITS_PER_BUCKET, res)
    check("no wait is left counted", app7.waits == 0 and not app7.waits_ip, (app7.waits, dict(app7.waits_ip)))
    S.MAX_WAITS, old = 1, S.MAX_WAITS
    try:
        th = threading.Thread(target=lambda: recv(srv7, r7, 0, h7, after=10 ** 6))
        th.start()
        time.sleep(0.2)
        st, r = post(srv7, {"op": "group.members", "room": r7, "cap": h7, "after": 10 ** 6}, ip="192.0.2.60")
        check("whole-service waits cap also stops group polls", st == 429, (st, r))
        th.join(5)
    finally:
        S.MAX_WAITS = old
    # members long poll wakes when someone knocks
    app7.wait_s = 5
    got = []
    hop(srv7, "group.remove", r7, h7, slot=1)              # a place is free again
    st, m = hop(srv7, "group.members", r7, h7, after=0)
    th = threading.Thread(target=lambda: got.append(hop(srv7, "group.members", r7, h7, after=m["v"])[1]),)
    th.start()
    time.sleep(0.3)
    knock(srv7, r7, j7, ip="192.0.2.61")
    th.join(4)
    check("host's member poll wakes on a knock", got and len(got[0]["lobby"]) == 1, got)
    app7.wait_s = 0.3
    # -- malformed ----------------------------------------------------------------------------------
    for body in ({"op": "group.knock", "room": "zz", "join": "0" * 64}, {"op": "group.knock", "room": "a" * 32},
                 {"op": "group.knock", "room": "a" * 32, "join": "0" * 64, "blob": "A" * 3000},
                 {"op": "group.knock", "room": "a" * 32, "join": "0" * 64, "ticket": "xx"},
                 {"op": "group.admit", "room": "a" * 32, "cap": "0" * 32},
                 {"op": "group.send", "room": "a" * 32, "slot": 300, "cap": "0" * 32, "to": 1, "seq": 0, "blob": "AA"},
                 {"op": "group.recv", "room": "a" * 32, "slot": 0, "cap": "0" * 32, "after": -1},
                 {"op": "group.remove", "room": "a" * 32, "cap": "0" * 32, "slot": "1"},
                 {"op": "group.wait", "room": "a" * 32, "cap": "0" * 32}):
        st, r = post(srv, body)
        check("malformed -> 400: " + body["op"], st == 400, (st, r))
    st, r = post(srv, {"op": "group.admit", "room": "a" * 32, "cap": "0" * 32, "knock": "1" * 32})
    check("unknown room -> gone", (st, r) == (200, {"r": "gone"}), (st, r))
    # -- 1:1 still works beside it ---------------------------------------------------------------------
    rm1, jn1, st, r = C.new_room(srv)
    check("1:1 room.create unchanged", st == 200 and r.get("r") == "ok", r)
    check("counts show groups", "groups" in app.counts())
    # -- the server answers as a real process: nothing on disk, no ids in the log -------------------------
    srv_dirs = tempfile.mkdtemp(prefix="osyr-group-test-")
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    out_path = os.path.join(srv_dirs, "out.log")
    secrets_seen = []
    with open(out_path, "wb") as logf:
        p = subprocess.Popen([sys.executable, "-I", os.path.join(ROOT, "scripts", "call-server.py"), "serve",
                              "--port", str(port), "--pow-bits", "0", "--group-max", "12"], stdout=logf,
                             stderr=subprocess.STDOUT, cwd=srv_dirs)
        try:
            for _ in range(50):
                try:
                    socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
                    break
                except OSError:
                    time.sleep(0.1)

            class Fake:
                server_address = ("127.0.0.1", port)
            before = set(os.listdir(srv_dirs))
            ip = "203.0.113.88"
            rr, jj, st, r = new_group(Fake, ip=ip, mx=12)
            hcap = r["cap"]
            check("real process: group.create with --group-max 12", st == 200 and r.get("r") == "ok", (st, r))
            st, k = knock(Fake, rr, jj, ip=ip, blob="SECRETHELLOSECR1")
            post(Fake, {"op": "group.admit", "room": rr, "cap": hcap, "knock": k["knock"]}, ip=ip)
            st, w = post(Fake, {"op": "group.wait", "room": rr, "knock": k["knock"], "cap": k["cap"]}, ip=ip)
            send(Fake, rr, 0, hcap, w["slot"], "SECRETBLOBSECRET")
            knock(Fake, rr, "9" * 64, ip=ip)
            post(Fake, None, raw="{broken " + rr, ip=ip)
            post(Fake, {"op": "group.end", "room": rr, "cap": hcap}, ip=ip)
            secrets_seen = [rr, jj, hcap, w["cap"], k["knock"], k["cap"], ip, "SECRETBLOBSECRET", "SECRETHELLOSECR1",
                            "9" * 64]
            files_open = [os.readlink(f"/proc/{p.pid}/fd/{x}") for x in os.listdir(f"/proc/{p.pid}/fd")]
            check("process has no regular file open for writing", not [f for f in files_open
                  if f.startswith("/") and not f.startswith(("/dev/", "/proc/", "/usr/", "/lib", "/etc/",
                                                             "/opt/", "/home/", "/sys/")) and f != out_path
                  and "socket" not in f and "pipe" not in f and "anon_inode" not in f], files_open)
            check("process made no file in its folder", set(os.listdir(srv_dirs)) == before)
            time.sleep(0.2)
        finally:
            p.terminate()
            p.wait(10)
    logtext = open(out_path, "rb").read().decode(errors="replace")
    for secret in secrets_seen:
        check("log has no secret: " + secret[:8], secret not in logtext, logtext[:200])
    check("log says what it should", "call-server on 127.0.0.1" in logtext and "RAM only" in logtext, logtext[:200])
    # an exception inside a group op logs a kind only
    app9, srv9 = C.start()
    app9.group_knock = lambda who, d: (_ for _ in ()).throw(ValueError("SECRETROOM"))
    st, r = post(srv9, {"op": "group.knock", "room": "a" * 32, "join": "0" * 64})
    check("an exception gives 500 without detail", st == 500 and "SECRET" not in str(r), (st, r))
    check("counted by kind", app9.stats.get("error_ValueError") == 1, dict(app9.stats))
    check("stats hold no ids", not any(len(k) > 40 for a in (app, app2, app3, app7) for k in a.stats))
    # everything forgotten at the end
    for a in (app, app2, app3, app4, app5, app6, app7):
        pass
    T[0] += 5 * 3600
    app.purge()
    check("everything is forgotten in the end", not app.groups and app.bytes == 0, (len(app.groups), app.bytes))
    order_cases()
    print(f"{total[0]} checks")
    if bad:
        print("FAILED:")
        for b in bad:
            print("  ", b)
        return 1
    print("all pass")
    return 0


def order_cases():
    """G1 needs (plan 5.3): `from` stamped from the sender's cap, per-recipient order, and a leave or removal
    delivered to each member in the same order as the messages around it."""
    app, srv = C.start()
    room, join, st, r = new_group(srv, mx=5)
    h = r["cap"]
    m1 = admit_one(srv, room, join, h)
    m2 = admit_one(srv, room, join, h)
    m3 = admit_one(srv, room, join, h)
    caps = {0: h, m1[0]: m1[1], m2[0]: m2[1], m3[0]: m3[1]}
    st, r = post(srv, {"op": "group.send", "room": room, "slot": 1, "cap": h, "to": 2, "seq": 0, "blob": blob()})
    check("order: slot 1 with the host's cap is refused (from cannot be chosen)", r == {"r": "gone"}, r)
    app.hits.pop("wrong", None)
    sent = []
    for i in range(30):                          # three senders interleaved towards slot 3
        f = (0, 1, 2)[i % 3]
        b = blob(8 + i)
        send(srv, room, f, caps[f], 3, b, seq=i)
        sent.append((f, i, b))
    st, r = recv(srv, room, 3, caps[3])
    check("order: every message, in the order sent, from stamped", [(m["from"], m["seq"], m["blob"]) for m in r["msgs"]]
          == sent, r)
    check("order: n grows by one", [m["n"] for m in r["msgs"]] == list(range(1, 31)), r)
    after = {k: 0 for k in caps}
    for k in caps:                                 # read everything so far
        st, r = recv(srv, room, k, caps[k])
        if r.get("msgs"):
            after[k] = r["msgs"][-1]["n"]
    # host sends A to everyone, removes slot 2, then sends B (the next epoch): every member sees A, gone(2), B
    hop_send = lambda to, b: send(srv, room, 0, h, to, b)   # noqa: E731
    ba, bb = blob(20), blob(21)
    for k in (1, 2, 3):
        hop_send(k, ba)
    st, rm = hop(srv, "group.remove", room, h, slot=2)
    for k in (1, 3):
        hop_send(k, bb)
    bc = blob(22)
    send(srv, room, 3, caps[3], 1, bc)        # a member's message after the removal too
    for k in (1, 3):
        st, r = recv(srv, room, k, caps[k], after=after[k])
        seen = [("gone", m["from"]) if m.get("gone") else (m["from"], m["blob"]) for m in r["msgs"]]
        want = [(0, ba), ("gone", 2), (0, bb)] + ([(3, bc)] if k == 1 else [])
        check(f"removal: slot {k} sees A, gone(2), B in that order", seen == want, seen)
        check("removal event carries no blob or seq", all(set(m) == {"n", "from", "gone"} for m in r["msgs"] if m.get("gone")), r)
        after[k] = r["msgs"][-1]["n"]
    st, r = recv(srv, room, 2, caps[2])
    check("the removed slot reads nothing", r == {"r": "gone"}, r)
    # a member leaves: the others get gone(slot) after what it sent before leaving
    bl = blob(23)
    send(srv, room, 3, caps[3], 1, bl)
    hop(srv, "group.leave", room, caps[3], slot=3)
    for k in (0, 1):
        st, r = recv(srv, room, k, caps[k], after=after.get(k, 0) if k else 0)
        seen = [("gone", m["from"]) if m.get("gone") else (m["from"], m["blob"]) for m in r["msgs"]]
        check(f"leave: slot {k} sees the leaver's last message, then gone(3)", seen[-1] == ("gone", 3)
              and (k == 0 or seen[-2] == (3, bl)), seen)
    # the host leaves: the new host (lowest slot) gets gone(0) before anything it sends next
    hop(srv, "group.leave", room, h, slot=0)
    st, r = recv(srv, room, 1, caps[1], after=after[1])
    check("host leaves: slot 1 gets gone(0) and the host rights", r["msgs"][-1] == {"n": r["msgs"][-1]["n"], "from": 0,
          "gone": True} and r["host"] == 1, r)
    check("gone events count in the held bytes and leave none behind",
          app.bytes == sum(len(m[3] or "") + S.MSG_COST for g in app.groups.values() for q in g.q.values() for m in q),
          app.bytes)
    T = C.T
    T[0] += 5 * 3600
    app.purge()
    check("order: everything forgotten", not app.groups and app.bytes == 0, app.bytes)
    # turn.cred for a group member
    secret = secrets.token_bytes(40)
    appt, srvt = C.start(turn_secret=secret, turn_urls=["turn:127.0.0.1:3478?transport=udp"])
    room, join, st, r = new_group(srvt, mx=3)
    h = r["cap"]
    st, t = post(srvt, {"op": "turn.cred", "room": room, "slot": 0, "cap": h})
    check("no TURN for a host alone (review G4.4)", t == {"r": "wait"}, t)
    s1, c1 = admit_one(srvt, room, join, h)
    st, t = post(srvt, {"op": "turn.cred", "room": room, "slot": s1, "cap": c1})
    import base64 as _b64
    import hmac as _hmac
    check("group turn.cred ok for a member", t.get("r") == "ok" and t["urls"] == ["turn:127.0.0.1:3478?transport=udp"]
          and t["credential"] == _b64.b64encode(_hmac.new(secret, t["username"].encode(), "sha1").digest()).decode(), t)
    st, t = post(srvt, {"op": "turn.cred", "room": room, "slot": s1, "cap": h})
    check("group turn.cred with another member's cap -> gone", t == {"r": "gone"}, t)
    appt.hits.pop("wrong", None)
    st, k = knock(srvt, room, join)
    st, t = post(srvt, {"op": "turn.cred", "room": room, "slot": 2, "cap": k["cap"]})
    check("a knocker in the lobby gets no TURN", t == {"r": "gone"}, t)
    appt.hits.pop("wrong", None)
    got = [post(srvt, {"op": "turn.cred", "room": room, "slot": 0, "cap": h})[1].get("r") for _ in range(5)]
    check("got 4 after waiting", got[:4] == ["ok"] * 4, got)
    check("4 TURN credentials per slot", got == ["ok"] * 4 + ["limit"], got)
    app0, srv0 = C.start()
    room, join, st, r = new_group(srv0, mx=3)
    admit_one(srv0, room, join, r["cap"])
    st, t = post(srv0, {"op": "turn.cred", "room": room, "slot": 0, "cap": r["cap"]})
    check("no TURN configured -> none", t == {"r": "none"}, t)
    for x in (srv, srvt, srv0):
        x.shutdown()


if __name__ == "__main__":
    sys.exit(main())
