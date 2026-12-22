"""OSYR — the multi-user interface of v0.60.0 in code (docs/MULTIUSER-PLAN.md section 6).

Every package of the plan (E, M1-M9) codes against this module and none of them edits it: a change goes through the
plan's coordinator and section 6 together. It holds names and rules only, no crypto and nothing that needs root:

- the people's group, the uid range of people and the account-name rule;
- the paths of the per-person home encryption (key files in the installer's state folder, removed homes, the helper,
  the PAM module) and of the model guard;
- the argon2id parameters and their floors (measured on the AMD A8 laptop: about 2 s a try);
- osyr-homekey's commands (argv, stdin lines, fd 3, who calls), result codes and exit codes;
- the key-file format: validate_keyfile(), aad(), keyfile_path();
- the recovery phrase (14 groups of 4, Crockford base32, its own checksum) and the "type two groups back" rule;
- the model guard's rules that clients see: slot kinds, the reduced GET /slots answer, saved-slot file names;
- call_helper(): the one way to run osyr-homekey (secrets on stdin, the phrase on fd 3, JSON on stdout).

Nothing here reads a person's home; people() and admins() read /etc/passwd and /etc/group only.
"""
import hmac
import hashlib
import json
import os
import re
import secrets
import subprocess

# --- People --------------------------------------------------------------------------------------------------

GROUP = "osyr-people"          # every person (uid FIRST_UID..LAST_UID) is in it; the graphical login requires it
GID = 990                      # fixed in board/osyr/users.txt (free in the v0.59 image: system groups are 100-115)
ADMIN_GROUP = "wheel"          # an administrator is a person who is also in wheel (sudo with their own password)
FIRST_UID = 1000
LAST_UID = 59999               # image.merge_accounts carries 1000 <= uid < 60000
STICK_USER = "osyr"            # the USB stick's one person (no install.conf): plain home, automatic login
NAME_RE = re.compile(r"[a-z_][a-z0-9_-]{0,31}\Z")
# Never a person's name: the image's system accounts and groups, and the prefixes of system services
SYSTEM_NAMES = frozenset((
    "root", "daemon", "bin", "sys", "sync", "mail", "www-data", "operator", "nobody", "adm", "tty", "disk", "lp",
    "kmem", "wheel", "cdrom", "dialout", "floppy", "video", "audio", "tape", "utmp", "plugdev", "staff", "lock",
    "netdev", "users", "avahi", "lpadmin", "dbus", "sshd", "pipewire", "saned", "sudo", "render", "input", "kvm",
    "sgx", "shadow", "nogroup", GROUP))
SYSTEM_PREFIXES = ("systemd-", "osyr-")   # osyr-greeter, osyr-diag, osyr-people... ("osyr" alone stays allowed: D1)

# Codes of a name refused (osyr-people-root add, the installer)
NAME_CODES = ("BAD_NAME", "SYSTEM_NAME", "EXISTS")


def name_refusal(name, passwd_file="/etc/passwd", group_file="/etc/group"):
    """None when `name` can be a new person's account name, else one of NAME_CODES.

    The rule: [a-z_][a-z0-9_-]{0,31} (so never a dot: it cannot meet /home/.osyr-state or /home/.osyr-removed),
    not a system name or prefix, and no account or group of that name yet."""
    if not isinstance(name, str) or not NAME_RE.match(name):
        return "BAD_NAME"
    if name in SYSTEM_NAMES or name.startswith(SYSTEM_PREFIXES):
        return "SYSTEM_NAME"
    for path in (passwd_file, group_file):
        try:
            with open(path) as f:
                if any(line.split(":", 1)[0] == name for line in f):
                    return "EXISTS"
        except OSError:
            pass
    return None


def _table(path):
    out = []
    try:
        with open(path) as f:
            for line in f:
                if line.strip() and not line.startswith("#"):
                    out.append(line.rstrip("\n").split(":"))
    except OSError:
        pass
    return out


