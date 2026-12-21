#!/usr/bin/env python3
"""OSYR — ring mode, the receiver's half (docs/CALLS-PLAN.md 5.10, R2): the mailbox watcher (osyr/call/mailring.py),
its command (osyr call mailring, mailringcli.py), the ring it hands to the call listener, and its unit.

Usage: tests/mailring_cases.py     prints the cases that fail; exit code 1 if any.
Local only: a fake IMAP server with IDLE over TLS on a free loopback port (tests/doubles/mail_fake.py with IDLE and the
partial fetches added here), scripts/call-server.py on a free loopback port for the rings that are answered, the fake
media helper tests/fake_call_rtc.py. Never a real mail account or the real call server.
"""
import email.message
import json
import os
import re
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-mailring-"))
RUN = os.path.join(HOME, "run")
os.makedirs(RUN, mode=0o700)
os.environ.update(HOME=HOME, XDG_CONFIG_HOME=os.path.join(HOME, ".config"), XDG_DATA_HOME=os.path.join(HOME, ".local/share"),
                  XDG_STATE_HOME=os.path.join(HOME, ".local/state"), XDG_RUNTIME_DIR=RUN, LANG="en_US.UTF-8",
                  CONTACTS_DIR=os.path.join(HOME, "Contacts"))
os.environ.pop("MAIL_ACCOUNT", None)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr")
sys.path.insert(0, LIB)
sys.path.insert(0, os.path.join(ROOT, "tests", "doubles"))
import mail_fake as mf  # noqa: E402
os.environ["MAIL_CA_FILE"] = mf.CERT
from osyr.call import callcrypto as cc, cli as ccli, mailring as mr, mailringcli as mc, private as pv  # noqa: E402
from osyr.call import ringkey as rk, rtc, store, trust  # noqa: E402
from osyr import trace  # noqa: E402

FAKE_RTC = os.path.join(ROOT, "tests", "fake_call_rtc.py")
FAILED = []
TOTAL = 0
ME = "me@example.org"
PASSWORD = "pw-" + os.urandom(6).hex()


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


def wait(cond, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


# --- the call server (only for the rings that are answered) -------------------------------------------------------
SERVER = subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "scripts", "call-server.py"), "serve", "--port", "0",
                           "--pow-bits", "8"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
_line = SERVER.stdout.readline()
PORT = int(_line.split(":")[1].split(",")[0]) if "127.0.0.1:" in _line else 0
URL = f"http://127.0.0.1:{PORT}/call/api/v1"
os.environ["OSYR_CALL_SERVER"] = URL
pv.set_say_code(False)
PAGE = pv.page_url(URL)


def helper():
    return ["env", sys.executable, "-B", FAKE_RTC]


class Stub:
    """A call server for the pipeline: counts every call; room.peek answers `mode` (waiting, gone, bad, network)."""

    def __init__(self, mode="waiting"):
        self.url, self.mode, self.calls = URL, mode, []

    def call(self, op, timeout=35, **body):
        self.calls.append(op)
        if self.mode == "bad":
            raise pv.ServerError("bad")
        if self.mode == "network":
            raise pv.ServerError("network")
        return {"r": self.mode}


# --- people, cards, keys ------------------------------------------------------------------------------------------
def new_card(name):
    return {"seed": cc.b64url(os.urandom(32)), "box": os.urandom(16).hex(), "key": os.urandom(32).hex(), "name": name}


def pk(c):
    return pv.parse_card(pv.card_string(c))["pk"]


def fp(c):
    return trust.fingerprint(pk(c))


MY = new_card("me")
store.private_dir(store.secrets_dir())
store.write_private(store.card_file(), json.dumps(MY))
BEA, CAL = new_card("bea"), new_card("cal")
P_BEA, P_CAL = os.urandom(32), os.urandom(32)


def setup_contacts():
    """Bea and Cal: saved cards, verified, each with a pair ring key made with this device's card."""
    store.write_private(store.cards_file(), json.dumps({"Bea": pv.card_string(BEA), "Cal": pv.card_string(CAL)}))
    trust.mark("Bea", pk(BEA))
    trust.mark("Cal", pk(CAL))
    trust.remember_pair(pk(BEA), pk(MY), P_BEA)
    trust.remember_pair(pk(CAL), pk(MY), P_CAL)


def fresh_state(**settings):
    for p in (mr.state_path(), mr.settings_path()):
        try:
            os.unlink(p)
        except OSError:
            pass
    s = {"on": True, "hours": None, "mute_until": 0, "always": []}
    s.update(settings)
    mr.save_settings(s)


def link_of(s):
    return PAGE + "#" + cc.link_string(s)


def tag(s, t, key=P_BEA, who=BEA, kind="voice", recipient=ME, sender_fp=None, recipient_fp=None):
    room = cc.derive_link(s)["room"]
    return rk.ring_tag_make(key, int(t), kind, room, recipient, sender_fp or fp(who), recipient_fp or fp(MY))


def mail(tags=(), body=None, link=None, frm="Bea <bea@example.org>", html=None, cte=None, extra=()):
    m = email.message.EmailMessage()
    m["From"] = frm
    m["To"] = ME
    m["Subject"] = "Bea invites you to a private call"
    for t in tags:
        m["X-OSYR-Ring"] = t
    for k, v in extra:
        m[k] = v
    text = body if body is not None else pv.words("body", who="Bea", link=link or "", dur="1 hour")
    if html is not None:
        m.set_content(html, subtype="html")
    elif cte:
        m.set_content(text, cte=cte)
    else:
        m.set_content(text)
    return m.as_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")


def header_fields(raw, fields=mr.FIELDS):
    """What a server answers to BODY[HEADER.FIELDS (...)]: those header lines (with their folding) and a blank line."""
    head = raw.split(b"\r\n\r\n", 1)[0]
    out, keep = [], False
    for line in head.split(b"\r\n"):
        if line[:1] in (b" ", b"\t"):
            if keep:
                out.append(line)
            continue
        keep = line.split(b":", 1)[0].strip().upper().decode("latin-1") in fields
        if keep:
            out.append(line)
    return b"\r\n".join(out) + b"\r\n\r\n"


def body_of(raw):
    return raw.split(b"\r\n\r\n", 1)[1] if b"\r\n\r\n" in raw else b""


def parts(raw):
    return header_fields(raw)[:mr.PART_MAX], body_of(raw)[:mr.PART_MAX]


class Rec:
    def __init__(self, answer="rung"):
        self.rings, self.notes, self.answer = [], [], answer

    def ring(self, info):
        self.rings.append(info)
        return self.answer

    def notice(self, title, body, tag):
        self.notes.append((title, body))


def watcher(server=None, rec=None, now=None):
    rec = rec or Rec()
    w = mr.Watcher(None, server or Stub(), MY, rec.ring, rec.notice, clock=(lambda: now) if now else time.time)
    w.address = ME
    return w, rec


def tools_log():
    try:
        with open(trace.log_path()) as f:
            return f.read()
    except OSError:
        return ""


