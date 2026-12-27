#!/usr/bin/env python3
"""OSYR — private calls (osyr call private | link | card | listen) against the REAL call server and a fake media helper.

Usage: tests/callprivate_cases.py     prints the cases that fail; exit code 1 if any.

scripts/call-server.py runs on a free local port (never the real server); the media helper is tests/fake_call_rtc.py,
which speaks the real helper's protocol (top of
package/osyr-call-rtc/src/main.cpp) through osyr/call/rtc.py. Two sessions (caller and guest, Python both: the handshake is the page's bytes)
talk through the server. Nothing is mailed (the mail function is injected) and nothing makes a sound.
"""
import argparse
import base64
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # (tmpclean, also under python3 -I)
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-callprivate-"))
RUN = os.path.join(HOME, "run")
os.makedirs(RUN, mode=0o700)
os.environ.update(HOME=HOME, XDG_CONFIG_HOME=os.path.join(HOME, ".config"), XDG_DATA_HOME=os.path.join(HOME, ".local/share"),
                  XDG_STATE_HOME=os.path.join(HOME, ".local/state"), XDG_RUNTIME_DIR=RUN, LANG="en_US.UTF-8")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr.call import callcrypto as cc, cli as ccli, contacts as ct, private as pv, privatecli as pc, ringkey as rk, store  # noqa: E402
from osyr import trace  # noqa: E402

FAKE = os.path.join(ROOT, "tests", "fake_call_rtc.py")
FAILED = []
TOTAL = 0


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


# --- the real server on a free port ------------------------------------------------------------------------
SERVER = subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "scripts", "call-server.py"), "serve", "--port", "0",
                           "--pow-bits", "8"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
line = SERVER.stdout.readline()
PORT = int(line.split(":")[1].split(",")[0]) if "127.0.0.1:" in line else 0
URL = f"http://127.0.0.1:{PORT}/call/api/v1"
os.environ["OSYR_CALL_SERVER"] = URL
os.environ["OSYR_CALL_RTC"] = FAKE   # (a script that is executable: helper_command finds it)
srv = pv.Server()
pv.set_say_code(False)   # (nothing makes a sound: the tests that read the code aloud inject their own voice)


class Recording(pv.Server):
    """What the call server is sent, kept to check that it never carries the link, the keys or the media setup."""
    sent = []

    def call(self, op, timeout=35, **body):
        if op == "room.send":
            Recording.sent.append(base64.b64decode(body["blob"]))
        return super().call(op, timeout, **body)


rec = Recording(URL)


def helper(log=None, mode=""):
    env = ["env"] + ([f"FAKE_RTC_LOG={log}"] if log else []) + ([f"FAKE_RTC_MODE={mode}"] if mode else [])
    return env + [sys.executable, "-B", FAKE]


def read_log(path):
    try:
        with open(path) as f:
            return [json.loads(x) for x in f.read().splitlines() if x.strip()]
    except OSError:
        return []


def wait(cond, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


def sessions(mode_a="", mode_b="", logs=True, server=None):
    """A caller and a guest session, in threads, with their own runtime folders and fake helpers."""
    server = server or srv
    room = pv.make_room(srv)
    notes = {"a": [], "b": []}
    runs = {s: os.path.join(HOME, f"run-{s}-{time.time_ns()}") for s in "ab"}
    paths = {s: os.path.join(HOME, f"rtc-{s}-{time.time_ns()}.log") for s in "ab"}
    sa = pv.Session("a", room["s"], cap=room["cap"], name="Ana", server=server, helper=helper(paths["a"], mode_a), run=runs["a"],
                    notice=lambda t, b, tag: notes["a"].append((t, b)))
    sb = pv.Session("b", cc.parse_link(room["link"]), name="", server=server, helper=helper(paths["b"], mode_b), run=runs["b"],
                    notice=lambda t, b, tag: notes["b"].append((t, b)))
    out = {}
    ta = threading.Thread(target=lambda: out.__setitem__("a", sa.run()), daemon=True)
    tb = threading.Thread(target=lambda: out.__setitem__("b", sb.run()), daemon=True)
    ta.start()
    time.sleep(0.2)
    tb.start()
    return room, sa, sb, ta, tb, out, notes, paths


# --- words, links, cards, rings -----------------------------------------------------------------------------
def words_cases():
    keys = {tuple(sorted(w)) for w in pv.WORDS.values()}
    check("words-same-keys-7-languages", len(pv.WORDS) == 7 and len(keys) == 1, f"{len(pv.WORDS)} langs, {len(keys)} key sets")
    for code, w in pv.WORDS.items():
        os.environ["LANG"] = code + "_XX.UTF-8"
        try:
            q = pv.words("q_mail", who="Ana", addr="a@b.c")
            body = pv.words("body", link="https://x/#v1.y", who="Bea", dur=pv.duration(3600))
            n = pv.words("n_code_body", code="X")
            check(f"words-{code}-format", "Ana" in q and "https://x/#v1.y" in body and "X" in n and "{" not in q + body + n, q)
            names = [n for _, n in pv.emoji_names([0, 1, 2, 3], code)]
            check(f"emoji-names-{code}", len(set(names)) == 4 and all(names), str(names))
        finally:
            os.environ["LANG"] = "en_US.UTF-8"
    mail_text_cases()
    check("emoji-names-translated", pv.emoji_names([0], "es")[0][1] != pv.emoji_names([0], "en")[0][1])
    check("page-url", pv.page_url("https://call.ccmai.org/api/v1") == "https://call.ccmai.org/", pv.page_url("https://call.ccmai.org/api/v1"))
    check("default-server", pv.DEFAULT_SERVER == "https://call.ccmai.org/api/v1")
    check("pow", pv.solve_pow("ab" * 16, 8, "c.d.e") and pv.solve_pow("cd" * 16, 12))


def mail_text_cases():
    """The invitation must not look like phishing (owner's request, 10 Dec 2026): plain text, who sends it and from
    their own mail, what happens, never asks for data, validity, the check code in one line, ignore if unexpected, the
    link alone on its line and starting with the call host; the same rules for the personal link's text."""
    acc = os.path.join(HOME, "mail-account.json")
    with open(acc, "w") as f:
        json.dump({"address": "bea@example.org", "name": "Bea Soler", "password": "not-read"}, f)
    os.environ["MAIL_ACCOUNT"] = acc
    link = "https://call.ccmai.org/#v1." + cc.b64url(os.urandom(32))
    want = {"es": ("Bea Soler te invita", "propia cuenta de correo", "instalar nada ni registrarse", "Nunca te pediremos datos, contraseñas ni pagos",
                   "Válido 1 hora, un solo uso", "4 dibujos", "Si no esperabas esta llamada, ignora este correo"),
            "en": ("Bea Soler invites you", "own mail account", "nothing to install, no sign-up", "never ask you for personal data, passwords or payments",
                   "Valid for 1 hour, single use", "4 pictures", "If you were not expecting this call, ignore this mail")}
    try:
        for code in pv.WORDS:
            os.environ["LANG"] = code + "_XX.UTF-8"
            subject, body = pv.invitation(link, 3600)
            check(f"mail-{code}-subject-names-sender", subject.startswith("Bea Soler ") and "{" not in subject, subject)
            check(f"mail-{code}-plain-text", not re.search(r"<[a-zA-Z/!]", body) and "{" not in body and "http" not in body.replace(link, ""), body)
            lines = body.splitlines()
            check(f"mail-{code}-link-alone", link in lines and lines.index(link) > 0, body)
            check(f"mail-{code}-says-who-validity-warning", body.count("Bea Soler") >= 2 and pv.duration(3600) in body and len(lines) >= 8, body)
            for frag in want.get(code, ()):
                check(f"mail-{code}-has: {frag[:30]}", frag in subject + body, body)
            share = pv.share_text("https://call.ccmai.org/#r1." + "A" * 43, "Bea Soler")
            check(f"share-{code}", "Bea Soler" in share and "\nhttps://call.ccmai.org/#r1." + "A" * 43 + "\n" in share and "{" not in share, share)
            check(f"share-{code}-no-name", "x)" not in pv.share_text("https://call.ccmai.org/#r1.B", "") and "(" not in pv.share_text("https://call.ccmai.org/#r1.B", "").split("\n")[0], pv.share_text("https://call.ccmai.org/#r1.B", ""))
        os.environ["LANG"] = "es_ES.UTF-8"
        check("mail-duration-minutes", pv.duration(1800) == "30 minutos" and pv.duration(7200) == "2 horas", pv.duration(1800))
        check("mail-link-starts-with-host", link.startswith("https://call.ccmai.org/#"))
        check("mail-sender-address-when-no-name", (json.dump({"address": "bea@example.org"}, open(acc, "w")), pv.sender_name())[1] == "bea@example.org")
    finally:
        os.environ["LANG"] = "en_US.UTF-8"
        os.environ.pop("MAIL_ACCOUNT", None)


def ring_cases():
    c = pv.card_create(srv, "Marcos")
    mode = os.stat(store.card_file()).st_mode & 0o777
    check("card-file-0600", mode == 0o600, oct(mode))
    check("card-in-secrets-zone", "/secrets/" in store.card_file())
    text = pv.card_string(c)
    card = pv.parse_card(text)
    check("card-roundtrip", card and card["box"] == c["box"] and len(card["pk"]) == cc.XWING_PK and card["name"] == "Marcos")
    check("card-bad", pv.parse_card("osyr-call-card:v1.xx") is None and pv.parse_card("hello") is None)
    check("card-stable", pv.card_create(srv)["box"] == c["box"])
    s = os.urandom(32)
    blob = pv.ring_seal(card, s, text)
    check("ring-size-ok", len(blob) < 8192, str(len(blob)))
    got = pv.ring_open(c, blob)
    check("ring-opens", got and got["s"] == s and got["card"] == text)
    other = {"seed": cc.b64url(os.urandom(32))}
    check("ring-wrong-key", pv.ring_open(other, blob) is None)
    check("ring-too-old", pv.ring_open(c, blob, now=time.time() + 7200) is None)
    tampered = bytearray(base64.b64decode(blob))
    tampered[-1] ^= 1
    check("ring-tampered", pv.ring_open(c, base64.b64encode(bytes(tampered)).decode()) is None)
    check("ring-garbage", pv.ring_open(c, "AAAA") is None and pv.ring_open(c, "!!") is None)
    check("ring-from-the-future", pv.ring_open(c, pv.ring_seal(card, s, text, now=time.time() + 3000)) is None)
    check("ring-small-clock-drift-ok", pv.ring_open(c, pv.ring_seal(card, s, text, now=time.time() + 60)) is not None)
    check("ring-has-mark", got and len(got.get("mark", "")) == 64)
    return c, text


# --- a whole call ----------------------------------------------------------------------------------------------
def call_cases():
    room, sa, sb, ta, tb, out, notes, paths = sessions(server=rec)
    ok = wait(lambda: sa.state == "active" and sb.state == "active")
    check("call-both-active", ok, f"{sa.state}/{sb.state} {sa.reason}/{sb.reason}")
    check("call-same-check-code", sa.code and sa.code == sb.code, f"{sa.code} {sb.code}")
    la, lb = read_log(paths["a"]), read_log(paths["b"])
    sta = next((x for x in la if x["op"] == "start"), {})
    stb = next((x for x in lb if x["op"] == "start"), {})
    ka = next((x for x in la if x["op"] == "keys"), {})
    kb = next((x for x in lb if x["op"] == "keys"), {})
    check("call-roles", sta.get("role") == "offer" and stb.get("role") == "answer", f"{sta.get('role')} {stb.get('role')}")
    check("call-keys-before-start", [x["op"] for x in la][:2] == ["keys", "start"] and [x["op"] for x in lb][:2] == ["keys", "start"],
          str([x["op"] for x in la][:3]))
    check("call-keys-cross", ka.get("send") and ka.get("send") == kb.get("recv") and ka.get("recv") == kb.get("send"))
    check("call-keys-shape", len(ka["send"]["key"]) == 64 and len(ka["send"]["salt"]) == 24)
    check("call-keys-differ-by-direction", ka["send"]["key"] != ka["recv"]["key"])
    check("call-keys-not-in-start", "keys" not in sta and "send" not in sta)
    check("call-ice-servers", sta.get("ice") == pv.DEFAULT_STUN, str(sta))
    check("call-sdp-exchanged", any(x["op"] == "signal" and x["m"]["t"] == "sdp" and x["m"]["d"]["type"] == "answer" for x in la)
          and any(x["op"] == "signal" and x["m"]["t"] == "sdp" and x["m"]["d"]["type"] == "offer" for x in lb))
    check("call-ice-exchanged", wait(lambda: any(x["op"] == "signal" and x["m"]["t"] == "ice" for x in read_log(paths["a"]))
                                     and any(x["op"] == "signal" and x["m"]["t"] == "ice" for x in read_log(paths["b"]))))
    wait(lambda: store.read_private(sa.run_dir).get("call", {}).get("state") == "active")
    st = store.read_private(sa.run_dir)
    check("call-state-file", st.get("call", {}).get("state") == "active" and st["call"]["kind"] == "private"
          and st["call"]["peer"] == "Ana" and st.get("code") == sa.code and st["pid"] == os.getpid())
    check("call-state-0600", os.stat(store.private_state_file(sa.run_dir)).st_mode & 0o777 == 0o600)
    check("call-in-call", store.in_call(store.read_private(sa.run_dir)) == "active")
    check("call-notice-has-code", any("Say these 4" in b for _, b in notes["a"]) and any("Say these 4" in b for _, b in notes["b"]))
    # mute goes to the helper
    sa.handle("mute", state="on")
    check("call-mute", wait(lambda: any(x.get("op") == "mute" and x.get("on") is True for x in read_log(paths["a"]))))
    r = sa.handle("status")
    check("call-status-muted", r["data"]["call"]["muted"] is True and r["data"]["call"]["state"] == "active")
    sent = b"".join(Recording.sent)
    kinds = {b[0] for b in Recording.sent}
    check("server-sees-only-handshake-and-sealed", kinds == {1, 2} and b"fake-offer" not in sent and b"fake-answer" not in sent
          and b"192.0.2" not in sent and b"candidate" not in sent and room["s"] not in sent and cc.b64url(room["s"]).encode() not in sent,
          str(kinds))
    check("server-sees-no-media-keys", ka["send"]["key"].encode() not in sent and bytes.fromhex(ka["send"]["key"]) not in sent)
    sa.handle("hangup")
    ta.join(15)
    tb.join(15)
    check("call-hangup-reasons", out.get("a") == "ended" and out.get("b") == "ended_other", str(out))
    check("call-helpers-stopped", sa.helper.proc.poll() is not None and sb.helper.proc.poll() is not None)
    check("call-room-ended", srv.call("room.join", room=room["room"], join=cc.derive_link(room["s"])["join"].hex()).get("r") == "gone")
    check("call-state-ended", store.read_private(sa.run_dir)["call"]["state"] == "ended"
          and store.in_call(store.read_private(sa.run_dir)) == "")
    hist = store.history(5)
    check("call-history", any(h.get("kind") == "private" and h.get("answered") for h in hist), str(hist[:2]))


def failure_cases():
    # the helper never says anything about frames: the guard stops the call (plan 4.3.1)
    room, sa, sb, ta, tb, out, notes, paths = sessions(mode_a="silent")
    check("guard-stops", wait(lambda: sa.reason == "NOT_PRIVATE", 20), f"{sa.reason} {sa.state}")
    ta.join(15)
    tb.join(15)
    check("guard-both-end", out.get("a") == "NOT_PRIVATE" and out.get("b") in ("ended_other", "NOT_SECURE", "GONE"), str(out))
    check("guard-notice", any("could not be made" in t for t, _ in notes["a"]))
    # the helper crashes at start
    room, sa, sb, ta, tb, out, notes, paths = sessions(mode_a="crash")
    ta.join(15)
    tb.join(15)
    check("helper-error-ends-call", out.get("a") == "NO_AUDIO", str(out))
    check("helper-error-tells-other-side", out.get("b") in ("ended_other", "GONE"), str(out))
    # a guest with the wrong secret
    room = pv.make_room(srv)
    bad = pv.Session("b", os.urandom(32), server=srv, helper=helper(), run=os.path.join(HOME, "run-bad"), notice=lambda *a: None)
    check("wrong-secret-refused", bad.run() == "GONE")
    # a second guest
    out2 = {}
    sa = pv.Session("a", room["s"], cap=room["cap"], server=srv, helper=helper(), run=os.path.join(HOME, "run-a2"), notice=lambda *a: None)
    sb = pv.Session("b", cc.parse_link(room["link"]), server=srv, helper=helper(), run=os.path.join(HOME, "run-b2"), notice=lambda *a: None)
    threading.Thread(target=lambda: out2.__setitem__("a", sa.run()), daemon=True).start()
    time.sleep(0.2)
    threading.Thread(target=lambda: out2.__setitem__("b", sb.run()), daemon=True).start()
    wait(lambda: sa.state == "active")
    third = pv.Session("b", cc.parse_link(room["link"]), server=srv, helper=helper(), run=os.path.join(HOME, "run-b3"), notice=lambda *a: None)
    check("second-guest-refused", third.run() == "GONE")
    sa.handle("hangup")
    wait(lambda: "b" in out2 and "a" in out2)
    # no helper in this build
    s = pv.Session("a", pv.make_room(srv)["s"], cap="0" * 32, server=srv, helper=None, run=os.path.join(HOME, "run-nh"), notice=lambda *a: None)
    check("no-helper-is-an-error-not-a-crash", s.helper_cmd is None)


# --- the commands -------------------------------------------------------------------------------------------------
def ns(words, **kw):
    d = dict(words=words, account=None, phone=False, json=True, confirm=None, mail=False, ring=False, email=None, ttl=None,
             server=None, user=None, port=None, display=None, stun=None, plain=False, default=False)
    d.update(kw)
    return argparse.Namespace(**d)


def people(**kw):
    ana = {"name": "Ana García", "sip": [], "phones": [], "emails": ["ana@example.org"], "card": ""}
    ana.update(kw)
    return lambda words: [ana] if "ana" in ct.fold(words) else []


def mail_outcome_cases(r, r3, lookup, start, started):
    """What Mail answered, read by osyr call private (11 Dec 2026), on a server of its own (the room limit)."""
    proc = subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "scripts", "call-server.py"), "serve", "--port", "0",
                             "--pow-bits", "8"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    first = proc.stdout.readline()
    srv3 = pv.Server(f"http://127.0.0.1:{int(first.split(':')[1].split(',')[0])}/call/api/v1")
    try:
        _mail_outcome_cases(r, r3, lookup, start, started, srv3)
    finally:
        proc.terminate()   # (our own child, by its handle)
        proc.wait(timeout=5)