def people(passwd_file="/etc/passwd", group_file="/etc/group"):
    """[(name, uid)] of the people: members of GROUP (by the group's member list or as their primary group) with a
    uid in FIRST_UID..LAST_UID, sorted by uid. Read from the account files only, never from homes."""
    uids = {f[0]: (int(f[2]), f[3]) for f in _table(passwd_file) if len(f) > 3 and f[2].isdigit()}
    members = set()
    for f in _table(group_file):
        if len(f) > 3 and f[0] == GROUP:
            members.update(n for n in f[3].split(",") if n)
            gid = f[2]
            members.update(n for n, (_, g) in uids.items() if g == gid)
    return sorted(((n, uids[n][0]) for n in members if n in uids and FIRST_UID <= uids[n][0] <= LAST_UID),
                  key=lambda p: p[1])


def admins(passwd_file="/etc/passwd", group_file="/etc/group"):
    """Names of the people who are also in ADMIN_GROUP, sorted by uid."""
    wheel = set()
    for f in _table(group_file):
        if len(f) > 3 and f[0] == ADMIN_GROUP:
            wheel.update(n for n in f[3].split(",") if n)
    return [n for n, _ in people(passwd_file, group_file) if n in wheel]


def one_person(passwd_file="/etc/passwd", group_file="/etc/group"):
    """True when the machine has at most one person: the model's slot saving is allowed only then (D16)."""
    return len(people(passwd_file, group_file)) <= 1


# --- Paths ---------------------------------------------------------------------------------------------------

STATE = "/home/.osyr-state"                   # the installer's state folder (privstate.STORE), root 0700
HOMEKEYS = STATE + "/homekeys"                # root 0700; key files root 0600
KEYFILE_LOCK = HOMEKEYS + "/.lock"            # flock while a key file is written
TRIES = "/run/osyr-homekey/tries"             # rate-limit state per uid and command, root 0600: TRIES/<uid>.<command>
REMOVED = "/home/.osyr-removed"               # removed or reset homes: REMOVED/<name>-<YYYYmmdd-HHMMSS>/, root 0700
REMOVED_STAMP = "%Y%m%d-%H%M%S"
HELPER = "/usr/lib/osyr/osyr-homekey"          # #!/usr/bin/python3 -I; its library is osyr/homekey.py (E)
PAM_MODULE = "/usr/lib/security/pam_osyr_home.so"
RECOVER_SERVICE = "osyr-recover"              # /etc/pam.d/osyr-recover: the "forgot password" text console
LOGIN_USERS = "/run/osyr/login-users"         # osyr-getty writes it: one person's name per line, by uid
NOTICES = "/var/lib/osyr/notices"             # notices waiting for the next administrator (M3)
LINGER = "/var/lib/systemd/linger"            # people's files there are removed at boot (M1)
STALE_ACCOUNTS = "/var/lib/osyr/accounts-stale"   # in a slot's root: merge accounts at its next boot (M5)
HOME_ID_RE = re.compile(r"[0-9a-f]{32}\Z")


def keyfile_path(home_id, homekeys=HOMEKEYS):
    """The key file of a home id (32 lowercase hex); ValueError for anything else."""
    if not isinstance(home_id, str) or not HOME_ID_RE.match(home_id):
        raise ValueError("bad home id")
    return os.path.join(homekeys, home_id + ".json")


def new_home_id():
    return secrets.token_hex(16)


def removed_name(name, when):
    """The folder name of a removed home: <name>-<YYYYmmdd-HHMMSS> (`when` a time.struct_time)."""
    import time
    return f"{name}-{time.strftime(REMOVED_STAMP, when)}"


# --- argon2id (one parameter set: the people's protectors; the /home volume when diskcrypt is pinned) --------