# --- the pipeline, step by step -----------------------------------------------------------------------------------
def pipeline_cases():
    setup_contacts()
    fresh_state()
    now = time.time()
    s = os.urandom(32)
    good = mail([tag(s, now)], link=link_of(s))
    w, rec = watcher()
    code = w.consider(now, *parts(good))
    check("accept: a verified contact's fresh invitation rings", code == "MAILRING_RING" and len(rec.rings) == 1, code)
    r = rec.rings[0] if rec.rings else {}
    check("accept: the name is the contact's own", r.get("name") == "Bea" and r.get("fp") == fp(BEA)
          and r.get("card") == pv.card_string(BEA) and r.get("kind") == "voice" and r.get("s") == s, str(r)[:200])
    check("accept: one peek before it rings", w.server.calls == ["room.peek"], w.server.calls)
    check("accept: seen-set and counters written", mr.load_state()["seen"] and mr.load_state()["all"])
    # video kind
    s2 = os.urandom(32)
    w, rec = watcher()
    w.consider(now, *parts(mail([tag(s2, now, kind="video")], link=link_of(s2))))
    check("accept: a video invitation rings as video", rec.rings and rec.rings[0]["kind"] == "video")

    # every refusal: nothing rings and NOTHING reaches the call server (the order of checks)
    def refused(name, raw, want, date=None, when=None, contacts_hook=None):
        w2, rec2 = watcher(now=when)
        code2 = w2.consider(now if date is None else date, *parts(raw))
        check(f"refuse: {name} ({want})", code2 == want, code2)
        check(f"refuse: {name}: no ring, no peek", not rec2.rings and w2.server.calls == [], (rec2.rings, w2.server.calls))
        return w2, rec2

    s = os.urandom(32)
    L = link_of(s)
    t = tag(s, now)
    w0, rec0 = watcher()
    check("ordinary mail: nothing at all", w0.consider(now, *parts(mail([], link=L))) is None and not rec0.rings
          and w0.server.calls == [])
    refused("not the tag's pattern", mail(["v2." + t[3:]], link=L), "MAILRING_BAD_TAG")
    refused("tag in an encoded-word", mail([t], link=L).replace(t.encode(), f"=?us-ascii?q?{t}?=".encode()),
            "MAILRING_BAD_TAG")
    refused("tag with padding", mail([t + "="], link=L), "MAILRING_BAD_TAG")
    refused("five tag headers", mail([t] * 5, link=L), "MAILRING_BAD_TAG")
    refused("unknown kid (another key)", mail([tag(s, now, key=os.urandom(32))], link=L), "MAILRING_BAD_TAG")
    refused("tag moved to another link", mail([t], link=link_of(os.urandom(32))), "MAILRING_BAD_TAG")
    refused("tag for another recipient", mail([tag(s, now, recipient="other@example.org")], link=L), "MAILRING_BAD_TAG")
    refused("voice flipped to video", mail([t.replace(".voice.", ".video.")], link=L), "MAILRING_BAD_TAG")
    refused("time changed", mail([t.replace(f".{int(now)}.", f".{int(now) + 1}.")], link=L), "MAILRING_BAD_TAG")
    refused("the other direction (a tag this device could make)",
            mail([tag(s, now, sender_fp=fp(MY), recipient_fp=fp(BEA))], link=L), "MAILRING_BAD_TAG")
    refused("from the person's own address", mail([t], link=L, frm=f"Me <{ME}>"), "MAILRING_OWN")
    refused("two links", mail([t], body=f"Join:\n{L}\nor\n{link_of(os.urandom(32))}\n"), "MAILRING_NO_LINK")
    refused("the same link twice", mail([t], body=f"{L}\n{L}\n"), "MAILRING_NO_LINK")
    refused("no link", mail([t], body="Call me later.\n"), "MAILRING_NO_LINK")
    refused("HTML only", mail([t], html=f"<p><a href='{L}'>{L}</a></p>"), "MAILRING_NO_LINK")
    refused("a link of another server", mail([t], body="https://evil.example/#" + cc.link_string(s) + "\n"),
            "MAILRING_NO_LINK")
    refused("a group link", mail([t], body=PAGE + "#g1." + "A" * 43 + "\n"), "MAILRING_NO_LINK")
    refused("future time", mail([tag(s, now + 300)], link=L), "MAILRING_BAD_TIME")
    refused("time after the provider's receipt", mail([t], link=L), "MAILRING_BAD_TIME", date=now - 200)
    refused("no INTERNALDATE", mail([t], link=L), "MAILRING_BAD_TIME", date=False)
    # a pair key that outlived its contact's mark (only a failure could do it): never trusted
    d = trust.load()
    saved = dict(d)
    del d[trust._key("Bea")]
    trust._save(d)
    refused("the card is no verified contact's now", mail([t], link=L), "MAILRING_NOT_VERIFIED")
    trust._save(saved)
    # unverify: the keys go, the tag is nothing
    trust.forget("Bea")
    check("unverify drops Bea's pair keys", fp(BEA) not in rk.load()["cards"])
    refused("after unverify", mail([t], link=L), "MAILRING_BAD_TAG")
    # a changed key (a new main card): the keys go too
    setup_contacts()
    check("re-verified", fp(BEA) in rk.load()["cards"])
    trust.state("Bea", pk(new_card("x")))
    check("changed key drops the pair keys", fp(BEA) not in rk.load()["cards"])
    refused("after a changed key", mail([t], link=L), "MAILRING_BAD_TAG")
    setup_contacts()

    # stale but valid: a missed call (history, a quiet notice), never a ring; then seen
    fresh_state()
    s = os.urandom(32)
    old = mail([tag(s, now - 181)], link=link_of(s))
    w, rec = watcher()
    check("stale -> missed", w.consider(now, *parts(old)) == "MAILRING_STALE" and not rec.rings and not w.server.calls)
    check("stale: a quiet missed-call notice", rec.notes and "Missed call from Bea" in rec.notes[0][0], rec.notes)
    hist = store.history(3)
    check("stale: in the history, by mail, not answered", hist and hist[-1].get("via") == "mail"
          and hist[-1].get("answered") is False and hist[-1].get("name") == "Bea", hist[-1:])
    check("stale: seen", w.consider(now, *parts(old)) == "MAILRING_SEEN" and len(rec.notes) == 1)
    s = os.urandom(32)
    w, rec = watcher()
    check("older than the link's life: no missed call", w.consider(now, *parts(mail([tag(s, now - 3700)], link=link_of(s))))
          == "MAILRING_STALE" and not rec.notes)

    # replay, also after a restart (the seen-set is on disk)
    fresh_state()
    s = os.urandom(32)
    raw = mail([tag(s, now)], link=link_of(s))
    w, rec = watcher()
    check("replay: first rings", w.consider(now, *parts(raw)) == "MAILRING_RING")
    check("replay: second is seen", w.consider(now, *parts(raw)) == "MAILRING_SEEN" and len(rec.rings) == 1)
    w2, rec2 = watcher()
    check("replay after a restart: seen", w2.consider(now, *parts(raw)) == "MAILRING_SEEN" and not rec2.rings
          and not w2.server.calls)
    check("replay: same room, another tag time: seen",
          w2.consider(now, *parts(mail([tag(s, now - 5)], link=link_of(s)))) == "MAILRING_SEEN")
    st = mr.load_state()
    st["seen"] = {k: now - mr.SEEN_KEEP_S - 1 for k in st["seen"]}
    mr.save_state(st)
    w3, _ = watcher()
    check("seen-set pruned after 2 h", w3.consider(now, *parts(raw)) == "MAILRING_RING"
          and len(mr.load_state()["seen"]) == 1)


def limit_cases():
    setup_contacts()
    fresh_state()
    now = time.time()
    w, rec = watcher()
    codes = []
    for _ in range(4):
        s = os.urandom(32)
        codes.append(w.consider(now, *parts(mail([tag(s, now)], link=link_of(s)))))
    check("limit: 3 per contact in 10 minutes", codes == ["MAILRING_RING"] * 3 + ["MAILRING_LIMIT"], codes)
    check("limit: 'tried 4 times', quietly", rec.notes and "tried to call you 4 times" in rec.notes[-1][0], rec.notes)
    check("limit: no peek past the limit", w.server.calls.count("room.peek") == 3, w.server.calls)
    w2, rec2 = watcher()      # a restart (a crash loop) does not reset the count
    s = os.urandom(32)
    check("limit survives a restart", w2.consider(now, *parts(mail([tag(s, now)], link=link_of(s)))) == "MAILRING_LIMIT"
          and not rec2.rings)
    s = os.urandom(32)
    check("limit: another contact still rings",
          w2.consider(now, *parts(mail([tag(s, now, key=P_CAL, who=CAL)], link=link_of(s), frm="Cal <c@x.org>")))
          == "MAILRING_RING" and rec2.rings[-1]["name"] == "Cal")
    later = now + 601
    w3, rec3 = watcher(now=later)
    s = os.urandom(32)
    check("limit: after 10 minutes, rings again", w3.consider(later, *parts(mail([tag(s, later)], link=link_of(s))))
          == "MAILRING_RING")
    w3b, _ = watcher(now=later)
    codes = []
    for _ in range(3):
        s = os.urandom(32)
        codes.append(w3b.consider(later, *parts(mail([tag(s, later)], link=link_of(s)))))
    check("limit: 6 per contact in an hour", codes[-1] == "MAILRING_LIMIT", codes)
    # over all contacts: 12 an hour
    fresh_state()
    st = mr.load_state()
    st["all"] = [now - 100] * 12
    mr.save_state(st)
    w4, rec4 = watcher()
    s = os.urandom(32)
    check("limit: 12 an hour over all contacts", w4.consider(now, *parts(mail([tag(s, now, key=P_CAL, who=CAL)],
                                                                              link=link_of(s)))) == "MAILRING_LIMIT")
    # a state file with no names: contacts are hashed
    raw = open(mr.state_path()).read()
    check("state: no names, addresses or links", "Bea" not in raw and "Cal" not in raw and "example" not in raw
          and "#v1" not in raw and "http" not in raw, raw[:200])


def policy_cases():
    setup_contacts()
    now = time.time()
    hour = time.localtime(now).tm_hour
    quiet = [hour, (hour + 2) % 24]

    def one(**settings):
        fresh_state(**settings)
        w, rec = watcher()
        s = os.urandom(32)
        return w.consider(now, *parts(mail([tag(s, now)], link=link_of(s)))), w, rec

    code, w, rec = one(hours=quiet)
    check("quiet hours: no ring, a quiet missed call", code == "MAILRING_QUIET" and not rec.rings and not w.server.calls
          and rec.notes and "Quiet hours" in rec.notes[0][1], (code, rec.notes))
    code, w, rec = one(hours=[(hour + 2) % 24, (hour + 4) % 24])
    check("outside quiet hours: rings", code == "MAILRING_RING")
    code, w, rec = one(hours=quiet, always=[trust._key("Bea")])
    check("always-ring list beats quiet hours", code == "MAILRING_RING" and rec.rings)
    code, w, rec = one(mute_until=int(now) + 600)
    check("muted: no ring", code == "MAILRING_SILENT" and not rec.rings and "muted" in rec.notes[0][1])
    code, w, rec = one(mute_until=int(now) + 600, always=[trust._key("Bea")])
    check("always-ring list beats a mute", code == "MAILRING_RING")
    code, w, rec = one(mute_until=int(now) - 1)
    check("a mute that ended: rings", code == "MAILRING_RING")
    # peek: gone -> nothing; cannot tell -> rings all the same
    for mode, want, ps in (("gone", "MAILRING_GONE", "ok"), ("bad", "MAILRING_RING", "unsupported"),
                           ("network", "MAILRING_RING", "unreachable")):
        fresh_state()
        w, rec = watcher(Stub(mode))
        s = os.urandom(32)
        code = w.consider(now, *parts(mail([tag(s, now)], link=link_of(s))))
        check(f"peek {mode} -> {want}", code == want and bool(rec.rings) == (want == "MAILRING_RING")
              and w.peek_state == ps, (code, w.peek_state))
    w.set_status("watching")
    d = mc.status_data(active=True)
    check("status says the call server cannot tell", "cannot tell" in d.get("call_server", ""), d)
    # the peek budget: 5 a minute
    fresh_state()
    w, _ = watcher()
    got = [w.peek(os.urandom(32)) for _ in range(7)]
    check("peek budget: 5 a minute, then 'cannot tell' without asking", got[:5] == ["waiting"] * 5
          and got[5:] == ["unknown"] * 2 and w.server.calls.count("room.peek") == 5, (got, w.server.calls))
    # busy (another call): a missed call
    fresh_state()
    w, rec = watcher(rec=Rec("busy"))
    s = os.urandom(32)
    code = w.consider(now, *parts(mail([tag(s, now)], link=link_of(s))))
    check("busy: a missed call", code == "MAILRING_BUSY" and "another call" in rec.notes[0][1], (code, rec.notes))


