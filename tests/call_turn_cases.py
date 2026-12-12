#!/usr/bin/env python3
"""OSYR - TURN credentials on the desktop side (osyr/call/rtc.py), docs/CALLS-PLAN.md 4.4.1.

Usage: tests/call_turn_cases.py     prints the cases that fail; exit code 1 if any. No network, nothing installed.
Covers: the ice entries made from a turn.cred answer (percent-encoding, only turn/turns URLs, at most 4, nothing
for "none"/"gone"/odd answers) and that Peer asks the server with its own side and cap, adds the entries to the
STUN list and still starts the helper when the server says no or fails.
"""
import os
import sys
import urllib.parse

import tmpclean  # noqa: F401

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr.call import rtc  # noqa: E402

bad = []
n = [0]


def check(name, ok, detail=""):
    n[0] += 1
    if not ok:
        bad.append(f"{name}  {detail}")


CRED = {"r": "ok", "urls": ["turn:turn.example.org:3478?transport=udp", "turns:turn.example.org:5349?transport=tcp"],
        "username": "2000000000:ab12cd34", "credential": "a+b/c=d+==", "ttl": 3660}


def main():
    ice = rtc.turn_ice(CRED)
    check("two entries", len(ice) == 2, ice)
    e = ice[0]
    check("scheme and host kept", e.startswith("turn:") and e.endswith("@turn.example.org:3478?transport=udp"), e)
    userpass = e[len("turn:"):e.index("@")]
    u, p = userpass.split(":")           # the ':' inside the username is encoded, so exactly one separator is left
    check("username round-trips", urllib.parse.unquote(u) == CRED["username"], u)
    check("password round-trips and has no raw + / =", urllib.parse.unquote(p) == CRED["credential"] and not set("+/=") & set(p), p)
    check("turns kept", ice[1].startswith("turns:") and ice[1].endswith("@turn.example.org:5349?transport=tcp"), ice[1])
    for name, c in (("none", {"r": "none"}), ("gone", {"r": "gone"}), ("limit", {"r": "limit"}), ("empty", {}),
                    ("no urls", dict(CRED, urls=[])), ("no username", {k: v for k, v in CRED.items() if k != "username"}),
                    ("urls not a list", dict(CRED, urls=5)), ("not a dict", None)):
        check("nothing for " + name, rtc.turn_ice(c) == [], rtc.turn_ice(c) if isinstance(c, dict) or c is None else "")
    odd = dict(CRED, urls=["http://evil.example/", CRED["urls"][0], "turn:a b:1", "stun:x.example:3478", "turn:@evil:1"] + ["turn:h.example:1"] * 9)
    got = rtc.turn_ice(odd)
    check("only turn/turns, well formed, at most 4 looked at", got and all(g.split(":")[0] in ("turn", "turns") for g in got) and len(got) == 1
          and not any("evil" in g or " " in g for g in got), got)

    # Peer: the request, the list given to the helper, failure and the switch
    sent, asked = [], []

    class H:
        def give_keys(self, k):
            pass

        def send(self, m):
            sent.append(m)

    def peer(api, **kw):
        pr = rtc.Peer("a", b"\x01" * 32, api, H(), ice=["stun:s.example:3478"], **kw)
        pr.cap = "c" * 32

        class HS:
            sas_indexes = [0, 1, 2, 3]
            caps_a = caps_b = ""   # (what each side said it can do: _keyed reads the other side's since 11 Dec 2026)

            @staticmethod
            def media_keys():
                return b"k"
        pr.hs = HS()
        pr.helper = H()
        pr.on_event = lambda *a: None
        return pr

    def ok_api(op, **b):
        asked.append((op, b))
        return CRED

    pr = peer(ok_api)
    pr._keyed()
    check("asked turn.cred with room, side and cap only",
          asked == [("turn.cred", {"room": pr.room, "side": "a", "cap": "c" * 32})], asked)
    check("helper gets STUN first, then the TURN entries", sent and sent[-1]["op"] == "start" and sent[-1]["ice"][0] == "stun:s.example:3478"
          and len(sent[-1]["ice"]) == 3, sent)
    for name, api in (("none", lambda op, **b: {"r": "none"}), ("limit", lambda op, **b: (_ for _ in ()).throw(rtc.CallEnded("limit"))),
                      ("network", lambda op, **b: (_ for _ in ()).throw(rtc.CallEnded("network")))):
        sent.clear()
        pr = peer(api)
        pr._keyed()
        check("the call still starts with STUN only when TURN says " + name, sent and sent[-1]["ice"] == ["stun:s.example:3478"], sent)
    sent.clear()
    asked.clear()
    pr = peer(ok_api, no_turn=True)
    pr._keyed()
    check("no_turn asks nothing", not asked and sent[-1]["ice"] == ["stun:s.example:3478"], (asked, sent))
    print(f"{n[0]} checks")
    if bad:
        print("FAILED:")
        for b in bad:
            print("  ", b)
        return 1
    print("all pass")
    return 0


if __name__ == "__main__":
    sys.exit(main())