KDF_ALG = "argon2id"
KDF_T = 2
KDF_M_KIB = 327680        # 320 MiB: measured on the AMD A8 laptop (t=2, p=1): 2.15 s per try (14 Dec 2026)
KDF_P = 1
KDF_MEASURED = True       # KDF_M_KIB is the A8's measured value (osyr security status says so)
KDF = {"t": KDF_T, "m": KDF_M_KIB, "p": KDF_P}
FLOORS = {"t": 2, "m": 262144, "p": 1}   # a protector below these fails closed (PARAMS_TOO_WEAK); p must be 1
CEILINGS = {"t": 20, "m": 4194304}       # above these the file is refused as damaged (no memory bomb)
AEAD = "chacha20-poly1305"
KEY_BYTES = 64            # the fscrypt v2 master key (AES-256-XTS needs 64)
WRAP_KEY_BYTES = 32       # argon2id output length, the AEAD key
SALT_BYTES = 16
NONCE_BYTES = 12
TAG_BYTES = 16
KEY_ID_BYTES = 16         # the kernel's v2 key identifier

# fscrypt v2 policy of a home (E sets it, M7 checks it)
POLICY = {"version": 2, "contents": "AES-256-XTS", "filenames": "AES-256-CTS", "padding": 32}

# --- Passwords, tries ----------------------------------------------------------------------------------------

PASSWORD_MIN_LEN = 12     # the strength rule lives in factorypw.py (M6); the helper calls it
TRIES_FREE = 5            # failed unwraps per uid in TRIES_WINDOW before slowing down
TRIES_WINDOW = 900
TRIES_SLOW_EVERY = 60     # then one try a minute

# --- osyr-homekey: commands, results ---------------------------------------------------------------------------

CODES = ("OK", "NO_KEYFILE", "BAD_SECRET", "RATE_LIMITED", "WEAK_PASSWORD", "ACCOUNT_LOCKED", "NOT_A_PERSON",
         "KEY_MISMATCH", "POLICY_MISMATCH", "UNKNOWN_VERSION", "PARAMS_TOO_WEAK", "BAD_KEYFILE", "EXISTS", "BUSY",
         "IO", "USAGE", "NOT_IMPLEMENTED", "SAME_PASSWORD")
EXIT_OK = 0               # only with {"ok": true}
EXIT_REFUSED = 1          # any other code but USAGE
EXIT_USAGE = 2            # bad arguments, or called the wrong way (no PAM_USER, no SUDO_UID, not root)


class Command:
    """One osyr-homekey command: its positional arguments, the secrets it reads from stdin (one per line, in order),
    whether it writes the recovery phrase on fd 3, how the person is known, the PAM_TYPE it requires and the
    options it takes (fixed words such as --must-change, never a value: no secret on a command line)."""

    def __init__(self, args=(), stdin=(), fd3=False, caller="root", pam_type=None, doc="", flags=()):
        self.args, self.stdin, self.fd3, self.caller, self.pam_type, self.doc, self.flags = \
            tuple(args), tuple(stdin), fd3, caller, pam_type, doc, tuple(flags)


def split_flags(spec, args):
    """(the command's options given, the positional arguments): an option is one of spec.flags, written as is."""
    return {a for a in args if a in spec.flags}, [a for a in args if a not in spec.flags]