def robustness_cases():
    setup_contacts()
    fresh_state()
    now = time.time()
    s = os.urandom(32)
    L = link_of(s)
    t = tag(s, now)
    w, rec = watcher()
    bad = [
        (b"X-OSYR-Ring: " + t.encode() + b"\r\nContent-Type: text/plain; charset=x-nonexistent\r\n\r\n", L.encode()),
        (b"X-OSYR-Ring: " + t.encode() + b"\r\nContent-Type: text/plain\r\nContent-Transfer-Encoding: base64\r\n\r\n", b"!!!not base64@@@"),
        (b"X-OSYR-Ring: " + t.encode() + b"\r\nContent-Type: multipart/mixed; boundary=\"x\"\r\n\r\n",
         b"".join(b"--x\r\nContent-Type: multipart/mixed; boundary=\"x\"\r\n\r\n" for _ in range(400))),
        (b"X-OSYR-Ring: " + t.encode() + b"\r\nContent-Type: multipart/alternative\r\n\r\n", b"--\r\n--\r\n"),
        (b"X-OSYR-Ring: " + (b"A" * 20000) + b"\r\n\r\n", b""),
        (b"X-OSYR-Ring: " + t.encode() + b"\r\n" + b"From: " + b"\xff\xfe\x00" * 3000 + b"\r\n\r\n", b"no link"),
        (b"\x00\x01garbage without a colon\r\nX-OSYR-Ring: " + t.encode() + b"\r\n\r\n", b"\x00" * 100),
        (b"X-OSYR-Ring: " + t.encode() + b"\r\nContent-Type: text/plain; charset=utf-16\r\n\r\n", b"\xff\xfe" + b"\xd8\x00" * 50),
        (b"", b""),
        (b"X-OSYR-Ring:\r\n\r\n", b""),
        (b"X-OSYR-Ring: " + t.encode() + b"\r\nFrom: =?utf-8?b?!!!?= <bad@@x>\r\n\r\n", b"no link here"),
    ]
    codes = []
    for head, text in bad:
        try:
            codes.append(w.consider(now, head, text))
        except Exception as e:  # noqa: BLE001
            codes.append("RAISED " + type(e).__name__)
    check("malformed mails never raise", not any(str(c).startswith("RAISED") for c in codes), codes)
    check("malformed mails never ring", not rec.rings, codes)
    s = os.urandom(32)
    junk_from = (b"X-OSYR-Ring: " + tag(s, now).encode() + b"\r\nFrom: " + b"\xff\xfe\x00" * 3000 + b"\r\n\r\n",
                 link_of(s).encode())
    check("a valid invitation with a junk From still rings", w.consider(now, *junk_from) == "MAILRING_RING")
    # odd but valid encodings of a real invitation still ring
    for cte in ("quoted-printable", "base64"):
        fresh_state()
        s = os.urandom(32)
        w, rec = watcher()
        code = w.consider(now, *parts(mail([tag(s, now)], link=link_of(s), cte=cte)))
        check(f"invitation in {cte} rings", code == "MAILRING_RING", code)
    fresh_state()
    s = os.urandom(32)
    folded = mail([tag(s, now)], link=link_of(s)).replace(b"X-OSYR-Ring: ", b"X-OSYR-Ring:\r\n\t ")
    w, rec = watcher()
    check("a folded tag header still rings", w.consider(now, *parts(folded)) == "MAILRING_RING")
    fresh_state()
    s = os.urandom(32)
    multi = email.message.EmailMessage()
    multi["From"], multi["To"] = "Bea <bea@example.org>", ME
    multi["X-OSYR-Ring"] = tag(s, now)
    multi.set_content(pv.words("body", who="Bea", link=link_of(s), dur="1 hour"))
    multi.add_alternative(f"<p>{link_of(s)}</p>", subtype="html")
    raw = multi.as_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    w, rec = watcher()
    check("text and HTML alternative: the plain part counts", w.consider(now, *parts(raw)) == "MAILRING_RING")
    # a flood of bogus tags: no crash, no network, the trace throttled
    fresh_state()
    before = tools_log().count("MAILRING_BAD_TAG")
    w, rec = watcher()
    for i in range(300):
        junk = mail([f"v1.{'A' * 11}.{int(now)}.voice.{'B' * 22}"], link=link_of(os.urandom(32)))
        w.consider(now, *parts(junk))
    check("flood: no ring, no peek", not rec.rings and not w.server.calls)
    check("flood: the trace is throttled", tools_log().count("MAILRING_BAD_TAG") - before <= 2,
          tools_log().count("MAILRING_BAD_TAG") - before)


# --- the fake IMAP server with IDLE ---------------------------------------------------------------------------------
class RingIMAP(mf.IMAPHandler):
    """mail_fake's IMAP server, plus IDLE (RFC 2177) and the partial fetches of HEADER.FIELDS and TEXT."""

    def handle(self):
        self.send(f"* OK [CAPABILITY {self.store.capabilities}] test server ready")
        while True:
            raw = self.readline()
            if raw is None:
                return
            text = raw.decode("utf-8", "replace")
            if not text.strip():
                continue
            tag, _, rest = text.partition(" ")
            cmd, _, args = rest.partition(" ")
            cmd = cmd.upper()
            if cmd == "UID":
                sub, _, args = args.partition(" ")
                cmd = "UID " + sub.upper()
            if cmd == "IDLE":
                with self.store.lock:
                    self.store.commands.append("IDLE")
                if "IDLE" not in self.store.capabilities.split():
                    self.send(f"{tag} BAD no IDLE here")
                    continue
                if not self.idle(tag):
                    return
                continue
            with self.store.lock:
                self.store.commands.append(cmd if cmd != "LOGIN" else "LOGIN")
                if cmd in ("UID SEARCH", "EXAMINE", "SELECT") and getattr(self, "box", None) is not None:
                    self.notified = len(self.box.msgs)
                try:
                    done = self.command(tag, cmd, args)
                except Exception as e:  # noqa: BLE001
                    self.send(f"{tag} BAD {type(e).__name__}")
                    done = False
            if done:
                return

    def idle(self, tag):
        self.send("+ idling")
        # (as real servers do: a mail that came since the client last looked is told at once, not only later ones)
        known = getattr(self, "notified", len(self.box.msgs) if self.box else 0)
        sock = self.request
        sock.settimeout(0.1)
        buf = b""
        try:
            while b"\n" not in buf:
                with self.store.lock:
                    n = len(self.box.msgs) if self.box else 0
                if n > known:
                    self.send(f"* {n} EXISTS")
                    known = n
                try:
                    chunk = sock.recv(64)
                except (TimeoutError, socket.timeout):
                    continue
                except OSError:
                    return False
                if not chunk:
                    return False
                buf += chunk
        finally:
            try:
                sock.settimeout(None)
            except OSError:
                pass
        self.send(f"{tag} OK IDLE terminated")
        return True

    def hostile(self, tag, args):
        """A hostile server's answers to UID FETCH for the UIDs in store.hostile ({uid: mode}); the others as usual.
        -> True when the connection is to be closed."""
        spec, _, items = args.partition(" ")
        full = "[TEXT]" in items.upper()
        uids = [m["uid"] for m in self.box.msgs]
        for u in mf.uid_set(spec, uids):
            i = uids.index(u)
            m = self.box.msgs[i]
            mode = self.store.hostile.get(u)
            date = mf.imap_date(m["date"])
            if full:
                self.store.fetched.append(u)
            if mode == "bad_date":
                self.send(f'* {i + 1} FETCH (UID {u} INTERNALDATE "17-Xyz-2026 10:00:00 +0000")')
            elif mode == "garbage":
                self.send(f'* {i + 1} FETCH (UID {u} ((((( BODY[ "unterminated \x01 {{x}}'.encode() + b"\r\n")
            elif mode == "huge" and full:
                n = 100000
                self.send(f'* {i + 1} FETCH (UID {u} INTERNALDATE "{date}" BODY[TEXT]<0> {{{n}}}\r\n'.encode()
                          + b"A" * n + b")\r\n")
            elif mode == "flood" and full:
                line = b"* OK " + b"f" * 990 + b"\r\n"
                self.send(line * 5200)
                self.send(f'* {i + 1} FETCH (UID {u} INTERNALDATE "{date}")')
            elif mode == "truncated" and full:
                self.send(f'* {i + 1} FETCH (UID {u} INTERNALDATE "{date}" BODY[TEXT]<0> {{5000}}\r\n'.encode()
                          + b"B" * 100)
                return True
            elif full:
                head = header_fields(m["data"])[:mr.PART_MAX]
                text = body_of(m["data"])[:mr.PART_MAX]
                fields = " ".join(mr.FIELDS)
                self.send(f'* {i + 1} FETCH (UID {u} INTERNALDATE "{date}" '
                          f'BODY[HEADER.FIELDS ({fields})]<0> {{{len(head)}}}\r\n'.encode() + head
                          + f" BODY[TEXT]<0> {{{len(text)}}}\r\n".encode() + text + b")\r\n")
            else:
                self.send(f'* {i + 1} FETCH (UID {u} INTERNALDATE "{date}")')
        self.send(f"{tag} OK UID FETCH done")
        return False

    def send(self, line):
        if isinstance(line, str):
            line = line.encode() + b"\r\n"
        try:
            self.wfile.write(line)
        except OSError:
            pass

    def command(self, tag, cmd, args):
        up = args.upper()
        if cmd == "UID FETCH" and getattr(self.store, "hostile", None):
            return self.hostile(tag, args)
        if cmd == "UID FETCH" and ("HEADER.FIELDS" in up or "[TEXT]" in up):
            spec, _, items = args.partition(" ")
            uids = [m["uid"] for m in self.box.msgs]
            for u in mf.uid_set(spec, uids):
                i = uids.index(u)
                m = self.box.msgs[i]
                self.store.fetched.append(u)
                if "PEEK" not in items.upper() and not self.readonly:
                    m["flags"].add("\\Seen")
                head = header_fields(m["data"])[:mr.PART_MAX]
                text = body_of(m["data"])[:mr.PART_MAX]
                fields = " ".join(mr.FIELDS)
                self.send(f'* {i + 1} FETCH (UID {u} INTERNALDATE "{mf.imap_date(m["date"])}" '
                          f'BODY[HEADER.FIELDS ({fields})]<0> {{{len(head)}}}\r\n'.encode() + head
                          + f" BODY[TEXT]<0> {{{len(text)}}}\r\n".encode() + text + b")\r\n")
            self.send(f"{tag} OK UID FETCH done")
            return False
        return super().command(tag, cmd, args)