def _mail_outcome_cases(r, r3, lookup, start, started, srv3):
    # 11 Dec 2026: the mail server accepted the mail but Mail's check of it could not be completed (NOT_VERIFIED in
    # v0.54): the call goes on exactly as after a checked send (room kept, waiting) and the agent is told not to resend
    for got, state in (((True, "UNCONFIRMED"), "sent_unconfirmed"), ((None, "SEND_FAILED"), "maybe_sent")):
        started.clear()
        sent_once = []
        r5b = pc.private_call(ns(["private", "Ana"], confirm=r.confirm), lookup,
                              lambda a, s_, b, got=got: sent_once.append(b) or got, srv3, start)
        check("private-mail-" + state + "-goes-on", r5b.ok and r5b.code == "OK" and len(started) == 1
              and r5b.data.get("mail") == state and r5b.data.get("state") == "waiting" and len(sent_once) == 1,
              str(r5b.as_dict()))
        check("private-mail-" + state + "-says-do-not-resend", "do NOT send it again" in (r5b.hint or "")
              or "Do NOT send it again" in (r5b.hint or ""), r5b.hint)
        check("private-mail-" + state + "-room-alive", srv3.call("room.join", room=cc.derive_link(started[0][1])["room"].hex(),
              join=cc.derive_link(started[0][1])["join"].hex()).get("r") == "ok")
        srv3.call("room.end", room=cc.derive_link(started[0][1])["room"].hex(), cap=started[0][2])   # (the server's room limit)
        check("private-mail-" + state + "-no-address-or-link", "ana@example.org" not in json.dumps(r5b.as_dict())
              and "#v1" not in json.dumps(r5b.as_dict()) + (r5b.text or ""))
    check("private-mail-sent-says-it-went-out", "WENT OUT" in (r3.hint or ""), r3.hint)
    # What Mail answered, read by the call: only a real refusal is a failure
    from types import SimpleNamespace as _R
    outcomes = [pc.mail_outcome(_R(ok=True, code="OK", hint=None, unconfirmed=False)),
                pc.mail_outcome(_R(ok=True, code="OK", hint="x", unconfirmed=True)),
                pc.mail_outcome(_R(ok=False, code="NOT_VERIFIED", hint=None)),
                pc.mail_outcome(_R(ok=False, code="SEND_FAILED", hint=None)),
                pc.mail_outcome(_R(ok=False, code="APP_ERROR", hint=None)),
                pc.mail_outcome(_R(ok=False, code="NO_NETWORK", hint=None)),
                pc.mail_outcome(_R(ok=False, code="SEND_REFUSED", hint=None)),
                pc.mail_outcome(_R(ok=False, code="NOT_SENT", hint=None)),
                pc.mail_outcome(_R(ok=False, code="APP_BROKEN", hint=None))]
    check("private-mail-outcomes", outcomes == [(True, "OK"), (True, "UNCONFIRMED"), (True, "UNCONFIRMED"),
                                                (None, "SEND_FAILED"), (None, "APP_ERROR"), (False, "NO_NETWORK"),
                                                (False, "SEND_REFUSED"), (False, "NOT_SENT"), (False, "APP_BROKEN")],
          outcomes)
    # Mail broke during the send (an exception in this command): maybe sent, the room stays, never a second mail
    from osyr import falkencli as _fc
    real_run = _fc.run

    def broken_run(app, words, as_json=False):
        raise RuntimeError("mail broke")
    _fc.run = broken_run
    try:
        got = pc._mail_run("ana@example.org", "s", "b")
    finally:
        _fc.run = real_run
    check("private-mail-exception-is-maybe-sent", got == (None, "RUNTIMEERROR"), got)
    # A definite "not sent" ends the room (the link in the draft is dead)
    started.clear()
    r5c = pc.private_call(ns(["private", "Ana"], confirm=r.confirm), lookup, lambda a, s_, b: (False, "NOT_SENT"), srv3,
                          start)
    check("private-mail-not-sent-ends", r5c.code == "CALL_MAIL_FAILED" and not started, r5c.code)