# caller: "root" (the user is an argument, or none is needed), "pam" (the user from PAM_USER, PAM_TYPE checked),
# "sudo" (the user from SUDO_UID: only the caller's own account)
COMMANDS = {
    "create": Command(("user",), ("password",), fd3=True, flags=("--must-change",),
                      doc="make the encrypted home of a new person (useradd -M done, in osyr-people); the recovery "
                          "phrase once on fd 3; data: user, uid, home_id. --must-change: an administrator chose the "
                          "password (osyr people add), so the person must choose their own at their first login (the "
                          "key file's must_change); without it (the installer's first person, who typed their own) "
                          "the flag is false"),
    "open": Command((), ("password",), caller="pam", pam_type="open_session",
                    doc="re-check the account, unwrap, verify, add the key; data: encrypted, must_change"),
    "check": Command((), (), caller="pam", pam_type="account",
                     doc="the person's key file exists and is valid (no secret); OK with encrypted=false when there "
                         "is nothing to open (not a person, or a plain home with no key file: the USB stick, an "
                         "updated pre-0.60 machine); an encrypted home whose key file is gone also passes (open "
                         "answers NO_KEYFILE and the session starts locked)"),
    "close": Command((), (), caller="pam", pam_type="close_session",
                     doc="end the person's processes and remove the key"),
    "lock": Command(("user",), (), doc="as close, for a named person (osyr-people-root)"),
    "sweep": Command((), (), doc="remove the key of every person with no logind session; data: locked, busy"),
    "passwd": Command((), ("old", "new"), fd3=True, caller="sudo",
                      doc="add the new password protector, chpasswd, drop the old one. While the key file's "
                          "must_change is set (an administrator chose the password): the same password again is "
                          "refused (SAME_PASSWORD, nothing changes), and the last write, the one that clears the "
                          "flag, also replaces the recovery protector: the new phrase once on fd 3 (through sudo, "
                          "which closes fd 3: \"phrase\" in the answer), the one the administrator saw stops "
                          "working"),
    "recover": Command((), ("user", "phrase", "new"),
                       doc="a new password from the recovery phrase (the osyr-recover console); must_change stays "
                           "as it was (the phrase may be the one an administrator saw: the first-login change, a "
                           "new password and a new phrase, still comes)"),
    "recovery": Command((), ("password",), fd3=True, caller="sudo",
                        doc="a new recovery phrase on fd 3; the old one stops working"),
    "reset": Command(("user",), ("password",),
                     doc="administrator reset without the phrase: the old home and its key file go to REMOVED, a "
                         "new empty home is made; data: moved_to; the new phrase on fd 3", fd3=True),
    "status": Command(("[user]",), (), doc="data: people: [{user, uid, home, home_id, encrypted, key_loaded, "
                      "policy_ok, protectors, must_change, busy}]"),
}


def result(code="OK", **data):
    """The helper's answer: {"ok": code == "OK", "code": code, ...data}, one JSON line on stdout."""
    if code not in CODES:
        raise ValueError(f"unknown result code {code}")
    return dict(data, ok=code == "OK", code=code)


def exit_code(res):
    if res.get("ok"):
        return EXIT_OK
    return EXIT_USAGE if res.get("code") == "USAGE" else EXIT_REFUSED


# --- Key file --------------------------------------------------------------------------------------------------

KEYFILE_VERSION = 1
KINDS = ("password", "recovery")
MAX_PROTECTORS = 4        # two of a kind only for the moment between adding a new one and dropping the old
_KEYS = {"v", "uid", "name", "home", "home_id", "key_id", "must_change", "protectors"}
_PROT_KEYS = {"kind", "kdf", "nonce", "sealed"}
_KDF_KEYS = {"alg", "t", "m", "p", "salt"}


def _hex(s, nbytes):
    return isinstance(s, str) and len(s) == 2 * nbytes and re.fullmatch(r"[0-9a-f]*", s) is not None


def _int(x):
    return isinstance(x, int) and not isinstance(x, bool)