class FakeMail:
    def __init__(self, caps="IMAP4rev1 IDLE"):
        self.store = mf.Store(folders=("INBOX", "Spam"))
        self.store.capabilities = caps
        self.store.fetched = []
        self.srv = mf.TLSServer(RingIMAP, mf.tls_context())
        self.srv.store, self.srv.user, self.srv.password = self.store, ME, PASSWORD
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    @property
    def port(self):
        return self.srv.server_address[1]

    def put(self, raw, date=None, folder="INBOX"):
        return self.store.put(folder, raw, date=time.time() if date is None else date)

    def account(self, password=PASSWORD):
        path = os.path.join(HOME, ".config", "osyr", "mail", "account.json")
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        with open(path, "w") as f:
            json.dump({"address": ME, "name": "Me", "username": ME, "password": password, "imap_host": "127.0.0.1",
                       "imap_port": self.port, "smtp_host": "127.0.0.1", "smtp_port": 1, "smtp_security": "ssl"}, f)
        os.chmod(path, 0o600)

    def stop(self):
        self.srv.shutdown()
        self.srv.server_close()


def run_watcher(rec, server=None):
    w = mr.Watcher(mr.mail_connect, server or Stub(), MY, rec.ring, rec.notice)
    th = threading.Thread(target=w.run, daemon=True)
    th.start()
    return w, th


def imap_cases():
    setup_contacts()
    fresh_state()
    box = FakeMail()
    box.account()
    try:
        c = mr.mail_connect()
        check("connect: TLS with the test authority, logged in", isinstance(c, mr.ImapClient) and c.address == ME
              and c.has_idle)
        v, nxt = c.examine()
        check("connect: INBOX examined read-only", v == 1 and nxt == 1 and "EXAMINE" in box.store.commands
              and "SELECT" not in box.store.commands, box.store.commands)
        c.close()
        # IDLE: an invitation that arrives rings within 2 s
        rec = Rec()
        w, th = run_watcher(rec)
        check("idle: watching", wait(lambda: mr.load_state()["status"].get("mode") == "watching", 10),
              mr.load_state()["status"])
        check("idle: IDLE issued", wait(lambda: "IDLE" in box.store.commands, 5), box.store.commands)
        s = os.urandom(32)
        t0 = time.time()
        uid = box.put(mail([tag(s, time.time())], link=link_of(s)))
        check("idle: rings within 2 s of the mail", wait(lambda: rec.rings, 5) and time.time() - t0 < 2.5,
              f"{time.time() - t0:.1f}s {rec.rings}")
        box.put(mail([], link=link_of(os.urandom(32))))           # an ordinary mail: looked at, nothing
        check("idle: the mail keeps its flags (BODY.PEEK, read-only)", wait(lambda: len(box.store.fetched) >= 2, 5)
              and all("\\Seen" not in m["flags"] for m in box.store.boxes["INBOX"].msgs)
              and "UID STORE" not in box.store.commands and "STORE" not in box.store.commands)
        check("idle: Spam is never read", "Spam" not in json.dumps(box.store.commands))
        box.put(mail([tag(s, time.time())], link=link_of(s)), folder="Spam")
        time.sleep(0.5)
        check("idle: a mail in Spam rings nothing", len(rec.rings) == 1)
        w.shutdown()
        th.join(10)
        check("idle: stops at once", not th.is_alive())
        st = mr.load_state()
        check("state: last UID and UIDVALIDITY kept", st["last_uid"] >= uid and st["uidvalidity"] == 1, st)
        # a restart looks at nothing already looked at
        fetched = len(box.store.fetched)
        rec2 = Rec()
        w, th = run_watcher(rec2)
        check("restart: watching again", wait(lambda: box.store.commands.count("IDLE") >= 2, 10))
        check("restart: nothing fetched twice, nothing rung", len(box.store.fetched) == fetched and not rec2.rings,
              box.store.fetched)
        w.shutdown()
        th.join(10)
        # UIDVALIDITY changes: old mails come again as new UIDs; the seen-set keeps them from ringing twice
        box.store.boxes["INBOX"].uidvalidity = 7
        rec3 = Rec()
        w, th = run_watcher(rec3)
        check("uidvalidity: looked at again", wait(lambda: mr.load_state()["uidvalidity"] == 7, 10))
        time.sleep(0.5)
        check("uidvalidity: no second ring", not rec3.rings, rec3.rings)
        check("uidvalidity: traced", "MAILRING_UIDVALIDITY" in tools_log())
        w.shutdown()
        th.join(10)
        # IDLE is issued again when its time is up
        old_idle = mr.IDLE_S
        mr.IDLE_S = 0.5
        n0 = box.store.commands.count("IDLE")
        w, th = run_watcher(Rec())
        check("idle: issued again after its time", wait(lambda: box.store.commands.count("IDLE") >= n0 + 3, 10))
        w.shutdown()
        th.join(10)
        mr.IDLE_S = old_idle
        # traces and state: no password, no address, no link
        log = tools_log() + open(mr.state_path()).read()
        mail_log = os.path.join(HOME, ".local", "state", "falken", "mail.log")
        log += open(mail_log).read() if os.path.exists(mail_log) else ""
        check("traces hold no password, address or link", PASSWORD not in log and ME not in log and "#v1." not in log
              and "example.org" not in log)
    finally:
        box.stop()


def catchup_cases():
    setup_contacts()
    fresh_state()
    box = FakeMail()
    box.account()
    try:
        now = time.time()
        old_uids = [box.put(mail([], link=link_of(os.urandom(32))), date=now - 7200) for _ in range(5)]
        many = [box.put(mail([], link=link_of(os.urandom(32))), date=now - 60) for _ in range(55)]
        s = os.urandom(32)
        stale_uid = box.put(mail([tag(s, now - 400)], link=link_of(s)), date=now - 400)
        s2 = os.urandom(32)
        fresh_uid = box.put(mail([tag(s2, now - 10)], link=link_of(s2)), date=now - 10)
        rec = Rec()
        w, th = run_watcher(rec)
        check("catch-up: done", wait(lambda: mr.load_state()["last_uid"] == fresh_uid, 10), mr.load_state()["last_uid"])
        check("catch-up: at most the newest 50 fetched", len(box.store.fetched) <= mr.CATCHUP_MAX
              and not set(box.store.fetched) & set(old_uids + many[:7]), len(box.store.fetched))
        check("catch-up: the fresh one rings", wait(lambda: len(rec.rings) == 1, 5) and rec.rings[0]["s"] == s2)
        check("catch-up: the stale one is a missed call", stale_uid in box.store.fetched
              and any("Missed call" in t for t, _ in rec.notes), rec.notes)
        w.shutdown()
        th.join(10)
        # mails older than an hour are skipped without their bodies
        fresh_state()
        box.store.fetched.clear()
        for _ in range(3):
            box.put(mail([], link=link_of(os.urandom(32))), date=now - 3 * 3600)
        st = mr.load_state()
        st["uidvalidity"], st["last_uid"] = 1, fresh_uid
        mr.save_state(st)
        w, th = run_watcher(Rec())
        check("catch-up: nothing older than an hour fetched", wait(lambda: mr.load_state()["last_uid"] > fresh_uid, 10)
              and box.store.fetched == [], box.store.fetched)
        w.shutdown()
        th.join(10)
    finally:
        box.stop()


def poll_cases():
    setup_contacts()
    fresh_state()
    box = FakeMail(caps="IMAP4rev1")
    box.account()
    old = mr.POLL_S
    mr.POLL_S = 0.5
    try:
        rec = Rec()
        w, th = run_watcher(rec)
        check("no IDLE: polling", wait(lambda: mr.load_state()["status"].get("mode") == "polling", 10))
        check("no IDLE: says so in status", wait(lambda: mc.status_data(active=True)["state"] == "polling", 5)
              and "every minute" in mc.status_cmd(lambda *a: True).text)
        s = os.urandom(32)
        box.put(mail([tag(s, time.time())], link=link_of(s)))
        check("no IDLE: rings at the next look", wait(lambda: rec.rings, 5))
        check("no IDLE: a look every POLL_S, never IDLE", wait(lambda: box.store.commands.count("NOOP") >= 2, 5)
              and "IDLE" not in box.store.commands, box.store.commands)
        check("no IDLE: traced", "MAILRING_NO_IDLE" in tools_log())
        w.shutdown()
        th.join(10)
    finally:
        mr.POLL_S = old
        box.stop()