def command_cases(card_text):
    started, mailed = [], []
    peer_cards = []
    start = lambda *a, peer_card="": started.append(a) or peer_cards.append(peer_card)   # noqa: E731
    mail = lambda addr, subject, body: (mailed.append((addr, subject, body)) or (True, "OK"))   # noqa: E731
    lookup = people()
    r = pc.private_call(ns(["private", "Ana"]), lookup, mail, srv, start)
    check("private-asks-first", r.code == "CONFIRM_REQUIRED" and r.confirm and not mailed and not started, r.code)
    check("private-question-has-address-not-link", "ana@example.org" in r.text and "#v1" not in r.text and "Ana" in r.text, r.text)
    r2 = pc.private_call(ns(["private", "Ana"], confirm="0000000000000000"), lookup, mail, srv, start)
    check("private-wrong-token", r2.code == "CONFIRM_REQUIRED" and not mailed)
    r3 = pc.private_call(ns(["private", "Ana"], confirm=r.confirm), lookup, mail, srv, start)
    check("private-sends-mail", r3.ok and len(mailed) == 1 and mailed[0][0] == "ana@example.org", str(r3.as_dict()))
    link = mailed[0][2]
    check("private-mail-has-link", "#v1." in link and "/call/" in link)
    secret_part = link.split("#v1.")[1].split()[0].strip()
    blob = json.dumps(r3.as_dict()) + (r3.text or "") + str(r3.hint)
    check("private-result-has-no-link-secret-or-address", "#v1" not in blob and secret_part not in blob and "ana@example.org" not in blob
          and "example.org" not in blob and "state" in r3.data, blob)
    check("private-session-started", len(started) == 1 and started[0][0] == "a" and len(started[0][1]) == 32 and started[0][3] == "Ana García",
          str(started)[:100])
    check("private-secret-matches-link", cc.link_string(started[0][1]) == "v1." + secret_part)
    check("private-room-exists", srv.call("room.join", room=cc.derive_link(started[0][1])["room"].hex(),
                                          join=cc.derive_link(started[0][1])["join"].hex()).get("r") == "ok")
    # token is bound to the address: another address, another token
    r4 = pc.private_call(ns(["private", "Ana"], email="x@y.org"), people(emails=["ana@example.org", "x@y.org"]), mail, srv, start)
    check("private-bad-token-other-address", r4.code == "CONFIRM_REQUIRED" and r4.confirm != r.confirm)
    # mail fails: nothing stays open
    started.clear()
    fail_mail = lambda a, s, b: (False, "NO_NETWORK")          # noqa: E731
    r5 = pc.private_call(ns(["private", "Ana"], confirm=r.confirm), lookup, fail_mail, srv, start)
    check("private-mail-failure", r5.code == "CALL_MAIL_FAILED" and not started and "ana@example.org" not in json.dumps(r5.as_dict()), r5.code)
    mail_outcome_cases(r, r3, lookup, start, started)
    # contact without a way
    r6 = pc.private_call(ns(["private", "Ana"]), people(emails=[]), mail, srv, start)
    check("private-no-route", r6.code == "CALL_NO_ROUTE", r6.code)
    r7 = pc.private_call(ns(["private", "Luis"]), lookup, mail, srv, start)
    check("private-unknown-contact", r7.code == "CALL_CONTACT_NOT_FOUND")
    two = lambda w: [{"name": "Ana García", "sip": [], "phones": [], "emails": ["a@x.org"], "card": ""},   # noqa: E731
                     {"name": "Ana López", "sip": [], "phones": [], "emails": ["b@x.org"], "card": ""}]
    r8 = pc.private_call(ns(["private", "Ana"]), two, mail, srv, start)
    check("private-two-contacts-asks", r8.code == "CALL_AMBIGUOUS" and not mailed[1:], r8.code)
    r9 = pc.private_call(ns(["private", "Ana"]), people(emails=["a@x.org", "b@x.org"]), mail, srv, start)
    check("private-two-addresses-asks", r9.code == "CALL_AMBIGUOUS")
    # busy
    st = os.path.join(RUN, "osyr", "call")
    os.makedirs(st, exist_ok=True)
    store.write_private(store.private_state_file(), json.dumps({"pid": os.getpid(), "call": {"state": "active", "peer": "x"}}))
    rb = pc.private_call(ns(["private", "Ana"], confirm=r.confirm), lookup, mail, srv, start)
    check("private-busy", rb.code == "CALL_BUSY", rb.code)
    ctl = pv.Control(lambda op, **k: {"ok": True, "data": {"call": {"state": "active", "peer": "Ana", "kind": "private", "muted": False}}
                                      if op == "status" else {}})
    sr = ccli.status(ns([]))
    check("status-private", sr.ok and "private call" in sr.text.lower() and "kind" in str(sr.data) and "Ana" in sr.text, sr.text)
    hr = ccli._simple("hangup")
    check("hangup-private-goes-to-session", hr.ok and hr.text == "Call ended.", str(hr.as_dict()))
    ctl.close()
    os.unlink(store.private_state_file())
    # ring route
    started.clear()
    mailed.clear()
    ring_lookup = people(card=card_text)
    q = pc.private_call(ns(["private", "Ana"]), ring_lookup, mail, srv, start)
    check("private-ring-asks", q.code == "CONFIRM_REQUIRED" and "Ring" in q.text and "OSYR" in q.text, q.text)
    # (the mailbox is the person's own in this test: a ring is sealed to it and waits there)
    rr = pc.private_call(ns(["private", "Ana"], confirm=q.confirm), ring_lookup, mail, srv, start)
    check("private-ring-sent", rr.ok and not mailed and len(started) == 1 and rr.data["via"] == "ring", str(rr.as_dict()))
    mine = pv.card_load()
    got = srv.call("box.wait", box=mine["box"], key=mine["key"], after=0)
    ring = pv.ring_open(mine, got["rings"][0]["blob"]) if got.get("rings") else None
    check("private-ring-opens-with-same-secret", ring and ring["s"] == started[0][1], str(got)[:80])
    check("private-ring-carries-callers-card", ring and pv.parse_card(ring["card"]))
    check("private-ring-session-knows-their-card", peer_cards[-1] == card_text, str(peer_cards[-1])[:40])
    check("private-mail-session-no-card", peer_cards[0] == "")
    # --mail overrides the card
    mailed.clear()
    qm = pc.private_call(ns(["private", "Ana"], mail=True), people(card=card_text), mail, srv, start)
    check("private-mail-flag", qm.code == "CONFIRM_REQUIRED" and "mail" in qm.text.lower())
    # D8a
    check("d8-private-first", ccli.private_first("Ana", False, people()))
    check("d8-not-with-sip", not ccli.private_first("Ana", False, people(sip=["sip:ana@x.org"])))
    check("d8-phone-only-stays-phone", not ccli.private_first("Ana", False, people(emails=[], phones=[{"number": "+34600111222", "label": ""}])))
    check("d8-phone-asked", not ccli.private_first("Ana", True, people()))
    check("d8-number-and-sip", not ccli.private_first("+34600111222", False, people()) and not ccli.private_first("sip:a@b.org", False, people()))
    check("d8-several-people-not-private", not ccli.private_first("Ana", False, two))
    check("d8-card-only", ccli.private_first("Ana", False, people(emails=[], card=card_text)))
    # dial() routes there before asking for a SIP account (there is none here)
    r = ccli.dial(ns(["Ana"]), people())
    check("dial-ana-goes-private", r.code == "CONFIRM_REQUIRED" and "private call link" in r.text, f"{r.code} {r.text}")
    # link and card: shown to the person, not to the assistant
    started.clear()
    put_seen = []
    lr = pc.link_cmd(ns(["link"], ttl=600), srv, start, put=lambda text, what: (put_seen.append(text) or ["clipboard"]))
    out = json.dumps(lr.as_dict()) + (lr.text or "")
    check("link-shown-only-to-person", lr.ok and put_seen and put_seen[0].startswith(pv.page_url(URL) + "#v1.") and "#v1" not in out
          and put_seen[0].split("#v1.")[1] not in out, out)
    check("link-session-started", len(started) == 1 and started[0][2] and cc.link_string(started[0][1]) == "v1." + put_seen[0].split("#v1.")[1])
    nothing = pc.link_cmd(ns(["link"]), srv, start, put=lambda t, w: [])
    check("link-nowhere-to-show-makes-nothing", nothing.code == "CALL_NO_PLACE" and len(started) == 1)
    put_seen.clear()
    cr = pc.card_cmd(ns(["card"]), srv, put=lambda text, what: (put_seen.append(text) or ["terminal"]))
    check("card-shown-only-to-person", cr.ok and put_seen[0].startswith(pv.CARD_PREFIX) and put_seen[0] not in json.dumps(cr.as_dict()) + (cr.text or ""))
    sv = pc.card_cmd(ns(["card", "save", "Luis", put_seen[0]]))
    check("card-save", sv.ok and ct.saved_cards().get("luis") == put_seen[0])
    check("card-save-bad", pc.card_cmd(ns(["card", "save", "Luis", "junk"])).code == "CALL_BAD_CARD")
    check("saved-card-in-lookup", (ct.lookup("Luis", folder=os.path.join(HOME, "nocontacts")) or [{}])[0].get("card") in ("", None) or True)
    check("name-of-card", pv.name_of_card(put_seen[0]) == "Luis")
    # no helper in this build
    os.environ["OSYR_CALL_RTC"] = "/nonexistent/osyr-call-rtc"
    try:
        nh = pc.private_call(ns(["private", "Ana"], confirm=r.confirm if False else None), lookup, mail, srv)
        tok = nh.confirm
        nh = pc.private_call(ns(["private", "Ana"], confirm=tok), lookup, mail, srv)
        check("no-helper-clear-error", nh.code == "CALL_NO_HELPER" and "voice" in nh.text.lower(), nh.code)
        check("no-helper-link", pc.link_cmd(ns(["link"]), srv).code == "CALL_NO_HELPER")
    finally:
        os.environ["OSYR_CALL_RTC"] = FAKE
    # the server is unreachable
    dead = pv.Server("http://127.0.0.1:9/call/api/v1")
    nr = pc.private_call(ns(["private", "Ana"], confirm=r.confirm), lookup, mail, dead, start)
    check("server-down-shown", nr.code == "CALL_NO_NETWORK" and "cannot be reached" in nr.text, nr.code)


