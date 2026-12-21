"""What osyr call keeps, where, and who may read it.

- Accounts: ~/.config/osyr/call/accounts.json (0600, its folder 0700): name, server, user, port,
  transport, display name. No password in it.
- Passwords: ~/.config/osyr/call/secrets/<account> (0600, folder 0700), one per account, written only
  by `osyr call account add` from what the person types at a terminal prompt (never an argument, never
  the chat). Both are in OSYR's own folder (~/.config/osyr), which the assistant's shell, file and write
  tools never read (osyr/zones.py), and the password files are also in zones.SECRET.
- History: ~/.local/share/osyr/call/history.jsonl (0600): when, which way, the number or address, the
  name when it came from the contacts, how long, how it ended. Only the person's; `osyr call history`
  shows it. The traces (tools.log) never have a number or a name: durations and codes only.
- Runtime: $XDG_RUNTIME_DIR/osyr/call/ (0700, in memory): the daemon's socket, baresip's
  configuration (no password in it: accounts are given to baresip over its control socket), the state
  the bar and `osyr call status` read, the ring tones, and the salt of the confirmation tokens.
"""
import hashlib
import json
import os
import re
import secrets
import stat
import threading
import time
import urllib.parse

from .. import filekey

NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}")
HOST = re.compile(r"(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,62})(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,62}))*")
USER = re.compile(r"[A-Za-z0-9._+~!$&'*=-]{1,64}")
# A password goes into baresip's account line, whose parameters end at ';' and whose address ends at '>':
# those characters, quotes, spaces and control characters cannot be passed safely, and are refused
PASSWORD_BAD = re.compile(r"[;<>\"\\\s\x00-\x1f\x7f]")
# A phone number as typed: digits with spaces, dots, dashes, brackets; a leading + (or 00)
NUMBER = re.compile(r"\+?[\d\s().\-]{3,32}")
DIGITS_PHONE = re.compile(r"\+?\d{3,20}")
# A STUN server: a name, maybe ':' and a port; nothing that could end or add a parameter of the account line
STUN = re.compile(r"(?=[^;=\s]{1,260}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,62})(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,62}))*(?::\d{1,5})?")
SIP = re.compile(r"sips?:([^@\s<>;\"]+@)?([A-Za-z0-9.\-]+|\[[0-9A-Fa-f:.]+\])(:\d{1,5})?(;[^\s<>\"]*)?", re.I)
HISTORY_MAX = 500


def _xdg(var, default):
    return os.environ.get(var) or os.path.expanduser(default)


def conf_dir():
    return os.path.join(_xdg("XDG_CONFIG_HOME", "~/.config"), "osyr", "call")


def accounts_file():
    return os.path.join(conf_dir(), "accounts.json")


def secrets_dir():
    return os.path.join(conf_dir(), "secrets")


def history_file():
    return os.path.join(_xdg("XDG_DATA_HOME", "~/.local/share"), "osyr", "call", "history.jsonl")


def run_dir():
    return os.path.join(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}", "osyr", "call")


def socket_path():
    return os.path.join(run_dir(), "calld.sock")


def state_file():
    return os.path.join(run_dir(), "state.json")


def private_state_file(run=None):
    """The state of a private call (cli/private.py): the same shape as state.json, with the check code apart."""
    return os.path.join(run or run_dir(), "private.json")


def private_socket(run=None):
    return os.path.join(run or run_dir(), "private.sock")


def card_file():
    """The person's own call card and its keys (private.py): inside the secrets folder (a secret zone)."""
    return os.path.join(secrets_dir(), "private.json")


def cards_file():
    """Call cards of contacts, saved with `osyr call card save` (name -> card string)."""
    return os.path.join(conf_dir(), "cards.json")


def more_cards_file():
    """Other devices' call cards of contacts (ring mode, CALLS-PLAN 5.10), `osyr call card save <name> <card> --device`:
    name -> [card string, ...]. A card ring still goes only to the main card (cards_file)."""
    return os.path.join(conf_dir(), "morecards.json")


def private_dir(path):
    """Makes a folder only its owner can open (and its parents if missing)."""
    os.makedirs(path, mode=0o700, exist_ok=True)
    os.chmod(path, 0o700)
    return path


def sealed_here(path):
    """True for the files a file key seals (osyr/filekey.py: the phone app): those in the secrets folder."""
    return filekey.active() and os.path.dirname(os.path.abspath(path)) == os.path.abspath(secrets_dir())


def read_secret(path):
    """The text of a file of the secrets folder, plain or sealed (osyr/filekey.py). OSError when missing or locked."""
    return filekey.read_text(path)


def write_private(path, text):
    """Writes a file only its owner can read, never through a link, replacing it whole. A file of the secrets
    folder is sealed when this process has a file key (osyr/filekey.py; the phone app), else written as it is."""
    private_dir(os.path.dirname(path))
    data = text.encode("utf-8")
    if sealed_here(path):
        filekey.guard(path)   # (a sealed file that does not open is never replaced: Locked)
        data = filekey.seal(data, path)
    elif os.path.dirname(os.path.abspath(path)) == os.path.abspath(secrets_dir()):
        filekey.guard(path)   # (no key: a sealed file there is the phone's, never replaced)
    tmp = f"{path}.{os.getpid()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# --- Accounts ---------------------------------------------------------------------------------

