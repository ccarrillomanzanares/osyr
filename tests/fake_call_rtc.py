#!/usr/bin/env python3
"""A stand-in for osyr-call-rtc that speaks the REAL helper's protocol (the comment at the top of
package/osyr-call-rtc/src/main.cpp): JSON lines on stdin and stdout.

It makes no media. It records every command it gets in the file named by FAKE_RTC_LOG (one JSON per line), refuses
"start" before "keys" (as the real one: error no_keys), makes a fake offer or answer as {"ev":"signal","m":{...}},
says "connected" when the descriptions have been exchanged, then "guard" and frame counts as if sealing and opening
worked. FAKE_RTC_MODE=silent: connects but never reports a frame nor the guard (Python's own guard must stop the
call); =crash: error "audio" at start and exit 1; =nostate: never connects.
"""
import json
import os
import sys
import threading
import time

LOG = os.environ.get("FAKE_RTC_LOG")
MODE = os.environ.get("FAKE_RTC_MODE", "")
_out = threading.Lock()


def out(**ev):
    with _out:
        sys.stdout.write(json.dumps(ev) + "\n")
        sys.stdout.flush()


def log(cmd):
    if LOG:
        with open(LOG, "a") as f:
            f.write(json.dumps(cmd) + "\n")


def stats_loop(state):
    sent = opened = 0
    while not state["stop"]:
        if MODE != "silent":
            sent += 50
            opened += 50
            if not state["guard"]:
                state["guard"] = True
                out(ev="guard", ok=True)
        out(ev="stats", sent=sent, opened=opened, dropped=0)
        time.sleep(0.2)


def connected(state):
    if MODE == "nostate" or state["connected"]:
        return
    state["connected"] = True
    out(ev="state", s="connecting")
    out(ev="state", s="connected")
    threading.Thread(target=stats_loop, args=(state,), daemon=True).start()


def main():
    out(ev="hello", version="fake")
    state = {"role": None, "keys": False, "stop": False, "guard": False, "connected": False}
    code, why = 0, "stopped"
    for line in sys.stdin:
        cmd = json.loads(line)
        log(cmd)
        op = cmd.get("op")
        if op == "keys":
            state["keys"] = True
        elif op == "start":
            if not state["keys"]:
                out(ev="error", why="no_keys")
                code, why = 1, "no_keys"
                break
            state["role"] = cmd["role"]
            if MODE == "crash":
                out(ev="error", why="audio", detail="no microphone")
                code, why = 1, "audio"
                break
            if cmd["role"] == "offer":
                out(ev="signal", m={"t": "sdp", "d": {"type": "offer", "sdp": "v=0 fake-offer"}})
                out(ev="signal", m={"t": "ice", "c": {"candidate": "candidate:1 1 UDP 1 192.0.2.1 9 typ host",
                                                      "sdpMid": "0", "sdpMLineIndex": 0}})
        elif op == "signal":
            m = cmd.get("m") or {}
            if m.get("t") == "sdp":
                if state["role"] == "answer":
                    out(ev="signal", m={"t": "sdp", "d": {"type": "answer", "sdp": "v=0 fake-answer"}})
                    out(ev="signal", m={"t": "ice", "c": {"candidate": "candidate:2 1 UDP 1 192.0.2.2 9 typ host",
                                                          "sdpMid": "0", "sdpMLineIndex": 0}})
                connected(state)
        elif op == "stop":
            break
    state["stop"] = True
    out(ev="ended", why=why)
    return code


if __name__ == "__main__":
    sys.exit(main())
