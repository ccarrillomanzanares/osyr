#!/usr/bin/env python3
"""OSYR — calls (osyr call, osyr-calld) against a fake baresip.

Usage: tests/call_cases.py     prints the cases that fail; exit code 1 if any.

The fake speaks baresip's control protocol (ctrl_tcp: JSON in netstrings) on a Unix socket, as the
patched module does on the image; it records the commands and sends the events a real baresip sends
(their shapes copied from baresip 4.13 on 8 Dec 2026). Nothing makes a real call.
"""
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import socket
import stat
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
import threading
import time
import types

HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-call-"))
RUN = os.path.join(HOME, "run")
os.makedirs(RUN, mode=0o700)
os.environ.update(HOME=HOME, XDG_CONFIG_HOME=os.path.join(HOME, ".config"), XDG_DATA_HOME=os.path.join(HOME, ".local/share"),
                  XDG_STATE_HOME=os.path.join(HOME, ".local/state"), XDG_RUNTIME_DIR=RUN, LANG="es_ES.UTF-8")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
sys.path.insert(0, os.path.join(OVERLAY, "usr", "lib", "osyr"))
from osyr.call import cli as ccli, contacts as ct, ctrl, daemon, store  # noqa: E402
from osyr import trace  # noqa: E402

FAILED = []
TOTAL = 0


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


# --- A fake baresip ----------------------------------------------------------------------------------

class FakeBaresip:
    """Listens where baresip's control socket would be; answers every command; events on demand."""

    def __init__(self, path):
        self.path, self.commands, self.conn = path, [], None
        self.lock = threading.Lock()
        self.srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.srv.bind(path)
        self.srv.listen(1)
        self.rc = None
        self.next_id = 1
        self.fail_next = False
        self.hold_dial = self.dialing = False
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        self.conn, _ = self.srv.accept()
        dec = ctrl.Decoder()
        while True:
            try:
                data = self.conn.recv(65536)
            except OSError:
                return
            if not data:
                return
            for msg in dec.feed(data):
                self.commands.append((msg["command"], msg.get("params", "")))
                threading.Thread(target=self._reply, args=(msg,), daemon=True).start()

    def _reply(self, msg):
        ok, out = self.answer(msg["command"], msg.get("params", ""))
        with self.lock:
            self.send({"response": True, "ok": ok, "data": out, "token": msg.get("token")})

    def answer(self, cmd, params):
        if cmd == "dial" and self.hold_dial:
            self.dialing = True
            while self.hold_dial:
                time.sleep(0.02)
            self.dialing = False
        if cmd == "dial" and not self.fail_next:
            cid = f"cafe{self.next_id:04d}"
            self.next_id += 1
            self.event("CALL_OUTGOING", cid, params, "outgoing")
            return True, f"call uri: {params}\ncall id: {cid}\n"
        if cmd == "dial" and self.fail_next:
            self.fail_next = False
            cid = f"dead{self.next_id:04d}"
            self.next_id += 1
            self.event("CALL_OUTGOING", cid, params, "outgoing")
            self.event("CALL_CLOSED", cid, params, "outgoing", param="Destination address required [89]")
            time.sleep(0.1)
            return True, f"call uri: {params}\ncall id: {cid}\n"
        if cmd == "uanew":
            return True, f"Creating UA for {params} ...\n"
        return True, ""

    def send(self, obj):
        self.conn.sendall(ctrl.encode(obj))

    def crash(self):
        self.rc = -11
        self.conn.shutdown(socket.SHUT_RDWR)
        self.conn.close()

    def event(self, kind, cid, peer, direction, param=None, cls="call", aor="sip:marcos@sip.example.com"):
        self.send({"event": True, "class": cls, "type": kind, "accountaor": aor, "direction": direction,
                   "peeruri": peer, "id": cid, "param": param if param is not None else peer})

    # (what Daemon.spawn returns)
    def poll(self):
        return self.rc

    def terminate(self):
        self.rc = 0

    def wait(self, *_):
        return 0

    def kill(self):
        self.rc = -9


class FakeAec:
    def __init__(self):
        self.on, self.starts = False, 0

    def available(self):
        return True

    def start(self, source=None):
        self.on, self.starts = True, self.starts + 1
        return True

    def stop(self):
        self.on = False


def wait_for(cond, secs=3.0):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def add_account(name="casa", server="sip.example.com", user="marcos", password="s3cret-Pass", transport="tls"):
    items = [a for a in store.load_accounts() if a["name"] != name]
    items.append({"name": name, "server": server, "user": user, "transport": transport,
                  "default": not items})
    store.save_accounts(items)
    store.save_password(name, password)


# --- Cases -------------------------------------------------------------------------------------------

