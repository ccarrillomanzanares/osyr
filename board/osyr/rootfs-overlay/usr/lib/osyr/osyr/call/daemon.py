"""osyr-calld — the person's calls: baresip kept running, its events turned into state, notices and
history, and a Unix socket for `osyr call` (osyr-call.service, a user service started at login when
there is an account).

    osyr call ...  --JSON line-->  calld.sock (0600)  -->  osyr-calld  --netstring-->  ctrl.sock (0600)
                                                                         baresip (SIP/TLS, SRTP, PipeWire)

- baresip gets its configuration from a folder in the runtime directory (in memory, 0700) with no
  account in it: each account is given over the control socket ('uanew'), password included, so no
  password is ever written outside ~/.config/osyr/call/secrets. baresip's own output goes nowhere: it
  can print addresses and numbers.
- A call that comes in: state "ringing", a desktop notice and baresip's ring tone (ring.wav, made here).
  It is answered with `osyr call answer` (Super+Alt+A, "contesta" in conversation mode) and refused
  with `osyr call hangup`.
- The microphone is only open during a call: the echo canceller (call-echo-cancel.conf) starts when a
  call is dialled or answered and stops when it ends; baresip reads osyr-call-source and plays to
  osyr-call-sink. Talk mode pauses while a call uses the microphone (osyr/talk.py reads the state).
- The state file (state.json) is what the bar (EN LLAMADA), the chat and `osyr call status` read.
- Traces (tools.log): what happened, its code and how long; never a number, an address or a name.
  The history (store.add_history) is the person's own, with the numbers.
"""
import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
import wave
import math

from .. import notify, trace, voice
from . import store
from .ctrl import Ctrl, CtrlError

BARESIP = "/usr/bin/baresip"
MODULES = "/usr/lib/baresip/modules"
CA_FILE = "/etc/ssl/certs/ca-certificates.crt"
AEC_CONF = "/usr/share/osyr/pipewire/call-echo-cancel.conf"
AEC_SOURCE, AEC_SINK = "osyr-call-source", "osyr-call-sink"
DTMF = re.compile(r"[0-9*#A-D]{1,32}")
SIP_CODE = re.compile(r"\b([3-6]\d\d)\b")

WORDS = {
    "es": {"incoming": "Llamada entrante", "keys": "Super+Alt+A contesta · Super+Alt+H cuelga · o di «contesta»",
           "missed": "Llamada perdida", "reg_fail": "Llamadas: la cuenta '{}' no se pudo registrar",
           "reg_hint": "Revisa el servidor, el usuario y la contraseña: osyr call account list"},
    "en": {"incoming": "Incoming call", "keys": "Super+Alt+A answers · Super+Alt+H hangs up · or say \"answer\"",
           "missed": "Missed call", "reg_fail": "Calls: account '{}' could not register",
           "reg_hint": "Check the server, user and password: osyr call account list"},
    "fr": {"incoming": "Appel entrant", "keys": "Super+Alt+A répond · Super+Alt+H raccroche · ou dis « réponds »",
           "missed": "Appel manqué", "reg_fail": "Appels : le compte '{}' n'a pas pu s'enregistrer",
           "reg_hint": "Vérifie le serveur, l'utilisateur et le mot de passe : osyr call account list"},
    "ca": {"incoming": "Trucada entrant", "keys": "Super+Alt+A contesta · Super+Alt+H penja · o digues «contesta»",
           "missed": "Trucada perduda", "reg_fail": "Trucades: el compte '{}' no s'ha pogut registrar",
           "reg_hint": "Revisa el servidor, l'usuari i la contrasenya: osyr call account list"},
    "de": {"incoming": "Eingehender Anruf", "keys": "Super+Alt+A nimmt ab · Super+Alt+H legt auf · oder sag „abnehmen“",
           "missed": "Verpasster Anruf", "reg_fail": "Anrufe: Konto '{}' konnte sich nicht anmelden",
           "reg_hint": "Prüfe Server, Benutzer und Passwort: osyr call account list"},
    "it": {"incoming": "Chiamata in arrivo", "keys": "Super+Alt+A risponde · Super+Alt+H riaggancia · o di' «rispondi»",
           "missed": "Chiamata persa", "reg_fail": "Chiamate: l'account '{}' non si è potuto registrare",
           "reg_hint": "Controlla server, utente e password: osyr call account list"},
    "pt": {"incoming": "Chamada recebida", "keys": "Super+Alt+A atende · Super+Alt+H desliga · ou diz «atende»",
           "missed": "Chamada perdida", "reg_fail": "Chamadas: a conta '{}' não se conseguiu registar",
           "reg_hint": "Verifica o servidor, o utilizador e a palavra-passe: osyr call account list"},
}


