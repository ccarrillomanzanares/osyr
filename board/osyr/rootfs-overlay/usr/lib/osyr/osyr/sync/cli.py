"""osyr sync — the person's commands for keeping their devices the same (docs/SYNC-PROTOCOL.md).

  osyr sync on <server-url> <setup-code> [--name N]   the first device: enrol, make the keys, the devices list
  osyr sync add                                       another device: shows a code, checks the 6 digits, hands
                                                      over the keys (the inviter's side of pairing)
  osyr sync join <server-url> <code> [--name N]       on the new device (the joiner's side)
  osyr sync now                                       one sync cycle (what the timer runs every 5 minutes)
  osyr sync devices                                   the devices of this space
  osyr sync forget <name>                             a lost or given-away device: refused by the server, and the
                                                      others take a new key it does not have
  osyr sync off                                       this device leaves: its token and keys are forgotten

They are the person's, never the assistant's: refused with --json, inside a chat's session (OSYR_CHAT_SESSION),
and, for the ones that change who is in, without a terminal. The chat refuses the `sync` space too
(USER_ONLY) and the shell guard blocks `osyr sync`.

The functions below (on, add, join, now, devices, forget, off) take where to write, what to show and how to ask
as arguments, so the tests drive them; register() wires them into `osyr`.
"""
import os
import shutil
import socket
import subprocess
import sys
import time

from ..result import Result, fail

WAIT = 600            # seconds a pairing waits for the other side (the invite lives 10 minutes)
JOIN_SETTLE = 60      # seconds the new device waits for the devices list that names it
YES = ("y", "yes", "s", "si", "sí")
TIMER_HINT = "To sync every 5 minutes: systemctl --user enable --now osyr-sync.timer"


class Stop(Exception):
    """A pairing or a command stopped: code, text for the person."""

    def __init__(self, code, text):
        super().__init__(text)
        self.code, self.text = code, text


# --- This device's account: keys.json and state.json in one 0700 folder ----------------------

class Account:
    def __init__(self, directory=None, home=None, clock=time.time):
        from . import keys
        self.dir = directory or keys.default_dir()
        self.home = home
        self.clock = clock
        self.keys = self.me = None

    @property
    def state_path(self):
        return os.path.join(self.dir, "state.json")

    def exists(self):
        return os.path.lexists(os.path.join(self.dir, "keys.json"))

    def load(self):
        from . import keys
        try:
            self.keys, self.me = keys.load_state(self.dir)
        except FileNotFoundError:
            raise Stop("SYNC_OFF", "Sync is not on for this device: osyr sync on (the first device) or "
                                   "osyr sync join (another one).") from None
        if self.keys is None:
            raise Stop("SYNC_NOT_JOINED", "This device has not been given the keys yet: run osyr sync join again.")
        return self

    def save_keys(self):
        from . import keys
        keys.save_state(self.keys, self.me, self.dir)

    def client(self):
        from .client import Client
        return Client(self.me.server, self.me.token)

    def state(self):
        from .state import State
        return State.load(self.state_path, device=self.me.device)

    def sources(self):
        from . import sources as S
        if not self.home:
            return S.default_sources()
        data = os.path.join(self.home, ".local", "share", "osyr")
        return {s.kind: s for s in (S.NotesSource(os.path.join(self.home, "Notes")),
                                    S.DocumentsSource(os.path.join(self.home, "Documents")),
                                    S.EventsSource(os.path.join(self.home, "Calendar")),
                                    S.ChatsSource(os.path.join(data, "chats")),
                                    S.MemorySource(os.path.join(data, "memory.json")))}

    def engine(self, st=None, client=None):
        from .engine import Engine
        st = st or self.state()
        return Engine(st, self.sources(), self.keys, client or self.client(), self.name(st), None, self.clock,
                      device=self.me, save_keys=self.save_keys)

    def name(self, st=None):
        for d in (st.devices if st else []):
            if d.get("device") == self.me.device:
                return d.get("name")
        return socket.gethostname()


def entry(me, name, added_by, at):
    return {"device": me.device if hasattr(me, "device") else me, "name": name,
            "public": (me.public if hasattr(me, "public") else b"").hex(), "added_by": added_by, "at": int(at)}


def poll(client, slot, code, wait, sleep, notfound):
    """A pairing slot's bytes, once the other side has put them there."""
    end = time.monotonic() + wait
    while True:
        try:
            return client.pairing_get(slot, code)
        except notfound:
            pass
        if time.monotonic() >= end:
            raise Stop("SYNC_PAIR_TIMEOUT", "The other device did not answer in time. Start again.")
        sleep(1)