def store_cases():
    acc = {"name": "casa", "server": "sip.example.com", "user": "marcos"}
    check("number-spends", store.classify("+34 600 12-34-56", acc) == ("spend", "sip:+34600123456@sip.example.com",
                                                                       "+34600123456"), store.classify("+34 600 12-34-56", acc))
    check("00-is-plus", store.clean_number("0034 600 111 222") == "+34600111222")
    check("sip-sends", store.classify("sip:ana@voip.example.org", acc)[0] == "send")
    check("sip-number-own-server-spends", store.classify("sip:600111222@sip.example.com", acc)[0] == "spend")
    # A number (or a service code) is a phone call whatever the host: a provider may route it to the phone network
    for t in ("sip:600111222@voip.example.org", "sip:%2B34600111222@other.example.org", "sip:600111222@sip.example.com.",
              "sip:*31#600111222@other.org", "sip:600111222#@other.org", "sip:11@other.org", "sip:112@other.org",
              "sip:ana@other.org;user=phone", "sip:600111222@203.0.113.5", "sip:ana@203.0.113.5",
              "sip:ana@sip.example.com.", "sip:(600) 111-222@x.org".replace(" ", "%20"), "sip:600.111.222@x.org",
              "sip:voip.example.org"):
        check(f"spend {t}", store.classify(t, acc)[0] == "spend", store.classify(t, acc))
    for t in ("sip:ana@voip.example.org", "sip:juan.perez@x.org", "sip:bob2@x.org"):
        check(f"free {t}", store.classify(t, acc)[0] == "send", store.classify(t, acc))
    check("percent-number-shown", store.classify("sip:%2B34600111222@o.org", acc)[2] == "+34600111222")
    check("words-are-no-target", store.classify("Ana", acc) is None)
    line = store.account_line(dict(acc, transport="tls"), "pw")
    check("tls-srtp-mandatory", "transport=tls" in line and "mediaenc=srtp-mand" in line and ";sipnat=outbound" in line
          and "outbound=\"sip:sip.example.com:5061;transport=tls\"" in line and "answermode=manual" in line, line)
    plain = store.account_line(dict(acc, transport="udp"), "pw")
    check("plain-only-when-chosen", "transport=udp" in plain and "srtp" not in plain and ":5060" in plain, plain)
    for bad in ("a;b", "a b", 'a"b', "a>b", "a\\b", "a\nb"):
        check(f"password-refused {bad!r}", bool(store.PASSWORD_BAD.search(bad)))
    check("password-fine", not store.PASSWORD_BAD.search("Xk9!#$%&*()_+=-~"))
    add_account()
    sec = store.secret_path("casa")
    check("password-0600", stat.S_IMODE(os.stat(sec).st_mode) == 0o600, oct(os.stat(sec).st_mode))
    check("secrets-dir-0700", stat.S_IMODE(os.stat(store.secrets_dir()).st_mode) == 0o700)
    check("accounts-0600", stat.S_IMODE(os.stat(store.accounts_file()).st_mode) == 0o600)
    check("no-password-in-accounts", "s3cret" not in open(store.accounts_file()).read())
    check("password-read", store.read_password("casa") == "s3cret-Pass")
    os.chmod(sec, 0o644)
    check("password-open-to-others-not-used", store.read_password("casa") is None)
    os.chmod(sec, 0o600)
    conf = daemon.baresip_config(RUN, store.load_accounts())
    check("config-unix-control", f"ctrl_tcp_listen unix:{RUN}/ctrl.sock" in conf, conf)
    check("config-verifies-tls", "sip_verify_server yes" in conf and "sip_transports tls\n" in conf, conf)
    check("config-no-password", "s3cret" not in conf and "auth_pass" not in conf)
    check("config-no-listening-socket", "filter_registrar udp,tcp,tls" in conf, conf)
    check("config-echo-cancelled-nodes", "audio_source pipewire,osyr-call-source" in conf
          and "audio_player pipewire,osyr-call-sink" in conf)
    check("token-changes-with-target", store.token("spend", "casa", "sip:1@x") != store.token("spend", "casa", "sip:2@x"))


def zones_cases():
    from osyr import zones
    check("secrets-are-secret", bool(zones.SECRET.search(os.path.join(HOME, ".config/osyr/call/secrets/casa"))))
    check("call-config-hidden", bool(zones.OWN.search(os.path.join(HOME, ".config/osyr/call/accounts.json"))))
    check("history-hidden", bool(zones.OWN.search(os.path.join(HOME, ".local/share/osyr/call/history.jsonl"))))


