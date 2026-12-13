"""osyr sync — the person's commands for keeping their devices the same (docs/SYNC-PROTOCOL.md).

  osyr sync on <server-url> [--name N]                the first device: asks the setup code; enrol, make the
                                                      keys, the devices list
  osyr sync add                                       another device: shows a code, checks the 6 digits, hands
                                                      over the keys (the inviter's side of pairing)
  osyr sync join <server-url> [--name N]              on the new device (the joiner's side): asks the code
  (A code given on the command line still works, and is taken off it at once: other users can read a command line.)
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
import secrets
import shutil
import socket
import subprocess
import sys
import time

from .. import yesno
from ..result import Result, fail

WAIT = 600            # seconds a pairing waits for the other side (the invite lives 10 minutes)
JOIN_SETTLE = 60      # seconds the new device waits for the devices list that names it
YES = yesno.YES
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
        return Client(self.me.server, self.me.token, retries_429=3)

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

    def engine(self, st=None, client=None, approve=None):
        from .engine import Engine
        st = st or self.state()
        return Engine(st, self.sources(), self.keys, client or self.client(), self.name(st), None, self.clock,
                      device=self.me, save_keys=self.save_keys, approve=approve)

    def name(self, st=None):
        for d in (st.devices if st else []):
            if d.get("device") == self.me.device:
                return d.get("name")
        return socket.gethostname()


def ids_seen(st):
    """Every device id this device has ever met: listed, forgotten, or in any item's version vector. A new
    device may have none of them (an old id would make its changes look already known)."""
    seen = {d.get("device") for d in st.devices} | set(st.forgotten) | {st.device}
    for s in st.items.values():
        seen |= set((s.get("vv") or {}).keys())
        seen.add(s.get("by"))
    return {x for x in seen if x}


def not_behind(acc, st, c):
    """add and forget change who is in: not while another device's newer key waits to be taken here."""
    eng = acc.engine(st, c)
    eng.take_rotation()
    if st.behind > acc.keys.epoch:
        raise Stop("SYNC_BEHIND", "Another device changed the keys and this one has not taken the new key yet: "
                                  "run osyr sync now first.")
    return eng


def new_device_id():
    return secrets.token_hex(8)


def enroll_own_id(client, code, name):
    """Enrols with an id made here (the server only stores it); a taken one: another id, once."""
    from .client import Conflict
    try:
        return client.enroll(code, name, new_device_id())
    except Conflict:
        return client.enroll(code, name, new_device_id())


def S_clean(name):
    from .engine import clean_name
    return clean_name(name)


def terminal_approve(ask=input):
    """The person's yes to a key change, asked in the terminal; None (wait) when there is no terminal."""
    def approve(question):
        if ask is input and not (sys.stdin.isatty() and sys.stdout.isatty()):
            return None
        return ask(question + " [y/N] ").strip().lower() in YES
    return approve


def entry(me, name, added_by, at):
    e = {"device": me.device if hasattr(me, "device") else me, "name": name,
         "public": (me.public if hasattr(me, "public") else b"").hex(), "added_by": added_by, "at": int(at)}
    if getattr(me, "kem_public", b""):
        e["kem"] = me.kem_public.hex()  # protocol v2: keys are sealed to it with X-Wing
    return e


NO_MLKEM = ("This computer's OpenSSL has no ML-KEM (3.5 or later is needed), so the keys cannot be sealed with "
            "post-quantum protection: nothing was handed over. Update this computer.")