def validate_keyfile(d, floors=None):
    """(code, detail): ("OK", "") for a key file this version may use, else UNKNOWN_VERSION (v or alg it does not
    know), PARAMS_TOO_WEAK (a protector below the floors) or BAD_KEYFILE (anything else malformed). Fails closed:
    unknown fields are refused too. `floors` only for tests of this function; the helper never passes it."""
    fl = dict(FLOORS, **(floors or {}))
    if not isinstance(d, dict):
        return "BAD_KEYFILE", "not an object"
    if d.get("v") != KEYFILE_VERSION or not _int(d.get("v")):
        return "UNKNOWN_VERSION", f"v={d.get('v')!r}"
    if set(d) != _KEYS:
        return "BAD_KEYFILE", f"fields {sorted(set(d) ^ _KEYS)}"
    if not _int(d["uid"]) or not FIRST_UID <= d["uid"] <= LAST_UID:
        return "BAD_KEYFILE", "uid"
    if not isinstance(d["name"], str) or not NAME_RE.match(d["name"]):
        return "BAD_KEYFILE", "name"
    if d["home"] != "/home/" + d["name"]:
        return "BAD_KEYFILE", "home"
    if not _hex(d["home_id"], 16):
        return "BAD_KEYFILE", "home_id"
    if not _hex(d["key_id"], KEY_ID_BYTES):
        return "BAD_KEYFILE", "key_id"
    if not isinstance(d["must_change"], bool):
        return "BAD_KEYFILE", "must_change"
    prots = d["protectors"]
    if not isinstance(prots, list) or not 1 <= len(prots) <= MAX_PROTECTORS:
        return "BAD_KEYFILE", "protectors"
    for i, p in enumerate(prots):
        if not isinstance(p, dict) or set(p) != _PROT_KEYS or p["kind"] not in KINDS:
            return "BAD_KEYFILE", f"protector {i}"
        k = p["kdf"]
        if not isinstance(k, dict) or set(k) != _KDF_KEYS:
            return "BAD_KEYFILE", f"protector {i} kdf"
        if k["alg"] != KDF_ALG:
            return "UNKNOWN_VERSION", f"protector {i} alg={k['alg']!r}"
        if not all(_int(k[x]) for x in ("t", "m", "p")):
            return "BAD_KEYFILE", f"protector {i} kdf numbers"
        if k["t"] < fl["t"] or k["m"] < fl["m"] or k["p"] != fl["p"]:
            return "PARAMS_TOO_WEAK", f"protector {i}: t={k['t']} m={k['m']} p={k['p']}"
        if k["t"] > CEILINGS["t"] or k["m"] > CEILINGS["m"]:
            return "BAD_KEYFILE", f"protector {i} kdf too large"
        if not _hex(k["salt"], SALT_BYTES) or not _hex(p["nonce"], NONCE_BYTES) \
                or not _hex(p["sealed"], KEY_BYTES + TAG_BYTES):
            return "BAD_KEYFILE", f"protector {i} sizes"
    if not any(p["kind"] == "password" for p in prots):
        return "BAD_KEYFILE", "no password protector"
    return "OK", ""


def aad(keyfile, protector):
    """The AEAD's associated data of one protector: a protector moved to another file, person or kind, or with
    other parameters, does not open."""
    k = protector["kdf"]
    return "|".join(("osyr-homekey", str(keyfile["v"]), str(keyfile["uid"]), keyfile["name"], keyfile["home_id"],
                     keyfile["key_id"], protector["kind"], str(k["t"]), str(k["m"]), str(k["p"]),
                     k["salt"])).encode()


def dump_keyfile(d):
    """The bytes written for a key file (the helper writes them atomically: temporary file, fsync, rename)."""
    return (json.dumps(d, sort_keys=True, separators=(",", ":")) + "\n").encode()


# --- Recovery phrase -------------------------------------------------------------------------------------------

PHRASE_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"   # Crockford base32, as osyr backup's phrase
PHRASE_GROUPS = 14
PHRASE_GROUP_LEN = 4
PHRASE_SECRET_BYTES = 32  # + 3 bytes of checksum = 280 bits = 56 characters
CONFIRM_GROUPS = 2        # D8: the person types back two groups chosen at random


def _check3(secret):
    # Its own domain: a backup phrase typed here (or this one in osyr backup) is refused by the checksum
    return hashlib.sha256(b"osyr-homekey phrase" + bytes(secret)).digest()[:3]


def new_phrase_secret():
    return bytearray(secrets.token_bytes(PHRASE_SECRET_BYTES))


def phrase_of(secret):
    """XXXX-XXXX-... (14 groups of 4) of a 32-byte secret. The recovery protector's argon2id input is the secret's
    32 bytes (secret_of), never the typed text."""
    if len(secret) != PHRASE_SECRET_BYTES:
        raise ValueError("bad secret length")
    n = int.from_bytes(bytes(secret) + _check3(secret), "big")
    total = PHRASE_GROUPS * PHRASE_GROUP_LEN
    chars = "".join(PHRASE_ALPHABET[(n >> (5 * i)) & 31] for i in reversed(range(total)))
    return "-".join(chars[i:i + PHRASE_GROUP_LEN] for i in range(0, total, PHRASE_GROUP_LEN))