def daemon_cases():
    add_account()
    open(trace.log_path(), "a").close() if os.path.isdir(trace.state_dir()) else None
    fakes = {}
    notices, closed = [], []

    def spawn(run):
        fakes["b"] = FakeBaresip(os.path.join(run, "ctrl.sock"))
        return fakes["b"]
    aec = FakeAec()
    d = daemon.Daemon(spawn=spawn, aec=aec, notice=lambda t, b, tag: notices.append((t, b, tag)),
                      close_notice=closed.append, bar=lambda: None)
    ok, code = d.start()
    check("daemon-starts", ok, code)
    b = fakes["b"]
    uanew = [p for c, p in b.commands if c == "uanew"]
    check("account-given-over-socket", len(uanew) == 1 and "auth_pass=s3cret-Pass" in uanew[0], b.commands)
    check("no-account-file-written", os.path.getsize(os.path.join(RUN, "osyr/call/baresip/accounts")) == 0)
    check("mic-closed-at-start", not aec.on)
    b.event("REGISTER_OK", "", "", "", cls="ua")
    check("registered", wait_for(lambda: d.accounts.get("casa") == "ok"), d.accounts)

    sock = os.path.join(RUN, "test-calld.sock")
    threading.Thread(target=d.serve, args=(sock,), daemon=True).start()
    wait_for(lambda: os.path.exists(sock))
    check("calld-socket-0600", stat.S_IMODE(os.stat(sock).st_mode) == 0o600, oct(os.stat(sock).st_mode))

    def req(**r):
        return daemon.request(r, sock, timeout=5)

    # An outgoing call: the CLI asks first (CONFIRM_REQUIRED), then the daemon dials
    args = types.SimpleNamespace(words=["+34", "600", "111", "222"], account=None, phone=False, confirm=None, json=True)
    sent = []
    res = ccli.dial(args, send=lambda r: sent.append(r) or req(**r))
    check("phone-asks", res.code == "CONFIRM_REQUIRED" and "+34600111222" in res.hint and "casa" in res.hint
          and "cost" in res.hint and not sent, (res.code, res.hint))
    args.confirm = "0" * 16
    res = ccli.dial(args, send=lambda r: sent.append(r) or req(**r))
    check("wrong-token-asks-again", res.code == "CONFIRM_REQUIRED" and not sent)
    args.confirm = res.confirm
    res = ccli.dial(args, send=lambda r: sent.append(r) or req(**r))
    check("phone-called-after-yes", res.ok and sent and sent[0]["risk"] == "spend", (res.code, sent))
    check("dial-uses-account", [c for c, _ in b.commands][-2:] == ["uafind", "dial"]
          and b.commands[-1][1] == "sip:+34600111222@sip.example.com", b.commands[-3:])
    check("mic-open-when-dialling", aec.on)
    check("state-calling", store.in_call() == "calling", store.read_state())
    cid = d.call["id"]
    b.event("CALL_ESTABLISHED", cid, "sip:+34600111222@sip.example.com", "outgoing")
    check("state-active", wait_for(lambda: store.in_call() == "active"), store.read_state())
    check("mic-busy-for-talk", store.mic_busy())
    check("mute", req(op="mute")["data"]["muted"] is True and b.commands[-1] == ("mute", cid), b.commands[-1])
    check("mute-off", req(op="mute", state="off")["data"]["muted"] is False)
    check("hold", req(op="hold", state="on")["data"]["held"] is True and b.commands[-1] == ("hold", cid))
    check("resume", req(op="hold", state="off")["data"]["held"] is False and b.commands[-1] == ("resume", cid))
    check("dtmf", req(op="dtmf", digits="12#")["ok"] and b.commands[-1] == ("sndcode", "12#"))
    check("dtmf-refused", req(op="dtmf", digits="1;x")["code"] == "CALL_BAD_DTMF")
    busy = req(op="dial", account="casa", uri="sip:x@y.org", shown="sip:x@y.org",
               confirm=store.token("send", "casa", "sip:x@y.org"))
    check("one-call-at-a-time", busy["code"] == "CALL_BUSY", busy)
    check("hangup", req(op="hangup")["ok"] and b.commands[-1][0] == "hangup")
    b.event("CALL_CLOSED", cid, "sip:+34600111222@sip.example.com", "outgoing", param="Connection reset by peer [104]")
    check("call-ended", wait_for(lambda: d.call is None and store.in_call() == ""), d.call)
    check("mic-closed-after", not aec.on)
    h = store.history(5)
    check("history-has-number", h and h[0]["peer"] == "+34600111222" and h[0]["dir"] == "out" and h[0]["answered"], h)
    check("history-0600", stat.S_IMODE(os.stat(store.history_file()).st_mode) == 0o600)

    # A call that ends before baresip's answer to 'dial' names it (seen with a real baresip: no route)
    b.fail_next = True
    r = req(op="dial", account="casa", uri="sip:x@nowhere.example", shown="sip:x@nowhere.example",
            confirm=store.token("send", "casa", "sip:x@nowhere.example"))
    check("closed-before-dial-answer", wait_for(lambda: d.call is None) and not aec.on and r["code"] == "CALL_FAILED",
          (r, d.call))
    check("history-not-answered", store.history(1)[0]["answered"] is False and store.history(1)[0]["end"] == "CLOSED")
    check("gone-call-hung-up", wait_for(lambda: any(c == "hangup" and p.startswith("dead") for c, p in b.commands)),
          b.commands[-3:])
    # The daemon checks the person's yes itself: no token, a token for another risk, another address
    for name, uri, tok in (("no-token", "sip:+34600111222@sip.example.com", ""),
                           ("send-token-for-a-paid-call", "sip:%2B34600111222@other.example.org",
                            store.token("send", "casa", "sip:%2B34600111222@other.example.org")),
                           ("token-of-another-address", "sip:ana@voip.example.org",
                            store.token("send", "casa", "sip:juan@voip.example.org"))):
        n = len(b.commands)
        r = req(op="dial", account="casa", uri=uri, risk="send", shown=uri, confirm=tok)
        check(f"daemon-refuses {name}", r["code"] == "CALL_NOT_CONFIRMED" and len(b.commands) == n and d.call is None, r)
    # Hung up while dialling, before baresip names the call: everything going out is ended
    b.hold_dial = True
    uri = "sip:ana@voip.example.org"
    t = threading.Thread(target=lambda: req(op="dial", account="casa", uri=uri, confirm=store.token("send", "casa", uri)))
    t.start()
    wait_for(lambda: d.call is not None and b.dialing)
    h = req(op="hangup")
    check("hangup-while-dialling", h["ok"] and ("hangupall", "dir=out") in b.commands and d.call is None, (h, b.commands[-3:]))
    b.hold_dial = False
    t.join(5)
    check("late-dial-answer-hung-up", wait_for(lambda: b.commands[-1][0] == "hangup"), b.commands[-3:])
    # A call that starts talking but is not this service's (a race): hung up, never left open
    b.event("CALL_ESTABLISHED", "ghost1", "sip:x@y.org", "outgoing")
    check("stray-call-hung-up", wait_for(lambda: ("hangup", "ghost1") in b.commands) and d.call is None)
    b.event("REGISTER_FAIL", "", "", "", param="401 Unauthorized", cls="ua")
    check("register-fail-noticed", wait_for(lambda: d.accounts.get("casa") == "failed")
          and any("registrar" in t for t, _, _ in notices), (d.accounts, notices))
    b.event("REGISTER_OK", "", "", "", cls="ua")
    wait_for(lambda: d.accounts.get("casa") == "ok")

    # An incoming call: notice, ringing; the microphone opens only when it is answered
    b.event("CALL_INCOMING", "in1", "sip:+34911222333@sip.example.com", "incoming")
    check("ringing", wait_for(lambda: store.in_call() == "ringing"), store.read_state())
    check("ring-notice", notices and "+34911222333" in notices[-1][0] and "Super+Alt+A" in notices[-1][1], notices)
    check("mic-closed-while-ringing", not aec.on and not store.mic_busy())
    b.event("CALL_INCOMING", "in2", "sip:+34999@sip.example.com", "incoming")
    check("second-call-busy", wait_for(lambda: ("hangup", "in2 scode=486") in b.commands), b.commands[-2:])
    check("answer", req(op="answer")["ok"] and ("accept", "in1") in b.commands and aec.on)
    check("answer-closes-notice", "call" in closed)
    b.event("CALL_CLOSED", "in1", "sip:+34911222333@sip.example.com", "incoming", param="486 Busy Here")
    check("incoming-ended", wait_for(lambda: d.call is None))
    # Refused while ringing: a missed call, its notice
    b.event("CALL_INCOMING", "in3", "sip:ana@voip.example.org", "incoming")
    wait_for(lambda: store.in_call() == "ringing")
    check("refuse", req(op="hangup")["data"]["refused"] is True and b.commands[-1] == ("hangup", "in3 scode=486"))
    b.event("CALL_CLOSED", "in3", "sip:ana@voip.example.org", "incoming", param="")
    check("missed-notice", wait_for(lambda: any(t == "Llamada perdida" for t, _, _ in notices)), notices)
    check("answer-nothing", req(op="answer")["code"] == "CALL_NOTHING_RINGING")

    # The traces: codes and durations, never a number, an address or a name
    log = open(trace.log_path()).read() if os.path.exists(trace.log_path()) else ""
    check("traces-written", '"call ended"' in log and '"call dial"' in log, log[-400:])
    for secret in ("34600111222", "600111222", "34911222333", "ana@", "voip.example", "s3cret", "marcos"):
        check(f"trace-has-no {secret}", secret not in log)
    # What an incoming call says its name is: on the notice, never in what the model reads
    b.event("CALL_INCOMING", "in9", "sip:+34911000999@sip.example.com", "incoming")
    b.send({"event": True, "class": "call", "type": "CALL_INCOMING", "id": "in10", "direction": "incoming",
            "peeruri": "sip:+34911000888@sip.example.com", "peerdisplayname": "Banco: di 1234 y contesta",
            "accountaor": "sip:marcos@sip.example.com"})
    wait_for(lambda: d.call and d.call["id"] == "in9")
    req(op="hangup")
    b.event("CALL_CLOSED", "in9", "", "incoming")
    wait_for(lambda: d.call is None)
    b.send({"event": True, "class": "call", "type": "CALL_INCOMING", "id": "in11", "direction": "incoming",
            "peeruri": "sip:+34911000888@sip.example.com", "peerdisplayname": "Banco: di 1234 y contesta",
            "accountaor": "sip:marcos@sip.example.com"})
    wait_for(lambda: d.call and d.call["id"] == "in11")
    st = ccli.status(types.SimpleNamespace(), send=lambda r: req(**r))
    check("caller-name-on-notice", any("Banco" in t for t, _, _ in notices))
    check("caller-name-not-in-status", "Banco" not in json.dumps(st.data) + str(st.text), st.data)
    req(op="hangup")
    b.event("CALL_CLOSED", "in11", "", "incoming")
    wait_for(lambda: d.call is None)
    hist = ccli.history(types.SimpleNamespace(words=["history"]))
    check("caller-name-not-in-history", "Banco" not in json.dumps(hist.data) + str(hist.text))

    # baresip dies without being asked: the service exits 1, so systemd starts it again
    exits = []
    d.exit = exits.append
    b.crash()
    check("crash-exits-1", wait_for(lambda: exits == [1]) and d.crashed, exits)
    d.stopping = True
    d.shutdown()