OLD_PEER = ("The other device runs an older OSYR (sync protocol 1, without post-quantum protection): update it "
            "first, then start again.")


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
    c = enroll_own_id(Client(server, retries_429=3), code, name)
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
    """The inviter's side of pairing (section 2): code; b_commit (B's key and id, committed); then a_pub (a key
    pair made for this pairing only: a long-lived one, seen in an earlier pairing, would let the server grind
    a key whose digits match); b_pub with B's id; the 6 digits over both keys and both ids; the yes; the wrap;
    B confirmed on the server and added to the devices list. Stopped any other way (no, timeout, Ctrl+C), the
    device that enrolled with the code is forgotten by the server: it was never given the keys."""
    from . import crypto, keys
    from .client import NotFound, SyncError
    from .sources import Refused
    acc = (acc or Account()).load()
    c = acc.client()
    st = acc.state()
    not_behind(acc, st, c)
    code, _ = c.invite()
    # The code is typed when join asks for it, not on its command line: a command line is readable by every user
    # of that computer (/proc/PID/cmdline), and join waits there for minutes
    line = f"osyr sync join {acc.me.server}"
    out(f"On the other device, run:\n\n    {line}\n\nand type this code when it asks:  {code}\n"
        f"(the code works for 10 minutes)")
    if show_qr and shutil.which("qrencode"):
        subprocess.run(["qrencode", "-t", "ANSIUTF8", "-m", "1"], input=f"{line} {code}".encode())   # (stdin)
    out("Waiting for the other device... (Ctrl+C to cancel)")
    b_id, done = None, False
    try:
        b_commit = poll(c, "b_commit", code, wait, sleep, NotFound)
        a_private, a_public = crypto.x25519_keypair()  # for this pairing only
        c.pairing_put("a_pub", code, keys.pairing_slot(a_public, acc.me.device, v2=True))
        try:
            b_pub, b_id, b_kem, v2 = keys.read_slot(poll(c, "b_pub", code, wait, sleep, NotFound))
        except keys.BadData:
            raise Stop("SYNC_PAIR_TAMPERED", "The other side sent something that is not a key: stopped.") from None
        if not v2 or b_kem is None:
            raise Stop("SYNC_PAIR_OLD", OLD_PEER)
        known = ids_seen(st) | {acc.me.device}
        listed = {d["device"]: d for d in c.devices()}
        if (poll(c, "b_commit", code, 0, sleep, NotFound) != b_commit
                or not keys.check_commit(b_commit, b_pub, b_id, b_kem) or b_id in known or b_id not in listed):
            raise Stop("SYNC_PAIR_TAMPERED", "The server changed a key or a device during the pairing: stopped, "
                                             "nothing was handed over. Tell whoever runs the server.")
        b_name = S_clean(listed[b_id].get("name") or b_id[:8])
        digits = keys.check_digits(a_public, b_pub, acc.me.device, b_id, b_kem)
        out(f"\nCheck digits:  {digits[:3]} {digits[3:]}\n")
        answer = ask(f"Does '{b_name}' show the same 6 digits? [y/N] ").strip().lower()
        if answer not in YES:
            raise Stop("SYNC_PAIR_DECLINED", "Not the same digits: stopped, nothing was handed over.")
        try:
            wrapped = keys.wrap_for_pairing(acc.keys, a_private, a_public, b_pub, b_kem)
        except keys.crypto.Unavailable:
            raise Stop("SYNC_NO_MLKEM", NO_MLKEM) from None
        c.pairing_put("wrap", code, wrapped)
        done = True  # (from here B holds the keys: forgetting it on the server alone would not take them back)
        try:
            c.confirm(b_id)
            eng = acc.engine(st, c)
            eng.write_devices(lambda entries: [e for e in entries if e["device"] != b_id]
                              + [{"device": b_id, "name": b_name, "public": b_pub.hex(), "kem": b_kem.hex(),
                                  "added_by": acc.me.device, "at": int(acc.clock())}])
        except (SyncError, Refused, RuntimeError, OSError) as e:
            raise Stop("SYNC_ADD_UNFINISHED",
                       f"'{b_name}' was given the keys, but it could not be added to the list of devices ({e}). It "
                       f"will not sync until it is. If you do not want it in, run: osyr sync forget '{b_name}' "
                       "(the other devices then change keys); otherwise run osyr sync forget and add it again.") \
                from None
    finally:
        if not done:
            # The device that enrolled with this code (if it said who it is) is refused from now on; one that
            # never did is dropped by the server 30 minutes after the invite, unconfirmed
            for d in ([b_id] if b_id else []):
                try:
                    c.forget(d)
                except (NotFound, SyncError):
                    pass
    out(f"Added '{b_name}'. It syncs from now on.")
    return {"device": b_id, "name": b_name}