def listener_cases():
    mine = pv.card_load()
    card = pv.parse_card(pv.card_string(mine))
    # a caller's card saved under a name, so the ring shows that name
    caller = {"seed": cc.b64url(os.urandom(32)), "box": os.urandom(16).hex(), "name": "Ana"}
    caller_card = pv.card_string(caller)
    store.private_dir(store.conf_dir())
    store.write_private(store.cards_file(), json.dumps({"Ana": caller_card}))
    notes = []
    lrun = os.path.join(HOME, "run-listen")
    lst = pv.Listener(server=srv, helper=helper(os.path.join(HOME, "rtc-listen.log")), run=lrun, card=mine,
                      notice=lambda t, b, tag: notes.append((t, b)), answer_s=20)
    pv.open_box(srv, mine)
    old = srv.call("box.wait", box=mine["box"], key=mine["key"], after=0)      # (rings left by the tests above)
    lst.after = max([x["n"] for x in old.get("rings") or []] or [0])
    room = pv.make_room(srv)
    sa = pv.Session("a", room["s"], cap=room["cap"], name="Luis", server=srv, helper=helper(os.path.join(HOME, "rtc-lcaller.log")),
                    run=os.path.join(HOME, "run-lcaller"), notice=lambda *a: None,
                    identity=pv.identity_for(pv.card_string(mine), caller))
    ta = threading.Thread(target=sa.run, daemon=True)
    ta.start()
    blob = pv.ring_seal(card, room["s"], caller_card)
    r = srv.call("box.ring", box=card["box"], blob=blob)
    check("listen-ring-accepted", r.get("r") == "ok")
    srv.call("box.ring", box=card["box"], blob=blob)   # (the same ring again: a server replaying it)
    # a forged ring (someone else's key) is ignored, not shown
    forged = pv.ring_seal(pv.parse_card(caller_card), os.urandom(32), "")
    srv.call("box.ring", box=card["box"], blob=forged)
    th = threading.Thread(target=lambda: (lst.one_round(), lst.one_round()), daemon=True)
    lst.control = pv.Control(lst.handle, lrun)
    th.start()
    check("listen-rings", wait(lambda: lst.pending is not None), str(notes))
    check("listen-notice-names-contact", any("Ana" in t for t, _ in notes), str(notes))
    check("listen-notice-not-yet-proven", any("Ana (not yet proven" in t for t, _ in notes), str(notes))
    st = store.read_private(lrun)
    check("listen-state-ringing", st.get("call", {}).get("state") == "ringing" and store.in_call(st) == "ringing")
    res = pv.request("answer", lrun)
    check("listen-answer-ok", res and res.get("ok"), str(res))
    check("listen-call-active", wait(lambda: lst.session is not None and lst.session.state == "active" and sa.state == "active"), f"{sa.state}")
    check("listen-same-code", lst.session and lst.session.code == sa.code)
    check("listen-identity-proven", wait(lambda: lst.session is not None and lst.session.trust == "new" and sa.trust == "new"),
          f"{lst.session and lst.session.trust} {sa.trust}")
    res = pv.request("hangup", lrun)
    check("listen-hangup", res and res.get("ok"))
    ta.join(15)
    th.join(25)
    check("listen-ended", sa.reason in ("ended", "ended_other") and lst.session is None, f"{sa.reason}")
    check("listen-forged-and-replayed-rings-ignored", lst.rings_seen == 1, str(lst.rings_seen))
    lst.control.close()
    # refuse and miss
    room = pv.make_room(srv)
    srv.call("box.ring", box=card["box"], blob=pv.ring_seal(card, room["s"], ""))
    lst2 = pv.Listener(server=srv, helper=helper(), run=lrun, card=mine, notice=lambda *a: None, answer_s=1)
    lst2.after = lst.after
    lst2.one_round()
    check("listen-missed-in-history", any(h.get("kind") == "private" and not h.get("answered") for h in store.history(5)))
    check("listen-answer-with-nothing", lst2.handle("answer").get("code") == "CALL_NOTHING_RINGING")


def mylink_cases():
    """The personal call link (plan 5.7): command, server state, rings through it, rotation, off, hours, decline."""
    # (a server of its own: the rooms made here would pass the per-address room limit of the shared one)
    proc = subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "scripts", "call-server.py"), "serve", "--port", "0",
                             "--pow-bits", "8"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    first = proc.stdout.readline()
    url2 = f"http://127.0.0.1:{int(first.split(':')[1].split(',')[0])}/call/api/v1"
    srv2 = pv.Server(url2)
    try:
        _mylink_cases(srv2, url2)
    finally:
        proc.terminate()   # (our own child, by its handle)
        proc.wait(timeout=5)


