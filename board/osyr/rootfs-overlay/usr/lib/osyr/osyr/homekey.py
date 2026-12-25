"""OSYR — the per-person home keys: everything behind /usr/lib/osyr/osyr-homekey (docs/MULTIUSER-PLAN.md 2.3, 6).

Each person's home (/home/<name>) is an fscrypt v2 folder with its own random 64-byte key. The key is kept only
sealed, in a key file of the installer's state folder (multiuser.HOMEKEYS, on the encrypted /home volume):
ChaCha20-Poly1305 under a key that argon2id makes from the person's password (the "password" protector) or from
their recovery phrase's 32 bytes (the "recovery" protector), with the associated data of multiuser.aad() so that a
protector moved to another file, person or kind, or with lowered parameters, does not open.

At login pam_osyr_home.so runs `open` (the password on stdin): the account is checked again, the key is unwrapped,
its identifier must equal the key file's key_id and the home's own policy, and only then is it given to the kernel.
At logout `close` ends the person's leftover processes (SIGTERM, up to 5 s, then SIGKILL) and takes the key away;
`sweep` (a timer, and the login screen each time it comes back) does the same for every person with no logind session.

Rules kept here:
- Root only. PR_SET_DUMPABLE 0 and RLIMIT_CORE 0 first (harden()), before any secret is read.
- Secrets only from stdin (one per line) and fd 3 (the recovery phrase, out), never in argv or the environment;
  they are kept in bytearrays and zeroed (ossl.zero). Python's str copies made for the strength check cannot be
  zeroed (said in the passwords plan): they live only in this short process.
- The key goes to the kernel by ioctl from this process (ctypes, the struct in a ctypes buffer zeroed after): no
  other program ever sees it. fscryptctl is in the image for an administrator's diagnosis only.
- Key files are written atomically (temporary file, fsync, rename, fsync of the folder) under flock(KEYFILE_LOCK).
- A password change adds the new protector, then runs chpasswd, then drops the old one: a crash between any two
  steps leaves a password that opens the home (and the next login with it drops the stale protector).
- The first change of a password an administrator chose (must_change; 2.3.3): the same password again is refused
  (SAME_PASSWORD), and the write that clears the flag also replaces the recovery protector with one of a new phrase,
  given once on fd 3 (or in the answer, through sudo): neither the administrator's password nor the phrase they saw
  opens the home after it. The flag and the old phrase go in the same atomic write, so there is never a cleared
  flag with the administrator's phrase still in force.
- Failed unwraps are counted per uid and command (TRIES: passwd, recover, recovery), TRIES_FREE in TRIES_WINDOW,
  then one a minute; `open` is not counted (PAM checked the password, and a wrong "forgot password" never
  keeps a home locked).
- The journal gets the person's name, the command and the result code; never a secret.

Everything that touches the system goes through System (paths, the kernel, programs, processes, time), so the
native tests run all of it without root (tests/doubles/fscrypt_fake.py).
"""
import contextlib
import ctypes
import ctypes.util
import errno
import fcntl
import hmac
import json
import os
import re
import resource
import secrets
import shutil
import signal
import subprocess
import sys
import time

from . import multiuser as mu
from .passwords import ossl

# --- Hardening -------------------------------------------------------------------------------------------------

PR_SET_DUMPABLE = 4
PR_GET_DUMPABLE = 3

_libc = None


def libc():
    global _libc
    if _libc is None:
        _libc = ctypes.CDLL(ctypes.util.find_library("c") or "libc.so.6", use_errno=True)
    return _libc


def harden():
    """No core file and no ptrace/proc reading of this process by its own uid: before any secret is read."""
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if libc().prctl(PR_SET_DUMPABLE, 0, 0, 0, 0) != 0:
        raise OSError(ctypes.get_errno(), "prctl(PR_SET_DUMPABLE)")


def dumpable():
    return libc().prctl(PR_GET_DUMPABLE, 0, 0, 0, 0)


# --- fscrypt v2 through ioctls (linux/fscrypt.h) ----------------------------------------------------------------

FS_IOC_SET_ENCRYPTION_POLICY = 0x800C6613
FS_IOC_GET_ENCRYPTION_POLICY_EX = 0xC0096616
FS_IOC_ADD_ENCRYPTION_KEY = 0xC0506617
FS_IOC_REMOVE_ENCRYPTION_KEY_ALL_USERS = 0xC0406619
FS_IOC_GET_ENCRYPTION_KEY_STATUS = 0xC080661A
MODE_AES_256_XTS = 1
MODE_AES_256_CTS = 4
FLAGS_PAD_32 = 0x03
KEY_SPEC_IDENTIFIER = 2
REMOVAL_FILES_BUSY = 0x1
KEY_STATUS = {1: "absent", 2: "present", 3: "incomplete"}
# The policy a home must have (multiuser.POLICY in the kernel's numbers)
WANT_POLICY = {"version": 2, "contents": MODE_AES_256_XTS, "filenames": MODE_AES_256_CTS, "flags": FLAGS_PAD_32}