def join(server, code, name=None, acc=None, out=print, sleep=time.sleep, wait=WAIT, settle=JOIN_SETTLE):
    """The joiner's side of pairing: b_commit, then (after a_pub) b_pub, the digits, the wrap; then a first sync."""
    from . import keys
    from .client import Client, NotFound, Refused as ServerRefused
    acc = acc or Account()
    if acc.exists():
        raise Stop("SYNC_ALREADY_ON", "Sync is already on for this device (osyr sync off first).")
    name = name or socket.gethostname()
    c = enroll_own_id(Client(server, retries_429=3), code, name)
    acc.me = keys.Device.new(c.device, c.token, server.rstrip("/"))
    keys.save_state(None, acc.me, acc.dir)
    me = acc.me
    c.pairing_put("b_commit", code, keys.commit(me.public, me.device, me.kem_public))  # these keys and id, fixed now
    out("Waiting for the other device...")
    try:
        a_pub, a_id, _, v2 = keys.read_slot(poll(c, "a_pub", code, wait, sleep, NotFound))
    except keys.BadData:
        raise Stop("SYNC_PAIR_TAMPERED", "The other side sent something that is not a key: stopped.") from None
    if not v2:
        raise Stop("SYNC_PAIR_OLD", OLD_PEER)
    c.pairing_put("b_pub", code, keys.pairing_slot(me.public, me.device, me.kem_public))
    digits = keys.check_digits(a_pub, me.public, a_id, me.device, me.kem_public)
    out(f"\nCheck digits:  {digits[:3]} {digits[3:]}\n\nSay yes on the other device only if it shows the same.")
    wrap = poll(c, "wrap", code, wait, sleep, NotFound)
    try:
        acc.keys = keys.unwrap_pairing(wrap, me.private, me.public, a_pub, me.kem_seed, me.kem_public)
    except keys.crypto.Unavailable:
        raise Stop("SYNC_NO_MLKEM", NO_MLKEM) from None
    acc.save_keys()
    st = acc.state()
    eng = acc.engine(st, c)
    end = time.monotonic() + settle
    while True:  # the inviter confirms this device and writes the devices list right after the wrap
        try:
            listed = eng.member()
        except ServerRefused as e:
            if getattr(e, "status", 0) != 403 or time.monotonic() >= end:
                raise
            listed = False  # (not confirmed yet)
        if listed:
            r = eng.cycle()
            break
        if time.monotonic() >= end:
            raise Stop("SYNC_NOT_LISTED", "The other device did not add this one to the list of devices with this "
                                          "device's own key: not syncing. Run osyr sync off, then join again.")
        sleep(1)
    out(f"Joined as '{name}'.\n" + report_text(r))
    out(TIMER_HINT)
    return r


def finish_rotation(acc, st, eng, out=print, ask=input):
    """The rotation this device started (forget) and has not finished: the new key to every other device,
    the devices list without the forgotten one, then every item sealed again. A device with no X-Wing key (an
    older OSYR) gets an old-style wrap only after the person's yes; with no terminal to ask, the rotation waits for
    the next `osyr sync now`; a no leaves that device without the new key (it must be updated and added again)."""
    from . import keys
    rot = (st.reseal or {}).get("rotation")
    if not rot:
        return
    epoch, key = rot["epoch"], acc.keys.epochs.get(rot["epoch"])
    c = eng.client
    for d in list(st.devices):
        if d["device"] in (acc.me.device, rot["forget"]) or d["device"] in rot.get("done", []):
            continue
        kem = bytes.fromhex(d["kem"]) if d.get("kem") else None
        if kem is None:  # (a device that has not published its X-Wing key yet: not updated since protocol 2)
            who = S_clean(d.get("name") or d["device"][:8])
            answer = terminal_approve(ask)(f"'{who}' runs an older OSYR: send it the new key without post-quantum "
                                           "protection?")
            if answer is None:
                out(f"The new key for '{who}' waits for your answer: run osyr sync now in a terminal.")
                return
            if not answer:
                out(f"'{who}' does not get the new key: update it, then add it again (osyr sync add).")
                rot.setdefault("done", []).append(d["device"])
                st.reseal = {"rotation": rot}
                st.save()
                continue
        try:
            wrapped = keys.wrap_rotation(acc.me.private, d["device"], bytes.fromhex(d["public"]),
                                         acc.me.device, epoch, key, forgot=[rot["forget"]], to_kem=kem)
        except keys.crypto.Unavailable:
            out("Warning: " + NO_MLKEM.replace("nothing was handed over", "the new key waits") + " (osyr sync now "
                "tries again)")
            return
        c.keys_put(d["device"], wrapped)
        rot.setdefault("done", []).append(d["device"])
        st.reseal = {"rotation": rot}
        st.save()
    st.forgotten = sorted(set(st.forgotten) | {rot["forget"]})
    eng.write_devices(lambda entries: [e for e in entries if e["device"] != rot["forget"]])
    eng.start_reseal()


def now(acc=None, out=print, ask=input):
    acc = (acc or Account()).load()
    st = acc.state()
    eng = acc.engine(st, approve=terminal_approve(ask))
    finish_rotation(acc, st, eng, out, ask)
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
        odd = "" if d["device"] in names else ("  (waiting to be confirmed)" if not d.get("confirmed", True)
                                                else "  (NOT in this device's list: forget it if you do not know it)")
        out(f"{S_clean(names.get(d['device']) or d.get('name'))}  last seen {when}{me}{odd}")
    return listed