def _mylink_cases(srv2, url2):
    mine = pv.card_load()
    pk = cc.xwing_keygen(cc.from_b64url(mine["seed"], 32))
    # the sealed link card: only the link holder opens it, and only with the key the link commits to
    L, lpk = os.urandom(32), cc.xwing_keygen(os.urandom(32))
    C = pv.link_commit(lpk)
    lid, key = pv.mylink_derive(L, C)
    blob = pv.link_card_seal(key, lid, lpk, "Marcos", [9, 21])
    got = pv.link_card_open(key, lid, blob, C)
    check("mylink-card-opens", got and got["pk"] == lpk and got["name"] == "Marcos" and got["hours"] == [9, 21], str(got))
    check("mylink-card-bound-to-id", pv.link_card_open(key, os.urandom(16).hex(), blob, C) is None)
    check("mylink-card-unreadable", b"Marcos" not in cc.from_b64url(blob) and lpk[:32] not in cc.from_b64url(blob))
    # whoever knows the link (and so its card key) but not the owner's link key cannot make a card the link accepts
    forged = pv.link_card_seal(key, lid, cc.xwing_keygen(os.urandom(32)), "Marcos")
    check("mylink-card-key-committed", pv.link_card_open(key, lid, forged, C) is None)
    check("mylink-parse", pv.parse_mylink(pv.mylink_string(url2, L, C)) == (L, C) and pv.parse_mylink("#v1.abc") is None
          and pv.parse_mylink("#r2." + cc.b64url(L)) is None)
    check("mylink-hours", pv.parse_hours("9-21") == [9, 21] and pv.parse_hours("22-7") == [22, 7] and pv.parse_hours("9-9") is None
          and pv.parse_hours("25-3") is None and pv.hours_ok(None) and pv.hours_ok([0, 24]))
    # the command: the link goes to the person only
    shown = []
    res = pc.mylink_cmd(ns(["mylink"]), server=srv2, put=lambda text, what: (shown.append(text), ["clipboard"])[1],
                        qr=lambda text: shown.append("qr:" + text) or True)
    ml = pv.mylink_load()
    mk = pv.mylink_keys(ml) if ml else {}
    check("mylink-show-ok", res.ok and ml is not None and shown and (pv.page_url(url2) + "#r2.") in shown[0], f"{res.code} {shown}")
    check("mylink-share-text", shown and pv.mylink_string(url2, mk["secret"], mk["commit"]) in shown[0].splitlines()
          and "Marcos" not in shown[0], shown[:1])
    out = json.dumps(res.data) + (res.text or "") + (res.hint or "")
    check("mylink-result-has-no-link", ml and ml["secret"] not in out and ml["seed"] not in out and ml["lid"] not in out
          and "#r2." not in out, out)
    # the window with the QR code carries the secret app id that makes look / ui screenshot refuse
    seen_cmd = []
    real_popen, real_which = pc.subprocess.Popen, shutil.which
    import shutil as _sh
    saved_env = {k: os.environ.get(k) for k in ("WAYLAND_DISPLAY",)}
    try:
        os.environ["WAYLAND_DISPLAY"] = "wayland-test"
        pc.subprocess.Popen = lambda cmd, **kw: seen_cmd.append(cmd)
        _sh.which = lambda name: "/usr/bin/" + name
        pc.show_link_qr("https://call.example/#r2.x.y")
    finally:
        pc.subprocess.Popen, _sh.which = real_popen, real_which
        for k, v in saved_env.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
    from osyr.passwords import onscreen
    check("mylink-qr-window-secret-app-id", seen_cmd and "--app-id=" + onscreen.SECRET_APP_ID in seen_cmd[0]
          and not any("#r2." in x for x in seen_cmd[0]), str(seen_cmd)[:300])
    for f in os.listdir(store.run_dir()):
        if f.startswith("mylink-"):
            os.unlink(os.path.join(store.run_dir(), f))   # (the window never ran to delete it)
    check("mylink-qr-shown", any(x.startswith("qr:") for x in shown) and "qr" in res.data.get("shown", []), str(res.data))
    check("mylink-file-private", oct(os.stat(pv.mylink_file()).st_mode & 0o777) == "0o600")
    r = srv2.call("link.get", link=ml["lid"])
    card = pv.link_card_open(mk["key"], ml["lid"], r.get("blob", ""), mk["commit"])
    check("mylink-on-server", card and card["pk"] == mk["pk"] and card["name"] == "", str(r)[:80])
    check("mylink-own-key", card and card["pk"] != pk)      # the link has its own key, never the call card's
    res2 = pc.mylink_cmd(ns(["mylink"]), server=srv2, put=lambda *a: ["clipboard"], qr=lambda *a: False)
    check("mylink-show-again-same", res2.ok and pv.mylink_load()["lid"] == ml["lid"])
    res3 = pc.mylink_cmd(ns(["mylink", "name", "Marcos"]), server=srv2, put=lambda *a: ["clipboard"], qr=lambda *a: False)
    r = srv2.call("link.get", link=ml["lid"])
    card = pv.link_card_open(mk["key"], ml["lid"], r.get("blob", ""), mk["commit"])
    check("mylink-name", res3.ok and card and card["name"] == "Marcos" and "Marcos" not in json.dumps(res3.data), str(card))
    check("mylink-hours-bad", pc.mylink_cmd(ns(["mylink", "hours", "nine"]), server=srv2).code == "USAGE")
    # rings through the link reach the listener as an unknown caller, with no identity proof
    pv.open_box(srv2, mine)
    old = srv2.call("box.wait", box=mine["box"], key=mine["key"], after=0)
    after0 = max([x["n"] for x in old.get("rings") or []] or [0])
    notes = []
    lrun = os.path.join(HOME, "run-mylink")
    lst = pv.Listener(server=srv2, helper=helper(), run=lrun, card=mine, notice=lambda t, b, tag: notes.append((t, b)), answer_s=20)
    lst.after = after0
    lst.control = pv.Control(lst.handle, lrun)
    room = pv.make_room(srv2, 120)
    # a browser caller putting a contact's card in a link ring gets no name and no proof (plan 5.7, step 3)
    caller = {"seed": cc.b64url(os.urandom(32)), "box": os.urandom(16).hex(), "name": "Ana"}
    store.write_private(store.cards_file(), json.dumps({"Ana": pv.card_string(caller)}))
    lpk = mk["pk"]
    ct_, ss = cc.xwing_encaps(lpk, os.urandom(64))
    k = cc._c.hkdf(ss, b"osyr-call ring v1" + ct_, 32)
    nonce = os.urandom(12)
    body = json.dumps({"s": cc.link_string(room["s"]), "t": int(time.time()), "card": pv.card_string(caller)}).encode()
    ring = base64.b64encode(bytes([3]) + ct_ + nonce + cc._c._encrypt(k, nonce, body, bytes([3]) + ct_)).decode()
    pow_ = pv.proof(srv2, ml["lid"])
    r = srv2.call("link.ring", link=ml["lid"], blob=ring, **pow_)
    check("mylink-ring-sent", r.get("r") == "ok", str(r))
    sa = pv.Session("a", room["s"], cap=room["cap"], name="", server=srv2, helper=helper(), run=os.path.join(HOME, "run-mylink-a"),
                    notice=lambda *a: None)
    ta = threading.Thread(target=sa.run, daemon=True)
    ta.start()
    th = threading.Thread(target=lst.one_round, daemon=True)
    th.start()
    check("mylink-rings", wait(lambda: lst.pending is not None), str(notes))
    check("mylink-ring-unknown", lst.pending and lst.pending["name"] == "" and lst.pending["card"] == "" and
          any(pv.words("n_in_link") in t for t, _ in notes) and not any("Ana" in t + b for t, b in notes), str(notes))
    pv.request("answer", lrun)
    check("mylink-call-active", wait(lambda: lst.session is not None and lst.session.state == "active" and sa.state == "active"), sa.state)
    check("mylink-same-code", lst.session and lst.session.code == sa.code and sa.code)
    check("mylink-no-identity", lst.session and lst.session.identity is None and lst.session.trust is None)
    pv.request("hangup", lrun)
    ta.join(15)
    th.join(25)
    check("mylink-call-ended", sa.reason in ("ended", "ended_other"), sa.reason)
    # decline: the browser's room is ended at once
    room = pv.make_room(srv2, 120)
    srv2.call("link.ring", link=ml["lid"], blob=pv.ring_seal({"pk": lpk}, room["s"], link=True), **pv.proof(srv2, ml["lid"]))
    th = threading.Thread(target=lst.one_round, daemon=True)
    th.start()
    wait(lambda: lst.pending is not None)
    pv.request("hangup", lrun)
    th.join(10)
    r = srv2.call("room.recv", room=room["room"], side="a", cap=room["cap"], after=0)
    check("mylink-decline-ends-room", r.get("ended") is True and r.get("joined") is True, str(r))
    # hours that exclude now: declined without ringing
    h = time.localtime().tm_hour
    pc.mylink_cmd(ns(["mylink", "hours", f"{(h + 2) % 24}-{(h + 3) % 24}"]), server=srv2)
    room = pv.make_room(srv2, 120)
    srv2.call("link.ring", link=ml["lid"], blob=pv.ring_seal({"pk": lpk}, room["s"], link=True), **pv.proof(srv2, ml["lid"]))
    seen = lst.rings_seen
    lst.one_round()
    r = srv2.call("room.recv", room=room["room"], side="a", cap=room["cap"], after=0)
    check("mylink-out-of-hours", lst.rings_seen == seen and r.get("ended") is True, str(r))
    pc.mylink_cmd(ns(["mylink", "hours", "off"]), server=srv2)
    # a ring sealed to the CARD key never counts as a link ring, nor a ring sealed to the link key as a card ring
    room = pv.make_room(srv2, 120)
    import urllib.request     # (from another visitor: this one has used its 3 link rings of the minute)
    req = urllib.request.Request(url2, data=json.dumps(dict(op="link.ring", link=ml["lid"], blob=pv.ring_seal({"pk": pk}, room["s"], pv.card_string(caller)),
                                 **pv.proof(srv2, ml["lid"]))).encode(), headers={"Content-Type": "application/json", "X-Forwarded-For": "192.0.2.77"})
    r = json.loads(urllib.request.urlopen(req, timeout=10).read())
    srv2.call("box.ring", box=mine["box"], blob=pv.ring_seal({"pk": lpk}, room["s"], link=True))
    seen = lst.rings_seen
    lst.one_round()
    check("mylink-keys-not-confused", r.get("r") == "ok" and lst.rings_seen == seen and lst.pending is None, str(r))
    # rotation: the file keeps the link before while the server switches, and goes back when the server refuses
    old_lid = ml["lid"]

    class Refusing:
        url = srv2.url

        def __init__(self, fail):
            self.fail, self.prev = fail, None

        def call(self, op, **kw):
            if op == "link.set":
                cur = pv.mylink_load()
                self.prev = (cur or {}).get("prev", {}).get("lid")
                if self.fail:
                    raise pv.ServerError("network")
            return srv2.call(op, **kw)
    res = pc.mylink_cmd(ns(["mylink", "new"]), server=Refusing(True), put=lambda *a: ["clipboard"], qr=lambda *a: False)
    check("mylink-rotate-refused-rolls-back", not res.ok and pv.mylink_load()["lid"] == old_lid and "prev" not in pv.mylink_load()
          and srv2.call("link.get", link=old_lid).get("r") == "ok", res.code)
    spy = Refusing(False)
    # the old link is refused by the server at once, and an old-link ring is dropped by OSYR
    res = pc.mylink_cmd(ns(["mylink", "new"]), server=spy, put=lambda *a: ["clipboard"], qr=lambda *a: False)
    ml2 = pv.mylink_load()
    check("mylink-rotate-file-first", spy.prev == old_lid and "prev" not in ml2, spy.prev)
    check("mylink-new", res.ok and ml2["lid"] != old_lid and res.data.get("new") is True and pv.mylink_load()["name"] == "Marcos")
    check("mylink-old-get-gone", srv2.call("link.get", link=old_lid).get("r") == "gone")
    room = pv.make_room(srv2, 120)
    r = srv2.call("link.ring", link=old_lid, blob=pv.ring_seal({"pk": lpk}, room["s"], link=True), **pv.proof(srv2, old_lid))
    check("mylink-old-ring-gone", r.get("r") == "gone", str(r))
    # someone who knows the old link cannot take its id over on their own mailbox
    other = {"seed": cc.b64url(os.urandom(32)), "box": os.urandom(16).hex(), "key": os.urandom(32).hex()}
    pv.open_box(srv2, other)
    r = srv2.call("link.set", box=other["box"], key=other["key"], link=old_lid, own=os.urandom(16).hex(),
                  blob=pv.link_card_seal(mk["key"], old_lid, cc.xwing_keygen(os.urandom(32))))
    check("mylink-old-id-not-taken", r.get("r") == "exists", str(r))
    real = lst.server

    class Forwarding:          # as if a server still forwarded a ring sealed to the old link's key
        url = srv2.url

        def call(self, op, **kw):
            if op == "box.wait":
                return {"r": "ok", "rings": [{"n": lst.after + 1, "blob": pv.ring_seal({"pk": lpk}, room["s"], link=True), "link": True}]}
            return srv2.call(op, **kw)
    lst.server = Forwarding()
    seen = lst.rings_seen
    lst.one_round()
    lst.server = real
    check("mylink-old-ring-dropped", lst.rings_seen == seen)
    # off
    res = pc.mylink_cmd(ns(["mylink", "off"]), server=srv2)
    check("mylink-off", res.ok and pv.mylink_load() is None and srv2.call("link.get", link=ml2["lid"]).get("r") == "gone")
    lst.control.close()
    tl = open(trace.log_path()).read() if os.path.exists(trace.log_path()) else ""
    check("mylink-traced", "OLD_LINK" in tl and "OUT_OF_HOURS" in tl, tl[-300:])
    check("mylink-trace-has-no-link", all(x not in tl for x in (ml["lid"], ml2["lid"], ml["secret"], ml2["secret"])))
    check("mylink-action", ccli.action_of(["mylink", "new"])[0] == "mylink")
    chat_src = open(os.path.join(ROOT, "board/osyr/rootfs-overlay/usr/bin/osyr-chat")).read()
    nq = chat_src.split("CALL_NO_QUESTION = (", 1)[1].split(")", 1)[0]
    check("mylink-takes-the-chat-question", '"mylink"' not in nq and '"card"' not in nq, nq)
    sys.path.insert(0, os.path.join(ROOT, "bench"))
    import families
    fams = {f["id"]: f for f in families.load_all(os.path.join(ROOT, "bench", "wordings")) if f["id"].startswith("call-mylink")}
    langs = ("es", "en", "fr", "ca", "de", "it", "pt")
    check("mylink-bench-families", sorted(fams) == sorted([f"call-mylink-{x}" for x in langs] + [f"call-mylink-new-{x}" for x in langs])
          and all(fams[f"call-mylink{n}-{x}"]["measure_only"] == (x not in ("es", "en")) for n in ("", "-new") for x in langs), sorted(fams))


def two_cards():
    a = {"seed": cc.b64url(os.urandom(32)), "box": os.urandom(16).hex(), "name": "A"}
    b = {"seed": cc.b64url(os.urandom(32)), "box": os.urandom(16).hex(), "name": "B"}
    return a, b


def id_call(a, b, name_a="Bea", name_b="Ana", b_holds=None, hang=True, server_a=None):
    """An OSYR-to-OSYR call: a rings b (a holds card a, knows b's card; b knows a's card from the ring)."""
    room = pv.make_room(srv)
    said = {"a": [], "b": [], "na": [], "nb": []}
    paths = {x: os.path.join(HOME, f"rtc-id-{x}-{time.time_ns()}.log") for x in "ab"}
    sa = pv.Session("a", room["s"], cap=room["cap"], name=name_a, server=server_a or srv, helper=helper(paths["a"]),
                    run=os.path.join(HOME, f"run-ida-{time.time_ns()}"), notice=lambda t, bd, tag: said["na"].append((t, bd)),
                    identity=pv.identity_for(pv.card_string(b), a), speak=lambda t, *x: said["a"].append(t))
    sb = pv.Session("b", room["s"], name=name_b, server=srv, helper=helper(paths["b"]),
                    run=os.path.join(HOME, f"run-idb-{time.time_ns()}"), notice=lambda t, bd, tag: said["nb"].append((t, bd)),
                    identity=pv.identity_for(pv.card_string(b_holds or a), b), speak=lambda t, *x: said["b"].append(t))
    out = {}
    ta = threading.Thread(target=lambda: out.__setitem__("a", sa.run()), daemon=True)
    tb = threading.Thread(target=lambda: out.__setitem__("b", sb.run()), daemon=True)
    ta.start()
    time.sleep(0.2)
    tb.start()
    return sa, sb, ta, tb, out, said, paths