def connect_fail_cases():
    setup_contacts()
    fresh_state()
    box = FakeMail()
    try:
        box.account(password="wrong-" + PASSWORD)
        try:
            mr.mail_connect()
            got = None
        except mr.MailringError as e:
            got = e.code
        check("a refused login: MAILRING_LOGIN", got == "MAILRING_LOGIN", got)
        w = mr.Watcher(mr.mail_connect, Stub(), MY, Rec().ring, Rec().notice)
        th = threading.Thread(target=w.run, daemon=True)
        th.start()
        check("refused login: status not connected", wait(lambda: mr.load_state()["status"].get("code") == "MAILRING_LOGIN", 10))
        w.shutdown()
        th.join(10)
        check("refused login: stops at once", not th.is_alive())
        box.account()
        other = "/etc/ssl/certs/ca-certificates.crt"     # (real authorities: none of them signed the test certificate)
        os.environ["MAIL_CA_FILE"] = other if os.path.exists(other) else os.path.join(HOME, "no-such-ca.pem")
        try:
            mr.mail_connect()
            got = None
        except mr.MailringError as e:
            got = e.code
        check("a certificate that does not check: never logged in", got in ("MAILRING_CERT", "MAILRING_CONNECT")
              and box.store.logins == 0, (got, box.store.logins))
        os.environ["MAIL_CA_FILE"] = mf.CERT
        # an account file others can read is not used
        path = os.path.join(HOME, ".config", "osyr", "mail", "account.json")
        os.chmod(path, 0o644)
        try:
            mr.mail_connect()
            got = None
        except mr.MailringError as e:
            got = e.code
        check("an account file readable by others: not used", got == "MAILRING_NO_ACCOUNT", got)
        os.chmod(path, 0o600)
        check("traces: no password", PASSWORD not in tools_log())
    finally:
        os.environ["MAIL_CA_FILE"] = mf.CERT
        box.stop()


# --- ringing: the own listener, the hand-off, the identity proof -----------------------------------------------------
def ring_cases():
    setup_contacts()
    fresh_state()
    srv = pv.Server(URL)
    pv.open_box(srv, MY)
    lrun = os.path.join(HOME, "run-own")
    notes = []
    ringer = mr.Ringer(srv, MY, run=lrun, helper=helper(), notice=lambda t, b, tag: notes.append((t, b)), answer_s=20,
                       peek_every=0.3)
    w = mr.Watcher(None, srv, MY, ringer, lambda *a: None)
    w.address = ME

    def caller(holder=BEA, on_idok=None):
        """on_idok: what the caller does instead of sending its proof ("drop": nothing, a late proof; "hangup")."""
        room = pv.make_room(srv)
        sa = pv.Session("a", room["s"], cap=room["cap"], name="Me", server=srv, helper=helper(),
                        run=os.path.join(HOME, f"run-caller-{time.time_ns()}"), notice=lambda *a: None,
                        identity=pv.identity_for(pv.card_string(MY), holder))
        if on_idok:
            send = sa.peer.send_signal

            def no_proof(msg):
                if isinstance(msg, dict) and msg.get("t") == "idok":
                    if on_idok == "hangup":
                        threading.Thread(target=sa.peer.hangup, daemon=True).start()
                    return None
                return send(msg)
            sa.peer.send_signal = no_proof
        out = {}
        th = threading.Thread(target=lambda: out.__setitem__("a", sa.run()), daemon=True)
        th.start()
        return room, sa, th, out

    # own listener: rings, the socket answers, the identity is proven, verified
    room, sa, ta, out = caller()
    now = time.time()
    code = w.consider(now, *parts(mail([tag(room["s"], now)], link=room["link"])))
    check("own: rings", code == "MAILRING_RING" and wait(lambda: ringer.listener and ringer.listener.pending), code)
    check("own: the notice names the verified contact", wait(lambda: notes) and notes[-1][0] == "Private call from Bea · verified contact"
          and "invitation by mail" in notes[-1][1], notes[-1:])
    sock = store.private_socket(lrun)
    check("own: control socket 0600", os.path.exists(sock) and stat.S_IMODE(os.stat(sock).st_mode) == 0o600)
    check("own: osyr call status sees it ringing", wait(lambda: store.in_call(store.read_private(lrun)) == "ringing"))
    res = pv.request("answer", lrun)
    check("own: answered", res and res.get("ok"), res)
    lst = ringer.listener
    check("own: the call is active", wait(lambda: lst.session is not None and lst.session.state == "active", 20))
    check("own: identity proven, verified contact", wait(lambda: lst.session is not None and lst.session.trust == "verified", 10),
          lst.session and lst.session.trust)
    pv.request("hangup", lrun)
    ta.join(15)
    ringer.thread.join(30)
    check("own: socket and state gone after the call", not os.path.exists(sock)
          and not os.path.exists(store.private_state_file(lrun)))
    # (the listener's own record is written when its side of the call closes, which can be after the caller's: wait for it)
    def own_history():
        return any(h.get("via") == "mail" and h["answered"] and h["dir"] == "in" for h in store.history(10))
    check("own: history says by mail, answered", wait(own_history, 20), store.history(10))

    # the caller hangs up while it rings: peek says gone, the ring stops
    room, sa, ta, out = caller()
    now = time.time()
    w.consider(now, *parts(mail([tag(room["s"], now)], link=room["link"])))
    check("gone: ringing", wait(lambda: ringer.listener.pending))
    sa.finish()
    ta.join(15)
    check("gone: the ring stops within seconds", wait(lambda: ringer.listener.pending is None, 15))
    ringer.thread.join(15)
    check("gone: said so", ringer.listener.last == "gone" and "MAILRING_GONE" in tools_log(), ringer.listener.last)

    # refuse: the room is ended at once (the caller is told)
    room, sa, ta, out = caller()
    now = time.time()
    w.consider(now, *parts(mail([tag(room["s"], now)], link=room["link"])))
    wait(lambda: ringer.listener.pending)
    pv.request("hangup", lrun)
    ta.join(20)
    ringer.thread.join(15)
    check("refused: the caller learns at once", sa.reason in ("GONE", "EXPIRED", "ended_other", "ended"), sa.reason)

    # an impostor (someone with this device's card and the link, but not Bea's key): the call ends, keys go
    fresh_state()
    w = mr.Watcher(None, srv, MY, ringer, lambda *a: None)
    w.address = ME
    impostor = new_card("bea?")
    room, sa, ta, out = caller(holder=impostor)
    now = time.time()
    code = w.consider(now, *parts(mail([tag(room["s"], now)], link=room["link"])))
    check("proof failed: it rang", code == "MAILRING_RING" and wait(lambda: ringer.listener.pending), code)
    check("proof failed: answered", (pv.request("answer", lrun) or {}).get("ok"))
    ringer.thread.join(40)
    ta.join(20)
    check("proof failed: the call ended", ringer.listener.session is None and not ringer.thread.is_alive(),
          ringer.listener.last)
    check("proof failed: the caller saw it", out.get("a") in ("IDENTITY_FAILED", "ended_other", "GONE"), out)
    check("proof failed: Bea's pair keys deleted", fp(BEA) not in rk.load()["cards"], list(rk.load()["cards"]))
    check("proof failed: traced", "MAILRING_PROOF_FAILED" in tools_log())
    check("proof failed: the identity alarm shown", any("could not prove it is Bea" in b for _, b in notes), notes[-3:])
    check("proof failed: rtc says a wrong proof came", ringer.listener.last == "answered")
    setup_contacts()

    # a proof that never came is no wrong proof: the keys stay, no alarm, "ended before it was verified"
    def unproven(label, on_idok=None, server=None, id_s=None):
        fresh_state()
        setup_contacts()
        del notes[:]
        before = tools_log().count("MAILRING_PROOF_FAILED")
        r = mr.Ringer(server or srv, MY, run=lrun, helper=helper(), notice=lambda t, b, tag: notes.append((t, b)),
                      answer_s=20, peek_every=0.3)
        w3 = mr.Watcher(None, server or srv, MY, r, lambda *a: None)
        w3.address = ME
        if server is not None:
            server.ringer = r
        old_id = rtc.ID_S
        if id_s:
            rtc.ID_S = id_s
        try:
            room, sa, ta, out = caller(on_idok=on_idok)
            now = time.time()
            code = w3.consider(now, *parts(mail([tag(room["s"], now)], link=room["link"])))
            check(f"{label}: it rang", code == "MAILRING_RING" and wait(lambda: r.listener and r.listener.pending), code)
            pv.request("answer", lrun)
            r.thread.join(60)
            ta.join(20)
            sess_last = r.listener.last
        finally:
            rtc.ID_S = old_id
            try:
                sa.finish()
            except Exception:  # noqa: BLE001
                pass
        check(f"{label}: the call ended", not r.thread.is_alive(), sess_last)
        check(f"{label}: Bea's pair keys stay", fp(BEA) in rk.load()["cards"], list(rk.load()["cards"]))
        check(f"{label}: no identity alarm", not any("could not prove" in b for _, b in notes)
              and tools_log().count("MAILRING_PROOF_FAILED") == before, notes)
        check(f"{label}: 'ended before it was verified'", any("ended before it was verified" in b for _, b in notes), notes)

    unproven("late proof (none within ID_S)", on_idok="drop", id_s=3)
    unproven("caller hangs up before its proof", on_idok="hangup")

    class ForgedEnd:
        """The call server, except that once the ringing side has the handshake's code and not yet the proof,
        room.recv for side b says the room ended (what an operator can always send)."""

        def __init__(self, real):
            self.real, self.url, self.ringer, self.fired = real, real.url, None, False

        def call(self, op, timeout=35, **body):
            lst = self.ringer.listener if self.ringer else None
            sess = lst.session if lst else None
            if op == "room.recv" and body.get("side") == "b" and sess is not None and sess.code is not None \
                    and sess.trust == "pending":
                self.fired = True
                return {"r": "ok", "msgs": [], "ended": True}
            return self.real.call(op, timeout=timeout, **body)
    forged = ForgedEnd(srv)
    unproven("the server forges 'ended' after the handshake", server=forged)
    check("the forged end did happen", forged.fired)
    setup_contacts()

    # hand-off: the card listener (osyr-call-ring) runs: the ring goes to it, one ringing owner
    fresh_state()
    hrun = os.path.join(HOME, "run-handoff")
    hnotes = []
    card_listener = pv.Listener(server=srv, helper=helper(), run=hrun, card=MY,
                                notice=lambda t, b, tag: hnotes.append((t, b)), answer_s=20, peek_every=0.3)
    card_listener.control = pv.Control(card_listener.handle, hrun)
    card_listener.write_idle()
    ringer2 = mr.Ringer(srv, MY, run=hrun, helper=helper(), notice=lambda *a: None)
    ringer2.own_pid = -1          # (the card listener is another process on a real system)
    w2 = mr.Watcher(None, srv, MY, ringer2, lambda *a: None)
    w2.address = ME
    room, sa, ta, out = caller()
    now = time.time()
    code = w2.consider(now, *parts(mail([tag(room["s"], now)], link=room["link"])))
    check("hand-off: handed to the card listener", code == "MAILRING_RING" and wait(lambda: card_listener.pending)
          and ringer2.listener is None, code)
    check("hand-off: its notice", wait(lambda: hnotes) and "verified contact" in hnotes[-1][0], hnotes)
    # a second invitation while it rings: busy, a missed call, never a second ringer
    room2 = pv.make_room(srv)
    rec_notes = []
    w2.notice = lambda t, b, tag: rec_notes.append((t, b))
    code2 = w2.consider(now, *parts(mail([tag(room2["s"], now)], link=room2["link"])))
    check("hand-off: busy while ringing -> missed", code2 == "MAILRING_BUSY" and rec_notes, code2)
    pv.request("answer", hrun)
    check("hand-off: answered, verified", wait(lambda: card_listener.session is not None
                                               and card_listener.session.trust == "verified", 20))
    pv.request("hangup", hrun)
    ta.join(15)
    wait(lambda: card_listener.session is None and card_listener.pending is None, 15)
    again = pv.request("ring_mail", hrun, s=cc.link_string(room["s"]), fp=fp(BEA), kind="voice", t=int(now))
    check("hand-off: the same room again is refused (the listener's own seen-set)",
          again and again.get("code") == "CALL_BAD_RING" and card_listener.pending is None, again)
    # what the listener takes from a hand-off: only a fresh ring of a verified card
    s = os.urandom(32)
    bad = [{"s": cc.link_string(s), "fp": fp(new_card("z")), "kind": "voice", "t": int(time.time())},
           {"s": cc.link_string(s), "fp": fp(BEA), "kind": "voice", "t": int(time.time()) - 600},
           {"s": cc.link_string(s), "fp": fp(BEA), "kind": "fax", "t": int(time.time())},
           {"s": "v1.short", "fp": fp(BEA), "kind": "voice", "t": int(time.time())},
           {"s": cc.link_string(s), "fp": fp(BEA), "kind": "voice", "t": str(int(time.time()))},
           {"s": cc.link_string(s), "fp": fp(BEA), "kind": "voice", "t": int(time.time()), "name": "Bank"}]
    got = [pv.request("ring_mail", hrun, **b) for b in bad[:5]]
    check("hand-off: refuses an unverified card, an old ring, odd shapes",
          all(g and g.get("code") == "CALL_BAD_RING" for g in got) and card_listener.pending is None, got)
    info = mr.handoff_info(bad[5])
    check("hand-off: the name never comes from the message", info and info["name"] == "Bea", info and info["name"])
    # another user's process (peer credentials): not answered
    real = pv.peer_uid
    pv.peer_uid = lambda conn: os.getuid() + 1
    try:
        res, why = pv.ask("ring_mail", hrun, s=cc.link_string(s), fp=fp(BEA), kind="voice", t=int(time.time()))
    finally:
        pv.peer_uid = real
    check("hand-off: another uid is not answered", res is None and card_listener.pending is None, (res, why))
    check("peer credentials read", pv.peer_uid(socket.socketpair()[0]) == os.getuid())
    card_listener.control.close()
    os.unlink(store.private_state_file(hrun))