def _normal(text):
    return re.sub(r"[\s\-_.]", "", str(text)).upper().translate(str.maketrans("OIL", "011"))


def secret_of(phrase):
    """The 32 bytes of a typed phrase (spaces, dashes and case ignored; O, I, L read as 0, 1, 1); ValueError if it is
    not one."""
    s = _normal(phrase)
    if len(s) != PHRASE_GROUPS * PHRASE_GROUP_LEN or any(c not in PHRASE_ALPHABET for c in s):
        raise ValueError("not a recovery phrase")
    n = 0
    for c in s:
        n = (n << 5) | PHRASE_ALPHABET.index(c)
    raw = n.to_bytes(PHRASE_SECRET_BYTES + 3, "big")
    if not hmac.compare_digest(raw[PHRASE_SECRET_BYTES:], _check3(raw[:PHRASE_SECRET_BYTES])):
        raise ValueError("recovery phrase with a mistake")
    return bytearray(raw[:PHRASE_SECRET_BYTES])


def confirm_picks(rng=None):
    """The groups the person must type back: CONFIRM_GROUPS distinct indexes 0..13, sorted (say them 1-based)."""
    rng = rng or secrets.SystemRandom()
    return sorted(rng.sample(range(PHRASE_GROUPS), CONFIRM_GROUPS))


def confirm_ok(phrase, picks, answers):
    """True when each answer is the group at its pick (case, spaces, O/I/L forgiven as in secret_of)."""
    groups = phrase.split("-")
    if len(picks) != CONFIRM_GROUPS or len(answers) != CONFIRM_GROUPS or len(set(picks)) != CONFIRM_GROUPS:
        return False
    ok = True
    for i, a in zip(picks, answers):
        if not 0 <= i < len(groups):
            return False
        ok &= hmac.compare_digest(_normal(a).encode(), groups[i].encode())
    return ok


# --- The model guard (M4) ------------------------------------------------------------------------------------

GUARD_SOCKET = "/run/osyr-llama-guard/llama.sock"     # 0666; the guard takes the caller's uid by SO_PEERCRED
GUARD_VISION_SOCKET = "/run/osyr-llama-guard/vision.sock"
GUARD_EMBED_SOCKET = "/run/osyr-llama-guard/embed.sock"
LLAMA_SOCKET = "/run/osyr-llama/llama.sock"            # llama-server's own: the guard only
LLAMA_VISION_SOCKET = "/run/osyr-llama-vision/vision.sock"   # (each server its own runtime folder: systemd removes
LLAMA_EMBED_SOCKET = "/run/osyr-embed/embed.sock"              # a unit's folder when that unit stops)
GUARD_WAKE_SOCKET = "/run/osyr-llama-guard/wake.sock"  # 0666; holds the agent's model loaded while a connection is open
POLL_HEADER = "X-OSYR-Poll"                            # on GET /health: only asking, never load the model for it
LEGACY_TCP = ("127.0.0.1", 8083)                       # the guard listens here for v0.60 only (uid by /proc/net/tcp)
# (/v1/models: GET only, the loaded model's name and context, nothing of anyone's; `osyr ai status`, `ai use local` and
# the context detection ask it, and without it the local model looked unreachable: QEMU, 15 Dec 2026)
GUARD_PATHS = ("/completion", "/v1/chat/completions", "/tokenize", "/props", "/health", "/slots", "/apply-template",
               "/v1/models")
GUARD_GET_PATHS = ("/health", "/props", "/slots", "/v1/models")   # the rest of GUARD_PATHS are POST
SLOT_HEADER = "X-OSYR-Slot"                            # the client says the kind; the guard picks the slot
SLOTS = {"chat": 0, "side": 1}                         # side: look, diag, advise, brief, meeting, hwtest
SLOT_DEFAULT = "side"
SLOT_FILE_RE = re.compile(r"(?:prefix|head)-u(\d+)-[0-9a-f]{16}\.bin\Z")   # warmup.slot_name (prefix, head)