class Kernel:
    """The real fscrypt interface. Every call opens what it needs and closes it; errors are OSError."""

    def __init__(self, mount="/home"):
        self.mount = mount

    @staticmethod
    def _ioctl(fd, req, buf):
        lc = libc()
        lc.ioctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_void_p]
        lc.ioctl.restype = ctypes.c_int
        if lc.ioctl(fd, req, ctypes.addressof(buf)) != 0:
            e = ctypes.get_errno()
            raise OSError(e, os.strerror(e))

    def _dirfd(self, path):
        return os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)

    @staticmethod
    def _spec(buf, identifier):
        ctypes.memmove(ctypes.addressof(buf), (KEY_SPEC_IDENTIFIER).to_bytes(4, "little"), 4)
        ctypes.memmove(ctypes.addressof(buf) + 8, bytes(identifier), 16)

    def add_key(self, key):
        """Gives the 64-byte key (a bytearray) to the filesystem; the kernel's identifier (16 bytes) back."""
        if len(key) != mu.KEY_BYTES:
            raise ValueError("key length")
        buf = ctypes.create_string_buffer(80 + len(key))
        try:
            ctypes.memmove(ctypes.addressof(buf), (KEY_SPEC_IDENTIFIER).to_bytes(4, "little"), 4)
            ctypes.memmove(ctypes.addressof(buf) + 40, len(key).to_bytes(4, "little"), 4)
            ctypes.memmove(ctypes.addressof(buf) + 80, (ctypes.c_char * len(key)).from_buffer(key), len(key))
            fd = self._dirfd(self.mount)
            try:
                self._ioctl(fd, FS_IOC_ADD_ENCRYPTION_KEY, buf)
            finally:
                os.close(fd)
            return bytes(buf.raw[8:24])
        finally:
            ctypes.memset(buf, 0, ctypes.sizeof(buf))

    def remove_key(self, identifier):
        """"removed", "busy" (files still open: the key is half removed) or "absent"."""
        buf = ctypes.create_string_buffer(64)
        self._spec(buf, identifier)
        fd = self._dirfd(self.mount)
        try:
            try:
                self._ioctl(fd, FS_IOC_REMOVE_ENCRYPTION_KEY_ALL_USERS, buf)
            except OSError as e:
                if e.errno == errno.ENOKEY:
                    return "absent"
                raise
        finally:
            os.close(fd)
        flags = int.from_bytes(buf.raw[40:44], "little")
        return "busy" if flags & REMOVAL_FILES_BUSY else "removed"

    def key_status(self, identifier):
        """"absent", "present" or "incomplete" (removed while files were busy)."""
        buf = ctypes.create_string_buffer(128)
        self._spec(buf, identifier)
        fd = self._dirfd(self.mount)
        try:
            self._ioctl(fd, FS_IOC_GET_ENCRYPTION_KEY_STATUS, buf)
        finally:
            os.close(fd)
        return KEY_STATUS.get(int.from_bytes(buf.raw[64:68], "little"), "absent")

    def supports_encryption(self, path):
        """True when the file system of path can hold encrypted folders (ext4 made with -O encrypt): the policy
        question answers, with a policy or with none (ENODATA). False when it cannot (EOPNOTSUPP, ENOTTY)."""
        fd = self._dirfd(path)
        buf = ctypes.create_string_buffer(32)
        ctypes.memmove(ctypes.addressof(buf), (24).to_bytes(8, "little"), 8)
        try:
            self._ioctl(fd, FS_IOC_GET_ENCRYPTION_POLICY_EX, buf)
            return True
        except OSError as e:
            if e.errno == errno.ENODATA:
                return True
            if e.errno in (errno.EOPNOTSUPP, errno.ENOTTY):
                return False
            raise
        finally:
            os.close(fd)

    def get_policy(self, path):
        """{version, contents, filenames, flags, key_id} of an encrypted folder; None for a plain one or none."""
        try:
            fd = self._dirfd(path)
        except FileNotFoundError:
            return None
        buf = ctypes.create_string_buffer(32)
        ctypes.memmove(ctypes.addressof(buf), (24).to_bytes(8, "little"), 8)
        try:
            self._ioctl(fd, FS_IOC_GET_ENCRYPTION_POLICY_EX, buf)
        except OSError as e:
            if e.errno in (errno.ENODATA, errno.EOPNOTSUPP, errno.ENOTTY):
                return None
            raise
        finally:
            os.close(fd)
        raw = buf.raw[8:]
        if raw[0] != 2:
            return {"version": raw[0], "contents": raw[1], "filenames": raw[2], "flags": raw[3], "key_id": ""}
        return {"version": 2, "contents": raw[1], "filenames": raw[2], "flags": raw[3], "key_id": raw[8:24].hex()}

    def set_policy(self, path, identifier):
        """The home's v2 policy (AES-256-XTS, AES-256-CTS, padding 32) on an empty folder; the key must be added."""
        buf = ctypes.create_string_buffer(24)
        ctypes.memmove(ctypes.addressof(buf), bytes((2, MODE_AES_256_XTS, MODE_AES_256_CTS, FLAGS_PAD_32, 0, 0, 0, 0)),
                       8)
        ctypes.memmove(ctypes.addressof(buf) + 8, bytes(identifier), 16)
        fd = self._dirfd(path)
        try:
            self._ioctl(fd, FS_IOC_SET_ENCRYPTION_POLICY, buf)
        finally:
            os.close(fd)


def policy_ok(pol, key_id):
    """True when a home's policy is the one OSYR sets, for this key identifier (hex)."""
    return bool(pol) and all(pol.get(k) == v for k, v in WANT_POLICY.items()) and pol.get("key_id") == key_id


# --- The system ----------------------------------------------------------------------------------------------

class Crash(Exception):
    """Raised by a test's System.step() to stop between two steps, as a power cut would."""


class System:
    """Paths, kernel, programs, processes and time; the tests give a root folder and replace the methods that need
    root (tests/doubles/fscrypt_fake.py)."""

    CHPASSWD = "/usr/sbin/chpasswd"
    LOGINCTL = "/usr/bin/loginctl"
    ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C"}

    def __init__(self, root="/", kernel=None):
        self.root = root
        self.kernel = kernel or Kernel(self.path("/home"))

    def path(self, p):
        """Where a system path is (the real one, or under the tests' root)."""
        return p if self.root == "/" else os.path.join(self.root, p.lstrip("/"))

    def euid(self):
        return os.geteuid()

    def now(self):
        return time.time()

    def sleep(self, s):
        time.sleep(s)

    def step(self, name):
        """Between two steps of a change that must survive a crash (the tests raise Crash here)."""

    def log(self, msg):
        try:
            import syslog
            syslog.openlog("osyr-homekey", 0, syslog.LOG_AUTHPRIV)
            syslog.syslog(syslog.LOG_NOTICE, msg)
        except Exception:
            print(msg, file=sys.stderr)

    def accounts_note(self):
        """Before chpasswd: the change is written down for the other system slot (people.accounts_note, on /home), so
        a crash before accounts_carry loses nothing. Never fails the change: None, or what went wrong (logged). A
        note that could not be written on an installed disk is kept in memory for accounts_carry (as
        people.accounts_changing does), so the other slot is still marked."""
        self.unwritten = None
        try:
            from . import people
            info = self.path(people.INSTALL_INFO)
            if people.accounts_note(install_info=info) is None and people.installed(info):
                from . import image
                self.unwritten = (image.state()[1], None, None)
                return "the change was not written down for the other system: it is carried from memory"
        except Exception as e:  # noqa: BLE001
            return f"the change was not written down for the other system: {type(e).__name__}: {e}"
        return None

    def accounts_carry(self):
        """A password changed here: the other system slot's accounts are older now (people.accounts_carry marks it
        stale, so its next start merges this one's; only on an installed disk). Never fails the change: None, or
        what went wrong (the caller logs it)."""
        try:
            from . import people
            u, self.unwritten = getattr(self, "unwritten", None), None
            people.accounts_carry(install_info=self.path(people.INSTALL_INFO), **({"unwritten": u} if u else {}))
        except Exception as e:  # noqa: BLE001
            return f"the other system was not marked stale: {type(e).__name__}: {e}"
        return None

    def kdf(self, secret, salt, t, m, p):
        return ossl.argon2("ARGON2ID", secret, salt, t, m, p, length=mu.WRAP_KEY_BYTES)

    def random_key(self, n=mu.KEY_BYTES):
        """n random bytes straight into a bytearray (no bytes copy to forget)."""
        buf = bytearray(n)
        with open("/dev/urandom", "rb", buffering=0) as f:
            got = 0
            view = memoryview(buf)
            while got < n:
                k = f.readinto(view[got:])
                if not k:
                    raise OSError("urandom")
                got += k
            view.release()
        return buf

    def parent(self):
        return os.getppid()

    def monotonic(self):
        return time.monotonic()

    def run(self, argv, data=None, timeout=60):
        """(returncode, stdout text) of a program with a clean environment; secrets only in `data` (stdin)."""
        p = subprocess.run(argv, input=data if data is not None else b"", stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, env=dict(self.ENV), timeout=timeout, close_fds=True)
        return p.returncode, p.stdout.decode(errors="replace")

    def chown(self, path, uid, gid):
        os.lchown(path, uid, gid)

    def signal_pid(self, pid, uid, sig=signal.SIGKILL):
        """The signal (SIGKILL) to pid if it still belongs to uid (by pidfd, so a reused pid is never hit)."""
        try:
            fd = os.pidfd_open(pid)
        except OSError:
            return False
        try:
            if uid not in proc_uids(self.path(f"/proc/{pid}/status")):
                return False
            signal.pidfd_send_signal(fd, sig)
            return True
        except OSError:
            return False
        finally:
            os.close(fd)

    def write_fd3(self, text):
        os.write(3, (text + "\n").encode())

    def fd3_open(self):
        try:
            os.fstat(3)
            return True
        except OSError:
            return False


