#!/usr/bin/env python3
"""OSYR — the call server's side of the group-call forwarder (scripts/call-server.py SfuMixin, osyr-sfu),
docs/GROUP-CALLS-PLAN.md 7.6, piece G6.

Usage: tests/group_sfu_cases.py     prints the cases that fail; exit code 1 if any.
Covers: group.create says whether a forwarder exists; group.sfu only for present members of a started group
("wait" alone, "none" without a forwarder, "gone" for a wrong cap or a removed member, 16 per slot); the ticket's
format and MAC (the same vector as sfu/internal/ticket/ticket_test.go); the room id never in a ticket; leaves,
removals and the end of the group reach the forwarder as kick tickets (a local stand-in records them), and only for
groups that used it. With SFU_BIN=<built osyr-sfu> it also runs the real forwarder: a ticket from this server is
accepted, a changed one refused, kicks accepted.
"""
import hashlib
import hmac
import http.server
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tmpclean  # noqa: E402,F401
import call_server_cases as C  # noqa: E402
import group_server_cases as GS  # noqa: E402

post = C.post
bad, total = [], [0]
SECRET = b"k" * 40
VEC_ROOM = "00112233445566778899aabbccddeeff"
VEC_TICKET = "1.ead61f5379b22d5585724dd670320e85.3.8.1000000000.j.540929beae4a91f1fd13b2f24baa12b3ee44a64697bbafe96ad4ca7a873e7c89"


def check(name, ok, detail=""):
    total[0] += 1
    if not ok:
        bad.append(f"{name}  {detail}")


def parse(t):
    p = t.split(".")
    body = ".".join(p[:6])
    good = hmac.compare_digest(p[6], hmac.new(SECRET, b"osyr-sfu ticket v1|" + body.encode(), hashlib.sha256).hexdigest())
    return {"group": p[1], "slot": int(p[2]), "max": int(p[3]), "exp": int(p[4]), "kind": p[5], "mac_ok": good}


class Kicks(http.server.BaseHTTPRequestHandler):
    got = []
    fail = 0          # answer this many requests with 503 (a forwarder restarting)
    renews = []
    alive = []        # the call server's liveness checks (an empty renew)
    down = False      # answer them 503 (osyr-sfu not running)

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        d = json.loads(self.rfile.read(n))
        if d.get("op") == "renew" and d.get("tickets") == []:
            Kicks.alive.append(d)
            if Kicks.down:
                self.send_response(503)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
        elif Kicks.fail > 0:
            Kicks.fail -= 1
            self.send_response(503)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if not (d.get("op") == "renew" and d.get("tickets") == []):
            (Kicks.renews if d.get("op") == "renew" else Kicks.got).append(d)
        b = b'{"r":"ok"}'
        self.send_response(200)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def log_message(self, *a):
        pass


def wait_kicks(n, s=5):
    t = time.time()
    while len(Kicks.got) < n and time.time() - t < s:
        time.sleep(0.05)
    return Kicks.got[:]