def report_text(r):
    parts = [f"{r['sent']} sent", f"{r['received']} received"]
    if r["deleted"]:
        parts.append(f"{r['deleted']} deleted")
    lines = ["Synced: " + ", ".join(parts) + "."]
    if r.get("rotated"):
        lines.append(f"New key taken (from {r['rotated']['from']}).")
    for c in r["conflicts"]:
        lines.append(f"Changed on two devices: {c['kind']} {c['id']} — {c['what']} (from {c['from']}).")
    lines += [f"Note: {w}" for w in r["warnings"]]
    return "\n".join(lines)


# --- The commands -----------------------------------------------------------------------------

def on(server, code, name=None, acc=None, out=print):
    """The first device of a space: enrols with the setup code, makes the keys and the devices list."""
    from . import keys
    from .client import Client
    acc = acc or Account()
    if acc.exists():
        raise Stop("SYNC_ALREADY_ON", "Sync is already on for this device (osyr sync off first).")
    name = name or socket.gethostname()
    c = Client(server).enroll(code, name)
    acc.me = keys.Device.new(c.device, c.token, server.rstrip("/"))
    acc.keys = keys.SyncKeys.new()
    acc.save_keys()
    st = acc.state()
    eng = acc.engine(st, c)
    eng.write_devices(lambda entries: [e for e in entries if e["device"] != acc.me.device]
                      + [entry(acc.me, name, acc.me.device, acc.clock())])
    r = eng.cycle()
    out(f"Sync is on. This device is '{name}'.\n" + report_text(r))
    out("To add another device: osyr sync add (here), then osyr sync join on the other one.")
    out(TIMER_HINT)
    return r


def add(acc=None, out=print, ask=input, sleep=time.sleep, wait=WAIT, show_qr=True):
    """The inviter's side of pairing (section 2): code, b_commit, a_pub, b_pub, the 6 digits, the yes, the wrap."""
    from . import keys
    from .client import NotFound
    acc = (acc or Account()).load()
    c = acc.client()
    st = acc.state()
    code, _ = c.invite()
    line = f"osyr sync join {acc.me.server} {code}"
    out(f"On the other device, run:\n\n    {line}\n\n(the code works for 10 minutes)")
    if show_qr and shutil.which("qrencode"):
        subprocess.run(["qrencode", "-t", "ANSIUTF8", "-m", "1", line])
    out("Waiting for the other device... (Ctrl+C to cancel)")
    b_commit = poll(c, "b_commit", code, wait, sleep, NotFound)
    known = {d.get("device") for d in st.devices} | {acc.me.device}
    new = [d for d in c.devices() if d["device"] not in known]
    if not new:
        raise Stop("SYNC_PAIR_LOST", "The new device is not on the server's list: run osyr sync add again.")
    b = max(new, key=lambda d: (d.get("created") or 0, d["device"]))  # (the one that just enrolled)

    def stop(code_, text):
        try:
            c.forget(b["device"])  # its token is refused from now on: it was never given the keys
        except NotFound:
            pass
        raise Stop(code_, text)
    c.pairing_put("a_pub", code, acc.me.public)
    b_pub = poll(c, "b_pub", code, wait, sleep, NotFound)
    if poll(c, "b_commit", code, 0, sleep, NotFound) != b_commit or not keys.check_commit(b_commit, b_pub):
        stop("SYNC_PAIR_TAMPERED", "The server changed a key during the pairing: stopped, nothing was handed "
                                   "over. Tell whoever runs the server.")
    digits = keys.check_digits(acc.me.public, b_pub)
    out(f"\nCheck digits:  {digits[:3]} {digits[3:]}\n")
    answer = ask(f"Does '{b.get('name')}' show the same 6 digits? [y/N] ").strip().lower()
    if answer not in YES:
        stop("SYNC_PAIR_DECLINED", "Not the same digits: stopped, nothing was handed over.")
    c.pairing_put("wrap", code, keys.wrap_for_pairing(acc.keys, acc.me.private, acc.me.public, b_pub))
    eng = acc.engine(st, c)
    eng.write_devices(lambda entries: [e for e in entries if e["device"] != b["device"]]
                      + [{"device": b["device"], "name": b.get("name") or b["device"][:8], "public": b_pub.hex(),
                          "added_by": acc.me.device, "at": int(acc.clock())}])
    out(f"Added '{b.get('name')}'. It syncs from now on.")
    return b