def find_device(st, me, said, server_list=()):
    """The device to forget: from the local devices list, or one the server has that is not in it (a joiner that
    never finished, or a device added behind this one's back)."""
    said = said.strip()
    pool = list(st.devices) + [d for d in server_list if d["device"] not in {x.get("device") for x in st.devices}]
    hits = [d for d in pool if d.get("name") == said or d.get("device") == said]
    if not hits:
        hits = [d for d in pool if said and (d.get("name") or "").lower() == said.lower()]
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
    c = acc.client()
    not_behind(acc, st, c)
    d = find_device(st, acc.me.device, said, c.devices())
    answer = ask(f"Forget '{S_clean(d.get('name'))}'? It will no longer sync, and the other devices change keys. [y/N] ")
    if answer.strip().lower() not in YES:
        raise Stop("SYNC_DECLINED", "Nothing was changed.")
    try:
        c.forget(d["device"])
    except NotFound:
        pass  # (already refused by the server)
    epoch, _ = acc.keys.rotate()
    acc.save_keys()  # (first: a crash then still holds the key the others are about to receive)
    st.reseal = {"rotation": {"epoch": epoch, "forget": d["device"], "done": []}}
    st.save()
    eng = acc.engine(st, c)
    finish_rotation(acc, st, eng, out, ask)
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


def code_of(args, question, ask=input, warn=None):
    """The code: asked here (typed, not on the command line: the safe way), or the one given on the command line,
    which is then taken off this process's command line (join waits minutes, and any user of the computer can read
    a command line: /proc/PID/cmdline). It was visible from the start until then; if it cannot be taken off, the
    person is told."""
    if args.code:
        from .. import procname
        try:
            procname.cmdline(sys.argv[:1] + [w for w in sys.argv[1:] if w != args.code])
            with open("/proc/self/cmdline", "rb") as f:
                gone = args.code.encode() not in f.read()
        except (OSError, ValueError, IndexError):
            gone = False
        if not gone:
            (warn or (lambda t: print(t, file=sys.stderr)))(
                "Note: the code stays visible to other users of this computer while this runs (next time, leave it "
                "out: it is asked).")
        return args.code
    code = ""
    while not code:
        code = ask(question).strip()
    return code


def run(args):
    """`osyr sync ...`: the person's alone."""
    if os.geteuid() == 0:
        # (sudo osyr sync add: root's sync would be another person's, and sudo has no terminal for the questions)
        return fail("NOT_AS_ROOT", "Run osyr sync without sudo: sync belongs to your own user.")
    if getattr(args, "json", False) or os.environ.get("OSYR_CHAT_SESSION"):
        what = f"osyr sync {args.action}" if getattr(args, "action", None) else "osyr sync"
        return fail("USER_ONLY", f"The chat refuses this on purpose: sync shows keys and asks the user questions, so "
                                 f"only the user runs it, in a terminal. Tell the user exactly: open a terminal with "
                                 f"Super+Return and run {what} there. Do not try another way.")
    if args.action in PERSON_ONLY and not (sys.stdin.isatty() and sys.stdout.isatty()):
        return fail("USER_ONLY", f"osyr sync {args.action} asks the user questions: open a terminal with Super+Return "
                                 f"and run it there.")
    from .client import Refused as ServerRefused, SyncError
    try:
        from .crypto import Unavailable
    except ImportError:  # (never: crypto is in the same package)
        Unavailable = RuntimeError
    try:
        if args.action == "on":
            on(args.server, code_of(args, "Setup code: "), args.name)
        elif args.action == "add":
            add()
        elif args.action == "join":
            join(args.server, code_of(args, "Code (shown by osyr sync add on the other device): "), args.name)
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
    except (Exception, RecursionError) as e:  # the last resort: one bad item or answer never ends in a traceback
        return fail("SYNC_FAILED", text=f"Sync stopped: {type(e).__name__}. It is tried again at the next sync.")
    return Result(True, "OK", {})


def register(sub):
    p = sub.add_parser("sync", help="keep your devices the same through your own server (yours to run, in a terminal)")
    s = p.add_subparsers(dest="action", required=True)
    a = s.add_parser("on", help="the first device: turn sync on with the setup code of your server")
    a.add_argument("server", help="the server's address, e.g. https://example.org/osyr-sync")
    a.add_argument("code", nargs="?", help="the setup code the server's administrator gave you (better: leave it out, "
                                           "it is asked: a command line is visible to other programs)")
    a.add_argument("--name", help="this device's name (default: its host name)")
    s.add_parser("add", help="add another device (shows a code for it)")
    a = s.add_parser("join", help="on a new device: join with the code that osyr sync add showed")
    a.add_argument("server")
    a.add_argument("code", nargs="?", help="leave it out: it is asked (a command line is visible to other programs)")
    a.add_argument("--name", help="this device's name (default: its host name)")
    s.add_parser("now", help="sync now")
    s.add_parser("devices", help="the devices that sync")
    a = s.add_parser("forget", help="a lost or given-away device: it no longer syncs, the others change keys")
    a.add_argument("device", nargs="+", help="its name (see osyr sync devices)")
    s.add_parser("off", help="this device stops syncing (its keys are forgotten here)")
    p.set_defaults(func=run)