def proc_uids(status_path):
    """The real, effective, saved and filesystem uids of a /proc/<pid>/status (empty if gone)."""
    try:
        with open(status_path) as f:
            for line in f:
                if line.startswith("Uid:"):
                    return {int(x) for x in line.split()[1:]}
    except (OSError, ValueError):
        pass
    return set()


def ended(proc_dir):
    """Nothing of this process runs any more: gone, or a zombie with no other thread. A process whose first thread
    ended while others run also says "State: Z" (its /proc/<pid>/task then holds them): that one is running. Only for
    waiting; what is signalled is never chosen by this."""
    try:
        with open(os.path.join(proc_dir, "status")) as f:
            state = next((x.split()[1:2] for x in f if x.startswith("State:")), [])
        return state in (["Z"], ["X"]) and len(os.listdir(os.path.join(proc_dir, "task"))) <= 1
    except (OSError, ValueError):
        return not os.path.exists(proc_dir)


# --- Accounts --------------------------------------------------------------------------------------------------

def _table(path):
    out = []
    try:
        with open(path) as f:
            for line in f:
                line = line.rstrip("\n")
                if line and not line.startswith("#"):
                    out.append(line.split(":"))
    except OSError:
        pass
    return out


class Account:
    def __init__(self, name, uid, gid, home):
        self.name, self.uid, self.gid, self.home = name, uid, gid, home