def join(server, code, name=None, acc=None, out=print, sleep=time.sleep, wait=WAIT, settle=JOIN_SETTLE):
    """The joiner's side of pairing: b_commit, then (after a_pub) b_pub, the digits, the wrap; then a first sync."""
    from . import keys
    from .client import Client, NotFound
    acc = acc or Account()
    if acc.exists():
        raise Stop("SYNC_ALREADY_ON", "Sync is already on for this device (osyr sync off first).")
    name = name or socket.gethostname()
    c = Client(server).enroll(code, name)
    acc.me = keys.Device.new(c.device, c.token, server.rstrip("/"))
    keys.save_state(None, acc.me, acc.dir)
    c.pairing_put("b_commit", code, keys.commit(acc.me.public))
    out("Waiting for the other device...")
    a_pub = poll(c, "a_pub", code, wait, sleep, NotFound)
    c.pairing_put("b_pub", code, acc.me.public)
    digits = keys.check_digits(a_pub, acc.me.public)
    out(f"\nCheck digits:  {digits[:3]} {digits[3:]}\n\nSay yes on the other device only if it shows the same.")
    wrap = poll(c, "wrap", code, wait, sleep, NotFound)
    acc.keys = keys.unwrap_pairing(wrap, acc.me.private, acc.me.public, a_pub)
    acc.save_keys()
    st = acc.state()
    eng = acc.engine(st, c)
    end = time.monotonic() + settle
    while True:  # the inviter writes the devices list right after the wrap
        r = eng.cycle()
        if any(d.get("device") == acc.me.device for d in st.devices) or time.monotonic() >= end:
            break
        sleep(1)
    out(f"Joined as '{name}'.\n" + report_text(r))
    out(TIMER_HINT)
    return r


def finish_rotation(acc, st, eng, out=print):
    """The rotation this device started (forget) and has not finished: the new key to every other device,
    the devices list without the forgotten one, then every item sealed again."""
    from . import keys
    rot = (st.reseal or {}).get("rotation")
    if not rot:
        return
    epoch, key = rot["epoch"], acc.keys.epochs.get(rot["epoch"])
    c = eng.client
    for d in list(st.devices):
        if d["device"] in (acc.me.device, rot["forget"]) or d["device"] in rot.get("done", []):
            continue
        c.keys_put(d["device"], keys.wrap_rotation(acc.me.private, d["device"], bytes.fromhex(d["public"]),
                                                   acc.me.device, epoch, key))
        rot.setdefault("done", []).append(d["device"])
        st.reseal = {"rotation": rot}
        st.save()
    eng.write_devices(lambda entries: [e for e in entries if e["device"] != rot["forget"]])
    eng.start_reseal()


def now(acc=None, out=print):
    acc = (acc or Account()).load()
    st = acc.state()
    eng = acc.engine(st)
    finish_rotation(acc, st, eng, out)
    r = eng.cycle()
    out(report_text(r))
    return r


def devices(acc=None, out=print):
    acc = (acc or Account()).load()
    st = acc.state()
    names = {d["device"]: d.get("name") for d in st.devices}
    listed = acc.client().devices()
    for d in listed:
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(d.get("last_seen") or 0)) if d.get("last_seen") else "never"
        me = "  (this one)" if d["device"] == acc.me.device else ""
        out(f"{names.get(d['device']) or d.get('name')}  last seen {when}{me}")
    return listed


def find_device(st, me, said):
    said = said.strip()
    hits = [d for d in st.devices if d.get("name") == said or d.get("device") == said]
    if not hits:
        hits = [d for d in st.devices if said and (d.get("name") or "").lower() == said.lower()]
    if len(hits) != 1:
        raise Stop("SYNC_NO_SUCH_DEVICE", f"No single device called '{said}': see osyr sync devices.")
    if hits[0]["device"] == me:
        raise Stop("SYNC_FORGET_SELF", "That is this device: to leave, osyr sync off.")
    return hits[0]


def forget(said, acc=None, out=print, ask=input):
    """A device that must no longer sync: the server refuses it at once; the others get a new key it lacks."""
    from .client import NotFound
    acc = (acc or Account()).load()
    st = acc.state()
    d = find_device(st, acc.me.device, said)
    answer = ask(f"Forget '{d.get('name')}'? It will no longer sync, and the other devices change keys. [y/N] ")
    if answer.strip().lower() not in YES:
        raise Stop("SYNC_DECLINED", "Nothing was changed.")
    c = acc.client()
    try:
        c.forget(d["device"])
    except NotFound:
        pass  # (already refused by the server)
    epoch, _ = acc.keys.rotate()
    acc.save_keys()  # (first: a crash then still holds the key the others are about to receive)
    st.reseal = {"rotation": {"epoch": epoch, "forget": d["device"], "done": []}}
    st.save()
    eng = acc.engine(st, c)
    finish_rotation(acc, st, eng, out)
    r = eng.cycle()
    out(f"'{d.get('name')}' is forgotten; the other devices take the new key at their next sync.\n" + report_text(r))
    return r