# --- a hostile mail server: nothing it sends ends the watcher (review 2, must 1 and should 3) ------------------------
def hostile_cases():
    setup_contacts()
    fresh_state()
    box = FakeMail()
    box.account()
    box.store.hostile = {}
    old = mr.BACKOFF, mr.LIMITS
    mr.BACKOFF, mr.LIMITS = (0.3, 1), ((20, 600),)       # (five rings from Bea here: not what is tested)
    rec = Rec()
    try:
        w, th = run_watcher(rec)
        check("hostile: watching", wait(lambda: "IDLE" in box.store.commands, 10))
        for mode in ("bad_date", "garbage", "huge", "flood", "truncated"):
            n_before = len(rec.rings)
            logins = box.store.commands.count("LOGIN")
            bad_uid = box.put(mail([], link=link_of(os.urandom(32))))
            box.store.hostile[bad_uid] = mode
            if mode == "truncated":
                # (a connection cut in the middle of an answer is the network's: the mail is asked for again;
                # the watcher lives on and reconnects; then the server answers properly)
                check(f"hostile {mode}: reconnects, never ends",
                      wait(lambda: box.store.commands.count("LOGIN") > logins, 10) and th.is_alive(),
                      box.store.commands[-6:])
                del box.store.hostile[bad_uid]
            s = os.urandom(32)
            good_uid = box.put(mail([tag(s, time.time())], link=link_of(s)))
            check(f"hostile {mode}: the watcher lives on", th.is_alive())
            check(f"hostile {mode}: a later invitation rings", wait(lambda: len(rec.rings) > n_before, 15),
                  (mode, mr.load_state()["status"], mr.load_state()["last_uid"], bad_uid, good_uid))
            # (the UID is saved after the ring is handed on: wait for it, a loaded machine shows the gap)
            check(f"hostile {mode}: the bad mail is behind (last UID)",
                  wait(lambda: mr.load_state()["last_uid"] >= good_uid, 10), mr.load_state()["last_uid"])
        log = tools_log()
        check("hostile: an oversized answer is MAILRING_TOO_BIG", "MAILRING_TOO_BIG" in log)
        check("hostile: traces hold nothing of the server's strings", "Xyz" not in log and "fff" not in log)
        w.shutdown()
        th.join(10)
        check("hostile: stops at once", not th.is_alive())
    finally:
        mr.BACKOFF, mr.LIMITS = old
        box.stop()
    # the demo of the review: a stub connection with an unknown month, through the real ImapClient
    fresh_state()

    class Conn:
        capabilities = ("IMAP4REV1",)

        def __init__(self):
            self.untagged_responses = {}

        def select(self, box, readonly=False):
            return "OK", [b"1"]

        def response(self, name):
            return name, [b"1"]

        def uid(self, cmd, *a):
            if cmd == "SEARCH":
                return "OK", [b"5"]
            return "OK", [b'1 (UID 5 INTERNALDATE "17-Xyz-2026 10:00:00 +0000")']

        def noop(self):
            return "OK", [b""]

        def logout(self):
            pass
    check("parse_internaldate: an unknown month is None", mr.parse_internaldate(b'INTERNALDATE "17-Xyz-2026 10:00:00 +0000"')
          is None and mr.parse_internaldate(b'INTERNALDATE "99-Dec-99999 99:99:99 +9999"') is None)
    check("fetch_parts: anything at all", mr.fetch_parts([(b"1 (UID 5 BODY[TEXT] {3}", None), 7, None, (b"x",), b"("])
          == {} or isinstance(mr.fetch_parts([7]), dict))
    old_poll = mr.POLL_S
    mr.POLL_S = 0.2
    w = mr.Watcher(lambda: mr.ImapClient(Conn(), ME), Stub(), MY, Rec().ring, Rec().notice)
    th = threading.Thread(target=w.run, daemon=True)
    th.start()
    check("unknown month: the UID is passed, the watcher lives", wait(lambda: mr.load_state()["last_uid"] == 5, 5)
          and th.is_alive())
    w.shutdown()
    th.join(5)
    mr.POLL_S = old_poll
    # untagged answers do not pile up
    tidy = mr.ImapClient(Conn(), ME)
    tidy.conn.untagged_responses.update({"OK": [b"x"] * 1000, "EXISTS": [b"3"], "RECENT": [b"1"]})
    tidy._tidy()
    check("untagged answers dropped after a command (EXISTS remembered)", tidy.conn.untagged_responses == {"EXISTS": [b"1"]})
    # a session that worked a while starts the backoff again; sessions that keep dying young let it grow
    fresh_state()
    lived = [0.0]

    class Breaks(Conn):
        def uid(self, cmd, *a):
            lived[0] += step[0]                    # (the session's life, on the watcher's clock)
            raise OSError("connection reset")      # (right after INBOX was examined)
    step = [mr.SESSION_OK_S]
    w = mr.Watcher(lambda: mr.ImapClient(Breaks(), ME), Stub(), MY, Rec().ring, Rec().notice,
                   clock=lambda: time.time() + lived[0])
    waits = []

    def fake_wait(t):
        waits.append(t)
        if len(waits) >= 6:
            w.stop.set()
        return w.stop.is_set()
    w.stop.wait = fake_wait
    w.run()
    sessions = [x for x in waits if x == mr.BACKOFF[0]]
    check("backoff: reset after a session that examined INBOX and lived", len(sessions) == len(waits) == 6, waits)
    fresh_state()
    step[0] = 1                                    # (each session dies a second after it began)
    w = mr.Watcher(lambda: mr.ImapClient(Breaks(), ME), Stub(), MY, Rec().ring, Rec().notice,
                   clock=lambda: time.time() + lived[0])
    waits = []
    w.stop.wait = fake_wait
    w.run()
    check("backoff: grows when sessions keep dying young", waits == [30, 60, 120, 240, 480, 900], waits)
    fresh_state()

    def never():
        raise mr.MailringError("MAILRING_CONNECT")
    w = mr.Watcher(never, Stub(), MY, Rec().ring, Rec().notice)
    waits = []
    w.stop.wait = fake_wait
    w.run()
    check("backoff: grows while no connection works", waits[:4] == [30, 60, 120, 240], waits)
    k = mr.ImapClient(SimpleNamespace(sock=socket.socket(), untagged_responses={}), ME)
    check("TCP keepalive on the mailbox socket", k.conn.sock.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE) == 1
          and k.conn.sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE) == mr.KEEPALIVE[0])
    k.conn.sock.close()