def slot_for(kind):
    """The slot id the guard sets for a request of this kind (unknown kinds: the side slot)."""
    return SLOTS.get(kind, SLOTS[SLOT_DEFAULT])


def slots_answer(raw):
    """GET /slots as the guard answers it: llama-server's list reduced to [{"id", "is_processing"}]."""
    return [{"id": int(s.get("id", i)), "is_processing": bool(s.get("is_processing"))} for i, s in enumerate(raw)]


def slot_file_ok(filename, uid):
    """True when a saved slot's file name belongs to this uid (prefix-u<uid>-<16 hex>.bin, or head-u<uid>-... for the
    prompt's head)."""
    m = SLOT_FILE_RE.match(filename or "") if isinstance(filename, str) else None
    return bool(m) and int(m.group(1)) == int(uid)


# --- Running the helper ----------------------------------------------------------------------------------------

def call_helper(command, args=(), secret_lines=(), helper=None, sudo=False, env=None, timeout=300):
    """Run osyr-homekey `command` and return (result dict, fd 3 text or None).

    Secrets go on stdin, one per line, never in argv or the environment; the recovery phrase comes back on fd 3.
    sudo=True runs `/usr/bin/sudo -n HELPER ...` (security.SUDO) (the "sudo" commands: passwd, recovery). `helper` is the program to run
    (the tests give the fake, tests/doubles/homekey_fake.py); there is no environment override on purpose."""
    spec = COMMANDS.get(command)
    if spec is None:
        raise ValueError(f"unknown osyr-homekey command {command}")
    need = [a for a in spec.args if not a.startswith("[")]
    if not len(need) <= len(split_flags(spec, args)[1]) <= len(spec.args):
        raise ValueError(f"{command}: arguments {spec.args}")
    if len(secret_lines) != len(spec.stdin):
        raise ValueError(f"{command}: stdin lines {spec.stdin}")
    if any("\n" in s or "\r" in s for s in secret_lines):
        raise ValueError("a secret with a line break")
    argv = [helper or HELPER, command, *args]
    if sudo:
        from .security import SUDO   # by its full path: the PATH is the person's to change
        argv = [SUDO, "-n", *argv]
    rfd = wfd = None
    if spec.fd3:
        rfd, wfd = os.pipe()
    try:
        def child():
            if wfd is not None:
                os.dup2(wfd, 3)
        p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             env=env, pass_fds=(wfd, 3) if wfd is not None else (), preexec_fn=child)
        if wfd is not None:
            os.close(wfd)
            wfd = None
        data = "".join(s + "\n" for s in secret_lines).encode()
        try:
            out, _err = p.communicate(data, timeout=timeout)
        except subprocess.TimeoutExpired:
            p.kill()
            p.communicate()
            return result("IO", detail="timeout"), None
        extra = None
        if rfd is not None:
            chunks = []
            while True:
                b = os.read(rfd, 4096)
                if not b:
                    break
                chunks.append(b)
            extra = b"".join(chunks).decode(errors="replace").strip() or None
    finally:
        for fd in (rfd, wfd):
            if fd is not None:
                os.close(fd)
    try:
        res = json.loads(out.decode().strip().splitlines()[-1])
        if not isinstance(res, dict) or res.get("code") not in CODES:
            raise ValueError
    except (ValueError, IndexError):
        res = result("IO", detail=f"no answer (exit {p.returncode})")
    # sudo closes every descriptor above 2, so a command run through it (recovery) gives the phrase in its JSON answer
    # instead of fd 3: it is taken out of the result here, so that no caller can log it with the rest
    phrase = res.pop("phrase", None)
    if extra is None and spec.fd3 and isinstance(phrase, str):
        extra = phrase.strip() or None
    return res, extra