def load_accounts():
    try:
        with open(accounts_file()) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    items = data.get("accounts") if isinstance(data, dict) else None
    return [a for a in items or [] if isinstance(a, dict) and NAME.fullmatch(str(a.get("name", "")))]


def save_accounts(items):
    write_private(accounts_file(), json.dumps({"accounts": items}, ensure_ascii=False, indent=1) + "\n")


def find_account(name=None, items=None):
    """The account by its name, or the default one (the first marked default, else the first)."""
    items = load_accounts() if items is None else items
    if name:
        return next((a for a in items if a["name"] == name), None)
    return next((a for a in items if a.get("default")), items[0] if items else None)


def secret_path(name):
    return os.path.join(secrets_dir(), name)


def save_password(name, password):
    private_dir(conf_dir())
    write_private(secret_path(name), password)


def read_password(name):
    """The account's password, for the daemon only (it hands it to baresip over the control socket).
    None when missing, or when the file is readable by others (it is then not trusted, and not used)."""
    path = secret_path(name)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return None
    with os.fdopen(fd, "rb") as f:
        st = os.fstat(f.fileno())
        if st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) & 0o077:
            return None
        try:
            return filekey.open_bytes(f.read(), path).decode("utf-8")
        except (filekey.Locked, UnicodeDecodeError):
            return None


def forget_password(name):
    try:
        os.unlink(secret_path(name))
    except FileNotFoundError:
        pass


def account_aor(a):
    return f"sip:{a['user']}@{a['server']}"


def account_line(a, password):
    """baresip's account line (given over the control socket with 'uanew', never written to a file).
    TLS: the server is reached over TLS (5061), and SRTP is mandatory (mediaenc=srtp-mand): a call whose
    other end offers no encryption fails instead of going in the clear. Plain UDP only when the person
    chose it at 'account add --plain'. The registration keeps a flow open with keep-alives (outbound,
    RFC 5626): the provider sends incoming calls down the connection this computer opened, so no port is
    open from outside (docs/SECURITY.md, "Calls")."""
    # (the file may have been edited by hand: nothing in it may end a parameter or add one)
    if not HOST.fullmatch(str(a.get("server", ""))) or not USER.fullmatch(str(a.get("user", ""))) \
            or not USER.fullmatch(str(a.get("auth_user") or a.get("user", ""))) or PASSWORD_BAD.search(password) \
            or (a.get("stun") and not STUN.fullmatch(str(a["stun"]))):
        raise ValueError("account not usable")
    tls = a.get("transport", "tls") == "tls"
    port = int(a.get("port") or (5061 if tls else 5060))
    transport = "tls" if tls else "udp"
    host = f"{a['server']}:{port}"
    display = re.sub(r"[\"\\<>;=\x00-\x1f]", "", str(a.get("display") or ""))[:40]
    line = (f"{chr(34) + display + chr(34) + ' ' if display else ''}"
            f"<sip:{a['user']}@{a['server']};transport={transport}>"
            f";auth_user={a.get('auth_user') or a['user']};auth_pass={password}"
            f";outbound=\"sip:{host};transport={transport}\";sipnat=outbound"
            f";regint={int(a.get('regint') or 600)};answermode=manual;dtmfmode=rtpevent"
            f";audio_codecs=opus,PCMA,PCMU")
    if tls:
        line += ";mediaenc=srtp-mand"
    if a.get("stun"):
        line += f";medianat=stun;stunserver=stun:{a['stun']}"
    return line


def instance_uuid():
    """This computer's SIP instance id (outbound, RFC 5626: the provider tells this laptop's connection
    from an older one by it), made once and kept. Not secret."""
    path = os.path.join(conf_dir(), "uuid")
    try:
        with open(path) as f:
            u = f.read().strip()
        if re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", u):
            return u
    except OSError:
        pass
    import uuid
    u = str(uuid.uuid4())
    write_private(path, u + "\n")
    return u


# --- What a call goes to, and what it costs ------------------------------------------------------

def clean_number(text):
    """'+34 600 12-34-56' -> '+34600123456'; None when it is not a phone number."""
    t = str(text).strip()
    if not NUMBER.fullmatch(t):
        return None
    d = re.sub(r"[\s().\-]", "", t)
    if d.startswith("00"):
        d = "+" + d[2:]
    return d if DIGITS_PHONE.fullmatch(d) else None


def is_sip(text):
    return bool(SIP.fullmatch(str(text).strip()))


def _sip_parts(uri):
    """(user as dialled, host, parameters) of a sip: address: the user percent-decoded (%2B34 is +34), the
    host without a final dot (provider.example. is provider.example)."""
    m = SIP.fullmatch(uri.strip())
    user = urllib.parse.unquote((m.group(1) or "")[:-1])
    host = m.group(2).lower().rstrip(".")
    return user, host, (m.group(4) or "").lower()