def main():
    ks = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Kicks)
    threading.Thread(target=ks.serve_forever, daemon=True).start()
    control = "http://127.0.0.1:%d/v1" % ks.server_address[1]
    wall = [1000000000 - 60]

    # -- the shared vector -------------------------------------------------------------------------
    app0, srv0 = C.start(sfu_secret=SECRET, sfu_control=control, wall=lambda: wall[0])
    check("ticket vector (same as the Go test)", app0.sfu_ticket(VEC_ROOM, 3, 8, "j") == VEC_TICKET, app0.sfu_ticket(VEC_ROOM, 3, 8, "j"))

    # -- without a forwarder --------------------------------------------------------------------------
    appn, srvn = C.start()
    room, join, st, r = GS.new_group(srvn, mx=8, topo="sfu")
    check("create without a forwarder says sfu: false", r.get("r") == "ok" and r.get("sfu") is False, r)
    st, a = post(srvn, {"op": "group.sfu", "room": room, "slot": 0, "cap": r["cap"]})
    check("group.sfu without a forwarder -> none", a == {"r": "none"}, a)

    # -- with one -------------------------------------------------------------------------------------
    srv = srv0
    wall[0] = int(time.time())
    room, join, st, r = GS.new_group(srv, mx=8, topo="sfu")
    host = r["cap"]
    check("create with a forwarder says sfu: true", r.get("r") == "ok" and r.get("sfu") is True, r)
    st, a = post(srv, {"op": "group.sfu", "room": room, "slot": 0, "cap": host})
    check("alone in the group -> wait", a == {"r": "wait"}, a)
    s1, c1 = GS.admit_one(srv, room, join, host)
    s2, c2 = GS.admit_one(srv, room, join, host)
    st, a = post(srv, {"op": "group.sfu", "room": room, "slot": s1, "cap": c1})
    t = parse(a.get("ticket", "1.0.0.0.0.0.0"))
    check("a member gets a join ticket", a.get("r") == "ok" and a.get("max") == 8 and t["kind"] == "j" and t["slot"] == s1 and
          t["max"] == 8 and t["mac_ok"], a)
    st, k = GS.knock(srv, room, join)
    check("after the first ticket the group says topology sfu to newcomers", k.get("topology") == "sfu", k)
    check("ticket lives 60 s", t["exp"] == wall[0] + 60, t)
    check("the room id is not in the ticket", room not in a.get("ticket", "") and t["group"] ==
          hmac.new(SECRET, b"osyr-sfu group v1|" + room.encode(), hashlib.sha256).hexdigest()[:32], a)
    st, a = post(srv, {"op": "group.sfu", "room": room, "slot": s1, "cap": c2})
    check("wrong cap -> gone", a == {"r": "gone"}, a)
    st, a = post(srv, {"op": "group.sfu", "room": room, "slot": 99, "cap": c1})
    check("not a member -> gone", a == {"r": "gone"}, a)
    st, a = post(srv, {"op": "group.sfu", "room": room, "slot": "1", "cap": c1})
    check("slot must be a number", st == 400, (st, a))
    for _ in range(16):
        post(srv, {"op": "group.sfu", "room": room, "slot": s2, "cap": c2})
    st, a = post(srv, {"op": "group.sfu", "room": room, "slot": s2, "cap": c2})
    check("16 tickets per slot, the 17th -> limit", st == 429 and a == {"r": "limit"}, (st, a))

    # -- kicks --------------------------------------------------------------------------------------
    Kicks.got.clear()
    st, a = GS.hop(srv, "group.remove", room, host, slot=s1)
    got = wait_kicks(1)
    k = parse(got[0]["ticket"]) if got else {}
    check("a removal is sent to the forwarder as a kick of that slot", a == {"r": "ok"} and len(got) == 1 and got[0].get("op") == "kick"
          and k.get("kind") == "k" and k.get("slot") == s1 and k.get("mac_ok"), got)
    st, a = post(srv, {"op": "group.sfu", "room": room, "slot": s1, "cap": c1})
    check("a removed member gets no ticket", a == {"r": "gone"}, a)
    st, a = post(srv, {"op": "group.leave", "room": room, "slot": s2, "cap": c2})
    got = wait_kicks(2)
    check("a leave is a kick", len(got) == 2 and parse(got[1]["ticket"])["slot"] == s2 and parse(got[1]["ticket"])["kind"] == "k", got)
    st, a = GS.hop(srv, "group.end", room, host)
    got = wait_kicks(3)
    check("the end is a kick of the whole group", len(got) == 3 and parse(got[2]["ticket"])["kind"] == "e", got)

    Kicks.got.clear()
    room2, join2, st, r2 = GS.new_group(srv, mx=4)
    s3, c3 = GS.admit_one(srv, room2, join2, r2["cap"])
    GS.hop(srv, "group.remove", room2, r2["cap"], slot=s3)
    time.sleep(0.5)
    check("a group that never used the forwarder sends it nothing", Kicks.got == [], Kicks.got)
    # -- review G6.4: kicks tried again, a forgotten group ended, leases renewed ------------------------
    Kicks.got.clear()
    room4, join4, st, r4 = GS.new_group(srv, mx=8, topo="sfu")
    s5, c5 = GS.admit_one(srv, room4, join4, r4["cap"])
    s6, c6 = GS.admit_one(srv, room4, join4, r4["cap"])
    post(srv, {"op": "group.sfu", "room": room4, "slot": s5, "cap": c5})
    Kicks.fail = 3
    GS.hop(srv, "group.remove", room4, r4["cap"], slot=s5)
    got = wait_kicks(1, 10)
    check("a kick the forwarder refused (restarting) is sent again until it gets through",
          len(got) == 1 and parse(got[0]["ticket"])["slot"] == s5 and Kicks.fail == 0, (got, Kicks.fail))
    with app0.lock:
        app0._group_purge(C.clock() + 10 ** 7)         # its time ran out: forgotten without group.end
    got = wait_kicks(2)
    check("a group forgotten without an end is ended at the forwarder too",
          len(got) == 2 and parse(got[1]["ticket"])["kind"] == "e" and parse(got[1]["ticket"])["group"] ==
          hmac.new(SECRET, b"osyr-sfu group v1|" + room4.encode(), hashlib.sha256).hexdigest()[:32], got)
    Kicks.got.clear()
    appr, srvr = C.start(sfu_secret=SECRET, sfu_control=control, sfu_renew=0.3)
    room5, join5, st, r5 = GS.new_group(srvr, mx=8, topo="sfu")
    s7, c7 = GS.admit_one(srvr, room5, join5, r5["cap"])
    s8, c8 = GS.admit_one(srvr, room5, join5, r5["cap"])
    GS.new_group(srvr, mx=4)                           # never used the forwarder: never renewed
    Kicks.renews.clear()
    time.sleep(0.5)
    check("no lease is renewed for a group that never used the forwarder", Kicks.renews == [], Kicks.renews)
    post(srvr, {"op": "group.sfu", "room": room5, "slot": s7, "cap": c7})
    Kicks.renews.clear()
    t0 = time.time()
    while not Kicks.renews and time.time() - t0 < 3:
        time.sleep(0.05)
    rn = [parse(x) for x in (Kicks.renews[0]["tickets"] if Kicks.renews else [])]
    check("the present members' legs are renewed at the forwarder (kind r, one ticket per slot)",
          sorted(x["slot"] for x in rn) == sorted([0, s7, s8]) and all(x["kind"] == "r" and x["mac_ok"] for x in rn), rn)
    GS.hop(srvr, "group.remove", room5, r5["cap"], slot=s8)
    Kicks.renews.clear()
    t0 = time.time()
    while not Kicks.renews and time.time() - t0 < 3:
        time.sleep(0.05)
    rn = [parse(x)["slot"] for x in (Kicks.renews[0]["tickets"] if Kicks.renews else [])]
    check("a removed member is no longer renewed", sorted(rn) == [0, s7], rn)
    GS.hop(srvr, "group.end", room5, r5["cap"])
    time.sleep(0.2)
    Kicks.renews.clear()
    time.sleep(0.5)
    check("an ended group is no longer renewed", all(x["tickets"] == [] for x in Kicks.renews), Kicks.renews)

    log = json.dumps(dict(app0.stats))
    check("the log has counters only", room not in log and "sfu_ticket" in log, log)

    # -- the forwarder down (review of v0.56.0): the secret alone is not a forwarder -------------------------------
    check("the forwarder's liveness was checked (an empty renew)", len(Kicks.alive) >= 1, len(Kicks.alive))
    dead = socket.socket()
    dead.bind(("127.0.0.1", 0))
    dead_port = dead.getsockname()[1]
    dead.close()                          # (nothing listens there)
    appd, srvd = C.start(sfu_secret=SECRET, sfu_control="http://127.0.0.1:%d/v1" % dead_port)
    room, join, st, r = GS.new_group(srvd, mx=8, topo="mesh")
    check("forwarder down: create says sfu: false", r.get("r") == "ok" and r.get("sfu") is False, r)
    st, a = post(srvd, {"op": "group.sfu", "room": "ab" * 16, "slot": 0, "cap": "cd" * 16})
    check("forwarder down: group.sfu -> none (the host makes a mesh group)", a == {"r": "none"}, a)
    check("forwarder down: counted by kind only", any(k.startswith("sfu_down_") for k in appd.stats), dict(appd.stats))
    appc, srvc = C.start(sfu_secret=SECRET, sfu_control=control)
    Kicks.down, n0 = False, len(Kicks.alive)
    check("forwarder up: alive", appc.sfu_alive() and len(Kicks.alive) == n0 + 1)
    Kicks.down = True
    check("the answer is kept a few seconds (no check per request)", appc.sfu_alive() and len(Kicks.alive) == n0 + 1)
    appc.sfu_alive_at = -1e9
    check("forwarder stopped: not alive after the cache", appc.sfu_alive() is False and len(Kicks.alive) == n0 + 2)
    st, a = post(srvc, {"op": "group.sfu", "room": "ab" * 16, "slot": 0, "cap": "cd" * 16})
    check("forwarder stopped: group.sfu -> none", a == {"r": "none"}, a)
    Kicks.down = False
    appc.sfu_alive_at = -1e9
    check("forwarder back: alive again", appc.sfu_alive() is True)

    # -- the real forwarder, if built ---------------------------------------------------------------
    binp = os.environ.get("SFU_BIN")
    if binp:
        with tempfile.TemporaryDirectory() as d:
            sf = os.path.join(d, "s")
            with open(sf, "wb") as f:
                f.write(SECRET)
            sock = socket.socket()
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
            sock.close()
            u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            u.bind(("127.0.0.1", 0))
            up = u.getsockname()[1]
            u.close()
            p = subprocess.Popen([binp, "--secret-file", sf, "--listen", "127.0.0.1:%d" % port, "--udp-ip", "127.0.0.1",
                                  "--ports", "%d-%d" % (up, up), "--loopback"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            try:
                time.sleep(0.7)
                url = "http://127.0.0.1:%d/sfu/v1" % port

                def ask(b):
                    req = urllib.request.Request(url, data=json.dumps(b).encode(), headers={"content-type": "application/json"})
                    try:
                        with urllib.request.urlopen(req, timeout=5) as r:
                            return r.status, json.loads(r.read())
                    except urllib.error.HTTPError as e:
                        return e.code, json.loads(e.read() or b"{}")
                room3, join3, st, r3 = GS.new_group(srv, mx=8, topo="sfu")
                s4, c4 = GS.admit_one(srv, room3, join3, r3["cap"])
                st, a = post(srv, {"op": "group.sfu", "room": room3, "slot": s4, "cap": c4})
                tk = a["ticket"]
                check("real forwarder: this server's ticket is accepted (a bad offer is then 'bad offer', not 'gone')",
                      ask({"op": "join", "ticket": tk, "sdp": "v=0"}) == (400, {"error": "bad offer"}))
                ch = tk[:-1] + ("0" if tk[-1] != "0" else "1")
                check("real forwarder: a changed ticket -> gone", ask({"op": "join", "ticket": ch, "sdp": "v=0"}) == (200, {"r": "gone"}))
                check("real forwarder: a join ticket cannot kick", ask({"op": "kick", "ticket": tk}) == (200, {"r": "gone"}))
                check("real forwarder: a kick ticket is accepted",
                      ask({"op": "kick", "ticket": app0.sfu_ticket(room3, s4, 8, "k")}) == (200, {"r": "ok"}))
                check("real forwarder: a kicked slot cannot join again with its old ticket",
                      ask({"op": "join", "ticket": tk, "sdp": "v=0"}) == (200, {"r": "gone"}))
                check("real forwarder: renew tickets are counted, others not",
                      ask({"op": "renew", "tickets": [app0.sfu_ticket(room3, s4, 8, "r"), tk, "x"]}) == (200, {"r": "ok", "n": 1}))
                st2, ans = ask({"op": "nope", "ticket": tk})
                check("real forwarder: unknown op -> 400", st2 == 400, (st2, ans))
            finally:
                p.terminate()
                out = p.communicate(timeout=5)[0].decode()
            check("real forwarder: its log has no ids or addresses", room3 not in out and "127.0.0.1:%d" % up not in out.split("\n", 1)[-1], out)

    print(f"{total[0] - len(bad)}/{total[0]} passed")
    for b in bad:
        print("FAIL", b)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
