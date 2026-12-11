"""One side of a private call driven by osyr/call/rtc.py with the osyr-call-rtc helper, for tests.

    python3 tests/call_rtc_peer.py --side a|b --secret <base64url> --api URL --helper PATH
                                   [--tone HZ] [--out FILE.s16] [--seconds N] [--break-key]
                                   [--relay] [--reconnect-s N] [--no-rejoin] [--after-reconnect N]

Prints one JSON line per event ({"ev": kind, "data": ...}) and hangs up after --seconds once guard is on
(0: wait for the other side). --break-key corrupts the receiving key (the other side's frames do not open).
--relay: TURN candidates only (the call server's turn.cred); --reconnect-s: the reconnect window (plan 5.8);
--no-rejoin: an older side that cannot rejoin; --after-reconnect N: hang up N s after the path came back;
--block-after N [--block-ms M] [--block-repeat K]: N s after the guard the helper drops its media for M ms (0: for good), as a broken
path would (helper built with the tests only: the op does not exist in the image's).
Used by tests/call_rtc_cases.py and tests/call_page/rtc.js."""
import argparse
import json
import os
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "board/osyr/rootfs-overlay/usr/lib/osyr"))
from osyr.call import callcrypto as cc  # noqa: E402
from osyr.call import rtc  # noqa: E402


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--side", required=True, choices=("a", "b"))
    p.add_argument("--secret", required=True)
    p.add_argument("--api", required=True)
    p.add_argument("--helper", required=True)
    p.add_argument("--tone", type=float, default=0)
    p.add_argument("--out", default="")
    p.add_argument("--seconds", type=float, default=0)
    p.add_argument("--break-key", action="store_true")
    p.add_argument("--helper-log", default="")
    p.add_argument("--relay", action="store_true")
    p.add_argument("--reconnect-s", type=float, default=rtc.RECONNECT_S)
    p.add_argument("--no-rejoin", action="store_true")
    p.add_argument("--after-reconnect", type=float, default=0)
    p.add_argument("--block-after", type=float, default=0, help="test helper builds: N s after the guard, drop media")
    p.add_argument("--block-ms", type=float, default=0, help="... for this long (0: for good)")
    p.add_argument("--block-repeat", type=int, default=0, help="... and again N more times, each N s after reconnecting")
    a = p.parse_args()

    argv = ["--audio", "file", "--tone", str(a.tone)] + (["--out", a.out] if a.out else [])
    err = open(a.helper_log, "wb") if a.helper_log else None
    if err:
        argv.append("--verbose")
    helper = rtc.RtcHelper(argv, binary=a.helper, stderr=err or rtc.subprocess.DEVNULL)
    if a.break_key:
        real = helper.give_keys

        def broken(keys):
            keys = {"send": keys["send"], "recv": {"key": bytes(32), "salt": keys["recv"]["salt"]}}
            real(keys)
        helper.give_keys = broken
    peer = rtc.Peer(a.side, cc.from_b64url(a.secret, 32), a.api, helper, ice=[], relay=a.relay,
                    reconnect_s=a.reconnect_s, rejoin=not a.no_rejoin)
    out_lock = threading.Lock()

    def say(kind, data):
        with out_lock:
            print(json.dumps({"ev": kind, "data": data}), flush=True)
        if kind == "guard" and a.seconds:
            threading.Timer(a.seconds, peer.hangup).start()
        if kind == "guard" and a.block_after:
            body = {"op": "test_block"}
            if a.block_ms:
                body["ms"] = a.block_ms
            threading.Timer(a.block_after, lambda: helper.send(body)).start()
        if kind == "state" and data == "reconnected" and a.block_repeat > 0:
            a.block_repeat -= 1
            body = {"op": "test_block", "ms": a.block_ms}
            threading.Timer(a.block_after, lambda: helper.send(body)).start()
        elif kind == "state" and data == "reconnected" and a.after_reconnect:
            threading.Timer(a.after_reconnect, peer.hangup).start()

    why = peer.run(say)
    helper.stop()
    time.sleep(0.2)
    say("exit", why)


if __name__ == "__main__":
    main()