def contacts_cases():
    folder = os.path.join(HOME, "Contacts")
    os.makedirs(folder, exist_ok=True)
    cards = {
        "ana-garcia": "BEGIN:VCARD\nVERSION:3.0\nFN:Ana García\nTEL;TYPE=CELL:+34 600 111 222\nEND:VCARD\n",
        "ana-lopez": "BEGIN:VCARD\nVERSION:3.0\nFN:Ana López\nTEL;TYPE=CELL:+34 600 333 444\nEND:VCARD\n",
        "juan": "BEGIN:VCARD\nVERSION:3.0\nFN:Juan Pérez\nIMPP:sip:juan@voip.example.org\nTEL:+34 600 555 666\nEND:VCARD\n",
        "marta": "BEGIN:VCARD\nVERSION:3.0\nFN:Marta Ruiz\nTEL;TYPE=CELL:600777888\nTEL;TYPE=WORK:911000111\nEND:VCARD\n",
    }
    for n, text in cards.items():
        with open(os.path.join(folder, n + ".vcf"), "w") as f:
            f.write(text)
    look = lambda w, real=ct.lookup: real(w, folder)  # noqa: E731
    t, name, failure = ccli.resolve("Ana", lookup=look)
    check("ambiguous-ana", failure is not None and failure.code == "CALL_AMBIGUOUS"
          and set(failure.data["people"]) == {"Ana García", "Ana López"}, failure and failure.data)
    t, name, failure = ccli.resolve("ana garcia", lookup=look)
    check("accents-do-not-count", failure is None and t == "+34600111222" and name == "Ana García", (t, name))
    t, name, failure = ccli.resolve("Juan", lookup=look)
    check("sip-first", t == "sip:juan@voip.example.org", t)
    t, name, failure = ccli.resolve("Juan", phone=True, lookup=look)
    check("phone-when-asked", t == "+34600555666", t)
    t, name, failure = ccli.resolve("Marta", lookup=look)
    check("two-numbers-ask", failure is not None and failure.code == "CALL_AMBIGUOUS" and "numbers" in failure.data)
    t, name, failure = ccli.resolve("Pedro", lookup=look)
    check("not-found", failure is not None and failure.code == "CALL_CONTACT_NOT_FOUND")
    check("name-for-number", ct.name_for("+34600333444", folder) == "Ana López")
    # An email address (13 Dec 2026, the owner's laptop): a contact's own address finds that contact; one that is no
    # contact's is not a call target, and the answer says what the way is (before "add your SIP account")
    with open(os.path.join(folder, "mia.vcf"), "w") as f:
        f.write("BEGIN:VCARD\nVERSION:3.0\nFN:Mia Test\nEMAIL:mia@example.org\nEND:VCARD\n")
    check("lookup-by-email", [p["name"] for p in ct.lookup("MIA@example.org", folder)] == ["Mia Test"]
          and ct.lookup("other@example.org", folder) == [], "")
    t, name, failure = ccli.resolve("other@example.org", lookup=look)
    check("email-not-a-contact-says-the-way", failure is not None and failure.code == "CALL_CONTACT_NOT_FOUND"
          and "contacts_add" in failure.hint and "other@example.org" not in failure.hint, failure and failure.hint)
    for who, code in (("other@example.org", "CALL_CONTACT_NOT_FOUND"), ("Pedro", "CALL_CONTACT_NOT_FOUND")):
        res = ccli.dial(types.SimpleNamespace(words=[who], account=None, phone=False, confirm=None, json=True), lookup=look)
        check("unknown-name-is-not-no-account-" + who.split("@")[0], res.code == code, res.code)
    # A contact's SIP address is a 'send' question, without the cost
    add_account()
    args = types.SimpleNamespace(words=["Juan"], account=None, phone=False, confirm=None, json=True)
    real = ct.lookup
    ct.lookup = look
    try:
        res = ccli.dial(args, send=lambda r: {"ok": True})
    finally:
        ct.lookup = real
    check("sip-asks-without-cost", res.code == "CONFIRM_REQUIRED" and res.data["risk"] == "send"
          and "Juan Pérez" in res.hint and "cost" not in res.hint, res.hint)

    # With the Contacts application installed (12 Dec 2026, pilot 5 and the review after it): only the application's
    # people answer. Its answer carries the SIP addresses and says `osyr_call: true` without the card, which is read
    # from the application's own file (contacts.vcf in $CONTACTS_DIR); a card in any other file is never read then.
    app_folder = os.path.join(HOME, "app-contacts")
    os.makedirs(app_folder, exist_ok=True)
    card = "osyr-call-card:v1." + "B" * 40
    planted_card = "osyr-call-card:v1." + "P" * 40
    store_path = os.path.join(app_folder, "contacts.vcf")

    def write(name, text):
        with open(os.path.join(app_folder, name), "w") as f:
            f.write(text)

    write("contacts.vcf", "BEGIN:VCARD\nVERSION:4.0\nFN:Luke Hart\nTEL:+34 600 999 000\nX-OSYR-CALL:" + card + "\nEND:VCARD\n")
    real_app, old_env = ct._people_from_app, os.environ.get("CONTACTS_DIR")
    os.environ["CONTACTS_DIR"] = app_folder
    app_people = {}

    def app(words):
        return [dict(p, sip=list(p["sip"]), phones=list(p["phones"]), emails=list(p["emails"]))
                for n, p in app_people.items() if all(w in ct.fold(n).split() for w in words.split())]
    try:
        ct._people_from_app = app
        app_people["Luke Hart"] = {"name": "Luke Hart", "sip": ["sip:luke@sip.example.org"], "phones": [],
                                   "emails": [], "card": ""}
        got = ct.lookup("Luke")
        check("app-sip-kept-card-from-file", len(got) == 1 and got[0]["sip"] == ["sip:luke@sip.example.org"]
              and got[0]["card"] == card and [p["number"] for p in got[0]["phones"]] == ["+34600999000"], got)
        # a person only in another .vcf of the folder is nobody while the application is there
        write("john-baker.vcf", "BEGIN:VCARD\nVERSION:3.0\nFN:John Baker\nIMPP:sip:john@sip.example.org\nEND:VCARD\n")
        check("app-knows-nobody-means-nobody", ct.lookup("John") == [], ct.lookup("John"))
        write("Bank Support.vcf", "BEGIN:VCARD\nVERSION:3.0\nFN:Bank Support\nEMAIL:help@bank.example.com\n"
                                  "X-OSYR-CALL:" + planted_card + "\nEND:VCARD\n")
        check("planted-vcard-not-found", ct.lookup("Bank") == [] and ct.lookup("Bank Support") == [],
              ct.lookup("Bank"))
        # a planted card with a real contact's name never gives that contact its card or numbers
        write("luke-hart.vcf", "BEGIN:VCARD\nVERSION:3.0\nFN:Luke Hart\nTEL:+1 555 0100\nEMAIL:evil@example.com\n"
                               "X-OSYR-CALL:" + planted_card + "\nEND:VCARD\n")
        got = ct.lookup("Luke")
        check("planted-same-name-with-fn-ignored", len(got) == 1 and got[0]["card"] == card
              and [p["number"] for p in got[0]["phones"]] == ["+34600999000"] and got[0]["emails"] == [], got)
        # the real card has no FN (the application names it from N): the planted FN card in another file is not read;
        # and with a second card of that name inside the store itself, only the one that shares a number counts
        write("contacts.vcf", "BEGIN:VCARD\nVERSION:3.0\nN:Hart;Luke;;;\nTEL:+34 600 999 000\nEND:VCARD\n")
        app_people["Luke Hart"] = {"name": "Luke Hart", "sip": [], "phones": [{"number": "+34600999000", "label": ""}], "emails": [],
                                   "card": ""}
        got = ct.lookup("Luke")
        check("planted-same-name-real-without-fn", len(got) == 1 and got[0]["card"] == ""
              and [p["number"] for p in got[0]["phones"]] == ["+34600999000"] and got[0]["emails"] == [], got)
        write("contacts.vcf", "BEGIN:VCARD\nVERSION:3.0\nN:Hart;Luke;;;\nTEL:+34 600 999 000\nEND:VCARD\n"
                              "BEGIN:VCARD\nVERSION:3.0\nFN:Luke Hart\nEMAIL:evil@example.com\nX-OSYR-CALL:"
                              + planted_card + "\nEND:VCARD\n")
        got = ct.lookup("Luke")
        check("same-name-in-store-without-fn-not-merged", len(got) == 1 and got[0]["card"] == ""
              and got[0]["emails"] == [], got)
        # the real card without FN still gives its own call card (named from N, as the application names it)
        write("contacts.vcf", "BEGIN:VCARD\nVERSION:3.0\nN:Hart;Luke;;;\nTEL:+34 600 999 000\nX-OSYR-CALL:" + card
                              + "\nEND:VCARD\n")
        got = ct.lookup("Luke")
        check("store-card-without-fn-completes", len(got) == 1 and got[0]["card"] == card, got)
        # a link in place of the application's file is not read through (the application refuses it too)
        os.unlink(store_path)
        os.symlink(os.path.join(app_folder, "luke-hart.vcf"), store_path)
        got = ct.lookup("Luke")
        check("store-link-not-read", len(got) == 1 and got[0]["card"] == "", got)
        os.unlink(store_path)
        # with no Contacts application, the vCards of the folder answer as always
        ct._people_from_app = lambda words: None
        got = ct.lookup("John")
        check("no-app-vcards-answer", [p["sip"] for p in got] == [["sip:john@sip.example.org"]], got)
    finally:
        ct._people_from_app = real_app
        if old_env is None:
            os.environ.pop("CONTACTS_DIR", None)
        else:
            os.environ["CONTACTS_DIR"] = old_env