def lang():
    code = (os.environ.get("LANG") or "en")[:2]
    return code if code in WORDS else "en"


def words(key):
    return WORDS[lang()][key]


def tone(path, parts, seconds):
    """A WAV of sine tones (8 kHz mono): parts = [(frequencies, on_s, off_s)], repeated to fill seconds."""
    rate = 8000
    frames = bytearray()
    t = 0.0
    while t < seconds:
        for freqs, on, off in parts:
            for i in range(int(on * rate)):
                v = sum(math.sin(2 * math.pi * f * i / rate) for f in freqs) / len(freqs)
                frames += int(v * 9000).to_bytes(2, "little", signed=True)
            frames += b"\0\0" * int(off * rate)
            t += on + off
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))


def baresip_config(run, accounts):
    """baresip's configuration: no account, no password. TLS servers are checked against the system's
    certificates. Its control socket is a Unix socket in the runtime folder (never a TCP port)."""
    transports = "tls" if all(a.get("transport", "tls") == "tls" for a in accounts) else "udp,tls"
    return "\n".join([
        "poll_method epoll",
        # A random port on each local address (the connections to the provider leave from it), and no
        # listening socket for TCP or TLS: with the registrar filter baresip only connects out, and takes
        # requests only from its registrar's address (check_origin, on by default). The UDP socket of a
        # --plain account cannot be avoided (UDP SIP is sent from it); it takes requests from the
        # registrar only, and the firewall drops what nobody asked for.
        "sip_listen 0.0.0.0:0",
        f"sip_transports {transports}",
        "filter_registrar udp,tcp,tls",
        f"sip_cafile {CA_FILE}",
        "sip_verify_server yes",
        "call_accept no",
        f"module_path {MODULES}",
        # (the instance id SIP outbound needs, kept in ~/.config/osyr/call/uuid: the same across starts)
        "module uuid.so",
        "module ctrl_tcp.so",
        "module g711.so", "module opus.so", "module srtp.so", "module stun.so", "module ice.so",
        "module turn.so", "module pipewire.so", "module auconv.so", "module auresamp.so",
        "module_app menu.so",
        f"ctrl_tcp_listen unix:{os.path.join(run, 'ctrl.sock')}",
        f"audio_player pipewire,{AEC_SINK}",
        f"audio_source pipewire,{AEC_SOURCE}",
        "audio_alert pipewire",
        f"ring_aufile {os.path.join(run, 'ring.wav')}",
        f"ringback_aufile {os.path.join(run, 'ringback.wav')}",
        "opus_bitrate 28000",
        "",
    ])


def peer_of(ev):
    """What the person sees of the other end: a number when the address is one, else the address."""
    uri = str(ev.get("peeruri") or ev.get("param") or "")
    m = store.SIP.fullmatch(uri.strip("<>"))
    if m and m.group(1):
        number = store.clean_number(m.group(1)[:-1])
        if number:
            return number
    return uri.strip("<>")[:120]


def end_code(param):
    """How a call ended, as a code for the traces: SIP_486, or CLOSED (never the text: it may hold an
    address)."""
    m = SIP_CODE.search(str(param or ""))
    return f"SIP_{m.group(1)}" if m else "CLOSED"


