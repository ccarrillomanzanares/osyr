"""The OSYR side of a personal-link call, for tests/call_page/mylink.js (docs/CALLS-PLAN.md 5.7).

    python3 tests/call_mylink_osyr.py --api URL --helper PATH --out FILE.s16 [--name NAME]

Runs with HOME/XDG folders the test gives it (a temporary home). Makes the person's call card and personal link on the
call server at --api, then runs the real listener (osyr/call/private.py Listener) with the real media helper on file
audio (660 Hz in, the other side's sound out to --out). One JSON line per event on stdout:
  {"ev":"link","url":..}  {"ev":"ringing","notice":..,"s":..}  {"ev":"code","data":[..]}  {"ev":"state","data":..}
  {"ev":"stats","data":{..}}  {"ev":"ended","data":reason}  {"ev":"trace","data":..}
("s" is the room's link secret, printed only so the test can check the server never saw it.)
Commands on stdin, one per line: accept | decline | rotate | quit."""
import argparse
import json
import os
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "board/osyr/rootfs-overlay/usr/lib/osyr"))
from osyr.call import callcrypto as cc  # noqa: E402
from osyr.call import private as pv  # noqa: E402
from osyr.call import store  # noqa: E402

LOCK = threading.Lock()


def emit(ev, **kw):
    with LOCK:
        print(json.dumps(dict(ev=ev, **kw)), flush=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--api", required=True)
    p.add_argument("--helper", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--name", default="")
    a = p.parse_args()
    store.private_dir(store.conf_dir())
    store.write_private(os.path.join(store.conf_dir(), "private.json"), json.dumps({"stun": [], "say_code": False}))
    srv = pv.Server(a.api)
    ml = pv.mylink_make(srv, name=a.name)
    emit("link", url=pv.mylink_string(a.api, pv.mylink_keys(ml)["secret"], pv.mylink_keys(ml)["commit"]))
    run = os.path.join(os.environ["XDG_RUNTIME_DIR"], "osyr-call")
    lst = pv.Listener(server=srv, helper=[a.helper, "--audio", "file", "--tone", "660", "--out", a.out], run=run,
                      card=pv.card_load(), notice=lambda t, b, tag: emit("notice", data=t), answer_s=50, speak=None)
    lst.control = pv.Control(lst.handle, run)
    stop = threading.Event()

    def rounds():
        while not stop.is_set():
            try:
                lst.one_round()
            except pv.ServerError:
                time.sleep(0.5)

    def watch():
        sess, pending, code, state, last = None, None, None, None, 0
        while not stop.is_set():
            if lst.pending is not None and pending is None:
                pending = lst.pending
                emit("ringing", s=cc.b64url(pending["s"]), name=pending["name"], card=pending["card"])
            if lst.pending is None:
                pending = None
            s = lst.session
            if s is not None:
                sess = s
                if s.code and s.code != code:
                    code = s.code
                    emit("code", data=code, trust=s.trust, identity=s.identity is not None)
                if s.state != state:
                    state = s.state
                    emit("state", data=state)
                if s.stats and time.time() - last > 1:
                    last = time.time()
                    emit("stats", data=s.stats)
            elif sess is not None:
                emit("ended", data=sess.reason, stats=sess.stats)
                sess, code, state = None, None, None
            time.sleep(0.05)

    threading.Thread(target=rounds, daemon=True).start()
    threading.Thread(target=watch, daemon=True).start()
    for line in sys.stdin:
        cmd = line.strip()
        if cmd == "accept":
            lst.answer.set()
        elif cmd == "decline":
            lst.refuse.set()
        elif cmd == "rotate":
            ml = pv.mylink_make(srv, new=True)
            emit("link", url=pv.mylink_string(a.api, pv.mylink_keys(ml)["secret"], pv.mylink_keys(ml)["commit"]))
        elif cmd == "quit":
            break
    stop.set()
    lst.stop.set()
    if lst.session is not None:
        lst.session.finish()
        time.sleep(1)
    lst.control.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
