#!/usr/bin/env python3
"""OSYR — the call server (scripts/call-server.py), docs/CALLS-PLAN.md section 5.2

Usage: tests/call_server_cases.py     prints the cases that fail; exit code 1 if any.
The server runs in a thread of this process on a random free port, with an injected clock (no sleeping) and a
short long-poll; nothing is installed, no root. One case starts the real `serve` command as a child process on a
free port to read its log and its files. Covers: create/join/send/recv/end, one guest only, caps, expiry (unjoined
ttl, joined 4 h), forget 10 s after the end, proof of work, limits (rooms, wrong proofs, messages, waits, rings,
whole-service), malformed input, mailboxes, long-poll timing, nothing on disk, no ids or addresses in the log;
room.peek (ring mode, CALLS-PLAN 5.10).
"""
import hashlib
import http.client
import importlib.util
import json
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
spec = importlib.util.spec_from_file_location("call_server", os.path.join(ROOT, "scripts", "call-server.py"))
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)

bad = []
total = [0]
T = [1000.0]


def check(name, ok, detail=""):
    total[0] += 1
    if not ok:
        bad.append(f"{name}  {detail}")


def clock():
    return T[0]


def start(**kw):
    kw.setdefault("pow_bits", 0)
    kw.setdefault("wait_s", 0.3)
    app = S.App(clock=clock, **kw)
    srv = S.make_server(app, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return app, srv


def post(srv, body, ip=None, path="/call/api/v1", raw=None, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
    h = {"Content-Type": "application/json"}
    if ip:
        h["X-Forwarded-For"] = ip
    h.update(headers or {})
    c.request("POST", path, raw if raw is not None else json.dumps(body), h)
    r = c.getresponse()
    data = r.read()
    c.close()
    try:
        return r.status, json.loads(data)
    except ValueError:
        return r.status, data


def blob(n=20):
    return __import__("base64").urlsafe_b64encode(secrets.token_bytes(n)).decode().rstrip("=")


def new_room(srv, ip=None, ttl=3600):
    room = secrets.token_hex(16)
    join = secrets.token_bytes(32)
    st, r = post(srv, {"op": "room.create", "room": room, "join_hash": hashlib.sha256(join).hexdigest(),
                       "ttl": ttl, "pow": "x"}, ip)
    return room, join.hex(), st, r


def peek_cases():
    """room.peek (ring mode, docs/CALLS-PLAN.md 5.10): waiting / gone, read only, a wrong join costs a guess, an unknown
    room answers and costs exactly as a gone one, nothing stored, nothing logged but counts."""
    app, srv = start()
    ip = "198.51.100.61"

    def peek(room, join, who=ip):
        return post(srv, {"op": "room.peek", "room": room, "join": join}, ip=who)
    room, join, st, r = new_room(srv, ip=ip)
    cap_a = r["cap"]
    before = (dict(app.rooms[room].__dict__, cond=None, q=None), app.counts(), app.bytes)
    check("peek waiting", peek(room, join) == (200, {"r": "waiting"}), peek(room, join))
    after = (dict(app.rooms[room].__dict__, cond=None, q=None), app.counts(), app.bytes)
    check("peek sets nothing and stores nothing", before == after and not app.rooms[room].joined
          and app.rooms[room].cap["b"] is None, (before, after))
    check("peek does not consume: the guest still joins", post(srv, {"op": "room.join", "room": room, "join": join},
                                                               ip="198.51.100.62")[1].get("r") == "ok")
    check("peek after join -> gone", peek(room, join) == (200, {"r": "gone"}))
    check("a right join on a joined room costs no guess", not app.hits["wrong"].get(ip))
    room2, join2, st, r = new_room(srv, ip=ip)
    check("peek a second room waiting", peek(room2, join2)[1] == {"r": "waiting"})
    post(srv, {"op": "room.end", "room": room2, "cap": r["cap"]})
    check("peek after end -> gone", peek(room2, join2) == (200, {"r": "gone"}))
    T[0] += 11
    app.purge()
    check("peek after the room is forgotten -> gone", peek(room2, join2, "198.51.100.63") == (200, {"r": "gone"}))
    check("... which costs a guess (it is unknown now)", len(app.hits["wrong"].get("198.51.100.63", ())) == 1)
    room3, join3, st, r = new_room(srv, ip=ip)
    wrong = secrets.token_bytes(32).hex()
    check("peek wrong join -> gone", peek(room3, wrong, "198.51.100.64") == (200, {"r": "gone"}))
    check("... counted as a wrong guess", len(app.hits["wrong"].get("198.51.100.64", ())) == 1, dict(app.hits["wrong"]))
    check("peek wrong join leaves the room waiting", peek(room3, join3)[1] == {"r": "waiting"})
    check("peek wrong join on a joined room -> gone and a guess", peek(room, wrong, "198.51.100.65") == (200, {"r": "gone"})
          and len(app.hits["wrong"].get("198.51.100.65", ())) == 1)
    unknown = secrets.token_hex(16)
    a1 = peek(unknown, wrong, "198.51.100.66")
    check("peek unknown room -> gone, same answer as a gone one", a1 == (200, {"r": "gone"}) == peek(room, wrong, "198.51.100.67"))
    check("... and the same cost", len(app.hits["wrong"]["198.51.100.66"]) == len(app.hits["wrong"]["198.51.100.67"]) == 1)
    for i in range(S.LIM_WRONG[0]):
        peek(secrets.token_hex(16), wrong, "198.51.100.68")
    check("too many wrong peeks -> limit", peek(room3, join3, "198.51.100.68") == (429, {"r": "limit"}))
    check("... and room.join is blocked for that visitor too",
          post(srv, {"op": "room.join", "room": room3, "join": join3}, ip="198.51.100.68")[0] == 429)
    for body, why in (({"room": "zz", "join": join3}, "room"), ({"room": room3, "join": "1" * 63}, "join"),
                      ({"room": room3}, "join"), ({"join": join3}, "room"), ({"room": 5, "join": join3}, "room"),
                      ({"room": room3.upper(), "join": join3}, "room")):
        st, rr = post(srv, dict(body, op="room.peek"), ip="198.51.100.69")
        check("peek malformed -> 400: " + why, st == 400, (st, rr))
    check("peek counted by kind only", app.stats.get("op_room_peek", 0) > 0 and app.stats.get("wrong_peek", 0) >= 3
          and not any(room in k or join in k for k in app.stats), dict(app.stats))
    check("a peeked waiting room still creates exists", post(srv, {"op": "room.create", "room": room3, "join_hash": "0" * 64,
                                                                   "ttl": 3600, "pow": "x"})[1] == {"r": "exists"})
    # a room past its ttl that the upkeep has not cleared yet: gone, a right join costs nothing, a wrong one a guess
    room4, join4, st, r = new_room(srv, ip=ip, ttl=60)
    T[0] += 61
    check("expired room still held (not purged yet)", room4 in app.rooms)
    check("peek expired room -> gone", peek(room4, join4, "198.51.100.70") == (200, {"r": "gone"}))
    check("... a right join costs no guess", not app.hits["wrong"].get("198.51.100.70"))
    check("peek expired room, wrong join -> gone and a guess", peek(room4, wrong, "198.51.100.71") == (200, {"r": "gone"})
          and len(app.hits["wrong"].get("198.51.100.71", ())) == 1)
    post(srv, {"op": "room.end", "room": room, "cap": cap_a})
    srv.shutdown()


def main():
    peek_cases()
    app, srv = start()
    # -- create, join, relay -------------------------------------------------------------------
    room, join, st, r = new_room(srv)
    check("create ok", st == 200 and r.get("r") == "ok" and len(r.get("cap", "")) == 32, (st, r))
    cap_a = r["cap"]
    st, r = post(srv, {"op": "room.create", "room": room, "join_hash": "0" * 64, "ttl": 3600, "pow": "x"})
    check("create same id -> exists", (st, r) == (200, {"r": "exists"}), (st, r))
    st, r = post(srv, {"op": "room.join", "room": room, "join": "1" * 64})
    check("join with a wrong proof -> gone", (st, r) == (200, {"r": "gone"}), (st, r))
    st, r = post(srv, {"op": "room.join", "room": room, "join": join})
    check("join ok", st == 200 and r.get("r") == "ok" and len(r.get("cap", "")) == 32, (st, r))
    cap_b = r["cap"]
    st, r = post(srv, {"op": "room.join", "room": room, "join": join})
    check("second guest with the right proof -> gone", (st, r) == (200, {"r": "gone"}), (st, r))
    check("caps differ", cap_a != cap_b)

    def send(side, cap, seq, b=None, room_=None):
        return post(srv, {"op": "room.send", "room": room_ or room, "side": side, "cap": cap, "seq": seq,
                          "blob": b or blob()})

    def recv(side, cap, after, room_=None):
        return post(srv, {"op": "room.recv", "room": room_ or room, "side": side, "cap": cap, "after": after})

    b1 = blob(30)
    st, r = send("b", cap_b, 0, b1)
    check("send b", (st, r.get("r"), r.get("n")) == (200, "ok", 1), (st, r))
    st, r = recv("a", cap_a, 0)
    check("a gets b's message", r.get("msgs") == [{"n": 1, "seq": 0, "blob": b1}] and r["joined"] is True
          and r["ended"] is False, (st, r))
    st, r = recv("b", cap_b, 0)
    check("b does not get its own", st == 200 and r.get("msgs") == [], (st, r))
    send("a", cap_a, 0)
    send("a", cap_a, 1)
    st, r = recv("b", cap_b, 1)
    check("after drops what was read", [m["n"] for m in r["msgs"]] == [2], r)
    st, r = recv("b", cap_b, 0)
    check("read messages are gone from the room", [m["n"] for m in r["msgs"]] == [2], r)
    st, r = send("a", cap_b, 5)
    check("a's side with b's cap -> gone", r == {"r": "gone"}, r)
    st, r = send("b", cap_a, 5)
    check("b's side with a's cap -> gone", r == {"r": "gone"}, r)
    st, r = send("a", "0" * 32, 5)
    check("unknown cap -> gone", r == {"r": "gone"}, r)
    st, r = recv("a", cap_a, 0, room_="f" * 32)
    check("unknown room -> gone (same as wrong cap)", r == {"r": "gone"}, r)
    # long poll
    t0 = time.monotonic()
    st, r = recv("a", cap_a, 1)
    dt = time.monotonic() - t0
    check("long poll answers empty after wait_s", r.get("msgs") == [] and 0.25 <= dt < 2, (r, dt))
    res = []
    th = threading.Thread(target=lambda: res.append(recv("a", cap_a, 1)))
    app.wait_s = 5
    th.start()
    time.sleep(0.3)
    t0 = time.monotonic()
    send("b", cap_b, 9, "AAAA")
    th.join(5)
    check("long poll wakes on a message", res and res[0][1].get("msgs") and time.monotonic() - t0 < 1.5, res)
    app.wait_s = 0.3
    # message limit per side
    room2, join2, _, r2 = new_room(srv)
    ca2 = r2["cap"]
    codes = [send("a", ca2, i, room_=room2)[0] for i in range(S.SENDS_PER_SIDE + 1)]
    n_ = S.SENDS_PER_SIDE
    check("%d sends per side then 429" % n_, codes[:n_] == [200] * n_ and codes[n_] == 429, codes[-3:])
    # a retry (same seq and blob as the side's last send, its answer lost) is not queued twice (CALLS-PLAN 5.8)
    room3, join3, _, r3 = new_room(srv)
    ca3 = r3["cap"]
    bx = blob()
    st1, r1 = send("a", ca3, 1, bx, room_=room3)
    st2, r2_ = send("a", ca3, 1, bx, room_=room3)
    st3, r3_ = send("a", ca3, 2, bx, room_=room3)
    check("a retry answers ok with the same n", (r1.get("n"), r2_.get("n"), r2_.get("r")) == (1, 1, "ok"), (r1, r2_))
    check("a new seq with the same blob is a new message", r3_.get("n") == 2, r3_)
    post(srv, {"op": "room.join", "room": room3, "join": join3})
    st, rr3 = recv("b", app.rooms[room3].cap["b"], 0, room_=room3)
    check("the retry was queued once", [m["n"] for m in rr3["msgs"]] == [1, 2], rr3)
    # -- end and forget --------------------------------------------------------------------------
    st, r = post(srv, {"op": "room.end", "room": room, "cap": "0" * 32})
    check("end with a wrong cap -> gone, room stays", r == {"r": "gone"} and room in app.rooms, r)
    st, r = post(srv, {"op": "room.end", "room": room, "cap": cap_b})
    check("end (by b)", (st, r) == (200, {"r": "ok"}), (st, r))
    check("messages dropped now", app.rooms[room].q == {"a": [], "b": []})
    st, r = recv("a", cap_a, 0)
    check("peer sees ended", r.get("ended") is True, r)
    st, r = send("a", cap_a, 3)
    check("send after end -> gone", r == {"r": "gone"}, r)
    st, r = post(srv, {"op": "room.create", "room": room, "join_hash": "0" * 64, "ttl": 3600, "pow": "x"})
    check("id stays taken during the 10 s", r == {"r": "exists"}, r)
    T[0] += 9
    app.purge()
    check("still there at 9 s", room in app.rooms)
    T[0] += 2
    app.purge()
    check("forgotten 10 s after the end", room not in app.rooms and room not in app.rooms)
    st, r = recv("a", cap_a, 0)
    check("recv after forgetting -> gone", r == {"r": "gone"}, r)
    # -- expiry ----------------------------------------------------------------------------------
    room3, join3, _, r3 = new_room(srv, ttl=60)
    T[0] += 61
    st, r = post(srv, {"op": "room.join", "room": room3, "join": join3})
    check("join after the ttl -> gone", r == {"r": "gone"}, r)
    app.purge()
    check("unjoined room purged after ttl", room3 not in app.rooms)
    room4, join4, _, r4 = new_room(srv, ttl=3600)
    st, r = post(srv, {"op": "room.join", "room": room4, "join": join4})
    cb4 = r["cap"]
    T[0] += 4 * 3600 - 5
    check("joined room alive before 4 h", send("b", cb4, 0, room_=room4)[1].get("r") == "ok")
    T[0] += 10
    check("joined room over after 4 h", send("b", cb4, 1, room_=room4)[1] == {"r": "gone"})
    app.purge()
    check("joined room purged after 4 h", room4 not in app.rooms)
    # waiting receivers are released when the room is ended
    room5, join5, _, r5 = new_room(srv)
    ca5 = r5["cap"]
    app.wait_s = 5
    res = []
    th = threading.Thread(target=lambda: res.append(recv("a", ca5, 0, room_=room5)))
    th.start()
    time.sleep(0.3)
    post(srv, {"op": "room.end", "room": room5, "cap": ca5})
    th.join(5)
    check("end wakes the waiting side", res and res[0][1].get("ended") is True, res)
    app.wait_s = 0.3
    # -- malformed input ---------------------------------------------------------------------------
    cases = [
        ("not json", dict(raw="{nope")), ("array", dict(raw="[1]")), ("string", dict(raw='"x"')),
        ("empty", dict(raw="")), ("deep", dict(raw="[" * 15000)),
        ("no op", dict(body={})), ("op not str", dict(body={"op": 5})), ("unknown op", dict(body={"op": "x"})),
        ("room short", dict(body={"op": "room.create", "room": "ab", "join_hash": "0" * 64, "ttl": 100})),
        ("room upper", dict(body={"op": "room.create", "room": "A" * 32, "join_hash": "0" * 64, "ttl": 100})),
        ("room int", dict(body={"op": "room.join", "room": 5, "join": "0" * 64})),
        ("room dict", dict(body={"op": "room.join", "room": {}, "join": "0" * 64})),
        ("ttl low", dict(body={"op": "room.create", "room": "a" * 32, "join_hash": "0" * 64, "ttl": 5})),
        ("ttl high", dict(body={"op": "room.create", "room": "a" * 32, "join_hash": "0" * 64, "ttl": 10 ** 9})),
        ("ttl over 1 h", dict(body={"op": "room.create", "room": "a" * 32, "join_hash": "0" * 64, "ttl": 3601})),
        ("ttl bool", dict(body={"op": "room.create", "room": "a" * 32, "join_hash": "0" * 64, "ttl": True})),
        ("ttl str", dict(body={"op": "room.create", "room": "a" * 32, "join_hash": "0" * 64, "ttl": "100"})),
        ("join non hex", dict(body={"op": "room.join", "room": "a" * 32, "join": "z" * 64})),
        ("side bad", dict(body={"op": "room.send", "room": "a" * 32, "side": "c", "cap": "0" * 32, "seq": 0,
                                "blob": "AAAA"})),
        ("seq neg", dict(body={"op": "room.send", "room": "a" * 32, "side": "a", "cap": "0" * 32, "seq": -1,
                               "blob": "AAAA"})),
        ("seq float", dict(body={"op": "room.send", "room": "a" * 32, "side": "a", "cap": "0" * 32, "seq": 1.5,
                                 "blob": "AAAA"})),
        ("blob big", dict(body={"op": "room.send", "room": "a" * 32, "side": "a", "cap": "0" * 32, "seq": 0,
                                "blob": "A" * 8193})),
        ("blob chars", dict(body={"op": "room.send", "room": "a" * 32, "side": "a", "cap": "0" * 32, "seq": 0,
                                  "blob": "a b!"})),
        ("blob null", dict(body={"op": "room.send", "room": "a" * 32, "side": "a", "cap": "0" * 32, "seq": 0,
                                 "blob": None})),
        ("after neg", dict(body={"op": "room.recv", "room": "a" * 32, "side": "a", "cap": "0" * 32, "after": -1})),
        ("ring blob", dict(body={"op": "box.ring", "box": "a" * 32, "blob": ""})),
        ("wait key", dict(body={"op": "box.wait", "box": "a" * 32, "key": "xx", "after": 0})),
    ]
    for name, kw in cases:
        st, r = post(srv, kw.get("body"), raw=kw.get("raw"))
        check("malformed: " + name, st == 400, (st, r))
    # (deep nesting is refused before it is parsed: Python 3.12 crashed in a 512 KiB thread on "[" * 15000)
    check("json depth", S.json_depth('{"a": "[[[[{{"}') == 1 and S.json_depth('{"a": [{"b": "\\"]"}]}') == 3
          and S.json_depth("[" * 15000) == S.MAX_DEPTH + 1 and S.json_depth("{}") == 1 and S.json_depth("") == 0,
          [S.json_depth(x) for x in ('{"a": "[[[[{{"}', '{"a": [{"b": "\\"]"}]}', "[" * 15000)])
    # a UTF-16 or UTF-32 body (json.loads(bytes) guesses those) is malformed: the depth scan reads UTF-8 text only
    # ('["\u225b", ' hides the rest from a byte scan: in UTF-16-LE that character is the bytes [ and ")
    for enc, n in (("utf-16-le", 3900), ("utf-16", 3900), ("utf-32-le", 1900)):
        deep = '["\u225b", ' + "[" * n + "]" * n + "]"
        st, r = post(srv, None, raw=deep.encode(enc))
        check(f"deep json body in {enc} -> 400", st == 400 and r == {"error": "a JSON object is required"}, (st, r))
        st, r = post(srv, None, raw=json.dumps({"op": "room.send", "room": "a" * 32}).encode(enc))
        check(f"flat json object in {enc} -> 400 (not parsed)", st == 400
              and r == {"error": "a JSON object is required"}, (st, r))
    st, r = post(srv, None, raw=b'{"op": "room.send", "x": "\xff"}')
    check("json body not UTF-8 -> 400", st == 400, (st, r))
    st, r = post(srv, None, raw=json.dumps({"op": "ping"}))
    check("server still answers after the encoded bodies", st in (200, 400) and isinstance(r, dict), (st, r))
    st, r = post(srv, None, raw=json.dumps({"op": "room.send", "room": "a" * 32, "side": "a", "cap": "0" * 32,
                                            "seq": 0, "blob": "A" * 8192}))
    check("blob of exactly 8192 accepted shape", st == 200 and r == {"r": "gone"}, (st, r))
    st, r = post(srv, None, raw="x" * (S.MAX_BODY + 1))
    check("body over 16 KB -> 413", st == 413, (st, r))
    s = socket.create_connection(("127.0.0.1", srv.server_address[1]), timeout=5)
    s.sendall(b"POST /call/api/v1 HTTP/1.0\r\n\r\n")
    check("no Content-Length -> 411", b" 411 " in s.recv(4096).split(b"\r\n")[0])
    s.close()
    for path in ("/", "/call/api/v2", "/call/api/v1/x", "/etc/passwd"):
        st, r = post(srv, {"op": "room.join"}, path=path)
        check("wrong path 404: " + path, st == 404, st)
    c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=5)
    c.request("GET", "/call/api/v1")
    check("GET -> 405", c.getresponse().status == 405)
    c.close()
    st, r = post(srv, {"op": "room.join", "room": "a" * 32, "join": "0" * 64}, path="/api/v1")
    check("/api/v1 prefix accepted too", st == 200, st)
    # truncated body: the server does not hang a thread
    s = socket.create_connection(("127.0.0.1", srv.server_address[1]), timeout=5)
    s.sendall(b"POST /call/api/v1 HTTP/1.0\r\nContent-Length: 100\r\n\r\n{\"op\"")
    s.shutdown(socket.SHUT_WR)
    data = s.recv(4096)
    s.close()
    check("truncated body -> 400", b" 400 " in data.split(b"\r\n")[0], data[:40])
    st, r = post(srv, {"op": "room.join", "room": "a" * 32, "join": "0" * 64})
    check("server alive after malformed input", st == 200)
    # -- proof of work -----------------------------------------------------------------------------
    app2, srv2 = start(pow_bits=12)
    room = secrets.token_hex(16)
    body = {"op": "room.create", "room": room, "join_hash": "0" * 64, "ttl": 100}
    st, r = post(srv2, dict(body, pow="nope"))
    check("create without proof of work -> 400", st == 400, (st, r))
    st, ch = post(srv2, {"op": "pow.challenge"})
    check("challenge issued", st == 200 and ch.get("bits") == 12 and S.CHALLENGE_RE.fullmatch(ch.get("challenge", "")),
          ch)
    c = ch["challenge"]

    def solve(ident, chal, bits=12):
        n = 0
        while not S.pow_ok(ident, str(n), bits, chal):
            n += 1
        return str(n)
    n_old = 0                      # the old scheme, without a challenge: work done ahead of time
    while not S.pow_ok(room, str(n_old), 12):
        n_old += 1
    st, r = post(srv2, dict(body, pow=str(n_old)))
    check("precomputed proof without a challenge -> 400", st == 400, (st, r))
    st, r = post(srv2, dict(body, challenge=c, pow=str(n_old)) if not S.pow_ok(room, str(n_old), 12, c) else
                 dict(body, challenge=c, pow="nope"))
    check("precomputed proof with a fresh challenge -> 400", st == 400, (st, r))
    forged = c.rsplit(".", 1)[0] + "." + "0" * 32
    st, r = post(srv2, dict(body, challenge=forged, pow=solve(room, forged)))
    check("forged challenge (bad HMAC) -> 400", st == 400, (st, r))
    n = solve(room, c)
    st, r = post(srv2, dict(body, challenge=c, pow=n))
    check("create with proof of work", r.get("r") == "ok", (st, r))
    st, r = post(srv2, dict(body, room=secrets.token_hex(16), challenge=c, pow=n))
    check("proof of work is bound to the id", st == 400, (st, r))
    room_b = secrets.token_hex(16)
    nb = solve(room_b, c)
    T[0] += S.CHALLENGE_TTL + 1
    st, r = post(srv2, dict(body, room=room_b, challenge=c, pow=nb))
    check("expired challenge -> 400", st == 400, (st, r))
    st, ch2 = post(srv2, {"op": "pow.challenge"})
    check("challenges differ", ch2["challenge"] != c)
    box = secrets.token_hex(16)
    st, r = post(srv2, {"op": "box.open", "box": box, "box_hash": "0" * 64, "challenge": ch2["challenge"],
                        "pow": "zz"})
    check("box.open needs proof of work too", st == 400, (st, r))
    # -- limits ------------------------------------------------------------------------------------
    app3, srv3 = start()
    codes = [new_room(srv3, ip="203.0.113.7")[2:] for _ in range(S.LIM_ROOMS[0] + 1)]
    check("rooms per address per hour", all(c[0] == 200 for c in codes[:-1]) and codes[-1] == (429, {"r": "limit"}),
          codes[-1])
    check("other address not affected", new_room(srv3, ip="203.0.113.8")[2] == 200)
    check("IPv6 /64 counts as one visitor", [new_room(srv3, ip=f"2001:db8:1:1::{i:x}")[2]
                                             for i in range(S.LIM_ROOMS[0] + 1)][-1] == 429)
    check("IPv6 /48 counts as one visitor (one /64 each)", [new_room(srv3, ip=f"2001:db8:2:{i:x}::1")[2]
                                                           for i in range(S.LIM_ROOMS[0] + 1)][-1] == 429)
    check("another /48 is another visitor", new_room(srv3, ip="2001:db8:3::1")[2] == 200)
    T[0] += 3601
    check("limit frees after the hour", new_room(srv3, ip="203.0.113.7")[2] == 200)
    r3, j3, _, rr = new_room(srv3, ip="198.51.100.1")
    out = [post(srv3, {"op": "room.join", "room": r3, "join": secrets.token_hex(32)}, ip="198.51.100.9")[0]
           for _ in range(S.LIM_WRONG[0] + 3)]
    check("wrong proofs are limited per address", out[:10] == [200] * 10 and out[-1] == 429, out)
    st, r = post(srv3, {"op": "room.join", "room": r3, "join": j3}, ip="198.51.100.9")
    check("a blocked guesser cannot join even with the right proof", st == 429, (st, r))
    st, r = post(srv3, {"op": "room.join", "room": r3, "join": j3}, ip="198.51.100.10")
    check("the real guest from another address joins", r.get("r") == "ok", r)
    T[0] += 61
    # whole-service limits
    S_MAX = S.MAX_ROOMS
    S.MAX_ROOMS = 3
    app4, srv4 = start()
    res = [new_room(srv4, ip=f"192.0.2.{i}")[2] for i in range(5)]
    S.MAX_ROOMS = S_MAX
    check("rooms in RAM are capped", res == [200, 200, 200, 429, 429], res)
    # per-IP request rate
    app5, srv5 = start()
    S.LIM_REQUESTS, old = (5, 60), S.LIM_REQUESTS
    res = [post(srv5, {"op": "room.join", "room": "a" * 32, "join": "0" * 64}, ip="192.0.2.50")[0] for _ in range(7)]
    S.LIM_REQUESTS = old
    check("requests per address per minute", res == [200] * 5 + [429] * 2, res)
    # waits
    app6, srv6 = start(wait_s=2)
    S.MAX_WAITS_PER_BUCKET, oldw = 2, S.MAX_WAITS_PER_BUCKET
    rooms6 = [new_room(srv6, ip="192.0.2.60") for _ in range(3)]
    ths, out = [], []
    for rm, jn, _, rr in rooms6:
        t = threading.Thread(target=lambda rm=rm, rr=rr: out.append(post(
            srv6, {"op": "room.recv", "room": rm, "side": "a", "cap": rr["cap"], "after": 0}, ip="192.0.2.60")[0]))
        t.start()
        ths.append(t)
        time.sleep(0.15)
    for t in ths:
        t.join(6)
    S.MAX_WAITS_PER_BUCKET = oldw
    check("concurrent waits per address", sorted(out) == [200, 200, 429], out)
    check("wait counters back to zero", app6.waits == 0 and not app6.waits_ip, (app6.waits, app6.waits_ip))
    # one wait per room side: a holder of a cap cannot pile up long polls on one room
    rm, jn, _, rr = new_room(srv6, ip="192.0.2.61")
    peak, out = [0], []
    ths = []
    for _ in range(6):
        t = threading.Thread(target=lambda: out.append(post(
            srv6, {"op": "room.recv", "room": rm, "side": "a", "cap": rr["cap"], "after": 0}, ip="192.0.2.61")))
        t.start()
        ths.append(t)
        time.sleep(0.1)
        peak[0] = max(peak[0], app6.waits)
    t0 = time.monotonic()
    for t in ths:
        t.join(6)
    check("one wait per room side (older ones answer at once)", peak[0] <= 1 and len(out) == 6
          and all(x == (200, {"r": "ok", "msgs": [], "joined": False, "ended": False}) for x in out), (peak, out))
    check("the newest wait still runs its full time", time.monotonic() - t0 > 1.0)
    check("wait counters back to zero (one per side)", app6.waits == 0 and not app6.waits_ip)
    # an attacker who fills the buckets of many addresses does not stop a real call
    S.MAX_WAITS_PER_BUCKET, S.MAX_WAITS, oldw, oldg = 2, 12, S.MAX_WAITS_PER_BUCKET, S.MAX_WAITS
    app6.wait_s = 3
    att = []
    for i in range(5):                                  # 5 attacking addresses x 3 rooms each, 2 waits allowed
        for _ in range(3):
            rm_, jn_, _, rr_ = new_room(srv6, ip=f"198.51.100.{i + 20}")
            for _ in range(2):                          # and two waits per room side: only one stays
                t = threading.Thread(target=lambda rm_=rm_, rr_=rr_, i=i: att.append(post(
                    srv6, {"op": "room.recv", "room": rm_, "side": "a", "cap": rr_["cap"], "after": 0},
                    ip=f"198.51.100.{i + 20}")[0]))
                t.start()
                ths.append(t)
    time.sleep(0.5)
    held = app6.waits
    rm, jn, _, rr = new_room(srv6, ip="203.0.113.50")
    st, rj = post(srv6, {"op": "room.join", "room": rm, "join": jn}, ip="203.0.113.51")
    res = {}
    ta = threading.Thread(target=lambda: res.__setitem__("a", post(
        srv6, {"op": "room.recv", "room": rm, "side": "a", "cap": rr["cap"], "after": 0}, ip="203.0.113.50")))
    ta.start()
    time.sleep(0.2)
    st, rs = post(srv6, {"op": "room.send", "room": rm, "side": "b", "cap": rj["cap"], "seq": 0, "blob": "AAAA"},
                  ip="203.0.113.51")
    ta.join(5)
    for t in ths:
        t.join(8)
    S.MAX_WAITS_PER_BUCKET, S.MAX_WAITS = oldw, oldg
    app6.wait_s = 2
    check("attackers hold at most their buckets' waits", held <= 10, held)
    check("a real call still gets its messages", res.get("a", (0, {}))[1].get("msgs", [{}])[0].get("blob") == "AAAA",
          res)
    # -- memory: per-room budget, whole-service byte cap, bytes released ---------------------------
    app10, srv10 = start()
    rm, jn, _, rr = new_room(srv10)
    big = "A" * 8000
    codes = [post(srv10, {"op": "room.send", "room": rm, "side": "a", "cap": rr["cap"], "seq": i, "blob": big})[0]
             for i in range(S.ROOM_BYTES // 8000 + 2)]
    nb = S.ROOM_BYTES // 8000
    check("per-room byte budget (%d KB)" % (S.ROOM_BYTES // 1024), codes[:nb] == [200] * nb and codes[nb:] == [429, 429], codes)
    check("held bytes counted", app10.bytes == nb * (8000 + S.MSG_COST), app10.bytes)
    st, r = post(srv10, {"op": "room.end", "room": rm, "cap": rr["cap"]})
    check("bytes released at the end", app10.bytes == 0, app10.bytes)
    rooms10 = [new_room(srv10, ip=f"192.0.2.{120 + i}") for i in range(2)]
    S.MAX_BYTES, oldb = 3 * (8000 + S.MSG_COST), S.MAX_BYTES
    codes = []
    for rm, jn, _, rr in rooms10:
        for i in range(2):
            codes.append(post(srv10, {"op": "room.send", "room": rm, "side": "a", "cap": rr["cap"], "seq": i,
                                      "blob": big})[0])
    check("whole-service byte cap refuses sends cleanly", codes == [200, 200, 200, 429], codes)
    check("and refuses new rooms while full", new_room(srv10, ip="192.0.2.130")[2] == 429)
    rm, jn, _, rr = rooms10[0]
    post(srv10, {"op": "room.join", "room": rm, "join": jn})
    post(srv10, {"op": "room.recv", "room": rm, "side": "b", "cap": app10.rooms[rm].cap["b"], "after": 2})
    S.MAX_BYTES = oldb
    check("reading releases bytes", app10.bytes == 1 * (8000 + S.MSG_COST), app10.bytes)
    check("MAX_TTL is one hour", S.MAX_TTL == 3600)
    # -- a link is single use: after a joined room is forgotten its id cannot open a room again -------------
    app11, srv11 = start()
    rm, jn, _, rr = new_room(srv11)
    post(srv11, {"op": "room.join", "room": rm, "join": jn})
    post(srv11, {"op": "room.end", "room": rm, "cap": rr["cap"]})
    T[0] += S.FORGET_AFTER_END + 1
    app11.purge()
    check("room forgotten", rm not in app11.rooms)
    st, r = post(srv11, {"op": "room.create", "room": rm, "join_hash": "0" * 64, "ttl": 600, "pow": "x"})
    check("used link cannot open its room again", r == {"r": "exists"}, r)
    check("the mark holds no id", all(rm not in repr(k) and bytes.fromhex(rm) not in k for k in app11.marks))
    T[0] += S.MAX_TTL + 1
    app11.purge()
    check("marks go after MAX_TTL", not app11.marks)
    rm2, jn2, st, r = new_room(srv11, ttl=60)
    T[0] += 61
    app11.purge()
    st, r = post(srv11, {"op": "room.create", "room": rm2, "join_hash": "0" * 64, "ttl": 600, "pow": "x"})
    check("an unanswered, unended room leaves no mark", r.get("r") == "ok", r)
    # -- mailboxes ---------------------------------------------------------------------------------
    app7, srv7 = start()
    box, key = secrets.token_hex(16), secrets.token_bytes(32)
    bh = hashlib.sha256(key).hexdigest()
    st, r = post(srv7, {"op": "box.open", "box": box, "box_hash": bh, "pow": "x"})
    check("box.open", r == {"r": "ok"}, r)
    st, r = post(srv7, {"op": "box.open", "box": box, "box_hash": "1" * 64, "pow": "x"})
    check("box.open by another -> exists", r == {"r": "exists"}, r)
    st, r = post(srv7, {"op": "box.open", "box": box, "box_hash": bh, "pow": "x"})
    check("owner re-opening is fine", r == {"r": "ok"}, r)
    rb = blob(100)
    st, r = post(srv7, {"op": "box.ring", "box": box, "blob": rb})
    check("ring", r == {"r": "ok"}, r)
    st, r = post(srv7, {"op": "box.ring", "box": "e" * 32, "blob": rb})
    check("ring to an unknown box -> gone", r == {"r": "gone"}, r)
    st, r = post(srv7, {"op": "box.wait", "box": box, "key": "2" * 64, "after": 0})
    check("wait with a wrong key -> gone (a contact cannot read)", r == {"r": "gone"}, r)
    st, r = post(srv7, {"op": "box.wait", "box": box, "key": key.hex(), "after": 0})
    check("wait gets the ring", r.get("rings") == [{"n": 1, "blob": rb}], r)
    st, r = post(srv7, {"op": "box.wait", "box": box, "key": key.hex(), "after": 1})
    check("after drops what was read", r.get("rings") == [], r)
    check("box holds nothing after read", app7.boxes[box].rings == [])
    post(srv7, {"op": "box.ring", "box": box, "blob": rb})
    T[0] += S.RING_TTL + 1
    st, r = post(srv7, {"op": "box.wait", "box": box, "key": key.hex(), "after": 1})
    check("rings expire after 1 hour", r.get("rings") == [], r)
    for i in range(S.MAX_RINGS_PENDING + 1):
        st, r = post(srv7, {"op": "box.ring", "box": box, "blob": rb}, ip=f"192.0.2.{i + 1}")
    check("pending rings per box are capped", st == 429, (st, r))
    T[0] += S.BOX_TTL + 1
    app7.purge()
    check("box expires 7 days after last use", box not in app7.boxes)
    app8, srv8 = start()
    box8 = secrets.token_hex(16)
    post(srv8, {"op": "box.open", "box": box8, "box_hash": bh, "pow": "x"})
    out = [post(srv8, {"op": "box.ring", "box": box8, "blob": rb}, ip="192.0.2.99")[0] for _ in range(70)]
    check("rings per address per hour", out[-1] == 429 and 200 in out, out[-3:])
    codes = [post(srv8, {"op": "box.open", "box": secrets.token_hex(16), "box_hash": bh, "pow": "x"},
                  ip="192.0.2.98")[0] for _ in range(S.LIM_BOXES[0] + 1)]
    check("boxes per address per hour", codes[-1] == 429 and codes[0] == 200, codes)
    # -- the personal call link (plan 5.7) ---------------------------------------------------------------
    appL, srvL = start()
    boxL, keyL = secrets.token_hex(16), secrets.token_bytes(32)
    post(srvL, {"op": "box.open", "box": boxL, "box_hash": hashlib.sha256(keyL).hexdigest(), "pow": "x"})
    lid1, card1 = secrets.token_hex(16), blob(300)
    ownL, own_o = secrets.token_hex(16), secrets.token_hex(16)
    st, r = post(srvL, {"op": "link.set", "box": boxL, "key": keyL.hex(), "link": lid1, "blob": card1})
    check("link.set without the owner's secret -> 400", st == 400, (st, r))
    bytes0 = appL.bytes
    st, r = post(srvL, {"op": "link.set", "box": boxL, "key": "3" * 64, "link": lid1, "blob": card1, "own": ownL})
    check("link.set with a wrong key -> gone", r == {"r": "gone"}, r)
    st, r = post(srvL, {"op": "link.set", "box": "f" * 32, "key": keyL.hex(), "link": lid1, "blob": card1, "own": ownL})
    check("link.set for an unknown box -> gone", r == {"r": "gone"}, r)
    st, r = post(srvL, {"op": "link.set", "box": boxL, "key": keyL.hex(), "link": lid1, "blob": "x" * (S.LINK_BLOB + 1), "own": ownL})
    check("link card too big -> 400", st == 400, (st, r))
    st, r = post(srvL, {"op": "link.set", "box": boxL, "key": keyL.hex(), "link": lid1, "blob": card1, "own": ownL})
    check("link.set", r == {"r": "ok"}, r)
    check("a link card counts in the server's memory", appL.bytes == bytes0 + len(card1) + S.MSG_COST, (appL.bytes, bytes0))
    check("only a hash of the owner's secret is kept", ownL not in json.dumps(appL.links), appL.links)
    st, r = post(srvL, {"op": "link.get", "link": lid1})
    check("link.get gives the sealed card", r == {"r": "ok", "blob": card1}, r)
    st, r = post(srvL, {"op": "link.get", "link": "e" * 32}, ip="192.0.2.150")
    check("link.get of an unknown link -> gone", r == {"r": "gone"}, r)
    codes = [post(srvL, {"op": "link.get", "link": secrets.token_hex(16)}, ip="192.0.2.151")[0] for _ in range(12)]
    check("guessing links is limited like wrong joins", codes[-1] == 429, codes)
    ringL = blob(1200)
    st, r = post(srvL, {"op": "link.ring", "link": lid1, "blob": ringL, "pow": "x"}, ip="192.0.2.160")
    check("ring via link", r == {"r": "ok"}, r)
    st, r = post(srvL, {"op": "box.wait", "box": boxL, "key": keyL.hex(), "after": 0})
    check("the owner gets the link ring, marked as one", r.get("rings") == [{"n": 1, "blob": ringL, "link": True}], r)
    check("the server keeps no link id with the ring", all(lid1 not in json.dumps(x) for x in appL.boxes[boxL].rings))
    post(srvL, {"op": "link.ring", "link": lid1, "blob": ringL, "pow": "x"}, ip="192.0.2.161")
    T[0] += S.LINK_RING_TTL + 1
    st, r = post(srvL, {"op": "box.wait", "box": boxL, "key": keyL.hex(), "after": 1})
    check("a link ring lives 60 s", r.get("rings") == [], r)
    # rotation: the old link stops at once, for get and for ring
    lid2, card2 = secrets.token_hex(16), blob(300)
    st, r = post(srvL, {"op": "link.set", "box": boxL, "key": keyL.hex(), "link": lid2, "blob": card2, "own": ownL})
    check("rotate", r == {"r": "ok"}, r)
    st, r = post(srvL, {"op": "link.get", "link": lid1}, ip="192.0.2.162")
    check("rotated link: get -> gone", r == {"r": "gone"}, r)
    st, r = post(srvL, {"op": "link.ring", "link": lid1, "blob": ringL, "pow": "x"}, ip="192.0.2.163")
    check("rotated link: ring -> gone", r == {"r": "gone"}, r)
    st, r = post(srvL, {"op": "link.get", "link": lid2})
    check("new link works", r.get("blob") == card2, r)
    check("one link per box", len(appL.links) == 1 and appL.boxes[boxL].link == lid2, appL.links)
    st, r = post(srvL, {"op": "link.set", "box": boxL, "key": keyL.hex(), "link": lid2, "blob": card1, "own": ownL})
    check("same link, new card (name or hours changed)", r == {"r": "ok"} and post(srvL, {"op": "link.get", "link": lid2})[1].get("blob") == card1, r)
    box_o, key_o = secrets.token_hex(16), secrets.token_bytes(32)
    post(srvL, {"op": "box.open", "box": box_o, "box_hash": hashlib.sha256(key_o).hexdigest(), "pow": "x"})
    st, r = post(srvL, {"op": "link.set", "box": box_o, "key": key_o.hex(), "link": lid2, "blob": card1, "own": own_o})
    check("another box cannot take a link id", r == {"r": "exists"} and appL.links[lid2][0] == boxL, r)
    st, r = post(srvL, {"op": "link.set", "box": boxL, "key": keyL.hex(), "link": lid2, "blob": card1, "own": own_o})
    check("nor the same box with another owner's secret", r == {"r": "exists"}, r)
    # a retired link id (rotated away) cannot be taken over, by another box or with another secret
    st, r = post(srvL, {"op": "link.set", "box": box_o, "key": key_o.hex(), "link": lid1, "blob": card1, "own": own_o})
    check("a rotated link id cannot be taken over by another box", r == {"r": "exists"} and lid1 not in appL.links, r)
    check("... it stays retired", lid1 in appL.retired, list(appL.retired))
    post(srvL, {"op": "box.ring", "box": box_o, "blob": ringL}, ip="192.0.2.164")
    st, r = post(srvL, {"op": "box.wait", "box": box_o, "key": key_o.hex(), "after": 0})
    check("a box ring is not marked as a link ring (box.wait answers as before)", r.get("rings") == [{"n": 1, "blob": ringL}], r)
    # limits: 3 a minute and 20 an hour per link and visitor, under 10 a minute and 60 an hour per link
    T[0] += 3600
    outs = [post(srvL, {"op": "link.ring", "link": lid2, "blob": ringL, "pow": "x"}, ip="198.51.100.1")[0] for i in range(4)]
    check("link rings: 3 a minute per link and visitor", outs == [200, 200, 200, 429], outs)
    st, r = post(srvL, {"op": "link.ring", "link": lid2, "blob": ringL, "pow": "x"}, ip="198.51.100.2")
    check("... one visitor does not use up the link for the others", st == 200, (st, r))
    post(srvL, {"op": "box.wait", "box": boxL, "key": keyL.hex(), "after": 99})
    outs = [post(srvL, {"op": "link.ring", "link": lid2, "blob": ringL, "pow": "x"}, ip=f"198.51.101.{i + 1}")[0]
            for i in range(S.LIM_LINK_RINGS[0][0])]
    check("link rings: 10 a minute per link, whatever the addresses", outs.count(200) == S.LIM_LINK_RINGS[0][0] - 4
          and outs[-1] == 429, outs)
    post(srvL, {"op": "box.wait", "box": boxL, "key": keyL.hex(), "after": 999})
    got = S.LIM_LINK_RINGS[0][0]
    for m in range(1, 10):
        T[0] += 61
        for i in range(S.LIM_LINK_RINGS[0][0]):
            if post(srvL, {"op": "link.ring", "link": lid2, "blob": ringL, "pow": "x"}, ip=f"198.51.{m}.{i + 1}")[0] == 200:
                got += 1
        post(srvL, {"op": "box.wait", "box": boxL, "key": keyL.hex(), "after": 9999})
    check("link rings: 60 an hour per link", got == S.LIM_LINK_RINGS[1][0], got)
    # off
    st, r = post(srvL, {"op": "link.off", "box": boxL, "key": "4" * 64})
    check("link.off with a wrong key -> gone", r == {"r": "gone"} and lid2 in appL.links, r)
    bytes1 = appL.bytes
    st, r = post(srvL, {"op": "link.off", "box": boxL, "key": keyL.hex()})
    check("link.off", r == {"r": "ok"} and not appL.links and appL.boxes[boxL].link is None, r)
    check("... its card no longer counts in memory", appL.bytes == bytes1 - len(card1) - S.MSG_COST, (appL.bytes, bytes1))
    st, r = post(srvL, {"op": "link.set", "box": box_o, "key": key_o.hex(), "link": lid2, "blob": card1, "own": own_o})
    check("a link id turned off cannot be taken over", r == {"r": "exists"}, r)
    st, r = post(srvL, {"op": "link.get", "link": lid2}, ip="192.0.2.170")
    check("off link: get -> gone", r == {"r": "gone"}, r)
    # the box going away takes its link with it; its owner (only) takes the id back on return
    lid3 = secrets.token_hex(16)
    post(srvL, {"op": "link.set", "box": box_o, "key": key_o.hex(), "link": lid3, "blob": card1, "own": own_o})
    T[0] += S.BOX_TTL + 1
    appL.purge()
    check("a box that expires drops its link", lid3 not in appL.links and lid3 in appL.retired, appL.links)
    for bx, ky in ((box_o, key_o), (boxL, keyL)):
        post(srvL, {"op": "box.open", "box": bx, "box_hash": hashlib.sha256(ky).hexdigest(), "pow": "x"}, ip="192.0.2.180")
    st, r = post(srvL, {"op": "link.set", "box": boxL, "key": keyL.hex(), "link": lid3, "blob": card2, "own": ownL},
                 ip="192.0.2.181")
    check("after the box was forgotten, someone else cannot take its link id", r == {"r": "exists"}, r)
    st, r = post(srvL, {"op": "link.set", "box": box_o, "key": key_o.hex(), "link": lid3, "blob": card1, "own": own_o})
    check("... its owner, with the owner's secret, takes it back", r == {"r": "ok"} and lid3 not in appL.retired, r)
    T[0] += S.BOX_TTL + 1
    appL.purge()
    T[0] += S.RETIRED_TTL + 1
    appL.purge()
    check("retired ids are forgotten after RETIRED_TTL", not appL.retired, list(appL.retired))
    # proof of work on link.ring (bound to the link id)
    appP, srvP = start(pow_bits=12)
    boxP, keyP = secrets.token_hex(16), secrets.token_bytes(32)
    st, chP = post(srvP, {"op": "pow.challenge"})
    post(srvP, {"op": "box.open", "box": boxP, "box_hash": hashlib.sha256(keyP).hexdigest(), "challenge": chP["challenge"],
                "pow": solve(boxP, chP["challenge"])})
    lidP = secrets.token_hex(16)
    st, r = post(srvP, {"op": "link.set", "box": boxP, "key": keyP.hex(), "link": lidP, "blob": card1, "own": ownL})
    check("link.set needs no proof (the owner's key)", r == {"r": "ok"}, r)
    st, r = post(srvP, {"op": "link.ring", "link": lidP, "blob": ringL, "pow": "x"})
    check("link.ring without a proof -> 400", st == 400, (st, r))
    st, chP = post(srvP, {"op": "pow.challenge"})
    st, r = post(srvP, {"op": "link.ring", "link": lidP, "blob": ringL, "challenge": chP["challenge"],
                        "pow": solve(boxP, chP["challenge"])})
    check("link.ring proof is bound to the link id", st == 400, (st, r))
    st, r = post(srvP, {"op": "link.ring", "link": lidP, "blob": ringL, "challenge": chP["challenge"],
                        "pow": solve(lidP, chP["challenge"])})
    check("link.ring with a proof", r == {"r": "ok"}, r)
    srvL.shutdown()
    srvP.shutdown()
    # the older ops answer as before (backward compatible): box.ring still lives 1 hour
    check("box rings still live 1 hour", S.RING_TTL == 3600)
    # -- the state holds no addresses and no secrets in logs; real process: disk and log -------------
    srv_dirs = tempfile.mkdtemp(prefix="osyr-call-test-")
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()      # the port was free a moment ago; nothing else of ours listens on it
    out_path = os.path.join(srv_dirs, "out.log")
    with open(out_path, "wb") as logf:
        p = subprocess.Popen([sys.executable, "-I", os.path.join(ROOT, "scripts", "call-server.py"), "serve",
                              "--port", str(port), "--pow-bits", "0"], stdout=logf, stderr=subprocess.STDOUT,
                             cwd=srv_dirs)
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
            room, join, st, r = new_room(Fake, ip="203.0.113.77")
            secret_cap = r["cap"]
            post(Fake, {"op": "room.join", "room": room, "join": join}, ip="203.0.113.77")
            post(Fake, {"op": "room.join", "room": room, "join": "9" * 64}, ip="203.0.113.77")
            post(Fake, None, raw="{broken " + room, ip="203.0.113.77")
            post(Fake, {"op": "room.send", "room": room, "side": "a", "cap": secret_cap, "seq": 0,
                        "blob": "SECRETBLOBSECRET"})
            post(Fake, {"op": "room.end", "room": room, "cap": secret_cap})
            nfiles = len(os.listdir("/proc/%d/fd" % p.pid))
            files_open = [os.readlink(f"/proc/{p.pid}/fd/{x}") for x in os.listdir(f"/proc/{p.pid}/fd")]
            check("server answers as a real process", st == 200, (st, r))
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
    for secret in (room, join, secret_cap, "203.0.113.77", "SECRETBLOBSECRET", "9" * 64):
        check("log has no secret: " + secret[:8], secret not in logtext, logtext[:200])
    check("log says what it should", "call-server on 127.0.0.1" in logtext and "RAM only" in logtext, logtext[:200])
    # an exception inside an op logs a kind only
    app9, srv9 = start()
    st, r = post(srv9, {"op": "room.join", "room": "a" * 32, "join": "0" * 64})
    check("sane before the fault", st == 200)
    app9.room_join = lambda who, d: (_ for _ in ()).throw(ValueError("SECRETROOM"))
    st, r = post(srv9, {"op": "room.join", "room": "a" * 32, "join": "0" * 64})
    check("an exception gives 500 without detail", st == 500 and "SECRET" not in json.dumps(r), (st, r))
    check("and is counted by kind", app9.stats.get("error_ValueError") == 1, dict(app9.stats))
    check("stats hold no ids", not any(len(k) > 40 for k in app9.stats))
    # -- TURN credentials (docs/CALLS-PLAN.md 4.4.1) -------------------------------------------
    import base64 as _b64
    import hmac as _hmac
    secret = secrets.token_bytes(48)
    urls = ["turn:turn.example.org:3478?transport=udp", "turns:turn.example.org:5349?transport=tcp"]
    appt, srvt = start(turn_secret=secret, turn_urls=urls, wall=lambda: 2_000_000_000.0)
    # no TURN configured: "none"; a short secret counts as none too
    room_n, join_n, st, r = new_room(srv)
    cap_n = r["cap"]
    st, r = post(srv, {"op": "room.join", "room": room_n, "join": join_n})
    st, r = post(srv, {"op": "turn.cred", "room": room_n, "side": "a", "cap": cap_n})
    check("turn.cred without TURN configured -> none", (st, r) == (200, {"r": "none"}), (st, r))
    check("a short secret is no secret", S.App(turn_secret=b"short", turn_urls=urls).turn_secret is None)
    rt, jt, st, r = new_room(srvt)
    ct_a = r["cap"]
    cred = {"op": "turn.cred", "room": rt, "side": "a", "cap": ct_a}
    st, r = post(srvt, cred)
    check("not joined yet -> gone (no credential for a link nobody opened)", (st, r) == (200, {"r": "gone"}), (st, r))
    st, r = post(srvt, {"op": "room.join", "room": rt, "join": jt})
    ct_b = r["cap"]
    st, r = post(srvt, cred)
    check("member a gets a credential", st == 200 and r.get("r") == "ok" and r.get("urls") == urls, (st, r))
    exp, rnd = r["username"].split(":")
    check("username = expiry:8 hex, expiry = now + room life + 60 s",
          int(exp) == 2_000_000_000 + 4 * 3600 + 60 and len(rnd) == 8 and r["ttl"] == 4 * 3600 + 60, r)
    want = _b64.b64encode(_hmac.new(secret, r["username"].encode(), "sha1").digest()).decode()
    check("credential = base64(HMAC-SHA1(secret, username)), as coturn computes it", r["credential"] == want)
    check("the answer never holds the secret", _b64.b64encode(secret).decode() not in json.dumps(r) and secret.hex() not in json.dumps(r))
    st, r2 = post(srvt, {"op": "turn.cred", "room": rt, "side": "b", "cap": ct_b})
    check("member b gets one; two credentials differ", r2.get("r") == "ok" and r2["username"] != r["username"], (st, r2))
    for bad_req, why in (({"room": rt, "side": "a", "cap": ct_b}, "the other side's cap"),
                         ({"room": rt, "side": "a", "cap": "0" * 32}, "a wrong cap"),
                         ({"room": "f" * 32, "side": "a", "cap": ct_a}, "an unknown room"),
                         ({"room": rt, "side": "a", "cap": ""}, "an empty cap")):
        st, r3 = post(srvt, dict(bad_req, op="turn.cred"))
        check("no credential for " + why, st in (200, 400) and r3.get("r") != "ok" and "credential" not in r3, (st, r3))
    for i in range(2):
        post(srvt, cred)
    st, r4 = post(srvt, cred)
    check("4 per side per room, then limit", st == 200 and r4.get("r") == "ok", (st, r4))
    st, r4 = post(srvt, cred)
    check("the 5th is refused with 429", st == 429 and r4 == {"r": "limit"}, (st, r4))
    post(srvt, {"op": "room.end", "room": rt, "cap": ct_a})
    st, r5 = post(srvt, {"op": "turn.cred", "room": rt, "side": "b", "cap": ct_b})
    check("after the end -> gone", (st, r5) == (200, {"r": "gone"}), (st, r5))
    # the real `serve` refuses a bad setup and never prints the secret
    d = tempfile.mkdtemp(prefix="turncred-")
    sf = os.path.join(d, "secret")
    with open(sf, "wb") as f:
        f.write(b"tooshort\n")
    pr = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "scripts", "call-server.py"), "serve", "--port", "0",
                         "--turn-secret-file", sf, "--turn-url", "turns:turn.example.org:5349?transport=tcp"],
                        capture_output=True, text=True, timeout=20)
    check("a short secret file stops the server", pr.returncode != 0 and "32" in pr.stderr, (pr.returncode, pr.stderr[-200:]))
    with open(sf, "wb") as f:
        f.write(b"x" * 40 + b"\n")
    pr = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "scripts", "call-server.py"), "serve", "--port", "0",
                         "--turn-secret-file", sf, "--turn-url", "http://evil.example/"],
                        capture_output=True, text=True, timeout=20)
    check("a URL that is not turn/turns/stun stops the server", pr.returncode != 0 and "turn-url" in pr.stderr, (pr.returncode, pr.stderr[-200:]))
    srvt.shutdown()
    __import__("shutil").rmtree(d, ignore_errors=True)
    # no state is shared between the two sides' bookkeeping after everything ends
    app.purge()
    T[0] += 4 * 3600 + 100
    app.purge()
    check("everything forgotten at the end", not app.rooms and not app.counts()["waits"], app.counts())
    srv.shutdown()
    print(f"{total[0]} checks")
    if bad:
        print("FAILED:")
        for b in bad:
            print("  ", b)
        return 1
    print("all pass")
    return 0


if __name__ == "__main__":
    sys.exit(main())