def off(acc=None, out=print, ask=input):
    """This device leaves the space: the server refuses its token, and its keys and state are deleted here.
    The synced files stay as they are."""
    from .client import SyncError
    acc = acc or Account()
    if not acc.exists():
        raise Stop("SYNC_OFF", "Sync is not on for this device.")
    answer = ask("Turn sync off on this device? Its keys are forgotten here; your files stay. [y/N] ")
    if answer.strip().lower() not in YES:
        raise Stop("SYNC_DECLINED", "Nothing was changed.")
    try:
        acc.load()
        acc.client().forget(acc.me.device)
    except (Stop, SyncError, OSError):
        pass  # (already refused, or the server cannot be reached: the keys are forgotten here anyway)
    for f in ("keys.json", "state.json"):
        try:
            os.remove(os.path.join(acc.dir, f))
        except FileNotFoundError:
            pass
    out("Sync is off on this device. Your files stay; the other devices keep syncing. "
        "Forget it from another device too (osyr sync forget) so they change keys.")


# --- In the osyr command ----------------------------------------------------------------------

PERSON_ONLY = ("on", "add", "join", "forget", "off")


def run(args):
    """`osyr sync ...`: the person's alone."""
    if getattr(args, "json", False) or os.environ.get("OSYR_CHAT_SESSION"):
        return fail("USER_ONLY", "Sync is set up and run by the user in a terminal (osyr sync), never by the "
                                 "assistant. Tell the user; do not try another way.")
    if args.action in PERSON_ONLY and not (sys.stdin.isatty() and sys.stdout.isatty()):
        return fail("USER_ONLY", f"osyr sync {args.action} asks the user questions: run it in a terminal.")
    from .client import Refused as ServerRefused, SyncError
    try:
        from .crypto import Unavailable
    except ImportError:  # (never: crypto is in the same package)
        Unavailable = RuntimeError
    try:
        if args.action == "on":
            on(args.server, args.code, args.name)
        elif args.action == "add":
            add()
        elif args.action == "join":
            join(args.server, args.code, args.name)
        elif args.action == "now":
            r = now()
            return Result(True, "OK", {k: (len(v) if isinstance(v, list) else v) for k, v in r.items()
                                       if k in ("sent", "received", "deleted", "conflicts", "warnings")})
        elif args.action == "devices":
            devices()
        elif args.action == "forget":
            forget(" ".join(args.device))
        elif args.action == "off":
            off()
    except Stop as e:
        return fail(e.code, text=e.text)
    except ServerRefused:
        return fail("SYNC_REFUSED", text="The sync server refused this device: it was forgotten from another device "
                                         "(or its token is wrong). osyr sync off, then join again if it should sync.")
    except (SyncError, ValueError) as e:
        return fail("SYNC_SERVER", text=f"Sync failed: {e}")
    except Unavailable as e:
        return fail("SYNC_NO_CRYPTO", text=f"No usable libcrypto on this system: {e}")
    return Result(True, "OK", {})


def register(sub):
    p = sub.add_parser("sync", help="keep your devices the same through your own server (yours to run, in a terminal)")
    s = p.add_subparsers(dest="action", required=True)
    a = s.add_parser("on", help="the first device: turn sync on with the setup code of your server")
    a.add_argument("server", help="the server's address, e.g. https://example.org/osyr-sync")
    a.add_argument("code", help="the setup code the server's administrator gave you")
    a.add_argument("--name", help="this device's name (default: its host name)")
    s.add_parser("add", help="add another device (shows a code for it)")
    a = s.add_parser("join", help="on a new device: join with the code that osyr sync add showed")
    a.add_argument("server")
    a.add_argument("code")
    a.add_argument("--name", help="this device's name (default: its host name)")
    s.add_parser("now", help="sync now")
    s.add_parser("devices", help="the devices that sync")
    a = s.add_parser("forget", help="a lost or given-away device: it no longer syncs, the others change keys")
    a.add_argument("device", nargs="+", help="its name (see osyr sync devices)")
    s.add_parser("off", help="this device stops syncing (its keys are forgotten here)")
    p.set_defaults(func=run)