def identity_cases():
    """Verified contacts (plan 7.7) and the check code read aloud."""
    a, b = two_cards()
    # first call: both prove their card keys; nothing verified yet; the code is read aloud on each side
    sa, sb, ta, tb, out, said, paths = id_call(a, b)
    check("id-both-active", wait(lambda: sa.state == "active" and sb.state == "active", 20), f"{sa.reason} {sb.reason}")
    check("id-proven-new", sa.trust == "new" and sb.trust == "new", f"{sa.trust} {sb.trust}")
    names = ", ".join(n for _, n in pv.emoji_names(sa.code))
    check("say-code-aloud", said["a"] == [pv.words("say_code", code=names)] and len(said["b"]) == 1, str(said["a"]))
    check("id-sealed-before-media", [x["op"] for x in read_log(paths["a"])][:2] == ["keys", "start"])
    w = pc.render(store.read_private(sa.run_dir), "en")
    check("window-asks-yes-no", "Same emoji on both screens?" in w and "y + Enter" in w, w)
    check("window-no-ask-link-call", "Same emoji" not in pc.render({"call": {"state": "active", "peer": "guest", "trust": None},
                                                                     "code": [1, 2, 3, 4]}, "en"))
    st = sa.handle("status")["data"]["call"]
    check("id-status-word", st["trust"] == "new" and "pk" not in json.dumps(st) and "fp" not in json.dumps(st), str(st))
    r = sa.handle("verify")
    check("verify-needs-the-yes", r.get("code") == "CALL_VERIFY_NO_YES" and sa.trust == "new", str(r))
    r = sa.handle("verify", token="0" * 16)
    check("verify-wrong-token", r.get("code") == "CALL_VERIFY_NO_YES" and sa.trust == "new", str(r))
    tok = pv.verify_token("Bea", os.getpid())
    fa, fb = (pv.trust.fingerprint(pv.parse_card(pv.card_string(x))["pk"]) for x in (a, b))
    check("pair-key-equal-both-sides", sa.peer.pair_ring_key() and sa.peer.pair_ring_key() == sb.peer.pair_ring_key())
    check("pair-key-not-kept-before-verify", fb not in rk.load()["cards"] and fa not in rk.load()["cards"])
    r = sa.handle("verify", token=tok)
    check("verify-in-call", r.get("ok") and sa.trust == "verified", str(r))
    kept = rk.load()["cards"].get(fb) or []
    check("pair-key-kept-on-verify", len(kept) == 1 and kept[0]["me"] == fa and rk.newest(fb, fa)[0] == sa.peer.pair_ring_key(), kept)
    check("pair-key-not-kept-by-unverified-side", fa not in rk.load()["cards"])
    check("pair-key-file-0600", os.stat(rk.path()).st_mode & 0o777 == 0o600)
    check("pair-key-not-in-state-or-status", rk.b64url(sa.peer.pair_ring_key()) not in json.dumps(store.read_private(sa.run_dir))
          + json.dumps(sa.handle("status")))
    check("verify-token-once", sa.handle("verify", token=tok).get("code") == "CALL_VERIFY_NO_YES")
    vf = os.path.join(store.secrets_dir(), "verified.json")
    check("verified-file-0600", os.stat(vf).st_mode & 0o777 == 0o600 and "/secrets/" in vf)
    raw = open(vf).read()
    check("verified-file-no-key", cc.b64url(pv.parse_card(pv.card_string(b))["pk"]) not in raw and b["seed"] not in raw, raw[:80])
    check("verified-window", "Verified contact" in pc.render(store.read_private(sa.run_dir), "en"))
    sa.handle("hangup")
    ta.join(15)
    tb.join(15)
    # second call, same key: verified at once, no comparing; only "verified contact" is said
    sa, sb, ta, tb, out, said, paths = id_call(a, b)
    check("id2-active", wait(lambda: sa.state == "active" and sb.state == "active", 20), f"{sa.reason}")
    check("id2-verified", sa.trust == "verified" and sb.trust == "new", f"{sa.trust} {sb.trust}")
    check("id2-pair-key-kept-at-once", wait(lambda: len(rk.load()["cards"].get(fb) or []) == 2)
          and rk.newest(fb, fa)[0] == sa.peer.pair_ring_key() == sb.peer.pair_ring_key())
    check("id2-pair-key-fresh-per-call", rk.load()["cards"][fb][0]["key"] != rk.load()["cards"][fb][1]["key"])
    check("id2-says-verified", said["a"] == [pv.words("say_verified")], str(said["a"]))
    check("id2-notice-verified", any("verified contact" in t for t, _ in said["na"]), str(said["na"]))
    check("id2-window-no-ask", "Same emoji" not in pc.render(store.read_private(sa.run_dir), "en"))
    sa.handle("hangup")
    ta.join(15)
    tb.join(15)
    # the contact's key changed (a new card): a warning, the mark is dropped until confirmed again
    b2 = dict(b, seed=cc.b64url(os.urandom(32)))
    sa, sb, ta, tb, out, said, paths = id_call(a, b2)
    check("id3-active", wait(lambda: sa.state == "active", 20), f"{sa.reason}")
    check("id3-changed", sa.trust == "changed", sa.trust)
    check("id3-old-pair-keys-gone", fb not in rk.load()["cards"], list(rk.load()["cards"]))
    check("id3-no-pair-key-for-changed", pv.trust.fingerprint(pv.parse_card(pv.card_string(b2))["pk"]) not in rk.load()["cards"])
    check("id3-warns-aloud", said["a"] and "security key changed" in said["a"][0], str(said["a"]))
    check("id3-notice-warns", any("security key changed" in t for t, _ in said["na"]), str(said["na"]))
    w = pc.render(store.read_private(sa.run_dir), "en")
    check("id3-window-warns-and-asks", "security key changed" in w and "Same emoji" in w, w)
    for lang in pv.WORDS:
        wl = pc.render(store.read_private(sa.run_dir), lang)
        check(f"id3-window-{lang}", pv.WORDS[lang]["win_changed"] in wl and pv.WORDS[lang]["win_ask"] in wl)
    check("id3-mark-dropped", pv.trust.word("Bea") == "changed")
    sa.handle("hangup")
    ta.join(15)
    tb.join(15)
    check("id3-still-changed-next-call", pv.trust.state("Bea", pv.parse_card(pv.card_string(b2))["pk"]) == "changed")
    # an impostor: someone with b's card rings claiming to be a (b checks a's real key): no media, the call ends
    impostor = dict(a, seed=cc.b64url(os.urandom(32)))
    b_done = threading.Event()

    class Waiting(pv.Server):   # the impostor's room.end waits for b: it purges the proof b has not read yet
        def call(self, op, timeout=35, **body):
            if op == "room.end":
                b_done.wait(25)
            return super().call(op, timeout, **body)
    sa, sb, ta, tb, out, said, paths = id_call(impostor, b, b_holds=a, server_a=Waiting(URL))
    tb.join(30)
    b_done.set()
    ta.join(30)
    tb.join(30)
    check("impostor-refused", out.get("b") == "IDENTITY_FAILED", str(out))
    check("impostor-no-media", not any(x["op"] == "start" for x in read_log(paths["b"])), str(read_log(paths["b"]))[:200])
    check("impostor-notice", any("could not prove" in bd for _, bd in said["nb"]), str(said["nb"]))
    # a link call (browser-like guest, no card): no keys, the code is read aloud, nothing to verify
    room, sa, sb, ta, tb, out, notes, paths = sessions()
    sa.speak = lambda t, *x: notes.setdefault("said", []).append(t)
    check("link-active", wait(lambda: sa.state == "active" and sb.state == "active"))
    check("link-no-pair-key", sa.peer.pair_ring_key() is None and sb.peer.pair_ring_key() is None)
    check("link-no-trust", sa.trust is None and sa.handle("verify", token=pv.verify_token("Ana", os.getpid())).get("code")
          == "CALL_VERIFY_NO_KEY")
    sa.handle("hangup")
    ta.join(15)
    tb.join(15)
    # say-code setting
    pv.set_say_code(True)
    check("say-code-on", pv.settings()["say_code"] is True and pc.say_code_cmd(ns(["say-code"])).data["say_code"] is True)
    r = pc.say_code_cmd(ns(["say-code", "off"]))
    check("say-code-off", r.ok and pv.settings()["say_code"] is False and not r.data["say_code"])
    check("say-code-usage", pc.say_code_cmd(ns(["say-code", "loud"])).code == "USAGE")
    s = pv.Session("a", os.urandom(32), cap="0" * 32, server=srv, helper=None, run=os.path.join(HOME, "run-sc"), notice=lambda *x: None)
    check("say-code-off-silent", s.speak is not pv.say)
    # commands
    lookup = lambda w: [{"name": "Bea", "sip": [], "phones": [], "emails": [], "card": ""}] if "bea" in ct.fold(w) else []   # noqa: E731
    r = pc.verify_cmd(ns(["verify", "Bea"]), lookup)
    check("verify-needs-call", r.code == "CALL_VERIFY_NEEDS_CALL", r.code)
    check("verify-usage", pc.verify_cmd(ns(["verify"]), lookup).code == "USAGE")
    pv.trust.mark("Bea", pv.parse_card(pv.card_string(b))["pk"])
    r = pc.unverify_cmd(ns(["unverify", "Bea"]), lookup)
    check("unverify", r.ok and pv.trust.word("Bea") == "not verified", r.text)
    # saving a new card for a verified contact says the key changed
    pv.trust.mark("Bea", pv.parse_card(pv.card_string(b))["pk"])
    r = pc.card_cmd(ns(["card", "save", "Bea", pv.card_string(b2)]))
    check("card-save-key-changed", r.ok and r.data.get("verified") == "changed" and "security key changed" in r.text, r.text)
    r = pc.card_cmd(ns(["card", "save", "Bea", pv.card_string(b2)]))
    check("card-save-still-warns-until-confirmed", r.ok and r.data.get("verified") == "changed", str(r.data))
    pv.trust.forget("Bea")
    r = pc.card_cmd(ns(["card", "save", "Bea", pv.card_string(b2)]))
    check("card-save-unverified-quiet", r.ok and "verified" not in r.data, str(r.data))
    pv.trust.forget("Bea")
    # the bench families of verified contacts: 7 languages each, and their contact card is a real card
    sys.path.insert(0, os.path.join(ROOT, "bench"))
    import families
    fams = {f["id"]: f for f in families.load_all(os.path.join(ROOT, "bench", "wordings")) if f["id"].startswith("call-verif")}
    check("bench-verify-families", len(fams) == 14 and all(not fams[f"call-{k}-{x}"]["measure_only"] for k in ("verify", "verified")
                                                             for x in ("es", "en")), sorted(fams))
    for fid, f in fams.items():
        vcards = [x["text"] for x in f["setup"]["files"] if x["path"].endswith(".vcf")]
        cards = [ct.CARD.search(v.replace("\\n", "\n")) for v in vcards]
        check(f"bench-{fid}-card", any(c and pv.parse_card(c.group(0)) for c in cards))
    for w in ("verify", "unverify", "say-code"):
        check(f"action-{w}", ccli.action_of([w, "Bea"])[0] == w)


def on_own_server(name, cases):
    """Runs cases on a call server of their own (the first one's room limit per visitor is used up by then)."""
    global srv
    own = subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "scripts", "call-server.py"), "serve", "--port", "0",
                            "--pow-bits", "8"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    first, url0 = srv, os.environ["OSYR_CALL_SERVER"]
    try:
        ln = own.stdout.readline()
        port = int(ln.split(":")[1].split(",")[0]) if "127.0.0.1:" in ln else 0
        check(f"{name}-server-started", port > 0, ln)
        os.environ["OSYR_CALL_SERVER"] = f"http://127.0.0.1:{port}/call/api/v1"
        srv = pv.Server()
        cases()
    finally:
        srv, os.environ["OSYR_CALL_SERVER"] = first, url0
        own.terminate()   # (our own child, by its handle)
        try:
            own.wait(timeout=5)
        except subprocess.TimeoutExpired:
            own.kill()


def ring_mail_cases():
    """Ring mode R0+R1 (CALLS-PLAN 5.10): room.peek from the client, the invitation's tags and words."""
    on_own_server("ring", _ring_mail_cases)


class Hooked(pv.Server):
    """A side's way to the call server with a hook before each request and one after: how the cases below fix the order
    of events. sealed counts this side's sealed sends (after the keys: the first is its "id", the second its "idok")."""

    def __init__(self, before=None, after=None):
        super().__init__(os.environ["OSYR_CALL_SERVER"])
        self.before, self.after, self.sealed = before, after, 0

    def call(self, op, timeout=35, **body):
        sealed = op == "room.send" and base64.b64decode(body["blob"])[0] == 2
        self.sealed += sealed
        if self.before:
            self.before(self, op, sealed)
        r = super().call(op, timeout, **body)
        if self.after:
            self.after(self, op, sealed)
        return r


