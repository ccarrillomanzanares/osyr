#!/usr/bin/env python3
"""A stand-in for osyr-call-rtc that follows docs/CALLS-PLAN.md 7.3 (JSON lines on stdin and stdout).

It makes no media. It records every command it gets in the file named by FAKE_RTC_LOG (one JSON per line), makes a
fake offer or answer, says "connected" when both descriptions have been exchanged and then reports frame counts as
if sealing and opening worked (FAKE_RTC_MODE=silent reports none: the guard must stop the call; =crash exits at
once with an error; =nostate never connects).
"""
import json
import os
import sys
import threading
import time

LOG = os.environ.get("FAKE_RTC_LOG")
MODE = os.environ.get("FAKE_RTC_MODE", "")


def out(**ev):
    sys.stdout.write(json.dumps(ev) + "\n")
    sys.stdout.flush()


def log(cmd):
    if LOG:
        with open(LOG, "a") as f:
            f.write(json.dumps(cmd) + "\n")


def stats_loop(state):
    sealed = opened = 0
    while not state["stop"]:
        if MODE != "silent":
            sealed += 5
            opened += 5
        out(ev="stats", sealed=sealed, opened=opened, dropped=0, seconds=0)
        time.sleep(0.2)


def main():
    out(ev="hello", version=1)
    state = {"role": None, "got": False, "stop": False}
    for line in sys.stdin:
        cmd = json.loads(line)
        log(cmd)
        op = cmd.get("op")
        if op == "start":
            state["role"] = cmd["role"]
            if MODE == "crash":
                out(ev="error", code="NO_MIC")
                return 1
            if cmd["role"] == "offer":
                out(ev="sdp", type="offer", sdp="v=0 fake-offer")
                out(ev="ice", candidate="candidate:1 1 UDP 1 192.0.2.1 9 typ host", mid="0")
        elif op == "sdp":
            state["got"] = True
            if state["role"] == "answer":
                out(ev="sdp", type="answer", sdp="v=0 fake-answer")
                out(ev="ice", candidate="candidate:2 1 UDP 1 192.0.2.2 9 typ host", mid="0")
            if MODE != "nostate":
                out(ev="state", state="connecting")
                out(ev="state", state="connected")
                threading.Thread(target=stats_loop, args=(state,), daemon=True).start()
        elif op == "stop":
            break
    state["stop"] = True
    out(ev="ended")
    return 0


if __name__ == "__main__":
    sys.exit(main())