def phone_like(user):
    """Is this user part a phone number or a service code (what a provider routes to the phone network)?
    Mostly digits once * # ( ) - . and spaces are taken out, any short code with * or #, or a number however
    short (sip:11@...: an emergency or service number)."""
    bare = re.sub(r"[\s*#()\-.]", "", user)
    if not bare:
        return bool(user)  # (only symbols: '*#')
    if re.fullmatch(r"\+?\d+", bare):
        return True
    if re.search(r"[*#]", user) and re.search(r"\d", user):
        return True
    digits = sum(ch.isdigit() for ch in bare)
    return digits >= 3 and digits * 2 >= len(bare)


def classify(target, account):
    """(risk, uri, shown) for a target that is a number or a sip: address.
    - A phone number: 'spend' (the provider charges calls to phones), dialled through the account's server.
    - A sip: address is 'spend' when its user part is a phone number or a service code (phone_like, after
      percent-decoding: %2B34...), when it says user=phone, when it has no user, or when it is at the
      account's own server or an address given by number (a provider's own IP): whatever the host, a
      provider may route those to the phone network. Only a user that is not a number at another domain
      (sip:ana@voip.example.org) is a call between SIP accounts: 'send', free.
    None when the target is neither."""
    t = str(target).strip()
    if is_sip(t):
        user, host, params = _sip_parts(t)
        number = clean_number(user) if user else None
        shown = number or t
        own = bool(account) and host == str(account["server"]).lower().rstrip(".")
        by_number = bool(re.fullmatch(r"[\d.]+|\[[0-9a-f:.]+\]", host))
        if not user or phone_like(user) or "user=phone" in params or own or by_number:
            return "spend", t, shown
        return "send", t, t
    number = clean_number(t)
    if number is None:
        return None
    server = account["server"] if account else "?"
    return "spend", f"sip:{number}@{server}", number


def _salt():
    """A random value kept in memory for the session: the confirmation token cannot be worked out by
    anything that cannot read OSYR's runtime folder (the assistant's tools cannot)."""
    path = os.path.join(run_dir(), "salt")
    try:
        with open(path) as f:
            s = f.read().strip()
        if len(s) >= 32:
            return s
    except OSError:
        pass
    s = secrets.token_hex(32)
    write_private(path, s)
    return s


def token(risk, account, uri):
    return hashlib.sha256(f"call\0{_salt()}\0{risk}\0{account}\0{uri}".encode()).hexdigest()[:16]


# --- History ----------------------------------------------------------------------------------------

_HISTORY_LOCK = threading.Lock()


def add_history(entry):
    """One line per call ended. Kept to the last HISTORY_MAX calls. The read, the new line and the write go under a
    lock (this process's threads: the two sides of a call and the mail watcher write at about the same moment, and
    their temporary file has the same name) and a flock of the folder (another process of the same person)."""
    path = history_file()
    try:
        private_dir(os.path.dirname(path))
        with _HISTORY_LOCK:
            fd = None
            try:
                import fcntl
                fd = os.open(os.path.dirname(path), os.O_RDONLY | os.O_DIRECTORY)
                fcntl.flock(fd, fcntl.LOCK_EX)
            except (ImportError, OSError):
                pass   # (no flock here: the lock of this process is all there is)
            try:
                lines = []
                try:
                    with open(path) as f:
                        lines = f.read().splitlines()[-(HISTORY_MAX - 1):]
                except OSError:
                    pass
                lines.append(json.dumps(entry, ensure_ascii=False))
                write_private(path, "\n".join(lines) + "\n")
            finally:
                if fd is not None:
                    os.close(fd)
    except OSError:
        pass


def history(n=20):
    try:
        with open(history_file()) as f:
            rows = [json.loads(line) for line in f.read().splitlines() if line.strip()]
    except (OSError, ValueError):
        return []
    return rows[-n:][::-1]


# --- State (written by the daemon, read by the bar, the chat and osyr call status) ---------------------

def read_state():
    try:
        with open(state_file()) as f:
            s = json.load(f)
        return s if isinstance(s, dict) else {}
    except (OSError, ValueError):
        return {}


def _live_state(s):
    c = s.get("call") or {}
    pid = s.get("pid")
    if not c or not isinstance(pid, int):
        return ""
    try:
        os.kill(pid, 0)
    except OSError:
        return ""
    return c.get("state", "") if c.get("state") in ("ringing", "calling", "active", "held") else ""


def read_private(run=None):
    try:
        with open(private_state_file(run)) as f:
            s = json.load(f)
        return s if isinstance(s, dict) else {}
    except (OSError, ValueError):
        return {}


def in_call(state=None):
    """'ringing' (a call comes in), 'calling' (one goes out), 'active', 'held', or '' (no call). A private call
    (osyr call private) counts the same as a SIP one."""
    if state is not None:
        return _live_state(state)
    return _live_state(read_state()) or _live_state(read_private())


def mic_busy(state=None):
    """Is a call using the microphone (going out, answered or held)? Talk mode pauses meanwhile."""
    return in_call(state) in ("calling", "active", "held")


def now():
    return time.strftime("%Y-%m-%d %H:%M:%S")