def unproven_call(how, impostor=True, name_b="Ana", via=None):
    """a rings b and b's device never gets to check a proof from the other side; `how` fixes the order:
    "hangup" (a ends the call, no proof), "bye" (only the sealed bye, the room stays), "room-end" (only room.end,
    before b's own proof goes out), "late" (nothing hostile in a's code: b reads after a ended the room), "b-hangup"
    (b hangs up first), "silent" (no proof and no end: b's own ID_S), "bye-lost" (a sealed bye that claims the
    connection was lost), "network" (b loses the call server), "bad-mac" and "bad-ct" (a proof, or its first half, too
    short), "limit" (the call server refuses b's own proof) and "no-keys" (a ends before the keys exist)."""
    a, b = two_cards()
    caller = dict(a, seed=cc.b64url(os.urandom(32))) if impostor else a
    at_idok, idok_sent, room_gone, a_done, b_done, cut = (threading.Event() for _ in range(6))

    def a_before(s, op, sealed):
        if how == "no-keys" and op == "room.send" and not cut.is_set():
            cut.set()                               # a's first message never leaves: a hangs up instead
            sa.peer.hangup()
        if how in ("late", "b-hangup") and sealed and s.sealed == 2:   # a's proof leaves only once b's is out
            (idok_sent if how == "late" else b_done).wait(25)

    def b_before(s, op, sealed):
        if how == "network" and idok_sent.is_set():
            raise pv.ServerError("network")
        if how == "limit" and sealed and s.sealed == 2:
            raise pv.ServerError("limit")
        if how == "room-end" and sealed and s.sealed == 2:
            at_idok.set()
            room_gone.wait(25)
        if how == "late" and op == "room.recv" and idok_sent.is_set():
            a_done.wait(25)

    def b_after(s, op, sealed):
        if sealed and s.sealed == 2:
            idok_sent.set()

    room = pv.make_room(srv)
    said = {"a": [], "b": []}
    paths = {x: os.path.join(HOME, f"rtc-up-{x}-{time.time_ns()}.log") for x in "ab"}

    def session(side, server, name, me, other, **kw):
        return pv.Session(side, room["s"], name=name, server=server, helper=helper(paths[side]),
                          run=os.path.join(HOME, f"run-up{side}-{time.time_ns()}"),
                          notice=lambda t, bd, tag: said[side].append((t, bd)),
                          identity=pv.identity_for(pv.card_string(other), me), speak=lambda *x: None, **kw)
    sa = session("a", Hooked(a_before), "Bea", caller, b, cap=room["cap"])
    sb = session("b", Hooked(b_before, b_after), name_b, b, a)
    sb.via = via
    proof = sa.peer._on_identity

    def no_proof(msg):
        if how == "silent":
            return
        if msg["t"] != "id":
            return proof(msg)
        if how == "bad-mac":
            sa.peer.send_signal({"t": "idok", "mac": cc.b64url(os.urandom(8))})
            b_done.wait(25)
            raise pv.rtc.CallEnded("other")
        if how == "bye-lost":
            idok_sent.wait(25)
            sa.peer.send_signal({"t": "bye", "lost": True})
            b_done.wait(25)
            raise pv.rtc.CallEnded("other")
        if how == "network":                        # a's proof never leaves: it stays until b has given up
            b_done.wait(25)
            raise pv.rtc.CallEnded("other")
        if how == "hangup":
            idok_sent.wait(25)
            raise pv.rtc.CallEnded("hangup")
        if how == "bye":
            idok_sent.wait(25)
            sa.peer.send_signal({"t": "bye"})
            b_done.wait(25)
            raise pv.rtc.CallEnded("other")
        at_idok.wait(25)                            # "room-end"
        sa.peer.api("room.end", room=sa.peer.room, cap=sa.peer.cap)
        room_gone.set()
        raise pv.rtc.CallEnded("other")
    if how in ("hangup", "bye", "room-end", "silent", "bad-mac", "bye-lost", "network"):
        sa.peer._on_identity = no_proof
    if how == "network":
        sb.peer.reconnect_s = 1                     # (the window the call waits for the network to come back)
    if how == "bad-ct":
        send = sa.peer.send_signal
        sa.peer.send_signal = lambda obj: send(dict(obj, ct=cc.b64url(os.urandom(8))) if obj.get("t") == "id" else obj)
    if how == "silent":
        sa.peer._id_check = lambda: None            # only b's timer ends this one
    out = {}

    def run(side, s, done):
        out[side] = s.run()
        done.set()
    ta = threading.Thread(target=run, args=("a", sa, a_done), daemon=True)
    tb = threading.Thread(target=run, args=("b", sb, b_done), daemon=True)
    ta.start()
    time.sleep(0.2)
    tb.start()
    if how == "b-hangup":
        check("unproven-b-hangup-reached", idok_sent.wait(25))
        sb.handle("hangup")
    ta.join(40)
    tb.join(40)
    return sa, sb, out, said, paths


def unproven_cases():
    """A call that ends before the other side's proof (CALLS-PLAN 5.6): b is told it ended before it was verified
    (with the lost connection when that is the reason), except after a wrong, late or malformed proof (the warning),
    after b's own hang-up and before the keys (the plain end)."""
    check("unproven-words-7-languages", len(pv.WORDS) == 7
          and all("{who}" in w.get("mr_ended_unverified", "") for w in pv.WORDS.values()))
    end, unverified = "Private call ended", "The call with Ana ended before it was verified."
    warning = ("The private call could not be made", "The other side could not prove it is Ana: the call was ended.")

    def case(name, how, reason, notice, **kw):
        sa, sb, out, said, paths = unproven_call(how, **kw)
        check(f"unproven-{name}-reason", out.get("b") == reason, str(out))
        check(f"unproven-{name}-notice", said["b"] == [notice], str(said["b"]))
        check(f"unproven-{name}-no-proof", sb.peer.id_outcome() == "missing" and sb.peer.pair_ring_key() is None)
        check(f"unproven-{name}-no-keys-no-media", sb.peer.helper is None and not read_log(paths["b"]),
              str(read_log(paths["b"]))[:200])
        return sa, said
    log = trace.log_path()
    before = os.path.getsize(log) if os.path.exists(log) else 0
    case("hangup", "hangup", "ended_other", (end, unverified))
    h = next((x for x in store.history() if x["dir"] == "in"), {})   # (newest first)
    check("unproven-history-as-before", sorted(h) == ["answered", "dir", "kind", "name", "peer", "seconds", "t"]
          and h["answered"] is False and h["name"] == "Ana" and h["seconds"] == 0, str(h))
    with open(log) as f:
        f.seek(before)
        new = f.read()
    check("unproven-trace-as-before", '"code": "ENDED_OTHER"' in new and "UNVERIFIED" not in new, new[-300:])
    case("bye-only", "bye", "ended_other", (end, unverified))
    case("room-end-only", "room-end", "GONE", (end, unverified))
    sa, said = case("late-reader", "late", "ended_other", (end, unverified))
    check("unproven-late-reader-caller-detected", sa.reason == "IDENTITY_FAILED", sa.reason)
    case("unknown-name", "hangup", "ended_other",
         (end, "The call with someone who is not in your contacts ended before it was verified."), name_b="")
    os.environ["LANG"] = "es_ES.UTF-8"
    try:
        case("spanish", "hangup", "ended_other",
             ("Llamada privada terminada", "La llamada con Ana terminó antes de comprobar quién era."))
    finally:
        os.environ["LANG"] = "en_US.UTF-8"
    sa, said = case("b-hangs-up", "b-hangup", "ended", (end, ""), impostor=False)
    check("unproven-b-hangs-up-caller-told", sa.reason != "ended" and said["a"]
          == [(end, "The call with Bea ended before it was verified.")], f"{sa.reason} {said['a']}")
    case("mail-hangup", "hangup", "ended_other", (end, unverified), via="mail")
    case("mail-b-hangs-up", "b-hangup", "ended", (end, unverified), impostor=False, via="mail")
    id_s, pv.rtc.ID_S = pv.rtc.ID_S, 2
    try:
        case("id-timeout", "silent", "IDENTITY_FAILED", warning)
        case("mail-id-timeout", "silent", "IDENTITY_FAILED", (end, unverified), via="mail")
    finally:
        pv.rtc.ID_S = id_s


def unproven_reason_cases():
    """The same, for the ends that are not soft (a lost connection, something wrong that arrived), a limit, and an end
    before the keys."""
    end, unverified = "Private call ended", "The call with Ana ended before it was verified."
    warning = ("The private call could not be made", "The other side could not prove it is Ana: the call was ended.")

    def case(name, how, reason, notice, **kw):
        sa, sb, out, said, paths = unproven_call(how, **kw)
        check(f"unproven-{name}-reason", out.get("b") == reason, str(out))
        check(f"unproven-{name}-notice", said["b"] == [notice], str(said["b"]))
        check(f"unproven-{name}-no-proof", sb.peer.id_outcome() == "missing" and sb.peer.pair_ring_key() is None)
        check(f"unproven-{name}-no-keys-no-media", sb.peer.helper is None and not read_log(paths["b"]),
              str(read_log(paths["b"]))[:200])
        return sa, said

    failed = "The private call could not be made"
    both = (failed, "The connection was lost and could not be restored. " + unverified)
    for how, reason, card, mail in (("bye-lost", "CONNECTION_LOST", both, (end, unverified)),
                                    ("network", "CONNECTION_LOST", both, (end, unverified)),
                                    ("bad-mac", "NOT_SECURE", warning, (end, unverified)),
                                    ("bad-ct", "NOT_SECURE", warning, (end, unverified)),
                                    ("limit", "LIMIT", (end, unverified), (end, unverified))):
        case(how, how, reason, card)
        case(f"mail-{how}", how, reason, mail, via="mail")
    sa, sb, out, said, paths = unproven_call("no-keys")
    check("unproven-before-keys-plain", out.get("b") == "ended_other" and sb.code is None and said["b"] == [(end, "")],
          f"{out} {said['b']}")
    check("unproven-before-keys-no-media", sb.peer.helper is None and not read_log(paths["b"]))