class Daemon:
    """The parts can be replaced (tests): spawn(run_dir) -> a process with poll()/terminate()/wait();
    aec: an object with start(source=None) -> bool, stop(), available(); notice(title, body, tag);
    close_notice(tag); clock."""

    def __init__(self, spawn=None, aec=None, notice=None, close_notice=None, clock=time.time, bar=None,
                 ctrl_wait=10.0, exit=os._exit):
        self.spawn = spawn or self._spawn
        self.aec = aec if aec is not None else self._aec()
        self.notice = notice or (lambda title, body, tag: notify.send(title, body, "critical", 60000, replace=tag))
        self.close_notice = close_notice or notify.close
        self.clock = clock
        self.bar = bar or voice.refresh_bar
        self.ctrl_wait = ctrl_wait
        self.lock = threading.RLock()
        self.call = None        # the current call: id, dir, state, peer, name, account, risk, since, answered
        self.muted = False
        self.accounts = {}      # name -> "registering" | "ok" | "failed"
        self.ctrl = None
        self.proc = None
        self.stopping = False
        self.crashed = False    # baresip went away without being asked: the service exits 1 (systemd restarts it)
        self.exit = exit
        self.server = None

    # --- Parts --------------------------------------------------------------------------------
    @staticmethod
    def _aec():
        from ..talk import AEC_LIB, EchoCancel
        return EchoCancel(conf=AEC_CONF, lib=AEC_LIB, nodes=(AEC_SOURCE, AEC_SINK), capture="osyr-call-capture")

    @staticmethod
    def _spawn(run):
        return subprocess.Popen([BARESIP, "-f", os.path.join(run, "baresip")], stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

    def trace(self, what, event="ok", code="OK", seconds=None, detail=None):
        trace.record(f"call {what}", event, code, seconds, detail)

    # --- Start ---------------------------------------------------------------------------------
    def prepare(self):
        run = store.private_dir(store.run_dir())
        conf = store.private_dir(os.path.join(run, "baresip"))
        accounts = store.load_accounts()
        with open(os.path.join(conf, "config"), "w") as f:
            f.write(baresip_config(run, accounts))
        open(os.path.join(conf, "accounts"), "w").close()  # (accounts come over the control socket)
        with open(os.path.join(conf, "uuid"), "w") as f:
            f.write(store.instance_uuid())  # (no line end: baresip checks the file's whole length)
        try:
            tone(os.path.join(run, "ring.wav"), [((440, 480), 1.0, 2.0)], 3)       # a phone ringing
            tone(os.path.join(run, "ringback.wav"), [((425,), 1.0, 4.0)], 5)       # the other end rings
        except OSError:
            pass
        return run, accounts

    def start(self):
        """baresip up, connected, accounts given. (ok, code)."""
        t0 = time.monotonic()
        run, accounts = self.prepare()
        if not accounts:
            self.trace("start", "fail", "CALL_NO_ACCOUNT")
            return False, "CALL_NO_ACCOUNT"
        sock = os.path.join(run, "ctrl.sock")
        try:
            os.unlink(sock)
        except OSError:
            pass
        try:
            self.proc = self.spawn(run)
        except OSError as e:
            self.trace("start", "fail", "CALL_NO_BARESIP", detail=type(e).__name__)
            return False, "CALL_NO_BARESIP"
        end = time.monotonic() + self.ctrl_wait
        while time.monotonic() < end:
            if self.proc.poll() is not None:
                self.trace("start", "fail", f"EXIT_{self.proc.returncode}")
                return False, "CALL_BARESIP_EXITED"
            if os.path.exists(sock):
                try:
                    self.ctrl = Ctrl(sock, self.on_event, self.on_ctrl_closed).connect()
                    break
                except OSError:
                    pass
            time.sleep(0.1)
        if self.ctrl is None:
            self.trace("start", "fail", "CALL_NO_CONTROL")
            self.stop_baresip()
            return False, "CALL_NO_CONTROL"
        for a in accounts:
            self.add_account(a)
        self.write_state()
        self.trace("start", "ok", "OK", time.monotonic() - t0, f"{len(accounts)} accounts")
        return True, "OK"

    def add_account(self, a):
        password = store.read_password(a["name"])
        if password is None:
            self.accounts[a["name"]] = "no password"
            self.trace("register", "fail", "CALL_NO_PASSWORD")
            return
        try:
            ok, _ = self.ctrl.command("uanew", store.account_line(a, password))  # (its answer repeats the line)
        except (CtrlError, ValueError, TypeError):
            ok = False
        self.accounts[a["name"]] = "registering" if ok else "failed"
        if not ok:
            self.trace("register", "fail", "CALL_ACCOUNT_REFUSED")

    def stop_baresip(self):
        p = self.proc
        if p and p.poll() is None:
            p.terminate()
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                p.kill()

    def on_ctrl_closed(self):
        if not self.stopping:
            rc = self.proc.poll() if self.proc else None
            self.trace("baresip", "fail", "CALL_BARESIP_EXITED", detail=f"rc {rc}")
            self.crashed = True
            self.end_call("CALL_BARESIP_EXITED")
            self.shutdown()
            self.exit(1)  # (a failure: systemd starts it again, Restart=on-failure)

    # --- State --------------------------------------------------------------------------------
    def write_state(self):
        with self.lock:
            c = dict(self.call) if self.call else None
            if c:
                c["muted"] = self.muted
                c["seconds"] = round(self.clock() - c["answered"]) if c.get("answered") else 0
            s = {"pid": os.getpid(), "call": c, "accounts": dict(self.accounts)}
        try:
            store.write_private(store.state_file(), json.dumps(s, ensure_ascii=False))
        except OSError:
            pass
        self.bar()

    def account_of(self, ev):
        aor = str(ev.get("accountaor") or "")
        for a in store.load_accounts():
            if store.account_aor(a).lower() == aor.lower():
                return a["name"]
        return "?"

    # --- baresip's events ------------------------------------------------------------------------
    def on_event(self, ev):
        kind, cls = str(ev.get("type") or ""), str(ev.get("class") or "")
        if cls in ("ua", "register") and kind in ("REGISTER_OK", "REGISTER_FAIL"):  # (baresip 4.13: class "ua")
            name = self.account_of(ev)
            if kind == "REGISTER_OK":
                if self.accounts.get(name) != "ok":
                    self.trace("register", "ok", "OK")
                self.accounts[name] = "ok"
            elif kind == "REGISTER_FAIL":
                was = self.accounts.get(name)
                self.accounts[name] = "failed"
                code = end_code(ev.get("param"))
                self.trace("register", "fail", code.replace("SIP_", "REGISTER_") if code != "CLOSED" else "REGISTER_FAIL")
                if was != "failed":
                    self.notice(words("reg_fail").format(name), words("reg_hint"), "call-register")
            self.write_state()
            return
        if cls != "call":
            return
        cid = str(ev.get("id") or "")
        with self.lock:
            c = self.call
            if c and c["dir"] == "out" and not c["id"] and str(ev.get("direction")) == "outgoing" and cid:
                c["id"] = cid  # (its events come before the answer to 'dial' that names it)
            if kind == "CALL_INCOMING":
                if c and c["id"] != cid:  # already in a call: the new one is refused (busy), and kept as missed
                    # (not on this thread: it is the one that reads baresip's answer)
                    threading.Thread(target=self.send, args=("hangup", f"{cid} scode=486"), daemon=True).start()
                    store.add_history({"t": store.now(), "dir": "in", "peer": peer_of(ev), "account": self.account_of(ev),
                                       "seconds": 0, "answered": False, "end": "BUSY"})
                    self.trace("incoming", "busy", "SIP_486")
                    return
                # (the name an incoming call gives is the caller's own words: shown to the person in the
                # notice, kept apart as caller_says, never handed to the model as a contact's name)
                says = re.sub(r"[\x00-\x1f]", "", str(ev.get("peerdisplayname") or ""))[:60]
                self.call = {"id": cid, "dir": "in", "state": "ringing", "peer": peer_of(ev), "name": "",
                             "caller_says": says, "account": self.account_of(ev), "since": self.clock(),
                             "answered": None}
                self.muted = False
                self.trace("incoming", "ok", "RINGING")
                who = f"{says} ({self.call['peer']})" if says else self.call["peer"]
                self.notice(f"{words('incoming')}: {who}", words("keys"), "call")
            elif kind in ("CALL_ANSWERED", "CALL_ESTABLISHED") and cid and not (c and c["id"] == cid):
                # a call this service does not know is talking (one that was hung up while it was being set up):
                # it is ended, never left with the microphone open
                threading.Thread(target=self.send, args=("hangup", cid), daemon=True).start()
                self.trace("stray", "fail", "CALL_STRAY_HUNG_UP")
                return
            elif c and c["id"] == cid and kind in ("CALL_ANSWERED", "CALL_ESTABLISHED"):
                if not c.get("answered"):
                    c["answered"] = self.clock()
                    self.trace("established", "ok", "OK", self.clock() - c["since"])
                c["state"] = "active" if c["state"] != "held" else "held"
                self.close_notice("call")
            elif c and c["id"] == cid and kind in ("CALL_RINGING", "CALL_PROGRESS", "CALL_OUTGOING"):
                c["state"] = "calling" if c["dir"] == "out" else c["state"]
            elif kind == "CALL_CLOSED" and c and c["id"] == cid:
                self.end_call(end_code(ev.get("param")))
                return
            elif kind == "CALL_CLOSED" and c is None:
                return
        self.write_state()

    def end_call(self, code):
        with self.lock:
            c, self.call = self.call, None
            self.muted = False
        if not c:
            return
        self.aec.stop()
        self.close_notice("call")
        talked = round(self.clock() - c["answered"]) if c.get("answered") else 0
        store.add_history({"t": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(c["since"])), "dir": c["dir"],
                           "peer": c["peer"], "name": c.get("name") or "", "caller_says": c.get("caller_says") or "",
                           "account": c["account"],
                           "seconds": talked, "answered": bool(c.get("answered")), "end": code})
        self.trace("ended", "ok", code, talked, f"{c['dir']} {'answered' if c.get('answered') else 'not answered'}")
        if c["dir"] == "in" and not c.get("answered"):
            who = f"{c['caller_says']} ({c['peer']})" if c.get("caller_says") else c["peer"]
            self.notice(words("missed"), who, "call-missed")
        self.write_state()

    def send(self, command, params=""):
        try:
            return self.ctrl.command(command, params)
        except (CtrlError, AttributeError) as e:
            self.trace(command, "fail", "CALL_NO_CONTROL", detail=type(e).__name__)
            return False, "baresip did not answer"

    def mic_on(self):
        """The echo canceller, when a call is about to use the microphone. Without it, the call goes on
        with the default microphone and loudspeaker (baresip's streams fall back to them)."""
        try:
            if self.aec.available():
                ok = self.aec.start()
                self.trace("echo-cancel", "ok" if ok else "fail", "OK" if ok else "CALL_NO_ECHO_CANCEL")
                return ok
            self.trace("echo-cancel", "fail", "CALL_NO_ECHO_CANCEL", detail="not available")
        except Exception as e:  # noqa: BLE001 (a call never fails for the canceller)
            self.trace("echo-cancel", "fail", "CALL_NO_ECHO_CANCEL", detail=type(e).__name__)
        return False

    # --- Requests of osyr call ---------------------------------------------------------------------
    def handle(self, req):
        op = str(req.get("op") or "")
        fn = getattr(self, f"op_{op}", None) if re.fullmatch(r"[a-z]{2,12}", op) else None
        if fn is None:
            return {"ok": False, "code": "CALL_BAD_REQUEST"}
        return fn(req)

    def op_status(self, req):
        self.write_state()
        return {"ok": True, "code": "OK", "data": store.read_state()}

    def op_dial(self, req):
        acc = store.find_account(req.get("account"))
        uri = str(req.get("uri") or "")
        if acc is None:
            return {"ok": False, "code": "CALL_NO_ACCOUNT"}
        if not store.is_sip(uri):
            return {"ok": False, "code": "CALL_BAD_TARGET"}
        # The person's yes is checked here too, for every call (spend and send): the risk worked out again
        # from the address, and the token that only a yes in the chat (or at the terminal) hands over
        risk = store.classify(uri, acc)[0]
        if str(req.get("confirm") or "") != store.token(risk, acc["name"], uri):
            self.trace("dial", "fail", "CALL_NOT_CONFIRMED")
            return {"ok": False, "code": "CALL_NOT_CONFIRMED"}
        with self.lock:
            if self.call:
                return {"ok": False, "code": "CALL_BUSY", "data": {"state": self.call["state"]}}
            self.call = {"id": "", "dir": "out", "state": "calling", "peer": str(req.get("shown") or uri)[:120],
                         "name": str(req.get("name") or "")[:60], "account": acc["name"],
                         "risk": risk, "since": self.clock(), "answered": None}
            self.muted = False
        self.mic_on()
        ok, data = self.send("uafind", store.account_aor(acc))
        if ok:
            ok, data = self.send("dial", uri)
        m = re.search(r"call id: (\S+)", data or "")
        if not ok or not m:
            with self.lock:
                self.call = None
            self.aec.stop()
            self.write_state()
            self.trace("dial", "fail", "CALL_DIAL_FAILED")
            return {"ok": False, "code": "CALL_DIAL_FAILED"}
        with self.lock:
            mine = self.call is not None and self.call["dir"] == "out" and self.call["id"] in ("", m.group(1))
            if mine:
                self.call["id"] = m.group(1)
        if not mine:
            # it ended, or the person hung up, before baresip's answer named it: if it is still being set up,
            # it must not go on unseen
            self.send("hangup", m.group(1))
            return {"ok": False, "code": "CALL_FAILED", "data": {"state": "ended"}}
        self.trace("dial", "ok", "OK", detail=risk)
        self.write_state()
        return {"ok": True, "code": "OK", "data": {"state": "calling"}}

    def op_answer(self, req):
        with self.lock:
            c = self.call
            if not c or c["state"] != "ringing":
                return {"ok": False, "code": "CALL_NOTHING_RINGING"}
        self.mic_on()
        ok, _ = self.send("accept", c["id"])
        if not ok:
            self.aec.stop()
            self.trace("answer", "fail", "CALL_ANSWER_FAILED")
            return {"ok": False, "code": "CALL_ANSWER_FAILED"}
        with self.lock:
            if self.call:
                self.call["state"] = "active"
                self.call.setdefault("answered", None)
                if not self.call["answered"]:
                    self.call["answered"] = self.clock()
        self.close_notice("call")
        self.trace("answer", "ok", "OK", self.clock() - c["since"])
        self.write_state()
        return {"ok": True, "code": "OK", "data": {"peer": c["peer"], "name": c.get("name") or ""}}

    def op_hangup(self, req):
        with self.lock:
            c = self.call
        if not c:
            return {"ok": False, "code": "CALL_NO_CALL"}
        refuse = c["state"] == "ringing"
        if c["id"]:
            ok, _ = self.send("hangup", c["id"] + (" scode=486" if refuse else ""))
        else:  # (dialling: baresip has not named the call yet; whatever goes out is ended, and so is ours)
            self.send("hangupall", "dir=out")
            ok = False
        if not ok:
            self.end_call("HANGUP_LOCAL")  # (whatever baresip says, the person wants it over)
        self.trace("hangup", "ok", "REFUSED" if refuse else "OK")
        return {"ok": True, "code": "OK", "data": {"refused": refuse}}

    def _in_call(self):
        with self.lock:
            c = self.call
        return c if c and c["state"] in ("active", "held", "calling") and c["id"] else None

    def op_mute(self, req):
        c = self._in_call()
        if not c:
            return {"ok": False, "code": "CALL_NO_CALL"}
        want = {"on": True, "off": False}.get(req.get("state"), not self.muted)
        if want != self.muted:
            ok, _ = self.send("mute", c["id"])
            if not ok:
                return {"ok": False, "code": "CALL_FAILED"}
            self.muted = want
        self.write_state()
        return {"ok": True, "code": "OK", "data": {"muted": self.muted}}

    def op_hold(self, req):
        c = self._in_call()
        if not c:
            return {"ok": False, "code": "CALL_NO_CALL"}
        want = {"on": True, "off": False}.get(req.get("state"), c["state"] != "held")
        if want != (c["state"] == "held"):
            ok, _ = self.send("hold" if want else "resume", c["id"])
            if not ok:
                return {"ok": False, "code": "CALL_FAILED"}
            with self.lock:
                if self.call:
                    self.call["state"] = "held" if want else "active"
        self.write_state()
        return {"ok": True, "code": "OK", "data": {"held": want}}

    def op_dtmf(self, req):
        c = self._in_call()
        digits = str(req.get("digits") or "").upper()
        if not c:
            return {"ok": False, "code": "CALL_NO_CALL"}
        if not DTMF.fullmatch(digits):
            return {"ok": False, "code": "CALL_BAD_DTMF"}
        ok, _ = self.send("sndcode", digits)
        return {"ok": ok, "code": "OK" if ok else "CALL_FAILED", "data": {"sent": len(digits)}}

    # --- The socket for osyr call -------------------------------------------------------------------
    def serve(self, path=None):
        path = path or store.socket_path()
        try:
            os.unlink(path)
        except OSError:
            pass
        old = os.umask(0o177)
        try:
            srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            srv.bind(path)
        finally:
            os.umask(old)
        srv.listen(8)
        self.server = srv
        while not self.stopping:
            try:
                conn, _ = srv.accept()
            except OSError:
                break
            threading.Thread(target=self._client, args=(conn,), daemon=True).start()

    def _client(self, conn):
        with conn:
            try:
                # only this user: the folder is 0700 and the socket 0600, and the peer is checked too
                import struct
                cred = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
                _, uid, _ = struct.unpack("3i", cred)
                if uid != os.getuid():
                    return
                conn.settimeout(30)
                data = b""
                while not data.endswith(b"\n") and len(data) < 65536:
                    piece = conn.recv(4096)
                    if not piece:
                        break
                    data += piece
                req = json.loads(data.decode() or "{}")
                res = self.handle(req if isinstance(req, dict) else {})
            except (OSError, ValueError) as e:
                res = {"ok": False, "code": "CALL_BAD_REQUEST", "data": {"error": type(e).__name__}}
            try:
                conn.sendall((json.dumps(res, ensure_ascii=False) + "\n").encode())
            except OSError:
                pass

    def shutdown(self, *_):
        self.stopping = True
        self.end_call("SHUTDOWN")
        try:
            if self.ctrl:
                self.ctrl.close()
        except Exception:  # noqa: BLE001
            pass
        self.stop_baresip()
        self.aec.stop()
        try:
            os.unlink(store.state_file())
        except OSError:
            pass
        if self.server:
            try:
                self.server.close()
            except OSError:
                pass
        self.bar()