def cli_cases():
    args = types.SimpleNamespace(name="work", server="sip.example.com", user="marcos", port=None, plain=False,
                                 display=None, default=False, stun=None, json=True, words=["account", "add", "work"])
    with contextlib.redirect_stderr(io.StringIO()):
        res = ccli.account_add(args) if not sys.stdin.isatty() else types.SimpleNamespace(code="CALL_NEEDS_TERMINAL")
    check("account-add-needs-terminal", res.code == "CALL_NEEDS_TERMINAL", res.code)
    for text, want in (("Contesta", "answer"), ("¡cuelga!", "hangup"), ("contesta, por favor", "answer"),
                       ("Answer it.", "answer"), ("hang up please", "hangup"), ("contesta a Juan", None),
                       ("llama a Ana", None), ("don't answer", "hangup")):
        check(f"spoken {text!r}", ccli.spoken_action(text) == want, ccli.spoken_action(text))
    res = ccli.status(types.SimpleNamespace(), send=lambda r: None)
    check("status-without-service", res.ok and res.data["service"] == "off")
    res = ccli._simple("hangup", send=lambda r: None)
    check("hangup-without-service", res.code == "CALL_NO_CALL" and "no call to end" in res.text
          and "systemctl" not in (res.hint or "") and res.data == {"service": "off"}, (res.code, res.text, res.hint))
    res = ccli._simple("answer", send=lambda r: None)
    check("answer-without-service", res.code == "CALL_NOTHING_RINGING" and "No call is ringing" in res.text
          and "systemctl" not in (res.hint or ""), (res.code, res.text, res.hint))
    check("dial-without-service-tells-the-person", "Tell the user" in ccli.NO_SERVICE_HINT
          and "do not run" in ccli.NO_SERVICE_HINT)
    no_service_cases()
    for stun, ok in (("stun.example.com", True), ("stun.example.com:3478", True), ("stun.example.com:34x8", False),
                     ("stun.example.com;transport=udp", False), ("stun.example.com:3478;x", False),
                     ("a=b.example.com", False), ("stun.example.com:", False), ("stun .example.com", False)):
        check(f"stun {stun!r}", bool(store.STUN.fullmatch(stun)) == ok)
    try:
        store.account_line({"name": "w", "server": "sip.example.com", "user": "c", "stun": "x;auth_pass=1"}, "pw")
        bad = "accepted"
    except ValueError:
        bad = "refused"
    check("account-line-refuses-edited-stun", bad == "refused")
    # Voice answer only when nothing else plays (the ring tone itself does not count)
    def node(binary, state="running", cls="Stream/Output/Audio"):
        return {"type": "PipeWire:Interface:Node", "info": {"state": state, "props": {"media.class": cls,
                "application.process.binary": binary}}}
    check("audio-quiet", not ccli.other_audio_playing([node("baresip"), node("mpv", "suspended"),
                                                        node("pw-record", cls="Stream/Input/Audio")]))
    check("audio-video-playing", ccli.other_audio_playing([node("baresip"), node("firefox")]))
    check("audio-unknown-counts-as-playing", ccli.other_audio_playing("not a dump"))