class Homekey:
    """The commands. One instance per run of the helper."""

    def __init__(self, system=None):
        self.sys = system or System()
        self.homekeys = self.sys.path(mu.HOMEKEYS)
        self.keyfile_lock = self.sys.path(mu.KEYFILE_LOCK)
        self.run_dir = self.sys.path(os.path.dirname(mu.TRIES))
        self.tries = self.sys.path(mu.TRIES)
        self.removed = self.sys.path(mu.REMOVED)
        # sudo closes every descriptor above 2, so a command run through sudo (recovery) cannot write fd 3: it
        # gives the phrase in its JSON answer instead ("phrase"; the caller reads it from stdout, which is a pipe
        # of its own, and never logs it). Set by run().
        self.phrase_in_answer = False
        self.answer_phrase = None
        self.password_set = False   # chpasswd changed an account's password
        self.grace_end = None       # when this run's time for processes to end is over (kill_uid)
        self.ending = None          # close: the pid that leads the session being closed (live_sessions)
        self.noted = None           # inside then_stale_other: False, then True once chpasswd wrote the note

    def stale_other(self):
        why = self.sys.accounts_carry()
        if why:
            self.sys.log(why)

    @contextlib.contextmanager
    def then_stale_other(self):
        """The commands that change a password (passwd, recover, reset): the change is written down for the other
        slot before chpasswd runs (chpasswd: note_other), and once the block is over, key-file lock let go, the
        other slot learns of it (stale_other waits up to image.SLOT_WAIT and mounts that slot: never while other
        key-file writers wait), also when the command failed or was stopped (Ctrl-C) after the note."""
        self.password_set, self.noted = False, False
        try:
            yield
        finally:
            noted, self.noted = self.noted, None
            if noted:
                self.stale_other()

    def note_other(self):
        """(chpasswd, inside then_stale_other) The note for the other slot, once per command, before the change."""
        if self.noted is False:
            why = self.sys.accounts_note()
            if why:
                self.sys.log(why)
            self.noted = True

    def emit_phrase(self, text):
        if self.phrase_in_answer:
            self.answer_phrase = text
        else:
            self.sys.write_fd3(text)

    # --- accounts

    def account(self, name=None, uid=None):
        """The person's Account (in osyr-people, uid in range), or None."""
        pw, grp = self.sys.path("/etc/passwd"), self.sys.path("/etc/group")
        people = dict(mu.people(pw, grp))
        for f in _table(pw):
            if len(f) < 6 or not f[2].isdigit() or not f[3].isdigit():
                continue
            if (name is not None and f[0] == name) or (uid is not None and int(f[2]) == uid):
                if people.get(f[0]) != int(f[2]):
                    return None
                return Account(f[0], int(f[2]), int(f[3]), f[5])
        return None

    def account_refusal(self, acc):
        """ACCOUNT_LOCKED when the shadow entry is locked ("!" or "*"), missing or expired; else None."""
        for f in _table(self.sys.path("/etc/shadow")):
            if f[0] != acc.name:
                continue
            if len(f) < 2 or not f[1] or f[1][0] in "!*":
                return "ACCOUNT_LOCKED"
            if len(f) > 7 and f[7].strip():
                try:
                    if int(f[7]) <= int(self.sys.now() // 86400):
                        return "ACCOUNT_LOCKED"
                except ValueError:
                    return "ACCOUNT_LOCKED"
            return None
        return "ACCOUNT_LOCKED"

    # logind's session classes (systemd 258, logind-session.h) that are not the person nor a job of theirs, the ones
    # logind itself does not count to keep a user (SESSION_CLASS_PIN_USER): the user manager's own session, which
    # stays "active" about 10 s after the last logout (UserStopDelaySec) and for ever with linger. Every other class,
    # background and an unknown one included, keeps the home open.
    NOT_THE_PERSON = ("manager", "manager-early", "none")

    def live_sessions(self, uid):
        """Ids of the logind sessions of uid that keep the home open (from /run/systemd/sessions): not closing, not
        the user manager's, and not the one that `close` was called to end (self.ending)."""
        out = []
        d = self.sys.path("/run/systemd/sessions")
        try:
            names = os.listdir(d)
        except OSError:
            return out
        for n in names:
            if n.endswith(".ref") or n.startswith("."):
                continue
            kv = {}
            try:
                with open(os.path.join(d, n)) as f:
                    for line in f:
                        k, _, v = line.rstrip("\n").partition("=")
                        kv[k] = v
            except OSError:
                continue
            if kv.get("CLASS") in self.NOT_THE_PERSON or (self.ending and kv.get("LEADER") == str(self.ending)):
                continue
            if kv.get("UID") == str(uid) and kv.get("STATE", "") != "closing":
                out.append(n)
        return sorted(out)

    # --- key files

    def keyfiles(self):
        """[(path, dict)] of every key file that parses as JSON (validity is checked by the user of one)."""
        out = []
        try:
            names = sorted(os.listdir(self.homekeys))
        except OSError:
            return out
        for n in names:
            if not re.fullmatch(r"[0-9a-f]{32}\.json", n):
                continue
            p = os.path.join(self.homekeys, n)
            try:
                with open(p, "rb") as f:
                    d = json.loads(f.read().decode())
            except (OSError, ValueError, UnicodeError):
                self.sys.log(f"key file {n}: unreadable")
                continue
            if isinstance(d, dict):
                out.append((p, d))
        return out

    def find(self, acc):
        """(path, keyfile, code): the person's key file, validated. code OK, NO_KEYFILE, or the validator's."""
        mine = [(p, d) for p, d in self.keyfiles() if d.get("uid") == acc.uid or d.get("name") == acc.name]
        if not mine:
            return None, None, "NO_KEYFILE"
        if len(mine) > 1:
            return None, None, "BAD_KEYFILE"
        p, d = mine[0]
        code, detail = mu.validate_keyfile(d)
        if code != "OK":
            self.sys.log(f"{acc.name}: key file {os.path.basename(p)}: {code} {detail}")
            return p, None, code
        if d["uid"] != acc.uid or d["name"] != acc.name or d["home"] != acc.home \
                or os.path.basename(p) != d["home_id"] + ".json":
            return p, None, "BAD_KEYFILE"
        return p, d, "OK"

    @contextlib.contextmanager
    def keyfile_locked(self):
        if not os.path.isdir(self.sys.path(mu.STATE)):
            raise OSError(errno.ENOENT, "no state folder (" + mu.STATE + "): not an installed disk")
        if not os.path.isdir(self.homekeys):
            os.mkdir(self.homekeys, 0o700)
        fd = os.open(self.keyfile_lock, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)

    @contextlib.contextmanager
    def keys_locked(self):
        """Adding and removing kernel keys, against the sweep (one at a time on the machine)."""
        os.makedirs(self.run_dir, mode=0o700, exist_ok=True)
        fd = os.open(os.path.join(self.run_dir, "keys.lock"), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC,
                     0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)

    def write_keyfile(self, d):
        """Atomic: a temporary file in the same folder, fsync, rename, fsync of the folder. Call it locked."""
        code, detail = mu.validate_keyfile(d)
        if code != "OK":
            raise ValueError(f"refusing to write a key file that does not validate: {code} {detail}")
        final = mu.keyfile_path(d["home_id"], self.homekeys)
        tmp = os.path.join(self.homekeys, "." + d["home_id"] + ".tmp")
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            os.fchmod(fd, 0o600)
            data = mu.dump_keyfile(d)
            while data:
                data = data[os.write(fd, data):]
            os.fsync(fd)
        finally:
            os.close(fd)
        self.sys.step("keyfile-before-rename")
        os.replace(tmp, final)
        dfd = os.open(self.homekeys, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
        return final

    # --- protectors

    def seal(self, kf, kind, secret, key):
        salt, nonce = secrets.token_bytes(mu.SALT_BYTES), secrets.token_bytes(mu.NONCE_BYTES)
        prot = {"kind": kind, "kdf": {"alg": mu.KDF_ALG, "t": mu.KDF_T, "m": mu.KDF_M_KIB, "p": mu.KDF_P,
                                      "salt": salt.hex()}, "nonce": nonce.hex(), "sealed": ""}
        wrap = self.sys.kdf(secret, salt, mu.KDF_T, mu.KDF_M_KIB, mu.KDF_P)
        try:
            prot["sealed"] = ossl.chacha20_poly1305_seal(wrap, nonce, key, mu.aad(kf, prot)).hex()
        finally:
            ossl.zero(wrap)
        return prot

    def unwrap(self, kf, kind, secret):
        """(key bytearray, the protector that opened) or (None, None). Tries every protector of that kind."""
        for prot in kf["protectors"]:
            if prot["kind"] != kind:
                continue
            k = prot["kdf"]
            wrap = self.sys.kdf(secret, bytes.fromhex(k["salt"]), k["t"], k["m"], k["p"])
            try:
                key = ossl.chacha20_poly1305_open(wrap, bytes.fromhex(prot["nonce"]), bytes.fromhex(prot["sealed"]),
                                                  mu.aad(kf, prot))
            except ossl.BadData:
                continue
            finally:
                ossl.zero(wrap)
            if len(key) != mu.KEY_BYTES:
                ossl.zero(key)
                continue
            return key, prot
        return None, None

    # --- tries

    # Each command has its own count (passwd, recover, recovery): "forgot password" typed wrong at the login screen
    # by anybody must never stop the person's own password from opening their home. `open` counts nothing: PAM
    # checked the password first (pam_unix and pam_faillock), and a home that does not open is a locked session.
    TRIES_KINDS = ("passwd", "recover", "recovery")

    def _tries_file(self, uid, kind):
        if kind not in self.TRIES_KINDS:
            raise ValueError(kind)
        os.makedirs(self.tries, mode=0o700, exist_ok=True)
        return os.path.join(self.tries, f"{int(uid)}.{kind}")

    def _tries_read(self, uid, kind):
        try:
            with open(self._tries_file(uid, kind)) as f:
                fails = json.load(f).get("fails", [])
            return [float(x) for x in fails if isinstance(x, (int, float))]
        except (OSError, ValueError, AttributeError):
            return []

    def tries_allowed(self, uid, kind):
        now = self.sys.now()
        fails = [t for t in self._tries_read(uid, kind) if now - t < mu.TRIES_WINDOW]
        return len(fails) < mu.TRIES_FREE or now - max(fails) >= mu.TRIES_SLOW_EVERY

    def tries_record(self, uid, ok, kind):
        path = self._tries_file(uid, kind)
        now = self.sys.now()
        fails = [] if ok else [t for t in self._tries_read(uid, kind) if now - t < mu.TRIES_WINDOW][-50:] + [now]
        tmp = path + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"fails": fails}, f)
        os.replace(tmp, path)

    # --- strength, chpasswd

    def weak(self, password, name):
        """None, or the reason a password may not lock a home (factorypw's rule plus the length)."""
        try:
            text = bytes(password).decode()
        except UnicodeError:
            return "not UTF-8"
        if len(text) < mu.PASSWORD_MIN_LEN:
            return f"at least {mu.PASSWORD_MIN_LEN} characters"
        from . import factorypw
        return factorypw.refusal(text, name)

    def chpasswd(self, name, password):
        self.note_other()   # (written down before the account changes: a crash right after it loses nothing)
        data = bytearray(name.encode() + b":") + password + b"\n"
        try:
            rc, _ = self.sys.run([self.sys.CHPASSWD], data)
        finally:
            ossl.zero(data)
        if rc == 0:
            self.password_set = True   # (the account changed, whatever happens next)
        return rc == 0

    def restore_hash(self, name, hashed):
        """An account's password hash as it was (a reset that failed after its chpasswd): `chpasswd -e`, the hash on
        stdin, never on a command line."""
        data = bytearray(f"{name}:{hashed}\n".encode())
        try:
            rc, _ = self.sys.run([self.sys.CHPASSWD, "-e"], data)
        finally:
            ossl.zero(data)
        return rc == 0

    # --- processes and keys

    # The time between SIGTERM and SIGKILL: at most KILL_GRACE seconds in one run of the helper, however many people a
    # sweep locks (the keys' lock is held meanwhile). Those who run it give it more: PAM 60 s (pam_osyr_home.c), the
    # login screen's sweep 30 s (osyr-getty SWEEP_WAIT), the timer's sweep no limit. logind is given LOGINCTL_WAIT.
    # So `lock` sends SIGKILL at most 15 s after it has the lock, and `close` and a sweep, which do not ask logind, 5 s.
    KILL_GRACE = 5.0
    KILL_LOOK = 0.1
    LOGINCTL_WAIT = 10

    def pids_of(self, uid):
        """Every process of uid, the ones that look ended too (see ended())."""
        proc = self.sys.path("/proc")
        try:
            pids = [int(p) for p in os.listdir(proc) if p.isdigit()]
        except OSError:
            return []
        return [p for p in pids if uid in proc_uids(os.path.join(proc, str(p), "status"))]

    def kill_uid(self, uid, terminate=True, grace=True, stop=None):
        """Ends every process of uid: logind's terminate-user (only `lock` and `reset`), SIGTERM by pid (cron jobs
        included), the time above for them to finish what they are writing, then SIGKILL to every one there is.
        grace=False: SIGKILL at once. stop(): looked at after the wait; true (a session began meanwhile) and nothing is killed:
        None."""
        if uid < mu.FIRST_UID:
            return 0
        if terminate:
            try:
                self.sys.run([self.sys.LOGINCTL, "terminate-user", str(uid)], timeout=self.LOGINCTL_WAIT)
            except (OSError, subprocess.SubprocessError) as e:
                self.sys.log(f"uid {uid}: loginctl: {type(e).__name__}: its processes are ended here")
        if grace:
            told = [p for p in self.pids_of(uid) if self.sys.signal_pid(p, uid, signal.SIGTERM)]
            if self.grace_end is None:
                self.grace_end = self.sys.monotonic() + self.KILL_GRACE
            while told and self.sys.monotonic() < self.grace_end:
                if ended(self.sys.path(f"/proc/{told[-1]}")):
                    told.pop()       # (one look at each that ended, not at the whole of /proc every time)
                else:
                    self.sys.sleep(self.KILL_LOOK)
            if told:
                self.sys.log(f"uid {uid}: processes still running after SIGTERM: killed")
        if stop is not None and stop():
            return None
        return sum(1 for p in self.pids_of(uid) if self.sys.signal_pid(p, uid))

    def lock_key(self, acc, kf, sweep=False, yields=False):
        """Removes the home's key (processes of the person ended first); "locked", "absent", "busy", or for the
        sweep "in use" (a session began meanwhile: looked at again right before each kill, and never logind's
        terminate-user, which would end a session that just started). yields: "in use" too when a session began while
        the processes were given their time to end (close; `lock` and `reset` lock whatever happens). `close` does not
        use terminate-user either: this helper and the login program run in the scope of the session being closed, and
        systemd ended them with it before the key was removed (seen in QEMU, 25 Dec 2026)."""
        ident = bytes.fromhex(kf["key_id"])
        state = self.sys.kernel.key_status(ident)
        if state == "absent":
            return "absent"
        for attempt in range(2):
            if sweep and self.live_sessions(acc.uid):
                return "in use"
            began = (lambda: self.live_sessions(acc.uid)) if sweep or yields else None
            # (the second try kills at once: they had their time)
            if self.kill_uid(acc.uid, terminate=not (sweep or yields), grace=not attempt, stop=began) is None:
                return "in use"
            got = self.sys.kernel.remove_key(ident)
            if got in ("removed", "absent"):
                return "locked"
            if attempt == 0:
                self.sys.sleep(2)
        self.sys.log(f"{acc.name}: home still busy after two tries: its key is half removed")
        return "busy"

    # --- commands

    def cmd_check(self, acc):
        if acc is None:
            return mu.result("OK", encrypted=False)
        _p, kf, code = self.find(acc)
        if code == "NO_KEYFILE":
            # An encrypted home whose key file is gone: the login is still let through (decided 14 Dec 2026), and
            # `open` refuses, so the session starts locked and says so (osyr-session --locked-home): the person
            # learns what happened instead of a login screen that only says no.
            if self.sys.kernel.get_policy(self.sys.path(acc.home)) is not None:
                return mu.result("OK", encrypted=True, detail="no key file: the session opens locked")
            return mu.result("OK", encrypted=False)
        if code != "OK":
            return mu.result(code)
        return mu.result("OK", encrypted=True)

    def cmd_open(self, acc, password):
        if acc is None:
            return mu.result("OK", encrypted=False)
        p, kf, code = self.find(acc)
        if code == "NO_KEYFILE":
            if self.sys.kernel.get_policy(self.sys.path(acc.home)) is not None:
                return mu.result("NO_KEYFILE")
            return mu.result("OK", encrypted=False)
        refused = self.account_refusal(acc)
        if refused:
            return mu.result(refused)
        if code != "OK":
            return mu.result(code)
        key, prot = self.unwrap(kf, "password", password) if password else (None, None)
        if key is None:
            return mu.result("BAD_SECRET")
        try:
            code = self.give_key(acc, kf, key)
            if code != "OK":
                return mu.result(code)
        finally:
            ossl.zero(key)
        try:
            self.heal(acc, prot)
        except Exception as e:  # noqa: BLE001  (the home is open: a tidy-up that failed must not lock the session)
            self.sys.log(f"{acc.name}: stale protectors not dropped: {type(e).__name__}: {e}")
        return mu.result("OK", encrypted=True, must_change=kf["must_change"])

    def give_key(self, acc, kf, key):
        """Checks the home's policy against key_id, adds the key and checks the kernel's identifier."""
        pol = self.sys.kernel.get_policy(self.sys.path(acc.home))
        if not policy_ok(pol, kf["key_id"]):
            self.sys.log(f"{acc.name}: the home's policy does not match its key file: refused")
            return "POLICY_MISMATCH"
        with self.keys_locked():
            ident = self.sys.kernel.add_key(key)
            if ident.hex() != kf["key_id"]:
                self.sys.kernel.remove_key(ident)
                self.sys.log(f"{acc.name}: the key's identifier is not the key file's: refused")
                return "KEY_MISMATCH"
        return "OK"

    def heal(self, acc, opened):
        """After a login with a password that opened `opened`: other password protectors are stale (a password
        change stopped half way), so they go."""
        with self.keyfile_locked():
            _p, kf, code = self.find(acc)
            if code != "OK":
                return
            others = [x for x in kf["protectors"] if x["kind"] == "password" and x != opened]
            if not others or opened not in kf["protectors"]:
                return
            kf["protectors"] = [x for x in kf["protectors"] if x not in others]
            self.write_keyfile(kf)
            self.sys.log(f"{acc.name}: {len(others)} stale password protector(s) dropped")

    def cmd_close(self, acc):
        if acc is None:
            return mu.result("OK")
        _p, kf, code = self.find(acc)
        if code == "NO_KEYFILE":
            return mu.result("OK")
        if code != "OK":
            return mu.result(code)
        # The login program (login, greetd's worker) runs this from pam_close_session and leads the session it closes.
        # logind was already told (pam_systemd), but its file says "active" until that program ends: without this the
        # session being closed would count as another one. Opened from inside another session, the leader is not our
        # parent and the home stays open.
        self.ending = self.sys.parent()
        if self.live_sessions(acc.uid):
            return mu.result("OK", detail="another session is open")
        with self.keys_locked():
            got = self.lock_key(acc, kf, yields=True)
        if got == "in use":
            return mu.result("OK", detail="another session is open")
        return mu.result("BUSY") if got == "busy" else mu.result("OK")

    def cmd_lock(self, acc):
        if acc is None:
            return mu.result("NOT_A_PERSON")
        _p, kf, code = self.find(acc)
        if code != "OK":
            return mu.result(code)
        with self.keys_locked():
            got = self.lock_key(acc, kf)
        return mu.result("BUSY") if got == "busy" else mu.result("OK")

    def cmd_sweep(self):
        locked, busy = [], []
        pw, grp = self.sys.path("/etc/passwd"), self.sys.path("/etc/group")
        with self.keys_locked():
            for name, uid in mu.people(pw, grp):
                acc = self.account(name=name)
                if acc is None:
                    continue
                _p, kf, code = self.find(acc)
                if code != "OK" or self.live_sessions(uid):
                    continue
                try:
                    if self.sys.kernel.key_status(bytes.fromhex(kf["key_id"])) == "absent":
                        continue
                except OSError:
                    continue
                got = self.lock_key(acc, kf, sweep=True)
                if got == "in use":
                    continue
                (busy if got == "busy" else locked).append(name)
        for n in locked:
            self.sys.log(f"{n}: no session: home locked by the sweep")
        return mu.result("OK", locked=locked, busy=busy)

    def change_password(self, acc, kf, key, new, keep=None, phrase_secret=None, clear=True):
        """Adds the new password protector, chpasswd, drops every other password protector. Locked by the caller.
        `keep`: nothing else to keep (the recovery protectors always stay, unless `phrase_secret` is given: then the
        last write puts a recovery protector of that secret in their place). `clear`: the last write clears
        must_change (recover keeps it as it was)."""
        old = [x for x in kf["protectors"] if x["kind"] == "password"]
        if len(kf["protectors"]) >= mu.MAX_PROTECTORS:
            # (leftovers of a change stopped half way: keep the one that opened, if any)
            kf["protectors"] = [x for x in kf["protectors"] if x["kind"] != "password" or x is keep] or \
                kf["protectors"][:1]
        fresh = self.seal(kf, "password", new, key)
        # (sealed before anything is written: the last write below is then only a write)
        phrase_prot = self.seal(kf, "recovery", phrase_secret, key) if phrase_secret is not None else None
        kf["protectors"].append(fresh)
        self.write_keyfile(kf)
        self.sys.step("after-add")
        if not self.chpasswd(acc.name, new):
            kf["protectors"].remove(fresh)
            self.write_keyfile(kf)
            return "IO"
        self.sys.step("after-chpasswd")
        kf["protectors"] = [x for x in kf["protectors"] if x["kind"] != "password" or x is fresh]
        if phrase_prot is not None:
            # One write: the flag, the administrator's password and the phrase they saw go together
            kf["protectors"] = [x for x in kf["protectors"] if x["kind"] != "recovery"] + [phrase_prot]
        if clear:
            kf["must_change"] = False
        self.write_keyfile(kf)
        self.sys.log(f"{acc.name}: password changed ({len(old)} old protector(s) dropped)"
                     + ("; recovery phrase replaced (the old one stops working)" if phrase_prot is not None else ""))
        return "OK"

    def cmd_passwd(self, acc, old, new):
        with self.then_stale_other():
            return self._passwd(acc, old, new)

    def _passwd(self, acc, old, new):
        if acc is None:
            return mu.result("NOT_A_PERSON")
        if not self.tries_allowed(acc.uid, "passwd"):
            return mu.result("RATE_LIMITED")
        if not os.path.isdir(self.sys.path(mu.STATE)):
            return self.plain_passwd(acc, old, new)
        with self.keyfile_locked():
            _p, kf, code = self.find(acc)
            if code == "NO_KEYFILE":
                return self.plain_passwd(acc, old, new)
            if code != "OK":
                return mu.result(code)
            key, prot = self.unwrap(kf, "password", old)
            if key is None:
                self.tries_record(acc.uid, False, "passwd")
                return mu.result("BAD_SECRET")
            secret = None
            try:
                self.tries_record(acc.uid, True, "passwd")
                first = kf["must_change"]
                if first and hmac.compare_digest(bytes(old), bytes(new)):
                    # An administrator chose it: the same one again would leave it theirs (2.3.3). (After a cut between
                    # chpasswd and the last write it may be the person's own first choice: refused too, said neutrally)
                    return mu.result("SAME_PASSWORD", detail="choose a password different from the current one")
                why = self.weak(new, acc.name)
                if why:
                    return mu.result("WEAK_PASSWORD", detail=why)
                if first:
                    if not (self.phrase_in_answer or self.sys.fd3_open()):
                        return mu.result("USAGE", detail="fd 3 must be open: the first change makes a new recovery "
                                                         "phrase and writes it there")
                    secret = mu.new_phrase_secret()
                code = self.change_password(acc, kf, key, new, keep=prot, phrase_secret=secret)
                if code == "OK" and secret is not None:
                    # Said before the phrase is handed over: if the caller dies first, the log still tells why the
                    # old phrase stopped working (the person's next login makes another: people.PHRASE_DUE)
                    self.sys.log(f"{acc.name}: first password of their own; giving the new recovery phrase to the "
                                 f"caller")
                    self.emit_phrase(mu.phrase_of(secret))
                return mu.result(code)
            finally:
                ossl.zero(key)
                if secret is not None:
                    ossl.zero(secret)

    def plain_passwd(self, acc, old, new):
        """A person whose home is not encrypted (the USB stick, a machine updated from before 0.60): the old
        password is checked against shadow, then chpasswd."""
        if self.sys.kernel.get_policy(self.sys.path(acc.home)) is not None:
            return mu.result("NO_KEYFILE")
        from . import factorypw
        hashed = None
        for f in _table(self.sys.path("/etc/shadow")):
            if f[0] == acc.name and len(f) > 1:
                hashed = f[1]
        try:
            ok = factorypw.matches(hashed, bytes(old).decode())
        except UnicodeError:
            ok = False
        if not ok:
            self.tries_record(acc.uid, False, "passwd")
            return mu.result("BAD_SECRET")
        self.tries_record(acc.uid, True, "passwd")
        why = self.weak(new, acc.name)
        if why:
            return mu.result("WEAK_PASSWORD", detail=why)
        return mu.result("OK" if self.chpasswd(acc.name, new) else "IO")

    def cmd_recover(self, name, phrase, new):
        try:
            name = bytes(name).decode()
        except UnicodeError:
            return mu.result("NOT_A_PERSON")
        acc = self.account(name=name) if mu.NAME_RE.match(name) else None
        if acc is None:
            return mu.result("NOT_A_PERSON")
        refused = self.account_refusal(acc)
        if refused:
            return mu.result(refused)
        if not self.tries_allowed(acc.uid, "recover"):
            return mu.result("RATE_LIMITED")
        with self.then_stale_other(), self.keyfile_locked():
            _p, kf, code = self.find(acc)
            if code != "OK":
                return mu.result(code)
            try:
                secret = mu.secret_of(bytes(phrase).decode())
            except (ValueError, UnicodeError):
                self.tries_record(acc.uid, False, "recover")
                return mu.result("BAD_SECRET")
            try:
                key, _prot = self.unwrap(kf, "recovery", secret)
            finally:
                ossl.zero(secret)
            if key is None:
                self.tries_record(acc.uid, False, "recover")
                return mu.result("BAD_SECRET")
            try:
                self.tries_record(acc.uid, True, "recover")
                why = self.weak(new, acc.name)
                if why:
                    return mu.result("WEAK_PASSWORD", detail=why)
                # (must_change stays: the phrase may be the one the administrator saw, so the first-login change,
                # a new password and a new phrase, still comes)
                code = self.change_password(acc, kf, key, new, clear=False)
                if code == "OK":
                    self.sys.log(f"{acc.name}: new password from the recovery phrase")
                return mu.result(code)
            finally:
                ossl.zero(key)

    def cmd_recovery(self, acc, password):
        if acc is None:
            return mu.result("NOT_A_PERSON")
        if not (self.phrase_in_answer or self.sys.fd3_open()):
            return mu.result("USAGE", detail="fd 3 must be open: the new phrase is written there")
        if not self.tries_allowed(acc.uid, "recovery"):
            return mu.result("RATE_LIMITED")
        with self.keyfile_locked():
            _p, kf, code = self.find(acc)
            if code != "OK":
                return mu.result(code)
            key, _prot = self.unwrap(kf, "password", password)
            if key is None:
                self.tries_record(acc.uid, False, "recovery")
                return mu.result("BAD_SECRET")
            secret = mu.new_phrase_secret()
            try:
                self.tries_record(acc.uid, True, "recovery")
                prot = self.seal(kf, "recovery", secret, key)
                phrase = mu.phrase_of(secret)
            finally:
                ossl.zero(key)
                ossl.zero(secret)
            kf["protectors"] = [x for x in kf["protectors"] if x["kind"] != "recovery"] + [prot]
            self.write_keyfile(kf)     # (first: a phrase shown is one that works)
            # Said before the phrase is handed over: if the caller dies first, the log still tells why the old
            # phrase stopped working (and that a new one must be made: osyr people recovery)
            self.sys.log(f"{acc.name}: recovery phrase replaced in the key file (the old one stops working); "
                         f"giving the new one to the caller")
            self.emit_phrase(phrase)
            self.sys.log(f"{acc.name}: new recovery phrase given to the caller")
            return mu.result("OK")

    def make_home(self, acc, password, must_change=False):
        """The encrypted home and its key file (create, reset). The folder must not exist. Returns (code, data)."""
        home = self.sys.path(acc.home)
        os.mkdir(home, 0o700)
        key = self.sys.random_key()
        secret = mu.new_phrase_secret()
        written = None
        added = None
        try:
            with self.keys_locked():
                added = self.sys.kernel.add_key(key)
            try:
                self.sys.kernel.set_policy(home, added)
            except OSError as e:
                if e.errno in (errno.EOPNOTSUPP, errno.ENOTTY):
                    raise OSError(e.errno, "this /home has no encryption (mkfs.ext4 -O encrypt)")
                raise
            if not policy_ok(self.sys.kernel.get_policy(home), added.hex()):
                raise OSError(errno.EIO, "the policy read back is not the one set")
            kf = {"v": mu.KEYFILE_VERSION, "uid": acc.uid, "name": acc.name, "home": acc.home,
                  "home_id": mu.new_home_id(), "key_id": added.hex(), "must_change": must_change, "protectors": []}
            kf["protectors"] = [self.seal(kf, "password", password, key), self.seal(kf, "recovery", secret, key)]
            written = self.write_keyfile(kf)
            self.sys.step("after-keyfile")
            self.emit_phrase(mu.phrase_of(secret))
            # (the skeleton is copied while the home is still root's 0700: the person gets it whole, then the folder;
            # and the folder becomes the person's only once its key is gone again, so no process of that uid can get
            # in while the key is loaded: the installer's first person may share the uid of the USB's own session)
            self.copy_skel(home, acc)
            with self.keys_locked():
                if self.sys.kernel.remove_key(added) == "busy":
                    self.sys.log(f"{acc.name}: new home busy after the skeleton copy")
            self.sys.chown(home, acc.uid, acc.gid)
            os.chmod(home, 0o700)
            if not self.chpasswd(acc.name, password):
                raise OSError(errno.EIO, "chpasswd failed")
            self.sys.step("after-home-chpasswd")
            return "OK", {"home_id": kf["home_id"]}
        except Exception:
            if added is not None:
                with contextlib.suppress(Exception):
                    self.sys.kernel.remove_key(added)
            if written:
                with contextlib.suppress(OSError):
                    os.unlink(written)
            shutil.rmtree(home, ignore_errors=True)
            raise
        finally:
            ossl.zero(key)
            ossl.zero(secret)

    def copy_skel(self, home, acc):
        skel = self.sys.path("/etc/skel")
        if not os.path.isdir(skel):
            return
        shutil.copytree(skel, home, symlinks=True, dirs_exist_ok=True)
        for top, dirs, files in os.walk(home):
            for n in dirs + files:
                self.sys.chown(os.path.join(top, n), acc.uid, acc.gid)

    def cmd_create(self, name, password, must_change=False):
        """A new person's encrypted home. must_change: an administrator chose this password (osyr people add), so
        the key file asks the person for their own at their first login (2.3.3); False for a password the person
        typed themself (the installer's first person)."""
        acc = self.account(name=name)
        if acc is None:
            return mu.result("NOT_A_PERSON")
        if acc.home != "/home/" + acc.name:
            return mu.result("USAGE", detail="the account's home must be /home/" + acc.name)
        if not (self.phrase_in_answer or self.sys.fd3_open()):
            return mu.result("USAGE", detail="fd 3 must be open: the recovery phrase is written there")
        why = self.weak(password, name)
        if why:
            return mu.result("WEAK_PASSWORD", detail=why)
        with self.keyfile_locked():
            if os.path.lexists(self.sys.path(acc.home)) or \
                    any(d.get("uid") == acc.uid or d.get("name") == acc.name for _p, d in self.keyfiles()):
                return mu.result("EXISTS")
            code, data = self.make_home(acc, password, must_change=must_change)
        if code == "OK":
            self.sys.log(f"{acc.name}: encrypted home made" + (" (a new password at the first login)" if must_change
                                                                else ""))
        return mu.result(code, user=acc.name, uid=acc.uid, **data)

    def cmd_reset(self, acc, password):
        if acc is None:
            return mu.result("NOT_A_PERSON")
        if not (self.phrase_in_answer or self.sys.fd3_open()):
            return mu.result("USAGE", detail="fd 3 must be open: the new phrase is written there")
        why = self.weak(password, acc.name)
        if why:
            return mu.result("WEAK_PASSWORD", detail=why)
        if self.live_sessions(acc.uid):
            return mu.result("BUSY", detail="logged in")
        with self.then_stale_other(), self.keyfile_locked():
            p, kf, code = self.find(acc)
            if code != "OK":
                return mu.result(code)
            with self.keys_locked():
                if self.lock_key(acc, kf) == "busy":
                    return mu.result("BUSY")
            os.makedirs(self.removed, mode=0o700, exist_ok=True)
            os.chmod(self.removed, 0o700)
            base = mu.removed_name(acc.name, time.localtime(self.sys.now()))
            dest = os.path.join(self.removed, base)
            n = 1
            while os.path.lexists(dest) or os.path.lexists(dest + ".json"):
                dest = os.path.join(self.removed, f"{base}-{n}")
                n += 1
            home = self.sys.path(acc.home)
            if os.path.lexists(home):
                os.rename(home, dest)
            else:
                os.mkdir(dest, 0o700)
            os.rename(p, dest + ".json")
            self.sys.step("after-move")
            moved = mu.REMOVED + "/" + os.path.basename(dest)
            # (the account's password as it was: the old key file opens with it, so it goes back with that file)
            old_hash = next((f[1] for f in _table(self.sys.path("/etc/shadow")) if f[0] == acc.name and len(f) > 1),
                            None)
            self.password_set = False
            try:
                code, data = self.make_home(acc, password, must_change=True)
            except Exception:
                # The old home and key file go back: else a retry would find no key file and make the home plain
                with contextlib.suppress(OSError):
                    if not os.path.lexists(home):
                        os.rename(dest, home)
                with contextlib.suppress(OSError):
                    if not os.path.lexists(p):
                        os.rename(dest + ".json", p)
                # ...and the old password, if chpasswd had already set the new one: the key file put back opens only
                # with the old one (the other slot is told after this, then_stale_other)
                if self.password_set:
                    ok = old_hash is not None and self.restore_hash(acc.name, old_hash)
                    self.sys.log(f"{acc.name}: reset failed: " + ("old password put back" if ok else
                                 "the old password could NOT be put back: the new one is set, the old key file needs "
                                 "the old one (recover with the phrase)"))
                self.sys.log(f"{acc.name}: reset failed: old home and key file put back")
                raise
            self.sys.log(f"{acc.name}: reset without the phrase: old home and key file moved to {moved}")
        return mu.result(code, moved_to=moved, **({} if code == "OK" else data))

    def cmd_status(self, only=None):
        pw, grp = self.sys.path("/etc/passwd"), self.sys.path("/etc/group")
        rows = []
        names = [n for n, _ in mu.people(pw, grp)]
        if only is not None:
            if only not in names:
                return mu.result("NOT_A_PERSON")
            names = [only]
        for name in names:
            acc = self.account(name=name)
            if acc is None:
                continue
            _p, kf, code = self.find(acc)
            try:
                pol = self.sys.kernel.get_policy(self.sys.path(acc.home))
            except OSError:
                pol = None
            row = {"user": name, "uid": acc.uid, "home": acc.home, "home_id": kf["home_id"] if kf else None,
                   "encrypted": pol is not None, "key_loaded": False, "policy_ok": False, "protectors": [],
                   "must_change": False, "busy": False, "keyfile": code}
            if kf:
                try:
                    state = self.sys.kernel.key_status(bytes.fromhex(kf["key_id"]))
                except OSError:
                    state = "absent"
                row.update(key_loaded=state == "present", busy=state == "incomplete",
                           policy_ok=policy_ok(pol, kf["key_id"]),
                           protectors=[x["kind"] for x in kf["protectors"]], must_change=kf["must_change"])
            rows.append(row)
        return mu.result("OK", people=rows)