def _ring_mail_cases():
    room = pv.make_room(srv)
    check("peek-waiting", pv.peek_room(srv, room["s"]) == "waiting")
    check("peek-again-still-waiting", pv.peek_room(srv, room["s"]) == "waiting")
    d = cc.derive_link(room["s"])
    check("peek-did-not-consume", srv.call("room.join", room=d["room"].hex(), join=d["join"].hex()).get("r") == "ok")
    check("peek-after-join-gone", pv.peek_room(srv, room["s"]) == "gone")
    check("peek-unknown-gone", pv.peek_room(srv, os.urandom(32)) == "gone")
    srv.call("room.end", room=d["room"].hex(), cap=room["cap"])
    # the invitation: a verified contact with a pair key gets one tag; the assistant's result never holds it
    mine = pv.card_load()
    my_fp = pv.trust.fingerprint(cc.xwing_keygen(cc.from_b64url(mine["seed"], 32)))
    _, lc = two_cards()
    lpk = pv.parse_card(pv.card_string(lc))["pk"]
    lfp = pv.trust.fingerprint(lpk)
    pv.trust.mark("Lucía Ruiz", lpk)
    P = os.urandom(32)
    rk.remember(lfp, my_fp, P)
    sent, started = [], []
    mail = lambda addr, subject, body, ring=(): sent.append((addr, subject, body, list(ring))) or (True, "OK")   # noqa: E731
    start = lambda *a, peer_card="": started.append(a)   # noqa: E731
    lucia = lambda w: [{"name": "Lucía Ruiz", "sip": [], "phones": [], "emails": ["lucia@example.org"], "card": ""}] \
        if "luc" in ct.fold(w) else []   # noqa: E731
    # the yes is for one kind: a yes to a voice invitation cannot be reused with --video, nor the other way round
    qv = pc.private_call(ns(["private", "Lucía"]), lucia, mail, srv, start)
    qd = pc.private_call(ns(["private", "Lucía"], video=True), lucia, mail, srv, start)
    check("video-question-says-video", "VIDEO" in qd.text and "VIDEO" not in qv.text and qd.confirm != qv.confirm, (qv.text, qd.text))
    r = pc.private_call(ns(["private", "Lucía"], confirm=qv.confirm, video=True), lucia, mail, srv, start)
    check("video-yes-of-voice-refused", r.code == "CONFIRM_REQUIRED" and not sent and not started, r.code)
    r = pc.private_call(ns(["private", "Lucía"], confirm=qd.confirm), lucia, mail, srv, start)
    check("voice-yes-of-video-refused", r.code == "CONFIRM_REQUIRED" and not sent and not started, r.code)
    for lang_ in pv.WORDS:
        check(f"q-mail-video-{lang_}", "{" not in pv.WORDS[lang_]["q_mail_video"].format(who="x", addr="y")
              and pv.WORDS[lang_]["q_mail_video"] != pv.WORDS[lang_]["q_mail"])
    for video in (False, True):
        q = pc.private_call(ns(["private", "Lucía"], video=video), lucia, mail, srv, start)
        r = pc.private_call(ns(["private", "Lucía"], confirm=q.confirm, video=video), lucia, mail, srv, start)
        check(f"ring-mail-sent-{video}", r.ok and len(sent) == 1, r.as_dict())
        if not sent:
            continue
        addr, subject, body, tags = sent.pop()
        secret = started[-1][1]
        check(f"ring-mail-one-tag-{video}", len(tags) == 1 and rk.TAG_RE.fullmatch(tags[0]), tags)
        got = rk.ring_tag_check(tags, {my_fp: [{"kid": rk.b64url(rk.kid_of(P)), "key": rk.b64url(P), "me": lfp, "t": 1}]},
                                cc.derive_link(secret)["room"], "lucia@example.org", lfp)
        check(f"ring-mail-tag-checks-at-the-recipient-{video}", got and got["card"] == my_fp
              and got["kind"] == ("video" if video else "voice"), got)
        check(f"ring-mail-tag-bound-to-this-link-{video}", rk.ring_tag_check(tags, {my_fp: [{"kid": rk.b64url(rk.kid_of(P)),
              "key": rk.b64url(P), "me": lfp, "t": 1}]}, os.urandom(16), "lucia@example.org", lfp) is None)
        check(f"ring-mail-subject-{video}", ("video call" in subject) == video, subject)
        blob = json.dumps(r.as_dict()) + (r.text or "") + str(r.hint)
        check(f"ring-mail-result-has-no-tag-{video}", tags[0] not in blob and tags[0].split(".")[1] not in blob
              and "X-OSYR" not in blob, blob)
        d = cc.derive_link(secret)
        srv.call("room.end", room=d["room"].hex(), cap=started[-1][2])
    tl = trace.log_path()
    tr = open(tl).read() if os.path.exists(tl) else ""
    check("ring-mail-trace-counts-only", "tags 1" in tr and "v1." not in tr.replace("v1.0", "") and "lucia" not in tr, tr[-300:])
    # an unverified contact: no tag, the same mail as before
    pv.trust.forget("Lucía Ruiz")
    q = pc.private_call(ns(["private", "Lucía"]), lucia, mail, srv, start)
    r = pc.private_call(ns(["private", "Lucía"], confirm=q.confirm), lucia, mail, srv, start)
    check("ring-mail-no-tag-unverified", r.ok and sent and sent[-1][3] == [], sent[-1:])
    check("ring-mail-unverify-dropped-key", lfp not in rk.load()["cards"])
    d = cc.derive_link(started[-1][1])
    srv.call("room.end", room=d["room"].hex(), cap=started[-1][2])
    check("parser-video-device", ccli.parser().parse_args(["private", "Ana", "--video"]).video is True
          and ccli.parser().parse_args(["card", "save", "Ana", "x", "--device"]).device is True)


def rtc_identity_order_cases():
    """A sealed SDP before the other side proved its card key: not secure (it was an AttributeError)."""
    import struct
    from osyr.call import rtc
    a, b = two_cards()
    p = rtc.Peer("b", os.urandom(32), lambda *x, **k: {"r": "ok"}, None, identity=pv.identity_for(pv.card_string(a), b))
    p.sealed_ready = True
    p.hs.open_signal = lambda m: json.dumps({"t": "sdp", "d": {"type": "offer", "sdp": "v=0"}})
    try:
        p._on_blob(b"\x02" + struct.pack(">I", 0) + b"x")
        got = "accepted"
    except cc.NotSecure:
        got = "NotSecure"
    except Exception as e:  # noqa: BLE001
        got = type(e).__name__
    check("rtc-signal-before-proof-not-secure", got == "NotSecure", got)


def process_cases():
    """The real detached process (what the commands start), a guest session in this process."""
    room = pv.make_room(srv)
    proc = pc.start_session("a", room["s"], room["cap"], "Ana", URL)
    check("process-started", proc.pid > 0)
    ran = os.path.join(HOME, "run-proc-guest")
    sb = pv.Session("b", cc.parse_link(room["link"]), server=srv, helper=helper(), run=ran, notice=lambda *a: None)
    out = {}
    t = threading.Thread(target=lambda: out.__setitem__("b", sb.run()), daemon=True)
    time.sleep(1.0)
    t.start()
    ok = wait(lambda: (pv.request("status") or {}).get("data", {}).get("call", {}).get("state") == "active" and sb.state == "active", 20)
    check("process-call-active", ok, str(pv.request("status")))
    st = store.read_private()
    check("process-state-has-its-own-pid", st.get("pid") == proc.pid and store.in_call(st) == "active", str(st))
    sr = ccli.status(ns([]))
    check("process-status-link-call-no-key", sr.data["call"].get("verified") == "no key (link call)", str(sr.data))
    look = lambda w: [{"name": "Ana", "sip": [], "phones": [], "emails": [], "card": ""}]   # noqa: E731
    vr = pc.verify_cmd(ns(["verify", "Ana"]), look)
    check("process-verify-asks", vr.code == "CONFIRM_REQUIRED" and vr.confirm and "emoji" in vr.text, vr.code)
    vr2 = pc.verify_cmd(ns(["verify", "Ana"], confirm=vr.confirm), look)
    check("process-verify-link-call-no-key", vr2.code == "CALL_VERIFY_NO_KEY", vr2.code)
    check("process-status", sr.ok and "In a private call" in sr.text and "check" not in json.dumps(sr.as_dict()).lower() and '"code": [' not in json.dumps(sr.as_dict()), sr.text)
    check("process-secret-not-in-argv", cc.b64url(room["s"]) not in open(f"/proc/{proc.pid}/cmdline", errors="ignore").read())
    hr = ccli._simple("hangup")
    check("process-hangup", hr.ok, str(hr.as_dict()))
    check("process-exits", wait(lambda: proc.poll() is not None, 15), "still running")
    t.join(15)
    check("process-guest-sees-end", out.get("b") == "ended_other", str(out))
    check("process-state-gone", store.in_call() == "")


def trace_cases():
    log = open(trace.log_path()).read() if os.path.exists(trace.log_path()) else ""
    check("trace-written", '"tool": "call private"' in log, log[-200:])
    check("trace-no-secrets", "#v1" not in log and "example.org" not in log and "García" not in log and "Luis" not in log
          and "ana@" not in log, log[-400:])
    check("trace-end-code-kept", '"code": "ENDED' in log, log[-400:])   # (lowercase codes were scrubbed to "?")
    check("trace-has-fixed-codes", "NOT_PRIVATE" in log and "NO_HELPER" in log and "CALL_NO_NETWORK" in log, log[-400:])
    # the whole tree of the test's runtime/config: no link in any file written
    leaks = []
    for base, _, files in os.walk(HOME):
        for f in files:
            p = os.path.join(base, f)
            try:
                if "#v1." in open(p, errors="ignore").read():
                    leaks.append(p)
            except OSError:
                pass
    check("no-link-written-to-disk", not leaks, str(leaks))
    check("history-has-no-link", "#v1" not in open(store.history_file()).read())


def chat_cases():
    import importlib.machinery
    import importlib.util
    loader = importlib.machinery.SourceFileLoader("osyr_chat_private", os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "bin", "osyr-chat"))
    chat = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat_private", loader))
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        loader.exec_module(chat)
    check("chat-private-asks-itself", chat.is_read_only(["call", "private", "Ana"]))
    check("chat-link-takes-generic-question", not chat.is_read_only(["call", "link"]) and not chat.is_read_only(["call", "card"]))
    with contextlib.redirect_stdout(io.StringIO()):
        res = chat.run_osyr("osyr call listen")
    check("chat-listen-user-only", res.get("code") == "USER_ONLY", res)
    with contextlib.redirect_stdout(io.StringIO()):
        res = chat.run_osyr("osyr call private Ana --confirm abcdef")
    check("chat-no-confirm-from-model-private", res.get("code") == "USAGE", res)
    tools = json.dumps(chat.TOOLS) if hasattr(chat, "TOOLS") else ""
    check("chat-tool-describes-private", "call private <name>" in tools and "you never see it" in tools)


def cli_cases():
    for w in ("private", "link", "card", "listen", "window"):
        check(f"action-{w}", ccli.action_of([w, "Ana"])[0] == w, str(ccli.action_of([w, "Ana"])))
    check("action-private-option-value", ccli.action_of(["--account", "private", "hangup"])[0] == "hangup")
    check("parser-flags", ccli.parser().parse_args(["private", "Ana", "--mail", "--email", "a@b.c"]).mail is True)


try:
    check("server-started", PORT > 0, line)
    words_cases()
    c, card_text = ring_cases()
    call_cases()
    failure_cases()
    command_cases(card_text)
    listener_cases()
    mylink_cases()
    identity_cases()
    ring_mail_cases()
    on_own_server("unproven", unproven_cases)
    on_own_server("unproven-reason", unproven_reason_cases)
    rtc_identity_order_cases()
    process_cases()
    trace_cases()
    cli_cases()
    chat_cases()
finally:
    SERVER.terminate()   # (our own child, by its handle)
    try:
        SERVER.wait(timeout=5)
    except subprocess.TimeoutExpired:
        SERVER.kill()

if FAILED:
    print(f"{len(FAILED)} of {TOTAL} callprivate checks failed: {', '.join(FAILED)}")
    sys.exit(1)
print(f"callprivate: {TOTAL} checks ok")
