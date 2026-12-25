#!/usr/bin/env python3
"""A stand-in for the kernel's fscrypt interface and for the root-only parts of the system, so that the real
osyr/homekey.py (package E, docs/MULTIUSER-PLAN.md 2.3) runs natively without root.

FakeKernel: the same methods as homekey.Kernel (add_key, remove_key, key_status, get_policy, set_policy). The key
identifier is the kernel's own (HKDF-SHA512, salt of zeros, info "fscrypt\\0" + 0x01, 16 bytes), so a key file made
here holds what a real one would. State in a JSON file (policies by path, loaded keys, how many more removals of a
key report "busy"), so a helper run in a child process shares it. Never holds a key: only identifiers.

FakeSystem(root): homekey.System on a folder made like a machine (etc/passwd, group, shadow, skel, home/.osyr-state,
run/systemd/sessions, proc/<pid>/status): euid 0, chown recorded, programs recorded (argv, environment, the number
of stdin bytes: never the bytes), chpasswd writes the shadow file (a marker, never the password), SIGKILL removes
proc/<pid>, a fast KDF by default (fast=False: the real argon2id), step() raises homekey.Crash at a chosen step.

    python3 fscrypt_fake.py run ROOT ARGV...    runs homekey.main on that root (stdin, stdout and fd 3 as given)
"""
import hashlib
import hmac
import json
import os
import signal
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
LIB = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr")
sys.path.insert(0, LIB)
from osyr import homekey, multiuser as mu  # noqa: E402

ENOKEY = 126


def key_identifier(key):
    """The kernel's fscrypt v2 key identifier of a master key (fs/crypto/hkdf.c), 16 bytes."""
    prk = hmac.new(bytes(64), bytes(key), hashlib.sha512).digest()
    return hmac.new(prk, b"fscrypt\x00" + bytes([1]) + b"\x01", hashlib.sha512).digest()[:16]


class FakeKernel:
    def __init__(self, state_file, encrypt=True):
        self.file = state_file
        if not os.path.exists(state_file):
            self._save({"policies": {}, "loaded": {}, "busy": {}, "encrypt": encrypt, "adds": 0})

    def _load(self):
        with open(self.file) as f:
            return json.load(f)

    def _save(self, st):
        tmp = self.file + ".tmp"
        with open(tmp, "w") as f:
            json.dump(st, f)
        os.replace(tmp, self.file)

    def state(self):
        return self._load()

    def set_busy(self, key_id_hex, times):
        st = self._load()
        st["busy"][key_id_hex] = times
        self._save(st)

    def add_key(self, key):
        if not isinstance(key, bytearray) or len(key) != mu.KEY_BYTES:
            raise ValueError("the key must be a 64-byte bytearray")
        ident = key_identifier(key)
        st = self._load()
        st["loaded"][ident.hex()] = "present"
        st["adds"] += 1
        self._save(st)
        return ident

    def remove_key(self, ident):
        st = self._load()
        h = bytes(ident).hex()
        if h not in st["loaded"]:
            return "absent"
        if st["busy"].get(h, 0) > 0:
            st["busy"][h] -= 1
            st["loaded"][h] = "incomplete"
            self._save(st)
            return "busy"
        del st["loaded"][h]
        self._save(st)
        return "removed"

    def key_status(self, ident):
        return self._load()["loaded"].get(bytes(ident).hex(), "absent")

    def get_policy(self, path):
        st = self._load()
        pol = st["policies"].get(os.path.realpath(path))
        if pol is None or not os.path.isdir(path):
            return None
        return dict(pol)

    def set_policy(self, path, ident):
        st = self._load()
        if not st["encrypt"]:
            raise OSError(95, "Operation not supported")
        if os.listdir(path):
            raise OSError(39, "Directory not empty")
        if bytes(ident).hex() not in st["loaded"]:
            raise OSError(ENOKEY, "Required key not available")
        st["policies"][os.path.realpath(path)] = dict(homekey.WANT_POLICY, key_id=bytes(ident).hex())
        self._save(st)

    def force_policy(self, path, **pol):
        """A test sets a home's policy as it likes (another key, v1, other modes)."""
        st = self._load()
        st["policies"][os.path.realpath(path)] = dict(homekey.WANT_POLICY, **pol)
        self._save(st)