# --- The command line ----------------------------------------------------------------------------------------

def parse(argv):
    """(command, args, options) or (None, a USAGE result). An option is one of the command's fixed words (spec.flags,
    e.g. create --must-change), at most once; anything else that starts with "-" is refused."""
    if not argv or argv[0] not in mu.COMMANDS:
        return None, mu.result("USAGE", detail="commands: " + " ".join(mu.COMMANDS))
    cmd = argv[0]
    spec = mu.COMMANDS[cmd]
    flags, args = mu.split_flags(spec, argv[1:])
    need = [a for a in spec.args if not a.startswith("[")]
    if not len(need) <= len(args) <= len(spec.args) or any(a.startswith("-") for a in args) \
            or any(not mu.NAME_RE.match(a) for a in args) or len(flags) != len(argv) - 1 - len(args):
        usage = " ".join([*(f"[{f}]" for f in spec.flags), *spec.args])
        return None, mu.result("USAGE", detail=f"{cmd} {usage}".strip())
    return (cmd, args, flags), None


MAX_STDIN = 64 * 1024


def read_lines(fd, count):
    """`count` lines of stdin as bytearrays (the whole input read into one bytearray, then split and zeroed)."""
    buf = bytearray(MAX_STDIN)
    n = 0
    view = memoryview(buf)
    try:
        while n < MAX_STDIN:
            try:
                k = os.readv(fd, [view[n:]])
            except InterruptedError:
                continue
            if not k:
                break
            n += k
        lines = []
        start = 0
        for i in range(n):
            if buf[i] == 0x0A:
                lines.append(bytearray(buf[start:i]))
                start = i + 1
        if start < n:
            lines.append(bytearray(buf[start:n]))
        if len(lines) < count or any(line.endswith(b"\r") for line in lines):
            for line in lines:
                ossl.zero(line)
            return None
        for line in lines[count:]:
            ossl.zero(line)
        return lines[:count]
    finally:
        view.release()
        ossl.zero(buf)