# --- the phone's review (R3): what the server sends before the login is bounded too ------------------------------------
def prelogin_cases():
    import socketserver
    fresh_state()

    class Greedy(socketserver.StreamRequestHandler):
        """A server that announces a 200 kB literal: in its greeting, or in its CAPABILITY answer."""
        def handle(self):
            where = self.server.where
            try:
                if where == "greeting":
                    self.wfile.write(b"* OK {200000}\r\n")
                    self.wfile.write(b"x" * 200000 + b"\r\n")
                    return
                self.wfile.write(b"* OK ready\r\n")
                line = self.rfile.readline()
                tag = line.split(b" ", 1)[0]
                self.wfile.write(b"* CAPABILITY IMAP4rev1 {200000}\r\n" + b"x" * 200000 + b"\r\n")
                self.wfile.write(tag + b" OK done\r\n")
                self.rfile.readline()
            except OSError:
                pass
    for where in ("greeting", "capability"):
        srv = mf.TLSServer(Greedy, mf.tls_context())
        srv.where = where
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        path = os.path.join(HOME, ".config", "osyr", "mail", "account.json")
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        with open(path, "w") as f:
            json.dump({"address": ME, "name": "Me", "username": ME, "password": PASSWORD, "imap_host": "127.0.0.1",
                       "imap_port": srv.server_address[1], "smtp_host": "127.0.0.1", "smtp_port": 1,
                       "smtp_security": "ssl"}, f)
        os.chmod(path, 0o600)
        reads = []
        real_guard = mr._guard

        def spy(conn):
            reads.append(type(conn).__name__)
            return real_guard(conn)
        mr._guard = spy
        try:
            mr.mail_connect()
            code = None
        except mr.MailringError as e:
            code = e.code
        finally:
            mr._guard = real_guard
            srv.shutdown()
            srv.server_close()
        check(f"before login ({where}): an oversized literal is MAILRING_TOO_BIG, never read", code == "MAILRING_TOO_BIG",
              (code, reads))
        check(f"before login ({where}): guarded from the greeting on", reads[:1] == ["Guarded"], reads)
    # a connection guarded twice counts each byte once (mail_connect's, then ImapClient's own)
    conn = SimpleNamespace(read=lambda n: b"x" * n, readline=lambda: b"y\r\n", sock=None, untagged_responses={})
    mr._guard(conn)
    first = conn.read
    mr.ImapClient(conn, ME)
    check("the guard is put on once", conn.read is first)


# --- the review's other notes: midnight, clock, state, hung listener --------------------------------------------------
def notes_cases():
    setup_contacts()

    def at(hour, minute=30):
        lt = list(time.localtime())
        lt[3], lt[4], lt[5] = hour, minute, 0
        return time.mktime(tuple(lt[:8]) + (-1,))

    for hour, want in ((23, "MAILRING_QUIET"), (3, "MAILRING_QUIET"), (6, "MAILRING_QUIET"), (7, "MAILRING_RING"),
                       (12, "MAILRING_RING"), (22, "MAILRING_RING")):
        fresh_state(hours=[23, 7])
        now = at(hour)
        w, rec = watcher(now=now)
        s = os.urandom(32)
        code = w.consider(now, *parts(mail([tag(s, now)], link=link_of(s))))
        check(f"quiet hours 23-7 at {hour}:30 -> {want}", code == want, code)
    # this computer's clock 5 minutes behind: a genuine invitation is a missed call, and status says why
    fresh_state()
    now = time.time()
    w, rec = watcher(now=now - 300)
    s = os.urandom(32)
    code = w.consider(now, *parts(mail([tag(s, now)], link=link_of(s))))
    check("clock behind: a missed call, not nothing", code == "MAILRING_CLOCK" and not rec.rings and not w.server.calls
          and rec.notes and "Missed call from Bea" in rec.notes[0][0], (code, rec.notes))
    s = os.urandom(32)
    w.consider(now, *parts(mail([tag(s, now)], link=link_of(s))))
    w.set_status("watching")
    d = mc.status_data(active=True)
    check("clock behind: status says the clock may be wrong", "clock may be wrong" in d.get("clock", ""), d)
    check("clock behind: in the status text", "clock may be wrong" in mc.status_cmd(lambda *a: True).text)
    fresh_state()
    w, rec = watcher()
    check("a good clock: no clock note", "clock" not in mc.status_data(active=True))
    # BAD_TIME (sender ahead of the provider's receipt) twice: the note too
    s = os.urandom(32)
    w.consider(now - 200, *parts(mail([tag(s, now)], link=link_of(s))))
    s = os.urandom(32)
    w.consider(now - 200, *parts(mail([tag(s, now)], link=link_of(s))))
    check("BAD_TIME repeated: status notes the clock", "clock" in mc.status_data(active=True))

    # the state file cannot be written: rings go on, traced, and closed_before keeps a restart from replays
    fresh_state()
    real_save = mr.save_state

    def broken(st):
        raise OSError("disk full")
    mr.save_state = broken
    try:
        w, rec = watcher()
        s = os.urandom(32)
        raw = mail([tag(s, now - 5)], link=link_of(s))
        code = w.consider(now, *parts(raw))
        check("state write failure: still rings", code == "MAILRING_RING", code)
        check("state write failure: traced", "MAILRING_STATE_WRITE_FAILED" in tools_log())
        check("state write failure: replay in this process is seen", w.consider(now, *parts(raw)) == "MAILRING_SEEN")
    finally:
        mr.save_state = real_save
    w.set_status("watching")
    check("state write failure: status says so", "state file" in mc.status_data(active=True).get("state_file", ""))
    w2, rec2 = watcher()
    check("state write failure, then a restart: no replay (fail closed)", w2.consider(now, *parts(raw)) == "MAILRING_SEEN"
          and not rec2.rings)
    # a corrupt or oversized state file: fail closed, and say so
    for label, data in (("corrupt", b"{not json"), ("oversized", b"{" + b" " * (1 << 20) + b"}"), ("a list", b"[1]")):
        fresh_state()
        with open(mr.state_path(), "wb") as f:
            f.write(data)
        os.chmod(mr.state_path(), 0o600)
        w, rec = watcher()
        s = os.urandom(32)
        code = w.consider(now + 1, *parts(mail([tag(s, now - 10)], link=link_of(s))))
        check(f"state {label}: an older tag counts as seen", code == "MAILRING_SEEN" and not rec.rings, code)
        s = os.urandom(32)
        later = w.started + 5
        w.clock = lambda: later
        code = w.consider(later, *parts(mail([tag(s, later)], link=link_of(s))))
        check(f"state {label}: a tag after the start rings", code == "MAILRING_RING", code)
        w.set_status("watching")
        check(f"state {label}: status says so", "state file" in mc.status_data(active=True).get("state_file", ""))
        check(f"state {label}: traced", "MAILRING_STATE_BAD" in tools_log())
    fresh_state()

    # a card listener that is there but does not answer: a missed call, not HANDOFF_WAIT per mail
    hrun = os.path.join(HOME, "run-hung")
    os.makedirs(os.path.dirname(store.private_socket(hrun)), mode=0o700, exist_ok=True)
    hung = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    hung.bind(store.private_socket(hrun))
    hung.listen(8)
    store.write_private(store.private_state_file(hrun), json.dumps({"pid": os.getpid(), "call": "idle"}))
    old = mr.HANDOFF_WAIT
    mr.HANDOFF_WAIT = 0.5
    try:
        r = mr.Ringer(Stub(), MY, run=hrun)
        r.own_pid = -1
        w, rec = watcher()
        w.ring = r
        t0 = time.time()
        s = os.urandom(32)
        code = w.consider(now, *parts(mail([tag(s, now)], link=link_of(s))))
        first = time.time() - t0
        t0 = time.time()
        s = os.urandom(32)
        code2 = w.consider(now, *parts(mail([tag(s, now, key=P_CAL, who=CAL)], link=link_of(s))))
        second = time.time() - t0
        check("hung listener: a missed call", code == code2 == "MAILRING_BUSY" and len(rec.notes) == 2, (code, code2))
        check("hung listener: asked once, then left alone", first >= 0.4 and second < 0.3, (first, second))
        check("hung listener: traced", "MAILRING_LISTENER_HUNG" in tools_log())
        check("hung listener: never a second ringer", r.listener is None)
    finally:
        mr.HANDOFF_WAIT = old
        hung.close()
        os.unlink(store.private_socket(hrun))
        os.unlink(store.private_state_file(hrun))