def ask(req, path=None, timeout=30):
    """osyr call's side: one request to the daemon, as (answer, None) or (None, why). why is "absent" when the
    service is not there (no socket, or nobody listening at it); anything else means it is there and did not answer:
    "timeout", "no_reply" (closed without a word, or reset), "bad_reply", or the error's name.
    12 Dec 2026 (review): a daemon that hangs in the middle of a call is not "no call" (the microphone may be open),
    so osyr call answer/hangup/mute... must tell the two apart; request() keeps its one answer for its other callers."""
    path = path or store.socket_path()
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            try:
                s.connect(path)
            except (FileNotFoundError, ConnectionRefusedError):
                return None, "absent"
            s.sendall((json.dumps(req) + "\n").encode())
            data = b""
            while not data.endswith(b"\n"):
                piece = s.recv(65536)
                if not piece:
                    break
                data += piece
        if not data.strip():
            return None, "no_reply"
        res = json.loads(data.decode())
    except TimeoutError:
        return None, "timeout"
    except (ConnectionResetError, BrokenPipeError):
        return None, "no_reply"     # (it closed on us: the same as closing without a word)
    except ValueError:
        return None, "bad_reply"
    except OSError as e:
        return None, type(e).__name__
    return (res, None) if isinstance(res, dict) else (None, "bad_reply")


def request(req, path=None, timeout=30):
    """osyr call's side: one request to the daemon. None when it is not running or did not answer (ask() says which)."""
    return ask(req, path, timeout)[0]


def main():
    d = Daemon()
    ok, code = d.start()
    if not ok:
        print(f"osyr-calld: {code}", file=sys.stderr)
        d.shutdown()
        return 0 if code == "CALL_NO_ACCOUNT" else 1
    signal.signal(signal.SIGTERM, lambda *a: (d.shutdown(), os._exit(1 if d.crashed else 0)))
    signal.signal(signal.SIGINT, lambda *a: (d.shutdown(), os._exit(1 if d.crashed else 0)))
    d.serve()
    return 0
