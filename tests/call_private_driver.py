"""The OSYR side of tests/call_page/private.js: `osyr call private Ana` for real (the command, its confirmation, the
detached session process, osyr/call/rtc.py and the REAL osyr-call-rtc helper with file audio) against a page guest.

    python3 tests/call_private_driver.py --api URL --helper PATH --out FILE.s16 [--tone HZ]

Prints JSON lines: {"ev":"link"} (the mailed link, which only the test, playing the guest's mailbox, reads),
{"ev":"result"} (what the assistant would get), {"ev":"state"} at each change of the session's state file,
{"ev":"done"} at the end with the session's trace records and leak checks. Reads "hangup" / "mute" lines on stdin
(osyr call hangup / mute, through the control socket). Its own temporary HOME; kills only its own child."""
import argparse
import json
import os
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-callpriv-e2e-"))
os.makedirs(os.path.join(HOME, "run"), mode=0o700)
os.environ.update(HOME=HOME, XDG_CONFIG_HOME=os.path.join(HOME, ".config"), XDG_DATA_HOME=os.path.join(HOME, ".local/share"),
                  XDG_STATE_HOME=os.path.join(HOME, ".local/state"), XDG_RUNTIME_DIR=os.path.join(HOME, "run"),
                  LANG="en_US.UTF-8")
os.environ.pop("WAYLAND_DISPLAY", None)
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr.call import callcrypto as cc, cli as ccli, private as pv, privatecli as pc, store  # noqa: E402
from osyr import trace  # noqa: E402

ADDR = "ana@example.org"
lock = threading.Lock()


def say(**ev):
    with lock:
        print(json.dumps(ev), flush=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--api", required=True)
    p.add_argument("--helper", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--tone", default="660")
    a = p.parse_args()
    os.environ["OSYR_CALL_SERVER"] = a.api
    os.environ["OSYR_CALL_RTC"] = f"{a.helper} --audio file --tone {a.tone} --out {a.out}"
    store.private_dir(store.conf_dir())
    with open(os.path.join(store.conf_dir(), "private.json"), "w") as f:
        json.dump({"stun": []}, f)   # local test: host candidates only

    mailed, procs = [], []
    lookup = lambda words: [{"name": "Ana", "sip": [], "phones": [], "emails": [ADDR], "card": ""}]   # noqa: E731
    mail = lambda addr, subject, body: (mailed.append((addr, body)) or (True, "OK"))                    # noqa: E731
    start = lambda *x: procs.append(pc.start_session(*x))                                               # noqa: E731
    ns = lambda **kw: argparse.Namespace(**dict(dict(words=["private", "Ana"], account=None, phone=False, json=True,   # noqa: E731
                                                     confirm=None, mail=False, ring=False, email=None, ttl=None, server=None,
                                                     user=None, port=None, display=None, stun=None, plain=False,
                                                     default=False), **kw))
    q = pc.private_call(ns(), lookup, mail, None, start)
    r = pc.private_call(ns(confirm=q.confirm), lookup, mail, None, start)
    if not (r.ok and mailed and procs):
        say(ev="error", why="private_call", r=r.as_dict())
        return 1
    link = mailed[0][1].split()[[i for i, w in enumerate(mailed[0][1].split()) if "#v1." in w][0]]
    say(ev="link", link=link)
    say(ev="result", question=q.as_dict(), qtext=q.text, r=r.as_dict(), text=r.text)
    proc = procs[0]

    def commands():
        for line in sys.stdin:
            w = line.strip()
            if w == "hangup":
                say(ev="hangup", r=ccli._simple("hangup").as_dict())
            elif w == "mute":
                say(ev="mute", r=(pv.request("mute") or {}))
    threading.Thread(target=commands, daemon=True).start()

    last = None
    deadline = time.time() + 180
    while proc.poll() is None and time.time() < deadline:
        st = store.read_private()
        now = (st.get("call") or {}).get("state"), st.get("code")
        if now != last:
            last = now
            say(ev="state", state=now[0], code=now[1], status=(pv.request("status") or {}).get("data"))
        time.sleep(0.2)
    if proc.poll() is None:
        proc.terminate()   # (our own child, by its handle)
        proc.wait(5)
    secret = link.split("#v1.")[1]
    log = open(trace.log_path()).read() if os.path.exists(trace.log_path()) else ""
    recs = [json.loads(x) for x in log.splitlines() if '"call private"' in x]
    leaks = []
    for base, _, files in os.walk(HOME):
        for f in files:
            try:
                text = open(os.path.join(base, f), errors="ignore").read()
            except OSError:
                continue
            if secret in text or "#v1." in text or ADDR in text:
                leaks.append(os.path.relpath(os.path.join(base, f), HOME))
    model = json.dumps([q.as_dict(), r.as_dict()]) + (q.text or "") + (r.text or "")   # (the question names the address on purpose)
    after = json.dumps(r.as_dict()) + (r.text or "")
    err = os.path.join(store.run_dir(), "rtc.err")
    say(ev="done", exit=proc.returncode, trace=recs, leaks=leaks, end=store.read_private().get("call"),
        model_has_secret=(secret in model or "#v1" in model or ADDR in after),
        rtc_err_mode=oct(os.stat(err).st_mode & 0o777) if os.path.exists(err) else None,
        history=store.history(3))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    finally:
        import shutil
        shutil.rmtree(HOME, ignore_errors=True)