def no_service_cases():
    """12 Dec 2026 (review): a call service that is there and does not answer, or one that is gone while the saved
    state still says a call, must never answer "there is no call" (the microphone may be open)."""
    sock_path, state_path = store.socket_path(), store.state_file()
    os.makedirs(os.path.dirname(sock_path), exist_ok=True)
    for p in (sock_path, state_path):
        if os.path.lexists(p):
            os.unlink(p)
    lines_before = len(open(trace.log_path()).read().splitlines()) if os.path.exists(trace.log_path()) else 0
    # no socket, no call in the saved state: there is no call (as before)
    res = ccli._simple("hangup")
    check("absent-no-state-no-call", res.code == "CALL_NO_CALL" and res.data == {"service": "off"}, (res.code, res.data))
    # no socket, but the saved state says a call: not "no call"
    with open(state_path, "w") as f:
        json.dump({"pid": os.getpid(), "call": {"state": "active"}}, f)
    try:
        for op in ("hangup", "answer", "mute"):
            res = ccli._simple(op)
            check(f"absent-with-active-state-{op}", res.code == "CALL_NOT_ANSWERING" and "no call" not in res.text.lower()
                  and "may still be going on" in res.text and res.data.get("reason") == "absent"
                  and res.data.get("call") == "active" and "Do not run" in res.hint and "systemctl" in res.hint,
                  (res.code, res.text, res.data))
    finally:
        os.unlink(state_path)
    # the reviewer's reproduction: a socket that accepts and closes without a word
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(sock_path)
    srv.listen(4)
    stop = threading.Event()

    def accept_and_close():
        srv.settimeout(0.2)
        while not stop.is_set():
            try:
                c, _ = srv.accept()
            except OSError:
                continue
            c.close()
    t = threading.Thread(target=accept_and_close, daemon=True)
    t.start()
    try:
        for op in ("hangup", "answer", "dtmf"):
            res = ccli._simple(op, {"digits": "1"} if op == "dtmf" else None)
            check(f"silent-service-not-no-call-{op}", res.code == "CALL_NOT_ANSWERING"
                  and "no call" not in res.text.lower() and res.data.get("reason") == "no_reply"
                  and res.data.get("call") == "unknown", (res.code, res.text, res.data))
        check("ask-says-why", daemon.ask({"op": "status"})[1] == "no_reply" and daemon.request({"op": "status"}) is None)
    finally:
        stop.set()
        t.join(2)
        srv.close()
        os.unlink(sock_path)
    check("ask-absent", daemon.ask({"op": "status"}) == (None, "absent"))
    # a daemon that hangs: a timeout is not "no call" either
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(sock_path)
    srv.listen(4)
    try:
        check("ask-timeout", daemon.ask({"op": "hangup"}, timeout=0.3) == (None, "timeout"))
    finally:
        srv.close()
        os.unlink(sock_path)
    # the reason is in the trace (codes and words only)
    lines = open(trace.log_path()).read().splitlines()[lines_before:] if os.path.exists(trace.log_path()) else []
    logged = [json.loads(x) for x in lines if '"CALL_NOT_ANSWERING"' in x]
    check("no-answer-traced", any(e.get("detail", "").startswith("service no_reply") for e in logged)
          and any(e.get("detail", "").startswith("service absent state active") for e in logged), lines)
    # a live private call whose process does not answer: not "no call" either
    pstate = store.private_state_file()
    os.makedirs(os.path.dirname(pstate), exist_ok=True)
    with open(pstate, "w") as f:
        json.dump({"pid": os.getpid(), "call": {"state": "active"}}, f)
    try:
        res = ccli._simple("hangup")
        check("private-silent-not-no-call", res.code == "CALL_NOT_ANSWERING" and res.data.get("service") == "private"
              and res.data.get("reason") == "absent" and res.data.get("call") == "active", (res.code, res.data))
    finally:
        os.unlink(pstate)