# --- the command --------------------------------------------------------------------------------------------------
def ns(words, json_=True):
    return SimpleNamespace(words=["mailring"] + words, json=json_)


def cli_cases():
    setup_contacts()
    fresh_state(on=False)
    calls = []

    def sysctl(*w):
        calls.append(w)
        return True
    lookup = lambda words: [{"name": "Bea", "emails": ["bea@example.org"], "card": pv.card_string(BEA)}]  # noqa: E731
    r = mc.mailring_cmd(ns(["status"]), systemctl=sysctl)
    check("status: free, off", r.ok and r.data["mailring"] == "off" and r.data["state"] == "off", r.data)
    r = mc.mailring_cmd(ns(["on"]), systemctl=sysctl)
    check("on: the assistant gets USER_ONLY", r.code == "USER_ONLY" and "terminal" in r.hint and not calls
          and not mr.load_settings()["on"], (r.code, r.hint))
    asked = []

    def yes(q):
        asked.append(q)
        return True
    os.makedirs(os.path.join(HOME, ".config", "osyr", "mail"), exist_ok=True)
    acc = os.path.join(HOME, ".config", "osyr", "mail", "account.json")
    if not os.path.exists(acc):
        with open(acc, "w") as f:
            f.write("{}")
    r = mc.mailring_cmd(ns(["on"], json_=False), ask=yes, systemctl=sysctl)
    check("on: at a terminal, after the consent text", r.ok and mr.load_settings()["on"]
          and ("enable", "--now", mc.UNIT) in calls, (r.code, calls))
    check("on: the consent text with the corrected sentence", asked and pv.words("mr_consent_title") in asked[0]
          and "Only while it rings, this device asks our call server" in asked[0]
          and "Nothing is sent to us" not in asked[0], asked[:1])
    check("on: quiet hours offered", len(asked) == 2 and "23:00" in asked[1] and mr.load_settings()["hours"] == [23, 7])
    for lang, wds in pv.WORDS.items():
        check(f"consent text {lang}", all(k in wds for k in ("mr_consent_title", "mr_consent_body", "mr_quiet_offer"))
              and "osyr call mailring off" in wds["mr_consent_body"] and wds["mr_consent_body"].count("\n- ") == 5)
    r = mc.mailring_cmd(ns(["on"], json_=False), ask=lambda q: False, systemctl=sysctl)
    check("on: no -> nothing", r.code == "USER_DECLINED")
    # loosening is the person's; tightening is free
    r = mc.mailring_cmd(ns(["hours", "off"]))
    check("hours off: USER_ONLY for the assistant", r.code == "USER_ONLY" and mr.load_settings()["hours"] == [23, 7])
    r = mc.mailring_cmd(ns(["hours", "0-8"]))
    check("hours 0-8 (fewer quiet hours): USER_ONLY", r.code == "USER_ONLY")
    r = mc.mailring_cmd(ns(["hours", "22-8"]))
    check("hours 22-8 (more quiet hours): free", r.ok and mr.load_settings()["hours"] == [22, 8], r.code)
    r = mc.mailring_cmd(ns(["hours", "9-17"]), ask=lambda q: True)
    check("hours changed by the person", r.ok and mr.load_settings()["hours"] == [9, 17])
    r = mc.mailring_cmd(ns(["hours", "nonsense"]))
    check("hours: bad value", r.code == "USAGE")
    r = mc.mailring_cmd(ns(["mute", "30"]))
    check("mute 30: free", r.ok and mr.load_settings()["mute_until"] > time.time() + 1700)
    r = mc.mailring_cmd(ns(["mute", "5"]))
    check("mute shorter: USER_ONLY", r.code == "USER_ONLY")
    r = mc.mailring_cmd(ns(["mute", "off"]))
    check("mute off while muted: USER_ONLY", r.code == "USER_ONLY" and mr.load_settings()["mute_until"] > time.time())
    r = mc.mailring_cmd(ns(["mute", "120"]))
    check("mute longer: free", r.ok)
    r = mc.mailring_cmd(ns(["mute", "off"], json_=False), ask=lambda q: True)
    check("mute off by the person", r.ok and mr.load_settings()["mute_until"] == 0)
    r = mc.always_cmd(ns(["always", "Bea"]), ["always", "bea"], lookup=lookup)
    check("always: USER_ONLY for the assistant", r.code == "USER_ONLY" and not mr.load_settings()["always"])
    r = mc.always_cmd(ns(["always", "Bea"], json_=False), ["always", "bea"], ask=lambda q: True, lookup=lookup)
    check("always: by the person", r.ok and mr.load_settings()["always"] == [trust._key("Bea")])
    r = mc.always_cmd(ns(["always", "remove", "Bea"]), ["always", "remove", "bea"], lookup=lookup)
    check("always remove: free", r.ok and mr.load_settings()["always"] == [])
    nobody = lambda words: [{"name": "Dan", "emails": ["d@x.org"], "card": ""}]  # noqa: E731
    r = mc.always_cmd(ns(["always", "Dan"], json_=False), ["always", "dan"], ask=lambda q: True, lookup=nobody)
    check("always: only verified contacts", r.code == "MAILRING_NOT_VERIFIED")
    r = mc.mailring_cmd(ns(["status"]), systemctl=sysctl)
    check("status: no address or name in it", r.ok and "example" not in json.dumps(r.data) and "Bea" not in json.dumps(r.data),
          r.data)
    r = mc.mailring_cmd(ns(["off"]), systemctl=sysctl)
    check("off: free, the unit stops", r.ok and not mr.load_settings()["on"] and ("disable", "--now", mc.UNIT) in calls)
    r = mc.mailring_cmd(ns(["what"]))
    check("usage", r.code == "USAGE")
    # through the call command's own parser and the chat's list of actions that need no generic question
    check("osyr call mailring is an action", ccli.action_of(["mailring", "on"])[0] == "mailring")
    chat = open(os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "bin", "osyr-chat")).read()
    block = chat[chat.index("CALL_NO_QUESTION = ("):chat.index("def call_action")]
    check("osyr-chat: mailring asks itself (USER_ONLY inside)", '"mailring"' in block)
    # the watcher stops when turned off
    fresh_state(on=False)
    check("main: off -> exits 0, nothing watched", mr.main() == 0 and "MAILRING_OFF" in tools_log())


# --- files, the unit, the module -----------------------------------------------------------------------------------
def files_cases():
    fresh_state()
    w, _ = watcher()
    w.set_status("watching")
    for p in (mr.settings_path(), mr.state_path()):
        check(f"mode 0600: {os.path.basename(os.path.dirname(p))}/{os.path.basename(p)}",
              stat.S_IMODE(os.stat(p).st_mode) == 0o600)
        check(f"folder 0700: {os.path.dirname(p)[-20:]}", stat.S_IMODE(os.stat(os.path.dirname(p)).st_mode) == 0o700)
    fd = mr.single()
    check("one watcher per person", fd is not None and mr.single() is None)
    lock = os.path.join(trace.state_dir(), "mailring.lock")
    check("lock 0600", stat.S_IMODE(os.stat(lock).st_mode) == 0o600)
    os.close(fd)
    os.chmod(mr.state_path(), 0o600)
    link = mr.state_path() + ".link"
    os.symlink(mr.state_path(), link)
    check("state never read through a link", mr._read_json(link) == {})
    os.unlink(link)
    unit = open(os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "systemd", "user",
                             "osyr-mail-ring.service")).read()
    for line in ("ConditionPathExists=%h/.config/osyr/mail/account.json",
                 "ConditionPathExists=%h/.config/osyr/call/secrets/private.json", "Restart=on-failure", "RestartSec=30",
                 "RestartMaxDelaySec=", "LimitCORE=0", "NoNewPrivileges=yes", "ExecStart=/usr/lib/osyr/osyr-mail-ring",
                 "WantedBy=default.target"):
        check(f"unit: {line}", line in unit)
    ring_unit = open(os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "systemd", "user",
                                  "osyr-call-ring.service")).read()
    check("unit: the call listener's hardening lines too", all(x in unit for x in re.findall(r"^(?:LimitCORE|NoNewPrivileges)=.*$",
                                                                                         ring_unit, re.M)))
    entry = os.path.join(LIB, "osyr-mail-ring")
    src = open(entry).read()
    check("entry: executable, named, not dumpable", os.access(entry, os.X_OK) and 'procname.own("osyr-mail-ring")' in src
          and "secure.harden(" in src and src.startswith("#!/usr/bin/python3 -I"))
    mod = open(os.path.join(LIB, "osyr", "call", "mailring.py")).read()
    top = [x for x in mod.splitlines() if re.match(r"(import|from) ", x)]
    check("module: no systemd or desktop import at module level (the phone reuses it)",
          not any(re.search(r"notify|subprocess|systemd|dbus|wayland|camera|media", x) for x in top), top)


def main():
    try:
        pipeline_cases()
        limit_cases()
        policy_cases()
        robustness_cases()
        imap_cases()
        catchup_cases()
        poll_cases()
        connect_fail_cases()
        ring_cases()
        hostile_cases()
        prelogin_cases()
        notes_cases()
        cli_cases()
        files_cases()
    finally:
        SERVER.terminate()
        try:
            SERVER.wait(10)
        except subprocess.TimeoutExpired:
            SERVER.kill()
    if FAILED:
        print(f"{len(FAILED)} of {TOTAL} mailring checks failed: {', '.join(FAILED)}")
        return 1
    print(f"mailring: {TOTAL} checks ok (python {sys.version.split()[0]})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
