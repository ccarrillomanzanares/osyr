"""One OSYR member of a group call (osyr/call/grouppeer.py with the osyr-call-rtc helper in group mode), for tests.

    python3 tests/call_group_peer.py --secret <base64url> --api URL --helper PATH [--host] [--name N]
                                     [--ticket HEX] [--tone HZ] [--out FILE.s16] [--auto-admit]

Prints one JSON line per event ({"ev": kind, "data": ...}); reads commands as JSON lines on stdin:
{"op": "admit"} (the first knock in the lobby), {"op": "deny"}, {"op": "remove", "slot": N}, {"op": "lock", "on": b},
{"op": "invite"} (prints {"ev": "ticket", "data": hex}), {"op": "view"}, {"op": "hangup"}. --auto-admit: the host
lets in every knock. Used by tests/call_page/group_rtc.js."""
import argparse
import json
import os
import sys
import threading

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "board/osyr/rootfs-overlay/usr/lib/osyr"))
from osyr.call import callcrypto as cc  # noqa: E402
from osyr.call import grouppeer as gp  # noqa: E402
from osyr.call import rtc  # noqa: E402


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--secret", required=True)
    p.add_argument("--api", required=True)
    p.add_argument("--helper", required=True)
    p.add_argument("--host", action="store_true")
    p.add_argument("--name", default="")
    p.add_argument("--ticket", default=None)
    p.add_argument("--tone", type=float, default=0)
    p.add_argument("--out", default="")
    p.add_argument("--auto-admit", action="store_true")
    p.add_argument("--helper-log", default="")
    a = p.parse_args()

    argv = ["--audio", "file", "--tone", str(a.tone)] + (["--out", a.out] if a.out else [])
    err = a.helper_log or rtc.subprocess.DEVNULL
    if a.helper_log:
        argv.append("--verbose")
    peer = gp.GroupPeer(cc.from_b64url(a.secret, 32), a.api, lambda: rtc.RtcHelper(argv, binary=a.helper, stderr=err),
                        host=a.host, name=a.name, ticket=a.ticket)
    out_lock = threading.Lock()

    def say(kind, data):
        with out_lock:
            print(json.dumps({"ev": kind, "data": data}), flush=True)
        if kind == "lobby" and a.auto_admit and data:
            threading.Thread(target=lambda: say("admitted", peer.admit(data[0]["knock"])), daemon=True).start()

    def commands():
        for line in sys.stdin:
            try:
                c = json.loads(line)
            except ValueError:
                continue
            op = c.get("op")
            if op == "admit" and peer.lobby:
                say("admitted", peer.admit(peer.lobby[0]["knock"]))
            elif op == "deny" and peer.lobby:
                say("denied", peer.deny(peer.lobby[0]["knock"]))
            elif op == "remove":
                say("removed", peer.remove(int(c["slot"])))
            elif op == "lock":
                say("locked", peer.set_lock(bool(c.get("on", True))))
            elif op == "invite":
                say("ticket", peer.invite())
            elif op == "view":
                say("view", peer.view())
            elif op == "hangup":
                peer.hangup()
                return
    threading.Thread(target=commands, daemon=True).start()
    why = peer.run(say)
    say("exit", why)


if __name__ == "__main__":
    main()