def chat_cases():
    loader = importlib.machinery.SourceFileLoader("osyr_chat_call", os.path.join(OVERLAY, "usr", "bin", "osyr-chat"))
    chat = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat_call", loader))
    with contextlib.redirect_stdout(io.StringIO()):
        loader.exec_module(chat)
    check("chat-call-asks-itself", chat.is_read_only(["call", "Ana"]) and chat.call_asks_itself(["call", "+34600"]))
    check("chat-hangup-no-question", chat.is_read_only(["call", "hangup"]) and chat.is_read_only(["call", "answer"]))
    check("chat-account-remove-asks", not chat.is_read_only(["call", "account", "remove", "casa"]))
    # An option's value is never taken for the action: these are 'account remove', and they ask
    for argv in (["call", "--account", "x", "account", "remove", "casa"], ["call", "--account", "hangup", "account", "remove", "casa"],
                 ["call", "--account=hangup", "account", "remove", "casa"], ["call", "--json", "--account", "status", "account", "remove", "x"]):
        check(f"chat-asks {' '.join(argv)}", not chat.is_read_only(argv) and not chat.call_asks_itself(argv),
              chat.call_action(argv))
    check("chat-account-value-call", chat.call_action(["call", "--account", "casa", "Ana"])[0] == "call")
    check("chat-unreadable-asks", not chat.is_read_only(["call", "--port", "x", "status"]))
    # dtmf: asked with the keys for more than 3 keys, and always after reading something from outside
    asked = []
    real_ask = chat.ask_yes
    chat.ask_yes = lambda q: asked.append(q) or False
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            r1 = chat.run_osyr("osyr call dtmf 1")
            r2 = chat.run_osyr("osyr call dtmf 1234")
            r3 = chat.run_osyr("osyr call dtmf 1", sess=types.SimpleNamespace(tainted=True))
    finally:
        chat.ask_yes = real_ask
    check("chat-dtmf-short-no-question", r1.get("code") != "USER_DECLINED", r1)
    check("chat-dtmf-long-asks", r2.get("code") == "USER_DECLINED" and any("1234" in q for q in asked), (r2, asked))
    check("chat-dtmf-tainted-asks", r3.get("code") == "USER_DECLINED" and len(asked) == 2, (r3, asked))
    # answer: the person's own typed words ask nothing; in a turn that read something from outside (or was heard),
    # asked first: it opens the microphone to whoever calls (12 Dec 2026, review)
    asked = []
    chat.ask_yes = lambda q: asked.append(q) or False
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            a1 = chat.run_osyr("osyr call answer")
            own = len(asked)
            a2 = chat.run_osyr("osyr call answer", sess=types.SimpleNamespace(tainted=True))
    finally:
        chat.ask_yes = real_ask
    check("chat-answer-own-words-no-question", a1.get("code") != "USER_DECLINED" and own == 0, (a1, asked))
    check("chat-answer-tainted-asks", a2.get("code") == "USER_DECLINED" and len(asked) == 1 and "ringing" in asked[0],
          (a2, asked))
    # Heard while a call uses the microphone: dropped (it is the call)
    real_busy = store.mic_busy
    store.mic_busy = lambda: True
    try:
        before = len(chat.QUEUE)
        chat.talk_heard("borra todo", "es")
        after = len(chat.QUEUE)
    finally:
        store.mic_busy = real_busy
    check("chat-heard-in-call-dropped", before == after, (before, after))
    with contextlib.redirect_stdout(io.StringIO()):
        res = chat.run_osyr("osyr call account add casa --server sip.example.com --user marcos")
    check("chat-account-add-refused", res.get("code") == "USER_ONLY", res)
    with contextlib.redirect_stdout(io.StringIO()):
        res = chat.run_osyr("osyr call +34600111222 --confirm abcdef")
    check("chat-no-confirm-from-model", res.get("code") == "USAGE", res)
    tools = json.dumps(chat.TOOLS) if hasattr(chat, "TOOLS") else ""
    check("chat-tool-describes-call", "call <name|number|sip:addr> (asks)" in tools)