def run(argv, env, system=None, stdin_fd=0):
    """The result dict of one call (stdin read here, after the arguments and the caller were checked)."""
    parsed, res = parse(argv)
    if not parsed:
        return res
    cmd, args, flags = parsed
    spec = mu.COMMANDS[cmd]
    hk = Homekey(system)
    if hk.sys.euid() != 0:
        return mu.result("USAGE", detail="root only")
    acc = None
    if spec.caller == "pam":
        user, ptype = env.get("PAM_USER", ""), env.get("PAM_TYPE", "")
        if ptype != spec.pam_type or not mu.NAME_RE.match(user):
            return mu.result("USAGE", detail="PAM_USER and PAM_TYPE=" + spec.pam_type)
        acc = hk.account(name=user)
    elif spec.caller == "sudo":
        uid = env.get("SUDO_UID", "")
        if not uid.isdigit():
            return mu.result("USAGE", detail="through sudo only (SUDO_UID)")
        acc = hk.account(uid=int(uid))
    elif args and cmd != "create":
        acc = hk.account(name=args[0])
    if spec.fd3 and spec.caller == "sudo" and not hk.sys.fd3_open():
        hk.phrase_in_answer = True
    lines = read_lines(stdin_fd, len(spec.stdin)) if spec.stdin else []
    if lines is None:
        return mu.result("USAGE", detail="stdin: " + ", ".join(spec.stdin))
    try:
        if cmd == "create":
            return hk.cmd_create(args[0], lines[0], must_change="--must-change" in flags)
        if cmd == "open":
            return hk.cmd_open(acc, lines[0])
        if cmd == "check":
            return hk.cmd_check(acc)
        if cmd == "close":
            return hk.cmd_close(acc)
        if cmd == "lock":
            return hk.cmd_lock(acc)
        if cmd == "sweep":
            return hk.cmd_sweep()
        if cmd == "passwd":
            res = hk.cmd_passwd(acc, lines[0], lines[1])
            if res.get("ok") and hk.answer_phrase:
                res["phrase"] = hk.answer_phrase
            return res
        if cmd == "recover":
            return hk.cmd_recover(lines[0], lines[1], lines[2])
        if cmd == "recovery":
            res = hk.cmd_recovery(acc, lines[0])
            if res.get("ok") and hk.answer_phrase:
                res["phrase"] = hk.answer_phrase
            return res
        if cmd == "reset":
            return hk.cmd_reset(acc, lines[0])
        if cmd == "status":
            sudo_uid = env.get("SUDO_UID", "")
            if sudo_uid and sudo_uid != "0":
                # Run by a person through sudo (NOPASSWD, osyr-firstboot reads must_change): only their own row,
                # no list, no other names. An administrator (wheel) through sudo sees everyone, as root does.
                me = hk.account(uid=int(sudo_uid)) if sudo_uid.isdigit() else None
                admins = mu.admins(hk.sys.path("/etc/passwd"), hk.sys.path("/etc/group"))
                if me is None or me.name not in admins:
                    if me is None:
                        return mu.result("NOT_A_PERSON")
                    if args:
                        return mu.result("USAGE", detail="status: only your own, with no name")
                    return hk.cmd_status(me.name)
            return hk.cmd_status(args[0] if args else None)
    except Crash:
        raise
    except (OSError, ValueError, ossl.Unavailable, ossl.BadData, subprocess.SubprocessError) as e:
        hk.sys.log(f"{cmd}: {type(e).__name__}: {getattr(e, 'strerror', None) or e}")
        return mu.result("IO", detail=str(getattr(e, "strerror", None) or e)[:200])
    finally:
        for line in lines:
            ossl.zero(line)
    return mu.result("USAGE")


def main(argv, system=None, env=None):
    """The helper's entry point: hardening, one JSON line on stdout, the exit code."""
    harden()
    res = run(argv, os.environ if env is None else env, system)
    if not res.get("ok"):
        who = os.environ.get("PAM_USER") or os.environ.get("SUDO_USER") or (argv[1] if len(argv) > 1 else "")
        (system or System()).log(f"{argv[0] if argv else '?'} {who}: {res.get('code')}")
    print(json.dumps(res, ensure_ascii=False), flush=True)
    return mu.exit_code(res)