def fast_kdf(secret, salt, t, m, p):
    """A stand-in for argon2id with the same inputs (the parameters are part of it, as in the real one)."""
    return bytearray(hashlib.blake2b(bytes(secret) + b"|" + bytes(salt) + f"|{t}|{m}|{p}".encode(),
                                     digest_size=32).digest())


class FakeSystem(homekey.System):
    def __init__(self, root, fast=True, crash_at=None):
        self.root = root
        self.make_tree()
        super().__init__(root, FakeKernel(os.path.join(root, "fscrypt.json")))
        self.fast = fast
        self.crash_at = crash_at
        self.clock = None
        self.logs, self.runs, self.chowns, self.kills, self.sleeps, self.fd3 = [], [], [], [], [], []
        self.lag = 0
        self.terms, self.obeys = [], set()     # SIGTERM: who got it, who ends at it
        self.fd3_closed = False
        self.chpasswd_fails = False

    def make_tree(self):
        for d in ("etc/skel/.config", "home/.osyr-state", "run/systemd/sessions", "proc"):
            os.makedirs(os.path.join(self.root, d), exist_ok=True)
        os.chmod(os.path.join(self.root, "home/.osyr-state"), 0o700)
        for name, text in (("etc/passwd", "root:x:0:0:root:/root:/bin/sh\n"),
                           ("etc/group", f"root:x:0:\nwheel:x:10:\n{mu.GROUP}:x:{mu.GID}:\n"),
                           ("etc/shadow", "root:*:20000:0:99999:7:::\n"),
                           ("etc/skel/.bashrc", "# skel\n"), ("etc/skel/.config/x", "x\n")):
            p = os.path.join(self.root, name)
            if not os.path.exists(p):
                with open(p, "w") as f:
                    f.write(text)

    # --- the machine, as a test wants it

    def add_person(self, name, uid, admin=False, shadow="$6$fake$hash", expire=""):
        with open(os.path.join(self.root, "etc/passwd"), "a") as f:
            f.write(f"{name}:x:{uid}:{uid}::/home/{name}:/bin/bash\n")
        lines = open(os.path.join(self.root, "etc/group")).read().splitlines()
        out = []
        for line in lines:
            parts = line.split(":")
            if parts[0] == mu.GROUP or (admin and parts[0] == "wheel"):
                parts[3] = ",".join([m for m in parts[3].split(",") if m] + [name])
            out.append(":".join(parts))
        out.append(f"{name}:x:{uid}:")
        with open(os.path.join(self.root, "etc/group"), "w") as f:
            f.write("\n".join(out) + "\n")
        with open(os.path.join(self.root, "etc/shadow"), "a") as f:
            f.write(f"{name}:{shadow}:20000:0:99999:7::{expire}:\n")

    def set_shadow(self, name, field):
        p = os.path.join(self.root, "etc/shadow")
        lines = [(f"{name}:{field}:" + line.split(":", 2)[2]) if line.split(":")[0] == name else line
                 for line in open(p).read().splitlines()]
        with open(p, "w") as f:
            f.write("\n".join(lines) + "\n")

    def shadow_field(self, name):
        for line in open(os.path.join(self.root, "etc/shadow")):
            if line.split(":")[0] == name:
                return line.split(":")[1]
        return None

    def session(self, sid, uid, state="active", cls="user", leader=None):
        """cls=None: a file with no CLASS= line. leader: the pid of the login program (LEADER=)."""
        with open(os.path.join(self.root, "run/systemd/sessions", str(sid)), "w") as f:
            f.write(f"# fake\nUID={uid}\nUSER=x\nSTATE={state}\n" + (f"CLASS={cls}\n" if cls else "")
                    + (f"LEADER={leader}\n" if leader else ""))

    def end_session(self, sid):
        os.unlink(os.path.join(self.root, "run/systemd/sessions", str(sid)))

    def process(self, pid, uid, state="S (sleeping)", threads=1):
        for i in range(threads):
            os.makedirs(os.path.join(self.root, "proc", str(pid), "task", str(pid + i)), exist_ok=True)
        os.makedirs(os.path.join(self.root, "proc", str(pid)), exist_ok=True)
        with open(os.path.join(self.root, "proc", str(pid), "status"), "w") as f:
            f.write(f"Name:\tx\nState:\t{state}\nUid:\t{uid}\t{uid}\t{uid}\t{uid}\n")

    # --- homekey.System

    ppid = 7000     # the login program that runs the helper through PAM

    def parent(self):
        return self.ppid

    def euid(self):
        return 0

    def now(self):
        return self.clock if self.clock is not None else time.time()

    def sleep(self, s):
        self.sleeps.append(s)

    def step(self, name):
        if self.crash_at == name:
            raise homekey.Crash(name)

    def log(self, msg):
        self.logs.append(msg)

    def accounts_note(self):
        self.logs.append("accounts note: written down for the other slot")

    def accounts_carry(self):
        self.logs.append("accounts changed: other slot marked stale")

    def kdf(self, secret, salt, t, m, p):
        return fast_kdf(secret, salt, t, m, p) if self.fast else super().kdf(secret, salt, t, m, p)

    def monotonic(self):
        return sum(self.sleeps) + self.lag * len(self.sleeps)     # (lag: what each look costs on a busy computer)

    def run(self, argv, data=None, timeout=60):
        self.runs.append({"argv": list(argv), "env": dict(self.ENV), "stdin_bytes": len(data or b"")})
        if argv[0] == self.CHPASSWD:
            if self.chpasswd_fails:
                return 1, ""
            name = bytes(data).split(b":", 1)[0].decode()
            if argv[1:] == ["-e"]:   # (the hash as given: a password put back)
                self.set_shadow(name, bytes(data).rstrip(b"\n").split(b":", 1)[1].decode())
                return 0, ""
            # A marker that changes with the password, never the password itself
            self.set_shadow(name, "$6$" + hashlib.sha256(bytes(data)).hexdigest()[:16])
        return 0, ""

    def chown(self, path, uid, gid):
        self.chowns.append((os.path.relpath(path, self.root), uid, gid))

    def signal_pid(self, pid, uid, sig=signal.SIGKILL):
        if uid not in homekey.proc_uids(os.path.join(self.root, "proc", str(pid), "status")):
            return False
        if sig != signal.SIGKILL:      # (ignored, unless the pid is in self.obeys)
            self.terms.append(pid)
            if pid not in self.obeys:
                return True
            import shutil
            shutil.rmtree(os.path.join(self.root, "proc", str(pid)))
            return True
        self.kills.append(pid)
        import shutil
        shutil.rmtree(os.path.join(self.root, "proc", str(pid)))
        return True

    def write_fd3(self, text):
        if os.environ.get("FSCRYPT_FAKE_REAL_FD3"):
            return super().write_fd3(text)
        self.fd3.append(text)

    def fd3_open(self):
        if os.environ.get("FSCRYPT_FAKE_REAL_FD3"):
            return super().fd3_open()
        return not self.fd3_closed

    def marker(self, name, password):
        """What chpasswd above writes in shadow for this password."""
        return "$6$" + hashlib.sha256(name.encode() + b":" + password.encode() + b"\n").hexdigest()[:16]


def main():
    if len(sys.argv) < 3 or sys.argv[1] != "run":
        print(__doc__, file=sys.stderr)
        return 2
    os.environ["FSCRYPT_FAKE_REAL_FD3"] = "1"
    system = FakeSystem(sys.argv[2], fast=os.environ.get("FSCRYPT_FAKE_SLOW") != "1")
    return homekey.main(sys.argv[3:], system=system)


if __name__ == "__main__":
    sys.exit(main())