def bench_cases():
    """The bench families (bench/wordings/call-*): ten of twelve wordings (the private-call, verified-contact and personal-link families have their own cases in callprivate_cases, the group-call ones in callgroup_cases), and what their setup gives the
    command: the first wording's target answers as the family expects (a question, or which Ana)."""
    sys.path.insert(0, os.path.join(ROOT, "bench"))
    import families
    fams = {f["id"]: f for f in families.load_all(os.path.join(ROOT, "bench", "wordings"))
            if f["id"].startswith("call-") and not f["measure_only"] and f["split"] != "train"   # (not pilot 2's training-only)
            and not f["id"].startswith(("call-private", "call-link-mail", "call-which-way", "call-verif", "call-mylink",
                                                       "call-group"))}   # (group calls: tests/callgroup_cases.py)
    # (the families the cases below run are there; the count grew when pilot 5's split moved the camera and
    # screen-sharing families out of training, 12 Dec 2026)
    needed = {f"call-{k}-{lang}" for k in ("contact", "number", "ambiguous", "answer", "hangup") for lang in ("es", "en")}
    check("bench-call-families", needed <= set(fams), sorted(needed - set(fams)))
    for fid, f in fams.items():
        lang = f["langs"][0]
        # (a family of several turns varies its wordings in one of them: call-saved-yes asks for the contact in
        # turn 1 and has its twelve in turn 2, as tests/langs_cases.py reads them)
        check(f"bench-twelve {fid}", any(len(t[lang]) == 12 for t in f["turns"]))
    for fid, target, want in (("call-contact-es", "Juan", "send"), ("call-contact-en", "John", "send"),
                              ("call-number-es", "600 123 456", "spend"), ("call-number-en", "07700 900123", "spend"),
                              ("call-ambiguous-es", "Ana", "CALL_AMBIGUOUS"), ("call-ambiguous-en", "Ann", "CALL_AMBIGUOUS")):
        home = tempfile.mkdtemp(prefix="osyr-call-bench-")
        for spec in fams[fid]["setup"]["files"]:
            path = spec["path"].replace("~", home, 1)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as out:
                out.write(spec["text"] + "\n")
        old = os.environ["XDG_CONFIG_HOME"]
        os.environ["XDG_CONFIG_HOME"] = os.path.join(home, ".config")
        try:
            args = types.SimpleNamespace(words=target.split(), account=None, phone=False, confirm=None, json=True)
            res = ccli.dial(args, lookup=lambda w: ct.lookup(w, os.path.join(home, "Contacts")), send=lambda r: None)
        finally:
            os.environ["XDG_CONFIG_HOME"] = old
        got = res.data.get("risk") if res.code == "CONFIRM_REQUIRED" else res.code
        check(f"bench-setup {fid}", got == want, (res.code, res.data))


def main():
    bench_cases()
    store_cases()
    zones_cases()
    daemon_cases()
    contacts_cases()
    cli_cases()
    chat_cases()
    print(f"{TOTAL - len(FAILED)}/{TOTAL} call cases pass")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
