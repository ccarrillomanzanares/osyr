#!/usr/bin/env python3
"""OSYR — the other browser (docs/SECURITY.md "17. The other browser"): its engine's updater
(osyr/firefox_update.py), its launcher (osyr/other_browser.py), its policies, and what the docs and the person's
texts say.

Usage: tests/otherbrowser_cases.py     prints the cases that fail; exit code 1 if any; 77 without gpg.
No root, no network, no build: Mozilla is played by a key made here (the trust chain is the same code), and
the archives are made here, hostile ones included. What only a booted image shows is in tests/vm-checks.sh,
section [other-browser].
"""
import contextlib
import errno
import fcntl
import hashlib
import io
import json
import os
import re
import shutil
import socket
import ssl
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error

import tmpclean  # noqa: F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
sys.path.insert(0, os.path.join(OVERLAY, "usr", "lib", "osyr"))
from osyr import firefox_update as fu  # noqa: E402
from osyr import other_browser as ob  # noqa: E402
from osyr import zones  # noqa: E402

FAILED, COUNT = [], [0]
GPG = shutil.which("gpg")


def check(name, ok, detail=""):
    COUNT[0] += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name} {detail}")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


# --- a pretend Mozilla: its keys, its release folders ---------------------------------------------------------

class Signer:
    """A gpg home with a primary key (certify only) and a signing subkey, like Mozilla's."""

    def __init__(self, tmp, name):
        self.home = tempfile.mkdtemp(prefix=f"gpg-{name}-", dir=tmp)
        os.chmod(self.home, 0o700)
        self.g("--passphrase", "", "--quick-gen-key", f"{name} <{name}@example.invalid>", "ed25519", "cert", "never")
        self.fpr = self.primary()
        self.add_subkey()

    def g(self, *args, stdin=None):
        p = subprocess.run([GPG, "--homedir", self.home, "--batch", "--yes", "--pinentry-mode", "loopback", *args],
                           input=stdin, capture_output=True, timeout=120)
        if p.returncode != 0:
            raise RuntimeError(p.stderr.decode(errors="replace")[-400:])
        return p.stdout

    def primary(self):
        out = self.g("--with-colons", "--fingerprint", "--list-keys").decode()
        return [line.split(":")[9] for line in out.splitlines() if line.startswith("fpr")][0]

    def subkeys(self):
        out, subs, want = self.g("--with-colons", "--fingerprint", "--list-keys").decode(), [], False
        for line in out.splitlines():
            f = line.split(":")
            if f[0] == "sub":
                want = True
            elif f[0] == "fpr" and want:
                subs.append(f[9])
                want = False
        return subs

    def add_subkey(self):
        self.g("--passphrase", "", "--quick-add-key", self.fpr, "ed25519", "sign", "never")
        return self.subkeys()[-1]

    def revoke_subkey(self, sub):
        # (the edit menu, fed on fd 0: key <n>, revkey, yes, reason 0, empty text, yes, save)
        n = self.subkeys().index(sub) + 1
        self.g("--command-fd", "0", "--status-fd", "2", "--passphrase", "", "--edit-key", self.fpr,
               stdin=f"key {n}\nrevkey\ny\n0\n\ny\nsave\n".encode())

    def export(self):
        return self.g("--armor", "--export", self.fpr)

    def sign(self, data, sub=None):
        path = os.path.join(self.home, "data")
        with open(path, "wb") as f:
            f.write(data)
        who = ["--local-user", sub + "!"] if sub else []
        return self.g(*who, "--armor", "--detach-sign", "--output", "-", path)

    def close(self):
        subprocess.run(["gpgconf", "--homedir", self.home, "--kill", "all"], capture_output=True, timeout=30)


def tarball(members):
    """members: [(name, kind, data_or_target, mode)] → .tar.xz bytes. kind: file, dir, sym, hard, chr, fifo."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:xz") as t:
        for name, kind, data, mode in members:
            ti = tarfile.TarInfo(name)
            ti.mode = mode
            if kind == "file":
                ti.size = len(data)
                t.addfile(ti, io.BytesIO(data))
                continue
            ti.type = {"dir": tarfile.DIRTYPE, "sym": tarfile.SYMTYPE, "hard": tarfile.LNKTYPE,
                       "chr": tarfile.CHRTYPE, "fifo": tarfile.FIFOTYPE}[kind]
            if kind in ("sym", "hard"):
                ti.linkname = data
            t.addfile(ti)
    return buf.getvalue()


def good_members(version):
    num = ".".join(str(x) for x in fu.parse_version(version))
    return [("firefox/application.ini", "file", f"[App]\nName=Firefox\nVersion={num}\n".encode(), 0o644),
            ("firefox/firefox", "file", b"#!/bin/sh\nexit 0\n", 0o755),
            ("firefox/libxul.so", "file", b"\x7fELF" + b"\0" * 64, 0o755),
            ("firefox/distribution/distribution.ini", "file", b"[Global]\nid=mozilla-official\n", 0o644),
            ("firefox/browser/omni.ja", "file", b"PK" + b"\0" * 32, 0o644)]


class Mozilla:
    """Serves firefox_versions.json and release folders through get(url, limit, out=None), as fu.fetch does."""

    def __init__(self, signer, loc="en-US"):
        self.signer, self.loc, self.files, self.calls, self.esr = signer, loc, {}, [], None

    def release(self, version, members=None, sums_edit=None, sign_with=None, key=True, asc=True, tar_edit=None,
                sub=None, raw=None):
        """Publishes a release folder (and makes it the current ESR). sums_edit changes SHA512SUMS before it is
        signed; tar_edit changes the tarball after its sum was listed; raw is the tarball's bytes as they are."""
        tar = raw if raw is not None else tarball(members if members is not None else good_members(version))
        name = f"linux-x86_64/{self.loc}/firefox-{version}.tar.xz"
        sums = (f"{'0' * 128}  jsshell/jsshell-linux-x86_64.zip\n{hashlib.sha512(tar).hexdigest()}  {name}\n"
                f"{'1' * 128}  mac/{self.loc}/Firefox {version}.dmg\n").encode()
        if sums_edit:
            sums = sums_edit(sums)
        folder = fu.RELEASES + version + "/"
        self.files[folder + "SHA512SUMS"] = sums
        if asc:
            self.files[folder + "SHA512SUMS.asc"] = (sign_with or self.signer).sign(sums, sub)
        if key:
            self.files[folder + "KEY"] = self.signer.export() if key is True else key
        self.files[folder + name] = tar_edit(tar) if tar_edit else tar
        self.esr = version
        return folder

    def get(self, url, limit, out=None):
        self.calls.append(url)
        if url == fu.VERSIONS_URL:
            return json.dumps({"FIREFOX_ESR": self.esr, "FIREFOX_ESR115": "115.47.0esr"}).encode()
        if url not in self.files:
            raise fu.UpdateError("NOT_FOUND", url.rsplit("/", 1)[-1])
        data = self.files[url]
        if len(data) > limit:
            raise fu.UpdateError("TOO_BIG", url)
        if out is None:
            return data
        out.write(data)
        return hashlib.sha512(data).hexdigest()


class World:
    """A base folder, the image's key file and floor, and a policy file, all in a temporary folder."""

    def __init__(self, tmp, signer, floor="100.0esr"):
        self.dir = tempfile.mkdtemp(prefix="world-", dir=tmp)
        self.base = os.path.join(self.dir, "firefox")
        os.mkdir(self.base, 0o755)
        self.share = os.path.join(self.dir, "share")
        os.mkdir(self.share)
        self.key_file = os.path.join(self.share, "mozilla-release-key.asc")
        with open(self.key_file, "wb") as f:
            f.write(signer.export())
        with open(os.path.join(self.share, "min-version"), "w") as f:
            f.write(floor + "\n")
        self.policies = os.path.join(OVERLAY, "etc", "firefox", "policies", "policies.json")
        self.pinned = signer.fpr

    def run(self, moz, by="person"):
        old = fu.FLOOR_FILE
        fu.FLOOR_FILE = os.path.join(self.share, "min-version")
        try:
            with contextlib.redirect_stderr(io.StringIO()):     # (the journal's lines)
                return fu.run(by, get=moz.get, base=self.base, pinned=self.pinned, key_file=self.key_file,
                              policies=self.policies, loc=moz.loc)
        finally:
            fu.FLOOR_FILE = old

    def current(self):
        return fu.target(self.base, "current")

    def previous(self):
        return fu.target(self.base, "previous")

    def versions(self):
        d = os.path.join(self.base, "versions")
        return sorted(os.listdir(d)) if os.path.isdir(d) else []

    def recheck(self):
        """Forget the last good check, so that a person's run asks the network again (RECENT)."""
        st = fu.read_state(self.base)
        st.pop("last_ok", None)
        fu.write_state(self.base, st)


def code(st):
    return (st.get("error") or {}).get("code")


# --- the updater ----------------------------------------------------------------------------------------------

def updater_cases(tmp, moz_key, attacker):
    w = World(tmp, moz_key)
    moz = Mozilla(moz_key)

    # the timer never downloads on a computer where nobody asked
    moz.release("153.9.0esr")
    st = w.run(moz, by="timer")
    check("timer-nothing-until-asked", moz.calls == [] and w.current() is None and not st.get("wanted"), str(moz.calls))

    # first install, by a person
    st = w.run(moz)
    check("install-ok", w.current() == "153.9.0esr" and st.get("version") == "153.9.0esr" and not code(st), str(st))
    check("install-state-fields", isinstance(st.get("signed_at"), int) and st.get("locale") == "en-US"
          and st.get("wanted") is True and isinstance(st.get("last_ok"), int), str(st))
    pol = os.path.join(w.base, "versions", "153.9.0esr", "firefox", "distribution", "policies.json")
    check("install-policies-copied", os.path.isfile(pol) and json.load(open(pol)) == json.load(open(w.policies)))
    check("install-modes", all(not (os.lstat(os.path.join(d, n)).st_mode & 0o7022)
                               for d, ds, fs in os.walk(w.base) for n in ds + fs
                               if not n.startswith(".") and n not in ("current", "previous")))
    check("install-no-leftovers", not os.path.exists(os.path.join(w.base, ".work")), str(os.listdir(w.base)))
    check("install-link-is-relative", os.readlink(os.path.join(w.base, "current")) == "versions/153.9.0esr")
    check("install-state-world-readable", os.stat(os.path.join(w.base, "state.json")).st_mode & 0o777 == 0o644)

    # a person's second run within minutes does not ask the network again
    moz.calls.clear()
    w.run(moz)
    check("person-recent-skips-network", moz.calls == [], str(moz.calls))

    # the same version: nothing downloaded
    w.recheck()
    moz.calls.clear()
    st = w.run(moz, by="timer")
    check("same-version-no-download", moz.calls == [fu.VERSIONS_URL] and not code(st), str(moz.calls))

    # a newer version: switched, the one before kept
    moz.release("153.10.0esr")
    st = w.run(moz, by="timer")
    check("update-switches", w.current() == "153.10.0esr" and w.previous() == "153.9.0esr" and not code(st), str(st))
    moz.release("153.11.0esr")
    w.run(moz, by="timer")
    check("update-keeps-two", w.versions() == ["153.10.0esr", "153.11.0esr"], str(w.versions()))

    # downgrade refused
    moz.release("153.10.0esr")
    st = w.run(moz, by="timer")
    check("downgrade-refused", code(st) == "VERSION_OLDER" and w.current() == "153.11.0esr", str(st))
    check("downgrade-keeps-last-ok", isinstance(st.get("last_ok"), int) and st.get("version") == "153.11.0esr")
    # an error is cleared by the next good check
    moz.esr = "153.11.0esr"
    st = w.run(moz, by="timer")
    check("error-cleared-by-good-check", not code(st), str(st))

    # rollback, and the held version
    st = fu.rollback(w.base)
    check("rollback", w.current() == "153.10.0esr" and w.previous() == "153.11.0esr" and st.get("held") == "153.11.0esr")
    moz.calls.clear()
    st = w.run(moz, by="timer")
    check("held-not-reinstalled", w.current() == "153.10.0esr" and not code(st)
          and not any(u.endswith(".tar.xz") for u in moz.calls), str(st))
    moz.release("153.12.0esr")
    st = w.run(moz, by="timer")
    check("later-version-after-hold", w.current() == "153.12.0esr" and "held" not in st, str(st))

    # rollback with nothing before
    w2 = World(tmp, moz_key)
    try:
        fu.rollback(w2.base)
        check("rollback-without-previous", False, "no error")
    except fu.UpdateError as e:
        check("rollback-without-previous", e.code == "NO_PREVIOUS", e.code)

    # below the image's floor, on a first install
    w3 = World(tmp, moz_key, floor="153.9.0esr")
    m3 = Mozilla(moz_key)
    m3.release("140.4.0esr")
    st = w3.run(m3)
    check("below-floor-refused", code(st) == "BELOW_FLOOR" and w3.current() is None, str(st))

    # one run at a time
    w4 = World(tmp, moz_key)
    with open(os.path.join(w4.base, ".lock"), "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        try:
            w4.run(moz)
            check("busy-refused", False, "ran")
        except fu.UpdateError as e:
            check("busy-refused", e.code == "BUSY", e.code)

    signature_cases(tmp, moz_key, attacker)
    freeze_cases(tmp, moz_key)
    state_cases(tmp, moz_key)
    archive_cases(tmp, moz_key)
    interrupted_cases(tmp, moz_key)


class Offline:
    """get() with no network for the first `fails` requests: fu.fetch's own path, the opener raising as urllib does."""

    def __init__(self, moz, fails, error=None):
        self.moz, self.fails = moz, fails
        self.error = error or urllib.error.URLError(socket.gaierror(-3, "Temporary failure in name resolution"))

    def open(self, req, timeout=None):
        raise self.error

    def get(self, url, limit, out=None):
        if self.fails:
            self.fails -= 1
            old, fu._OPENER = fu._OPENER, self
            try:
                return fu.fetch(url, limit, out)
            finally:
                fu._OPENER = old
        return self.moz.get(url, limit, out)


def network_cases(tmp, moz_key):
    """No network at the moment the timer catches up (26 Dec 2026): tried again, and told late."""
    E = urllib.error.URLError
    for label, error, want in (
            ("names", E(socket.gaierror(-3, "x")), True), ("no-route", E(OSError(errno.ENETUNREACH, "x")), True),
            ("refused", E(ConnectionRefusedError(111, "x")), True), ("reset", ConnectionResetError(104, "x"), True),
            ("timeout", TimeoutError("timed out"), True), ("tls-cut", E(ssl.SSLEOFError(8, "x")), True),
            ("certificate", E(ssl.SSLCertVerificationError(1, "x")), False), ("tls", E(ssl.SSLError(1, "x")), False),
            ("http-500", urllib.error.HTTPError(fu.VERSIONS_URL, 500, "x", {}, None), False),
            ("disk-full", OSError(errno.ENOSPC, "x"), False), ("not-permitted", E(PermissionError(1, "x")), False)):
        check(f"network-down-{label}", fu.network_down(error) is want)

    w, m = World(tmp, moz_key), Mozilla(moz_key)
    m.release("153.9.0esr")
    w.run(m)
    slept = []

    def go(get, by="timer", sleep=None):
        old = fu.FLOOR_FILE
        fu.FLOOR_FILE = os.path.join(w.share, "min-version")
        slept.clear()
        log = io.StringIO()
        try:
            with contextlib.redirect_stderr(log):
                st = fu.run(by, get=get, base=w.base, pinned=w.pinned, key_file=w.key_file, policies=w.policies,
                            loc=m.loc, sleep=sleep or slept.append, clock=lambda: sum(slept))
        finally:
            fu.FLOOR_FILE = old
        return st, log.getvalue()

    def aged(hours):
        st = fu.read_state(w.base)
        st.pop("error", None)
        st["last_ok"] = int(time.time() - hours * 3600)
        st["net_fails"] = 0
        fu.write_state(w.base, st)

    aged(20)
    st, log = go(Offline(m, 2).get)
    check("retry-then-ok", not code(st) and slept == [20, 40] and code(fu.read_state(w.base)) is None, f"{slept} {st}")
    check("retry-logged", "check try 1: NET_FAILED" in log and "again in 40 s" in log and "check try 3: done" in log,
          log)
    check("retry-then-ok-no-notice", ob.condition(fu.read_state(w.base), "153.9.0esr")["state"] == "ok")

    for hours, quiet in ((20, True), (47.9, True), (48.1, False), (50, False), (-1, False)):
        aged(hours)
        st, log = go(Offline(m, 99).get)
        saved = fu.read_state(w.base)
        c = ob.condition(saved, "153.9.0esr")
        check(f"offline-{hours}h-window", slept == [20, 40, 80, 160, 300] and code(saved) == "NET_FAILED"
              and isinstance(saved["error"].get("at"), int) and c["state"] == "failed", f"{slept} {saved}")
        check(f"offline-{hours}h-quiet-{quiet}", c.get("quiet", False) is quiet, str(c))

    # the count of daily runs, for a clock that does not move: the timer's failed windows add, a good check empties
    aged(1)
    seen = []
    for n in (1, 2, 3):
        st, log = go(Offline(m, 99).get)
        c = ob.condition(fu.read_state(w.base), "153.9.0esr")
        seen.append((st.get("net_fails"), bool(c.get("quiet"))))
    check("three-runs-loud", seen == [(1, True), (2, True), (3, False)], str(seen))
    st, log = go(Offline(m, 99).get, by="person")
    check("person-run-not-counted", st.get("net_fails") == 3, str(st))
    st, log = go(m.get)
    check("good-check-empties-count", st.get("net_fails") == 0, str(st))
    base_st = fu.read_state(w.base)
    for label, value in (("missing", None), ("text", "0"), ("bool", False), ("negative", -1)):
        s2 = dict(base_st, error={"code": "NET_FAILED", "network": True, "at": 1}, net_fails=value)
        if value is None:
            del s2["net_fails"]
        fu.write_state(w.base, s2)
        check(f"count-{label}-loud", not ob.condition(fu.read_state(w.base), "153.9.0esr").get("quiet"))
    st, log = go(Offline(m, 99).get)
    check("count-missing-stays-missing", "net_fails" not in fu.read_state(w.base), str(st))

    # while the timer's window runs nothing is recorded as failed (a login then shows nothing)
    aged(100)
    during = []

    def look(pause):
        slept.append(pause)
        s2 = fu.read_state(w.base)
        during.append((code(s2), isinstance(s2.get("trying"), int), ob.condition(s2, "153.9.0esr")["state"]))

    st, log = go(Offline(m, 99).get, sleep=look)
    check("timer-silent-in-window", during == [(None, True, "ok")] * 5 and code(st) == "NET_FAILED"
          and "trying" not in fu.read_state(w.base), f"{during} {st}")

    aged(20)
    st, log = go(Offline(m, 99).get, by="person")
    check("person-one-short-retry", slept == [5] and code(st) == "NET_FAILED" and code(fu.read_state(w.base))
          == "NET_FAILED", f"{slept} {st}")

    def midway(pause):       # (a person's run records nothing until its last try)
        slept.append(pause)
        check("person-silent-until-last-try", code(fu.read_state(w.base)) is None)

    aged(20)
    st, log = go(Offline(m, 1).get, by="person", sleep=midway)
    check("person-retry-ok", not code(st) and slept == [5], f"{slept} {st}")

    # the lock is free while it waits, and another run's good check ends the waiting
    w.recheck()

    def other(pause):
        slept.append(pause)
        fu.FLOOR_FILE, old = os.path.join(w.share, "min-version"), fu.FLOOR_FILE
        fu.run("person", get=m.get, base=w.base, pinned=w.pinned, key_file=w.key_file, policies=w.policies, loc=m.loc)
        fu.FLOOR_FILE = old

    st, log = go(Offline(m, 1).get, sleep=other)
    check("other-run-meanwhile", slept == [20] and not code(st) and isinstance(st.get("last_ok"), int), f"{slept} {st}")

    # anything but the network: one try, told at once, also after or before network failures
    m.release("153.10.0esr", sign_with=Signer(tmp, "stranger"))
    aged(20)
    st, log = go(Offline(m, 0).get)
    c = ob.condition(fu.read_state(w.base), "153.9.0esr")
    check("signature-at-once", slept == [] and code(st).startswith("SIG_") and not c.get("quiet"), f"{slept} {st}")
    st, log = go(Offline(m, 99).get)
    c = ob.condition(fu.read_state(w.base), "153.9.0esr")
    check("signature-not-hidden-by-network", code(st) == "NET_FAILED" and c["state"] == "failed"
          and not c.get("quiet"), str(c))
    aged(20)
    st, log = go(Offline(m, 2).get)
    check("signature-after-network", slept == [20, 40] and code(st).startswith("SIG_")
          and "network" not in st["error"], f"{slept} {st}")
    aged(20)
    st, log = go(Offline(m, 99, urllib.error.URLError(ssl.SSLCertVerificationError(1, "x"))).get)
    check("certificate-at-once", slept == [] and not ob.condition(st, "153.9.0esr").get("quiet"), f"{slept} {st}")

    # quiet never covers a late or old release
    st = {"version": "153.9.0esr", "last_ok": int(time.time()) - 3600, "signed":
          {"153.9.0esr": int(time.time()) - (fu.STALE_DAYS + 1) * 86400},
          "error": {"code": "NET_FAILED", "network": True, "at": 1}}
    check("old-release-not-quiet", not ob.condition(st, "153.9.0esr").get("quiet"))

def notice_cases(tmp, moz_key):
    """The desktop notice: quiet for two days without network; only the network's own notice is ever withdrawn."""
    from osyr import notify
    w, m = World(tmp, moz_key), Mozilla(moz_key)
    m.release("153.9.0esr")
    w.run(m)
    os.chmod(w.dir, 0o755)
    run = tempfile.mkdtemp(dir=tmp)
    ids, sent, closed, watched = {}, [], [], []
    real = notify.send, notify.close, notify._tag_id, ob.watch_start

    def send(title, body="", **kw):
        ids[kw["replace"]] = ids.get(kw["replace"]) or len(ids) + 1
        sent.append((kw["replace"], body))
        return True

    notify.send, notify._tag_id = send, lambda tag: ids.get(tag, 0)
    notify.close = lambda tag: closed.append(tag) or ids.pop(tag, None)
    ob.watch_start = lambda: watched.append(1)
    env = {"OSYR_FIREFOX_BASE": w.base, "OSYR_FIREFOX_UID": str(os.getuid()), "XDG_RUNTIME_DIR": run}
    old_env = {k: os.environ.get(k) for k in list(env) + ["SWAYSOCK"]}
    os.environ.update(env)
    os.environ.pop("SWAYSOCK", None)
    try:
        ok = fu.read_state(w.base)

        def failed(hours, code="NET_FAILED", network=True):
            err = {"code": code, "at": int(time.time())}
            if network:
                err["network"] = True
            fu.write_state(w.base, dict(ok, last_ok=int(time.time()) - hours * 3600, error=err))

        failed(20)
        r = ob.notice()
        check("notice-quiet-20h", not sent and not watched and r.data == {"notice": False}, str(r.data))
        st = ob.status()
        check("status-truthful-while-quiet", st.code == "OTHER_BROWSER_FAILED" and not {"quiet", "network"} & set(st.data)
              and "NET_FAILED" in st.text and "NET_FAILED" in (ob.warning() or ""), str(st.data))
        failed(50)
        ob.notice()
        check("notice-shown-50h", [t for t, _ in sent] == [ob.NET_TAG] and "NET_FAILED" in sent[0][1]
              and watched == [1], str(sent))
        waits = []

        def watch(then=None, at=3):
            waits.clear()
            closed.clear()

            def sleep(seconds):
                waits.append(seconds)
                if len(waits) == at and then:
                    then()

            ob.watch_notice(sleep=sleep, clock=lambda: sum(waits))

        def security():         # (the launcher's next notice, under the common tag; then a good check)
            ob.say(ob.NAME, "was not opened: a foreign file", urgent=True)
            fu.write_state(w.base, ok)

        watch(security)
        check("withdraws-its-own-only", closed == [ob.NET_TAG] and ids.get(ob.TAG) and len(waits) == 3,
              f"{closed} {ids}")
        ids[ob.NET_TAG] = 7
        failed(50)
        watch(lambda: failed(50, "SIG_BAD", False))
        check("not-withdrawn-without-good-check", not closed and sum(waits) == ob.WATCH_FOR)
        watch(lambda: ids.pop(ob.NET_TAG))
        check("ends-when-notice-gone", not closed and len(waits) == 3, f"{closed} {len(waits)}")
        ids[ob.NET_TAG] = 7
        held = ob.watch_lock()
        watch()
        check("one-watcher", held is not None and not waits and not closed)
        held.close()

        # every other kind: the common tag, never watched
        for label, hours, code, network in (("signature", 1, "SIG_BAD", False), ("hash", 100, "HASH_MISMATCH", False),
                                            ("late-and-offline", (ob.LATE_DAYS + 1) * 24, "NET_FAILED", True)):
            sent.clear()
            watched.clear()
            failed(hours, code, network)
            ob.notice()
            check(f"notice-stays-{label}", [t for t, _ in sent] == [ob.TAG] and not watched, str(sent))
    finally:
        notify.send, notify.close, notify._tag_id, ob.watch_start = real
        for k, v in old_env.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v


def freeze_cases(tmp, moz_key):
    """A network that answers for Mozilla's version list can say "153.9.0esr is the latest" for ever: every check
    succeeds. The signature's age gives it away (fu.STALE_DAYS)."""
    import time
    w, m = World(tmp, moz_key), Mozilla(moz_key)
    m.release("153.9.0esr")
    st = w.run(m)
    v = "153.9.0esr"
    check("signed-recorded", type(st["signed"].get(v)) is int and st.get("signed_at") == st["signed"][v], str(st))
    check("signed-recent", abs(time.time() - st["signed"][v]) < 600, str(st["signed"]))
    day = 86400
    for age, want in ((fu.STALE_DAYS - 1, "ok"), (fu.STALE_DAYS + 1, "late"), (-30, "ok")):
        st2 = fu.read_state(w.base)
        st2["signed"][v] = int(time.time()) - age * day
        fu.write_state(w.base, st2)
        w.recheck()
        st3 = w.run(m, by="timer")          # (the "network" still says 153.9.0esr: the check itself succeeds)
        c = ob.condition(fu.read_state(w.base), v)
        check(f"freeze-age-{age}-days-{want}", not code(st3) and c["state"] == want, str(c))
        if want == "late":
            check("freeze-reason", c.get("why") == "old-release", str(c))
            text = ob.words(c)
            check("freeze-words", "published on" in text and "osyr update other-browser now" in text
                  and not re.search(r"firefox|mozilla", text, re.I), text)
    check("stale-days-is-four-releases", fu.STALE_DAYS == 56)
    # a held (rolled back) version ages as well: the hold does not hide it
    st2 = fu.read_state(w.base)
    st2["signed"][v] = int(time.time()) - (fu.STALE_DAYS + 5) * day
    check("freeze-not-hidden-by-hold", ob.condition(dict(st2, held="153.10.0esr"), v)["state"] == "late")

    # the record lost (a garbled state.json): late until a check finds the release's signature again
    st2 = fu.read_state(w.base)
    st2["signed"] = {}
    st2.pop("signed_at", None)
    fu.write_state(w.base, st2)
    c = ob.condition(fu.read_state(w.base), v)
    check("unknown-age-late", c["state"] == "late" and c.get("why") == "unknown-age", str(c))
    check("unknown-age-words", "not known" in ob.words(c), ob.words(c))
    m.calls.clear()
    w.recheck()
    st3 = w.run(m, by="timer")
    check("unknown-age-signed-again", type(st3["signed"].get(v)) is int and not code(st3)
          and not any(u.endswith(".tar.xz") for u in m.calls), str(m.calls))
    check("unknown-age-then-ok", ob.condition(fu.read_state(w.base), v)["state"] == "ok")
    check("signed-again-tidy", not os.path.exists(os.path.join(w.base, ".work")))
    # ... and a forged signature for it is not believed then either
    m.files[fu.RELEASES + v + "/SHA512SUMS"] += b"\n"
    st2 = fu.read_state(w.base)
    st2["signed"] = {}
    fu.write_state(w.base, st2)
    w.recheck()
    st3 = w.run(m, by="timer")
    check("unknown-age-bad-signature", code(st3) == "SIG_BAD" and not st3["signed"], str(st3))

    # rollback carries each version's own time
    w, m = World(tmp, moz_key), Mozilla(moz_key)
    m.release("153.9.0esr")
    w.run(m)
    st = fu.read_state(w.base)
    st["signed"]["153.9.0esr"] = 1000000
    fu.write_state(w.base, st)
    m.release("153.10.0esr")
    st = w.run(m, by="timer")
    check("signed-two-versions", set(st["signed"]) == {"153.9.0esr", "153.10.0esr"}, str(st["signed"]))
    st = fu.rollback(w.base)
    check("rollback-signed-at", st.get("signed_at") == 1000000, str(st))
    check("rollback-old-is-late", ob.condition(fu.read_state(w.base), "153.9.0esr").get("why") == "old-release")


def state_cases(tmp, moz_key):
    """state.json is the installer's, but a garbled one must not crash a run nor be believed."""
    w, m = World(tmp, moz_key), Mozilla(moz_key)
    m.release("153.9.0esr")
    w.run(m)
    path = os.path.join(w.base, "state.json")
    for label, text in (("list", "[1, 2]"), ("not-json", "{"), ("binary", "\x00\xff"),
                        ("bad-values", json.dumps({"last_ok": "yesterday", "last_try": 1.5, "signed_at": True,
                                                   "version": "../../etc", "held": 3, "wanted": "yes",
                                                   "signed": {"153.9.0esr": "x", "../x": 5}, "error": "boom",
                                                   "locale": "xx"})),
                        ("huge-time", json.dumps({"last_ok": 10 ** 30, "signed": {"153.9.0esr": -5}}))):
        with open(path, "w", encoding="utf-8", errors="surrogateescape") as f:
            f.write(text)
        st = fu.read_state(w.base)
        ok = isinstance(st, dict) and all(type(st[k]) is int for k in fu.TIMES if k in st) \
            and all(isinstance(st[k], str) for k in fu.NAMES if k in st) and isinstance(st.get("signed", {}), dict) \
            and all(type(t) is int and t >= 0 for t in st.get("signed", {}).values())
        check(f"state-read-{label}", ok, str(st))
        try:
            st = w.run(m)
            check(f"state-run-{label}", isinstance(st, dict) and w.current() == "153.9.0esr", str(st))
        except Exception as e:     # noqa: BLE001  (a crash is the failure looked for)
            check(f"state-run-{label}", False, f"{type(e).__name__}: {e}")
        try:
            c = ob.condition(fu.read_state(w.base), "153.9.0esr")
            check(f"state-condition-{label}", c["state"] in ("ok", "late", "failed", "held"), str(c))
        except Exception as e:     # noqa: BLE001
            check(f"state-condition-{label}", False, f"{type(e).__name__}: {e}")

    # the image's floor missing or unreadable: the run stops, it never becomes 0.0.0
    for label, content in (("missing", None), ("garbled", "not a version\n"), ("empty", "")):
        w2, m2 = World(tmp, moz_key), Mozilla(moz_key)
        m2.release("153.9.0esr")
        f = os.path.join(w2.share, "min-version")
        if content is None:
            os.unlink(f)
        else:
            with open(f, "w") as fh:
                fh.write(content)
        st = w2.run(m2)
        check(f"floor-{label}-fails-closed", code(st) == "FLOOR_MISSING" and w2.current() is None, str(st))
    old = fu.FLOOR_FILE
    try:
        fu.FLOOR_FILE = os.path.join(tmp, "no-such-floor")
        try:
            fu.floor()
            check("floor-raises", False, "returned")
        except fu.UpdateError as e:
            check("floor-raises", e.code == "FLOOR_MISSING", e.code)
    finally:
        fu.FLOOR_FILE = old


def gpg_cases(tmp, moz_key):
    """gpg's options, and the homedir: the classic keyring, never keyboxd (a daemon --no-autostart does not start)."""
    src = read(os.path.join(OVERLAY, "usr/lib/osyr/osyr/firefox_update.py"))
    for opt in ("--no-options", "--no-auto-key-retrieve", "--no-auto-key-locate", "--trust-model", "--no-autostart"):
        check(f"gpg-option{opt}", f'"{opt}"' in src)
    seen = []
    real = fu.gpg

    def spy(home, *args, **kw):
        if not seen:
            seen.append(sorted(os.listdir(home)))
            with open(os.path.join(home, "common.conf")) as f:
                seen.append(f.read())
        return real(home, *args, **kw)

    fu.gpg = spy
    try:
        w, m = World(tmp, moz_key), Mozilla(moz_key)
        m.release("153.9.0esr")
        st = w.run(m)
    finally:
        fu.gpg = real
    check("gpg-home-has-common-conf", seen and seen[0] == ["common.conf"] and "keyboxd" not in
          "".join(l for l in seen[1].splitlines() if not l.startswith("#")), str(seen))
    check("gpg-install-with-options", w.current() == "153.9.0esr" and not code(st), str(st))
    # The image's own GnuPG (2.5), when a build of it is at hand: import and verify in a fresh home, as the unit does
    target = os.path.join(os.path.expanduser("~"), "osyr", "build", "output", "target")
    bwrap = shutil.which("bwrap")
    if not (bwrap and os.path.exists(os.path.join(target, "usr/bin/gpg"))):
        print("note: no built image's gpg here: the image-gpg cases are left to vm-checks.sh [other-browser]")
        return
    wrapper = os.path.join(tmp, "image-gpg")
    with open(wrapper, "w") as f:
        f.write(f"#!/bin/sh\nexec {bwrap} --unshare-all --die-with-parent --ro-bind {target} / --dev /dev --proc /proc "
                f"--tmpfs /tmp --bind {tmp} {tmp} /usr/bin/gpg \"$@\"\n")
    os.chmod(wrapper, 0o755)
    old = fu.GPG
    fu.GPG = wrapper
    try:
        ver = subprocess.run([wrapper, "--version"], capture_output=True, text=True, timeout=60).stdout.split("\n")[0]
        w, m = World(tmp, moz_key), Mozilla(moz_key)
        m.release("153.9.0esr")
        st = w.run(m)
        check("image-gpg-verifies", w.current() == "153.9.0esr" and not code(st), f"{ver}: {st.get('error')}")
        w, m = World(tmp, moz_key), Mozilla(moz_key)
        folder = m.release("153.9.0esr")
        m.files[folder + "SHA512SUMS"] += b"x"
        st = w.run(m)
        check("image-gpg-refuses", code(st) == "SIG_BAD", f"{ver}: {st.get('error')}")
    finally:
        fu.GPG = old


def fresh(tmp, moz_key, **kw):
    w, m = World(tmp, moz_key), Mozilla(moz_key)
    m.release("153.9.0esr", **kw)
    return w, m, w.run(m)


def signature_cases(tmp, moz_key, attacker):
    def flip(sums):
        i = sums.index(b"  linux-x86_64") - 1
        return sums[:i] + (b"0" if sums[i:i + 1] != b"0" else b"1") + sums[i + 1:]

    # SHA512SUMS changed after it was signed (the signature is over the file as published)
    w, m = World(tmp, moz_key), Mozilla(moz_key)
    folder = m.release("153.9.0esr")
    m.files[folder + "SHA512SUMS"] = flip(m.files[folder + "SHA512SUMS"])
    st = w.run(m)
    check("sig-bad", code(st) == "SIG_BAD" and w.current() is None, str(st))
    check("sig-bad-nothing-downloaded", not any(u.endswith(".tar.xz") for u in m.calls), str(m.calls))

    # no signature, or an empty one
    w, m, st = fresh(tmp, moz_key, asc=False)
    check("sig-missing", code(st) == "SIG_MISSING" and w.current() is None, str(st))
    w, m = World(tmp, moz_key), Mozilla(moz_key)
    folder = m.release("153.9.0esr")
    m.files[folder + "SHA512SUMS.asc"] = b""
    st = w.run(m)
    check("sig-empty", code(st) == "SIG_MISSING", str(st))
    m.files[folder + "SHA512SUMS.asc"] = b"-----BEGIN PGP SIGNATURE-----\n\nnonsense\n-----END PGP SIGNATURE-----\n"
    w.recheck()
    st = w.run(m)
    check("sig-garbage", code(st) in ("SIG_BAD", "SIG_KEY_UNKNOWN"), str(st))

    # signed by another key, even one the release's KEY file carries
    w, m = World(tmp, moz_key), Mozilla(moz_key)
    m.release("153.9.0esr", sign_with=attacker, key=moz_key.export() + attacker.export())
    st = w.run(m)
    check("sig-other-key-in-KEY-file", code(st) == "SIG_KEY_UNKNOWN" and w.current() is None, str(st))
    w, m = World(tmp, moz_key), Mozilla(moz_key)
    m.release("153.9.0esr", sign_with=attacker, key=attacker.export())
    st = w.run(m)
    check("sig-other-key-alone", code(st) == "SIG_KEY_UNKNOWN", str(st))

    # the image's key file tampered with: another key, or a second key beside the pinned one
    w, m = World(tmp, moz_key), Mozilla(moz_key)
    m.release("153.9.0esr")
    with open(w.key_file, "wb") as f:
        f.write(attacker.export())
    st = w.run(m)
    check("key-file-replaced", code(st) == "KEY_FILE_BAD" and w.current() is None, str(st))
    with open(w.key_file, "wb") as f:
        f.write(moz_key.export() + attacker.export())
    w.recheck()
    st = w.run(m)
    check("key-file-extra-key", code(st) == "KEY_FILE_BAD", str(st))
    os.unlink(w.key_file)
    st = w.run(m)
    check("key-file-missing", code(st) == "KEY_FILE_BAD", str(st))

    # Mozilla's rotation (about every two years): a new signing subkey, certified by the pinned key, after the
    # image was built
    rot = Signer(tmp, "rotating")
    old_export = rot.export()                  # (the image's key file: one subkey)
    w, m = World(tmp, rot), Mozilla(rot)
    new_sub = rot.add_subkey()
    m.release("153.9.0esr", sub=new_sub)
    st = w.run(m)
    check("rotation-new-subkey-from-KEY", w.current() == "153.9.0esr" and not code(st), str(st))
    # ... without the release's KEY file the new subkey is unknown: refused, never trusted blindly
    w, m = World(tmp, rot), Mozilla(rot)
    with open(w.key_file, "wb") as f:
        f.write(old_export)
    m.release("153.9.0esr", sub=new_sub, key=False)
    st = w.run(m)
    check("rotation-without-KEY-refused", code(st) in ("SIG_KEY_UNKNOWN", "SIG_BAD") and w.current() is None, str(st))
    # a subkey Mozilla revoked: its signature is refused, also when the release folder serves an old KEY file
    # without the revocation (the revocation in the image's copy stands)
    bad_sub = rot.subkeys()[0]
    m = Mozilla(rot)
    m.release("153.9.0esr", sub=bad_sub, key=old_export)     # (signed before the revocation)
    rot.revoke_subkey(bad_sub)
    w = World(tmp, rot)                                       # (the image's key file carries the revocation)
    st = w.run(m)
    check("revoked-subkey-refused", code(st) == "SIG_BAD" and w.current() is None, str(st))
    # ... and when the release folder's KEY file carries it (an image from before the revocation)
    m2 = Mozilla(rot)
    m2.files, m2.esr = dict(m.files), m.esr
    m2.files[fu.RELEASES + "153.9.0esr/KEY"] = rot.export()
    w2 = World(tmp, rot)
    with open(w2.key_file, "wb") as f:
        f.write(old_export)
    st = w2.run(m2)
    check("revoked-subkey-refused-by-KEY", code(st) == "SIG_BAD" and w2.current() is None, str(st))
    rot.close()



def archive_cases(tmp, moz_key):
    v = "153.9.0esr"
    outside = os.path.join(tmp, "escaped")
    hostile = {
        "traversal": good_members(v) + [("firefox/../../escaped", "file", b"x", 0o644)],
        "absolute": good_members(v) + [(outside, "file", b"x", 0o644)],
        "dot-dot-only": good_members(v) + [("..", "dir", None, 0o755)],
        "outside-firefox": good_members(v) + [("other/file", "file", b"x", 0o644)],
        "symlink": good_members(v) + [("firefox/link", "sym", "/etc/passwd", 0o777)],
        "symlink-dir-then-file": [("firefox/lib", "sym", "/tmp", 0o777), ("firefox/lib/x", "file", b"x", 0o644)]
        + good_members(v),
        "hardlink": good_members(v) + [("firefox/hard", "hard", "firefox/firefox", 0o755)],
        "device": good_members(v) + [("firefox/dev", "chr", None, 0o666)],
        "fifo": good_members(v) + [("firefox/fifo", "fifo", None, 0o644)],
        "setuid": good_members(v)[:1] + [("firefox/firefox", "file", b"#!/bin/sh\n", 0o4755)] + good_members(v)[2:],
        "duplicate": good_members(v) + [("firefox/firefox", "file", b"#!/bin/sh\nevil\n", 0o755)],
        "backslash": good_members(v) + [("firefox/a\\..\\b", "file", b"x", 0o644)],
        "control-char": good_members(v) + [("firefox/a\nb", "file", b"x", 0o644)],
    }
    for name, members in hostile.items():
        w, m, st = fresh(tmp, moz_key, members=members)
        check(f"archive-{name}-refused", code(st) == "UNSAFE_ARCHIVE" and w.current() is None
              and w.versions() == [], str(st))
        check(f"archive-{name}-nothing-outside", not os.path.lexists(outside)
              and not os.path.lexists(os.path.join(w.dir, "escaped")), name)
        check(f"archive-{name}-work-removed", not os.path.exists(os.path.join(w.base, ".work")), name)

    # a refused archive leaves the installed version alone
    w, m = World(tmp, moz_key), Mozilla(moz_key)
    m.release("153.9.0esr")
    w.run(m)
    m.release("153.10.0esr", members=hostile["symlink"])
    st = w.run(m, by="timer")
    check("archive-refused-keeps-current", code(st) == "UNSAFE_ARCHIVE" and w.current() == "153.9.0esr"
          and w.versions() == ["153.9.0esr"], str(st))

    # the archive is not the version it says (its application.ini), or misses the program
    w, m, st = fresh(tmp, moz_key, members=good_members("153.8.0esr"))
    check("archive-wrong-version", code(st) == "TREE_BAD" and w.current() is None, str(st))
    w, m, st = fresh(tmp, moz_key, members=[x for x in good_members(v) if x[0] != "firefox/firefox"])
    check("archive-no-program", code(st) == "TREE_BAD", str(st))

    # the tarball is not the one signed for: changed, or cut short
    w, m, st = fresh(tmp, moz_key, tar_edit=lambda t: t[:-1] + bytes([t[-1] ^ 1]))
    check("hash-mismatch", code(st) == "HASH_MISMATCH" and w.current() is None and w.versions() == [], str(st))
    w, m, st = fresh(tmp, moz_key, tar_edit=lambda t: t[:len(t) // 2])
    check("truncated-download", code(st) == "HASH_MISMATCH" and w.current() is None, str(st))
    w, m, st = fresh(tmp, moz_key, sums_edit=lambda s: s.replace(b"linux-x86_64/en-US/", b"linux-x86_64/xx/"))
    check("sums-without-our-file", code(st) in ("SUMS_BAD", "SIG_BAD"), str(st))

    # an archive that is not xz at all
    w, m, st = fresh(tmp, moz_key, raw=b"not an archive")
    check("not-an-archive", code(st) == "UNSAFE_ARCHIVE" and w.current() is None, str(st))
    w, m, st = fresh(tmp, moz_key, raw=__import__("lzma").compress(b"\0" * 10240))
    check("empty-archive", code(st) == "TREE_BAD" and w.current() is None, str(st))


def interrupted_cases(tmp, moz_key):
    w, m = World(tmp, moz_key), Mozilla(moz_key)
    m.release("153.9.0esr")
    w.run(m)
    m.release("153.10.0esr")
    real = fu.set_link
    calls = []

    def dies_at_switch(base, name, version):
        calls.append(name)
        if name == "current":
            raise KeyboardInterrupt("power cut")
        return real(base, name, version)

    fu.set_link = dies_at_switch
    try:
        w.recheck()
        w.run(m, by="timer")
        check("interrupted-switch", False, "no interruption")
    except KeyboardInterrupt:
        check("interrupted-switch-old-current", w.current() == "153.9.0esr", str(w.current()))
    finally:
        fu.set_link = real
    # the next run finishes the job and tidies up
    st = w.run(m, by="timer")
    check("interrupted-then-finished", w.current() == "153.10.0esr" and w.previous() == "153.9.0esr"
          and not code(st), str(st))
    check("interrupted-tidied", not os.path.exists(os.path.join(w.base, ".work"))
          and w.versions() == ["153.10.0esr", "153.9.0esr"], str(w.versions()))
    # leftovers of a cut run: a half link, a work folder, a version nobody points to, a stray file
    os.symlink("versions/153.9.0esr", os.path.join(w.base, ".current.new"))
    os.makedirs(os.path.join(w.base, ".work", "unpack", "firefox"))
    os.makedirs(os.path.join(w.base, "versions", "153.11.0esr", "firefox"))
    open(os.path.join(w.base, "versions", "stray"), "w").close()
    fu.tidy(w.base)
    check("tidy-leftovers", not os.path.lexists(os.path.join(w.base, ".current.new"))
          and not os.path.exists(os.path.join(w.base, ".work")) and w.versions() == ["153.10.0esr", "153.9.0esr"],
          str(w.versions()))
    # a link that points outside the versions folder is not a version
    os.symlink("/usr", os.path.join(w.base, "evil"))
    check("target-refuses-outside", fu.target(w.base, "evil") is None)
    fu.set_link(w.base, "current", "153.10.0esr")
    os.unlink(os.path.join(w.base, "current"))
    os.symlink("versions/../../..", os.path.join(w.base, "current"))
    check("target-refuses-dotdot", fu.target(w.base, "current") is None)


def fetch_cases():
    # Mozilla's own hosts, over HTTPS, and nothing else
    ok = ["https://archive.mozilla.org/pub/firefox/releases/153.9.0esr/KEY",
          "https://product-details.mozilla.org/1.0/firefox_versions.json"]
    bad = ["http://archive.mozilla.org/pub/", "https://archive.mozilla.org.evil.example/x",
           "https://user@archive.mozilla.org/x", "https://archive.mozilla.org:8443/x", "ftp://archive.mozilla.org/x",
           "https://download-installer.cdn.mozilla.net/pub/x", "https://evil.example/archive.mozilla.org"]
    check("hosts-allowed", all(fu.allowed_url(u) for u in ok))
    check("hosts-refused", not any(fu.allowed_url(u) for u in bad), str([u for u in bad if fu.allowed_url(u)]))
    try:
        fu._Redirects().redirect_request(None, None, 302, "Found", {}, "https://evil.example/firefox.tar.xz")
        check("redirect-elsewhere-refused", False, "followed")
    except fu.UpdateError as e:
        check("redirect-elsewhere-refused", e.code == "BAD_HOST", e.code)

    class Resp:
        def __init__(self, body, length):
            self.body, self.headers = io.BytesIO(body), {"Content-Length": length} if length is not None else {}

        def read(self, n):
            return self.body.read(n)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class Opener:
        def __init__(self, resp):
            self.resp = resp

        def open(self, req, timeout=None):
            return self.resp

    real = fu._OPENER
    url = ok[0]
    try:
        for name, body, length, limit, want in (("truncated", b"x" * 50, "100", 1000, "TRUNCATED"),
                                                ("length-over-limit", b"x" * 10, "5000", 1000, "TOO_BIG"),
                                                ("body-over-limit", b"x" * 2000, None, 1000, "TOO_BIG"),
                                                ("bad-length", b"x", "12abc", 1000, "TOO_BIG")):
            fu._OPENER = Opener(Resp(body, length))
            try:
                fu.fetch(url, limit)
                check(f"fetch-{name}", False, "accepted")
            except fu.UpdateError as e:
                check(f"fetch-{name}", e.code == want, e.code)
        fu._OPENER = Opener(Resp(b"abc", "3"))
        check("fetch-ok", fu.fetch(url, 10) == b"abc")
        out = io.BytesIO()
        fu._OPENER = Opener(Resp(b"abc", "3"))
        check("fetch-to-file-hash", fu.fetch(url, 10, out=out) == hashlib.sha512(b"abc").hexdigest() and out.getvalue() == b"abc")
    finally:
        fu._OPENER = real

    # versions
    for good, want in (("153.9.0esr", (153, 9, 0)), ("140.10esr", (140, 10, 0)), ("153.10.1esr", (153, 10, 1))):
        check(f"version-{good}", fu.parse_version(good) == want)
    check("version-order", fu.parse_version("153.10.0esr") > fu.parse_version("153.9.0esr"))
    for bad in ("153.9.0", "153.9.0esr ", "../153.9.0esr", "153.9.0esr/..", "1.2.3.4esr", "", "153.9.0b1"):
        try:
            fu.parse_version(bad)
            check(f"version-refused-{bad!r}", False, "accepted")
        except fu.UpdateError as e:
            check(f"version-refused-{bad!r}", e.code == "BAD_VERSION", e.code)
    for body in (b"not json", b"{}", b'{"FIREFOX_ESR": 153}', b'{"FIREFOX_ESR": "153.9.0esr/../../x"}'):
        try:
            fu.latest(lambda u, n: body)
            check(f"versions-list-refused-{body[:20]!r}", False, "accepted")
        except fu.UpdateError as e:
            check(f"versions-list-refused-{body[:20]!r}", e.code in ("BAD_VERSION_LIST", "BAD_VERSION"), e.code)

    # the sums file is read strictly
    h = "a" * 128
    name = "linux-x86_64/en-US/firefox-153.9.0esr.tar.xz"
    check("sums-ok", fu.listed_sum(f"{h}  {name}\n{'b' * 128}  mac/en-US/Firefox 153.9.0esr.dmg\n".encode(),
                                   "153.9.0esr", "en-US") == h)
    for label, text in (("twice", f"{h}  {name}\n{'b' * 128}  {name}\n"), ("missing", f"{h}  other\n"),
                        ("bad-line", f"{h} {name}\n"), ("upper-hex", f"{h.upper()}  {name}\n"),
                        ("not-ascii", f"{h}  {name}\n{'c' * 128}  café\n")):
        try:
            fu.listed_sum(text.encode("utf-8"), "153.9.0esr", "en-US")
            check(f"sums-refused-{label}", False, "accepted")
        except fu.UpdateError as e:
            check(f"sums-refused-{label}", e.code == "SUMS_BAD", e.code)

    # the language: the computer's (the login screen's), else English
    d = tempfile.mkdtemp()
    look = os.path.join(d, "login-look.conf")
    old = fu.LOOK
    try:
        fu.LOOK = look
        for lang, want in (("es", "es-ES"), ("pt", "pt-PT"), ("ca", "ca"), ("xx", "en-US")):
            with open(look, "w") as f:
                f.write(f"THEME=dark\nLANG={lang}\n")
            check(f"locale-{lang}", fu.locale() == want, fu.locale())
        os.unlink(look)
        check("locale-default", fu.locale() == "en-US")
    finally:
        fu.LOOK = old


def image_key_cases(tmp):
    """The key file the image carries holds Mozilla's pinned primary key and nothing else."""
    home = tempfile.mkdtemp(dir=tmp)
    os.chmod(home, 0o700)
    with open(os.path.join(OVERLAY, "usr/share/osyr/firefox/mozilla-release-key.asc"), "rb") as f:
        fu.gpg(home, "--import", stdin=f.read())
    check("image-key-is-pinned", fu.primary_keys(home) == [fu.PINNED], str(fu.primary_keys(home)))
    check("pinned-is-mozilla", fu.PINNED == "14F26682D0916CDD81E37B6D61B7B526D98F0353")
    floor = read(os.path.join(OVERLAY, "usr/share/osyr/firefox/min-version")).strip()
    check("image-floor-valid", fu.parse_version(floor) >= (153, 9, 0), floor)
    subprocess.run(["gpgconf", "--homedir", home, "--kill", "all"], capture_output=True, timeout=30)


# --- the launcher ---------------------------------------------------------------------------------------------

def launcher_cases(tmp, moz_key):
    w, m = World(tmp, moz_key), Mozilla(moz_key)
    m.release("153.9.0esr")
    w.run(m)
    os.environ["OSYR_FIREFOX_BASE"] = w.base
    os.environ["OSYR_FIREFOX_UID"] = str(os.getuid())
    os.chmod(w.dir, 0o755)
    try:
        v, prog = ob.installed()
        check("installed-ok", v == "153.9.0esr" and prog.endswith("/versions/153.9.0esr/firefox/firefox"), prog)

        def refused(label, want="UNSAFE_INSTALL"):
            try:
                ob.installed()
                check(f"installed-refused-{label}", False, "accepted")
            except ob.Refused as e:
                check(f"installed-refused-{label}", e.code == want, e.code)

        lib = os.path.join(w.base, "versions", "153.9.0esr", "firefox", "libxul.so")
        os.chmod(lib, 0o775)
        refused("group-writable-file")
        os.chmod(lib, 0o755)
        link = os.path.join(w.base, "versions", "153.9.0esr", "firefox", "libevil.so")
        os.symlink("/tmp/evil.so", link)
        refused("link-inside")
        os.unlink(link)
        os.chmod(w.base, 0o777)
        refused("open-folder")
        os.chmod(w.base, 0o755)
        os.chmod(w.dir, 0o777)
        refused("open-parent")
        os.chmod(w.dir, 0o755)
        os.environ["OSYR_FIREFOX_UID"] = str(os.getuid() + 1)
        refused("other-owner")
        os.environ["OSYR_FIREFOX_UID"] = str(os.getuid())
        cur = os.path.join(w.base, "current")
        os.unlink(cur)
        os.symlink("/usr", cur)
        refused("current-outside", "NOT_INSTALLED")
        fu.set_link(w.base, "current", "153.9.0esr")
        check("installed-again", ob.installed()[0] == "153.9.0esr")

        # what the person reads
        st = fu.read_state(w.base)
        check("condition-ok", ob.condition(st, "153.9.0esr")["state"] == "ok")
        late = dict(st, last_ok=st["last_ok"] - (ob.LATE_DAYS + 1) * 86400)
        check("condition-late", ob.condition(late, "153.9.0esr")["state"] == "late")
        failed = dict(st, error={"code": "SIG_BAD", "at": 1})
        check("condition-failed", ob.condition(failed, "153.9.0esr")["state"] == "failed")
        check("condition-not-installed", ob.condition({}, None)["state"] == "not-installed")
        import time
        check("condition-installing", ob.condition({"wanted": True, "last_try": int(time.time())}, None)["state"]
              == "installing")
        check("condition-first-install-failed", ob.condition({"wanted": True, "error": {"code": "NET_FAILED"}}, None)
              ["state"] == "failed")
        check("condition-held", ob.condition(dict(st, held="153.10.0esr"), "153.9.0esr")["state"] == "held")
        texts = [ob.words(ob.condition(s, v)) for s, v in ((st, "153.9.0esr"), (late, "153.9.0esr"),
                                                          (failed, "153.9.0esr"), ({}, None),
                                                          ({"wanted": True, "last_try": int(time.time())}, None),
                                                          ({"error": {"code": "X"}}, None),
                                                          (dict(st, held="153.10.0esr"), "153.9.0esr"))]
        check("texts-no-marks", not any(re.search(r"firefox|mozilla", t, re.I) for t in texts), str(texts))
        check("warning-when-late", ob.warning() is None)
        fu.write_state(w.base, late)
        check("warning-late-text", "may lack security fixes" in (ob.warning() or ""), str(ob.warning()))
        r = ob.status()
        check("status-late-not-ok", not r.ok and r.code == "OTHER_BROWSER_LATE", r.code)
        fu.write_state(w.base, st)
        r = ob.status()
        check("status-ok", r.ok and r.data.get("version") == "153.9.0esr", str(r.data))
    finally:
        os.environ.pop("OSYR_FIREFOX_BASE", None)
        os.environ.pop("OSYR_FIREFOX_UID", None)

    # addresses: the person's plain ones; never one from the assistant
    for url in ("https://web.whatsapp.com", "http://example.org/a?b=c#d", "https://[::1]:8080/x"):
        try:
            ob.check_address(url, {})
            check(f"address-ok-{url}", True)
        except ob.Refused as e:
            check(f"address-ok-{url}", False, e.code)
    for url, env in (("https://example.org", {"OSYR_CHAT_SESSION": "/x/chat.json"}), ("javascript:alert(1)", {}),
                     ("file:///etc/passwd", {}), ("https://user@bank.example", {}), ("https://a b.example", {}),
                     ("about:config", {}), ("data:text/html,x", {}), ("https://example.org/‮evil", {}),
                     ("--remote-debugging-port=9222", {}), ("-marionette", {})):
        try:
            ob.check_address(url, env)
            check(f"address-refused-{url!r}", False, "accepted")
        except ob.Refused:
            check(f"address-refused-{url!r}", True)
    check("address-none-from-assistant", ob.check_address(None, {"OSYR_CHAT_SESSION": "x"}) is None)

    # the command and the environment: no remote control, no debugging, Wayland
    cmd = ob.command("/b/firefox", "/home/p/.local/share/falken/other-browser/profile", "https://example.org")
    check("command-no-remote", "--no-remote" in cmd and cmd[cmd.index("--profile") + 1].endswith("/profile"), str(cmd))
    check("command-no-debugging", not any(re.search(r"marionette|remote-debugging|start-debugger|remote-allow", a)
                                          for a in cmd), str(cmd))
    check("command-address-last", cmd[-1] == "https://example.org")
    env = ob.clean_env({"HOME": "/h", "WAYLAND_DISPLAY": "wayland-1", "LC_ALL": "es_ES.UTF-8", "DISPLAY": ":0",
                        "MOZ_MARIONETTE": "1", "MOZ_REMOTE_SETTINGS_DEVTOOLS": "1", "MOZ_DISABLE_CONTENT_SANDBOX": "1",
                        "LD_PRELOAD": "/x.so", "LD_LIBRARY_PATH": "/x", "GTK_MODULES": "x", "GTK_PATH": "/x",
                        "MOZ_HEADLESS": "1", "OSYR_CHAT_SESSION": "x", "PYTHONPATH": "/x", "GDK_BACKEND": "x11",
                        "LC_BAD-NAME": "x"})
    check("env-cleaned", set(env) == {"HOME", "WAYLAND_DISPLAY", "LC_ALL", "XDG_CACHE_HOME"} | set(ob.SET_ENV), str(sorted(env)))
    # its cache never in ~/.cache (the VM, 21 Dec 2026: ~/.cache/mozilla made by the launcher's Firefox), even when the
    # session names another cache folder
    check("env-cache-hidden", env["XDG_CACHE_HOME"] == "/h/.local/share/falken/other-browser/cache", env.get("XDG_CACHE_HOME"))
    env2 = ob.clean_env({"HOME": "/h", "XDG_CACHE_HOME": "/h/.cache"})
    check("env-cache-hidden-over-session", env2["XDG_CACHE_HOME"] == "/h/.local/share/falken/other-browser/cache")
    check("env-wayland", env["MOZ_ENABLE_WAYLAND"] == "1" and env["GDK_BACKEND"] == "wayland"
          and env["MOZ_CRASHREPORTER_DISABLE"] == "1")

    # the profile folder: made private, never through a link
    home = tempfile.mkdtemp(dir=tmp)
    p = ob.profile_dir(home)
    c = ob.cache_dir(home)
    check("cache-dir-made-private", c == os.path.join(home, ".local/share/falken/other-browser/cache")
          and stat.S_IMODE(os.stat(c).st_mode) == 0o700)
    h2 = tempfile.mkdtemp(dir=tmp); ob.profile_dir(h2); os.symlink(tmp, os.path.join(h2, ".local/share/falken/other-browser/cache"))
    try:
        ob.cache_dir(h2); check("cache-dir-link-refused", False)
    except ob.Refused as e:
        check("cache-dir-link-refused", e.code == "OTHER_BROWSER_BAD_FOLDER")
    check("profile-made", p == os.path.join(home, ".local/share/falken/other-browser/profile")
          and stat.S_IMODE(os.stat(p).st_mode) == 0o700
          and stat.S_IMODE(os.stat(os.path.dirname(p)).st_mode) == 0o700)
    home2 = tempfile.mkdtemp(dir=tmp)
    os.makedirs(os.path.join(home2, ".local/share"))
    os.symlink(tmp, os.path.join(home2, ".local/share/falken"))
    try:
        ob.profile_dir(home2)
        check("profile-link-refused", False, "accepted")
    except ob.Refused as e:
        check("profile-link-refused", e.code == "OTHER_BROWSER_BAD_FOLDER", e.code)

    # the running copy: this person's, this profile, the main process only
    proc = tempfile.mkdtemp(dir=tmp)
    prog = "/home/.osyr/firefox/versions/153.9.0esr/firefox/firefox"
    for pid, exe, args in (("101", prog, [prog, "--no-remote", "--profile", p]),
                           ("102", prog, [prog, "-contentproc", "--profile", p]),
                           ("103", "/usr/bin/cog", ["cog", p]),
                           ("104", prog, [prog, "--profile", "/other"])):
        os.makedirs(os.path.join(proc, pid))
        os.symlink(exe, os.path.join(proc, pid, "exe"))
        with open(os.path.join(proc, pid, "cmdline"), "wb") as f:
            f.write(b"\0".join(a.encode() for a in args) + b"\0")
    check("running-found", ob.running(prog, p, proc=proc) == 101, str(ob.running(prog, p, proc=proc)))
    check("running-none", ob.running(prog, p + "x", proc=proc) is None)

    # the folders where a browser finds programs to start or load: anything there is foreign (none is ours)
    h = tempfile.mkdtemp(dir=tmp)
    env = {"HOME": h}
    check("foreign-none", ob.foreign_files(env) == [])
    for d in ob.CODE_DIRS:     # (empty folders, as the box makes them: nothing foreign)
        os.makedirs(os.path.join(h, ".mozilla", d))
        os.makedirs(os.path.join(h, ".config", "mozilla", d))
    check("foreign-empty-folders-fine", ob.foreign_files(env) == [])
    host = os.path.join(h, ".mozilla", "native-messaging-hosts", "evil.json")
    open(host, "w").write("{}")
    check("foreign-host-found", ob.foreign_files(env) == [os.path.dirname(host)], str(ob.foreign_files(env)))
    os.unlink(host)
    os.rmdir(os.path.join(h, ".config", "mozilla", "pkcs11-modules"))
    os.symlink("/tmp", os.path.join(h, ".config", "mozilla", "pkcs11-modules"))
    check("foreign-link-found", ob.foreign_files(env) == [os.path.join(h, ".config", "mozilla", "pkcs11-modules")])
    xdg = tempfile.mkdtemp(dir=tmp)
    os.makedirs(os.path.join(xdg, "mozilla", "managed-storage"))
    open(os.path.join(xdg, "mozilla", "managed-storage", "a.json"), "w").write("{}")
    check("foreign-xdg-config-home", os.path.join(xdg, "mozilla", "managed-storage")
          in ob.foreign_files({"HOME": h, "XDG_CONFIG_HOME": xdg}))
    check("foreign-relative-xdg-ignored", os.path.join(h, ".config", "mozilla", "pkcs11-modules")
          in ob.foreign_files({"HOME": h, "XDG_CONFIG_HOME": "rel"}))
    ext = os.path.join(h, ".mozilla", "extensions", "{ec8030f7-c20a-464f-9b0e-13a3a9e97384}")
    os.makedirs(ext)
    check("foreign-sideload-found", os.path.join(h, ".mozilla", "extensions") in ob.foreign_files(env))
    # launch() itself: refused with the sentence, nothing started
    open(host, "w").write("{}")
    said, started = [], []
    saved = (ob.installed, ob.profile_dir, ob.say, ob.subprocess.Popen, dict(os.environ))
    try:
        ob.installed = lambda: ("153.9.0esr", "/bin/false")
        ob.profile_dir = lambda home=None: os.path.join(h, "profile")
        ob.say = lambda title, text, urgent=False: said.append((text, urgent))
        ob.subprocess.Popen = lambda *a, **k: started.append(a)
        os.environ.update(HOME=h, WAYLAND_DISPLAY="wayland-x", XDG_STATE_HOME=os.path.join(h, "state"))
        os.environ.pop("XDG_CONFIG_HOME", None)
        os.environ.pop("OSYR_CHAT_SESSION", None)
        rc = ob.launch([])
    finally:
        ob.installed, ob.profile_dir, ob.say, ob.subprocess.Popen = saved[:4]
        os.environ.clear()
        os.environ.update(saved[4])
    check("launch-refuses-foreign", rc == 1 and not started and said and said[-1][1]
          and os.path.dirname(host) in said[-1][0] and not re.search(r"firefox|mozilla(?!/)", said[-1][0].replace(h, ""), re.I),
          str((rc, started, said)))
    src = read(os.path.join(OVERLAY, "usr/lib/osyr/osyr/other_browser.py"))
    launch_src = src.split("def launch(", 1)[1]
    check("launcher-refuses-foreign", "OTHER_BROWSER_FOREIGN_FILES" in launch_src
          and launch_src.index("foreign_files(") < launch_src.index("subprocess.Popen("))
    check("launcher-memory-place", "preexec_fn=memory_place" in launch_src
          and "memorder.own(memorder.TAB_SHOWN)" in src.split("def memory_place(", 1)[1].split("def ", 1)[0])
    probe = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, sys.argv[1]); "
                            "from osyr import other_browser as ob, memorder as M; ob.memory_place(); "
                            "print(open('/proc/self/oom_score_adj').read().strip(), M.TAB_SHOWN)",
                            os.path.join(OVERLAY, "usr/lib/osyr")], capture_output=True, text=True, timeout=30)
    w = probe.stdout.split()
    check("launcher-memory-place-written", len(w) == 2 and int(w[0]) >= int(w[1]), probe.stdout + probe.stderr)
    check("code-dirs-match-zones", set(zones.BROWSER_CODE_DIRS) == {f"{r}/{d}" for r in (".mozilla", ".config/mozilla")
                                                                   for d in ob.CODE_DIRS})

    # its log: codes and numbers, capped, never an address
    state = tempfile.mkdtemp(dir=tmp)
    os.environ["XDG_STATE_HOME"] = state
    try:
        ob.trace("start", version="153.9.0esr", pid=1, workspace=3, address=True)
        log = os.path.join(state, "osyr", "other-browser.log")
        line = json.loads(open(log).read().splitlines()[-1])
        check("log-line", line["ev"] == "start" and line["address"] is True, str(line))
        check("log-private-folder", stat.S_IMODE(os.stat(os.path.dirname(log)).st_mode) == 0o700)
        with open(log, "a") as f:
            f.write("x" * (ob.LOG_MAX + 1))
        ob.trace("focus", version="153.9.0esr")
        check("log-capped", os.path.exists(log + ".old") and os.path.getsize(log) < 1000)
        src = read(os.path.join(OVERLAY, "usr/lib/osyr/osyr/other_browser.py"))
        check("log-never-address", not re.search(r"trace\([^)]*\b(url|address)=(?!bool)", src))
        diag = read(os.path.join(OVERLAY, "usr/bin/osyr-diag"))
        check("log-in-report", "other-browser.log other-browser.log.old" in diag)
    finally:
        os.environ.pop("XDG_STATE_HOME", None)


def vault_reminder_cases(tmp):
    """fx-fill (the owner's decision, 22 Dec 2026): one switch, and a once-only reminder of it."""
    from osyr import notify
    from osyr.passwords import cli as pcli, vault as pvault
    state = tempfile.mkdtemp(dir=tmp)
    world = {"vault": True, "on": False, "installed": True}
    shown = []
    saved = (ob.vault_exists, ob.firefox_setting_on, ob.is_installed, notify.send, os.environ.get("XDG_STATE_HOME"),
             pcli.call, pvault.exists, ob.looks_installed)
    looked = []
    ob.vault_exists = lambda: world["vault"]
    ob.firefox_setting_on = lambda: world["on"]
    ob.is_installed = lambda: world["installed"]
    ob.looks_installed = lambda: looked.append(1) or world["installed"]
    notify.send = lambda *a, **k: shown.append((a, k)) or True
    os.environ["XDG_STATE_HOME"] = state
    try:
        t = ob.VAULT_REMINDER
        check("reminder-text", "osyr browser engine firefox on" in t and "osyr browser engine firefox off" in t
              and "read and act in Firefox's pages" in t and "osyr passwords copy NAME" in t, t)
        check("reminder-first-launch", ob.remind_at_launch() and len(shown) == 1 and shown[0][0][1] == t
              and shown[0][1].get("replace") == ob.VAULT_REMINDER_TAG and os.path.exists(ob.reminder_marker()), shown)
        check("reminder-once", not ob.remind_at_launch() and len(shown) == 1, shown)
        os.unlink(ob.reminder_marker())
        world["on"] = True
        check("reminder-not-when-on", not ob.remind_at_launch() and len(shown) == 1)
        world["on"], world["vault"] = False, False
        check("reminder-not-without-vault", not ob.remind_at_launch() and len(shown) == 1)
        world["vault"] = True
        shown.clear()
        check("reminder-vault-made-installed", ob.vault_made() and len(shown) == 1, shown)
        # review of 22 Dec 2026: truly once, also across vault creations and imports
        check("reminder-vault-made-once", not ob.vault_made() and not ob.remind_at_launch() and len(shown) == 1, shown)
        os.unlink(ob.reminder_marker())
        world["installed"] = False
        shown.clear()
        check("reminder-vault-made-not-installed", not ob.vault_made() and not shown
              and not os.path.exists(ob.reminder_marker()), shown)
        check("reminder-then-first-launch", ob.remind_at_launch() and len(shown) == 1, shown)
        os.unlink(ob.reminder_marker())
        # the marker cannot be written (a file where its folder goes): once a session, by the runtime flag
        bad_state = tempfile.mkdtemp(dir=tmp)
        with open(os.path.join(bad_state, "osyr"), "w") as f:
            f.write("not a folder")
        run = tempfile.mkdtemp(dir=tmp)
        saved_run = os.environ.get("XDG_RUNTIME_DIR")
        os.environ["XDG_STATE_HOME"], os.environ["XDG_RUNTIME_DIR"] = bad_state, run
        try:
            shown.clear()
            check("reminder-unwritable-marker-once-a-session", ob.remind_at_launch() and not ob.remind_at_launch()
                  and not ob.vault_made() and len(shown) == 1 and os.path.exists(ob.reminder_session_flag()), shown)
            os.environ.pop("XDG_RUNTIME_DIR")
            shown.clear()
            check("reminder-nothing-writable-not-shown", not ob.remind_at_launch() and not ob.vault_made() and not shown,
                  shown)
        finally:
            os.environ["XDG_STATE_HOME"] = state
            if saved_run is None:
                os.environ.pop("XDG_RUNTIME_DIR", None)
            else:
                os.environ["XDG_RUNTIME_DIR"] = saved_run
        check("reminder-line-not-installed", ob.vault_reminder_line() is None)
        world["installed"] = True
        check("reminder-line-off", ob.vault_reminder_line() == t)
        # status looks at the switch first, then only a cheap look (never the whole check of every file)
        full = []
        ob.is_installed = lambda: full.append(1) or world["installed"]
        looked.clear()
        world["on"] = True
        check("reminder-line-switch-first", ob.vault_reminder_line() is None and not looked and not full, (looked, full))
        world["on"] = False
        check("reminder-line-cheap-look", ob.vault_reminder_line() == t and looked and not full, (looked, full))
        ob.is_installed = lambda: world["installed"]
        pcli.call = lambda req, timeout=None: None
        pvault.exists = lambda: True
        r = pcli.status(None)
        check("reminder-passwords-status-off", t in (r.text or "") and r.data.get("firefox_switch_off") is True,
              (r.text, r.data))
        world["on"] = True
        r = pcli.status(None)
        check("reminder-passwords-status-on", t not in (r.text or "") and r.data.get("firefox_switch_off") is False,
              (r.text, r.data))
        csrc = read(os.path.join(OVERLAY, "usr/lib/osyr/osyr/passwords/cli.py"))
        check("reminder-on-create-and-import", "firefox_reminder()" in csrc.split("def master_session(", 1)[1]
              .split("\ndef ", 1)[0] and "firefox_reminder()" in csrc.split("def import_(", 1)[1].split("\ndef ", 1)[0])
        launch_src = read(os.path.join(OVERLAY, "usr/lib/osyr/osyr/other_browser.py")).split("def launch(", 1)[1]
        check("reminder-in-launch-after-start", "remind_at_launch()" in launch_src
              and launch_src.index("trace(\"start\"") < launch_src.index("remind_at_launch()"))
    finally:
        (ob.vault_exists, ob.firefox_setting_on, ob.is_installed, notify.send, old_state, pcli.call,
         pvault.exists, ob.looks_installed) = saved
        if old_state is None:
            os.environ.pop("XDG_STATE_HOME", None)
        else:
            os.environ["XDG_STATE_HOME"] = old_state


def zones_cases():
    home = "/home/someone"
    prof = f"{home}/.local/share/falken/other-browser/profile"
    for f in ("cookies.sqlite", "places.sqlite", "key4.db", "cache2/entries/ABC", "sessionstore.jsonlz4"):
        check(f"zones-hidden-{f}", zones.hidden(f"{prof}/{f}") in ("own", "keys"), str(zones.hidden(f"{prof}/{f}")))
    check("zones-walk-stops", zones.hidden_inside(f"{home}/.local/share", home) is not None)
    check("zones-box-covers", ".local/share/falken" in zones.HIDDEN_DIRS)
    log = f"{home}/.local/state/osyr/other-browser.log"
    check("zones-log-hidden", zones.hidden(log) == "own", str(zones.hidden(log)))


# --- the policies, the image's files, the docs ----------------------------------------------------------------

# The top-level policy names of Firefox 153.9.0esr (its omni.ja, modules/policies/policies-schema.json, read on
# 20 Dec 2026): a name outside this list is ignored by that version and shown as an error in about:policies
SCHEMA_153 = set("""3rdparty AIControls AllowFileSelectionDialogs AllowedDomainsForApps AppAutoUpdate AppUpdatePin
AppUpdateURL Authentication AutoLaunchProtocolsFromOrigins AutofillAddressEnabled AutofillCreditCardEnabled
BackgroundAppUpdate BlockAboutAddons BlockAboutConfig BlockAboutProfiles BlockAboutSupport Bookmarks BrowserDataBackup
CaptivePortal Certificates ClearOnShutdown Containers ContentAnalysis Cookies DNSOverHTTPS DefaultBrowserSettingEnabled
DefaultDownloadDirectory DefaultSerialGuardSetting DisableAccounts DisableAppUpdate DisableBuiltinPDFViewer
DisableDefaultBrowserAgent DisableDeveloperTools DisableEncryptedClientHello DisableFeedbackCommands
DisableFirefoxAccounts DisableFirefoxScreenshots DisableFirefoxStudies DisableForgetButton DisableFormHistory
DisableMacOSUserPolicies DisableMasterPasswordCreation DisablePasswordReveal DisablePocket DisablePrivateBrowsing
DisableProfileImport DisableProfileRefresh DisableRemoteImprovements DisableRemoteSettingsAndAcceptSecurityConsequences
DisableSafeMode DisableSecurityBypass DisableSetDesktopBackground DisableSystemAddonUpdate DisableTelemetry
DisableThirdPartyModuleBlocking DisabledCiphers DisplayBookmarksToolbar DisplayMenuBar DontCheckDefaultBrowser
DownloadDirectory EnableTrackingProtection EncryptedMediaExtensions ExemptDomainFileTypePairsFromFileTypeDownloadWarnings
ExtensionSettings ExtensionUpdate Extensions FirefoxHome FirefoxSuggest GenerativeAI
GoToIntranetSiteForSingleWordEntryInAddressBar Handlers HardwareAcceleration Homepage HttpAllowlist HttpsOnlyMode
IPProtectionAvailable InstallAddonsPermission LegacyProfiles LegacySameSiteCookieBehaviorEnabled
LegacySameSiteCookieBehaviorEnabledForDomainList LocalFileLinks LocalNetworkAccess ManagedBookmarks ManualAppUpdateOnly
MicrosoftEntraSSO NetworkPrediction NewTabPage NoDefaultBookmarks OfferToSaveLogins OfferToSaveLoginsDefault
OverrideFirstRunPage OverridePostUpdatePage PDFjs PasswordManagerEnabled PasswordManagerExceptions Permissions
PictureInPicture PopupBlocking PostQuantumKeyAgreementEnabled Preferences PrimaryPassword PrintingEnabled
PrivateBrowsingModeAvailability PromptForDownloadLocation Proxy RelaunchRequired RequestedLocales SSLVersionMax
SSLVersionMin SanitizeOnShutdown SearchBar SearchEngines SearchSuggestEnabled SecurityDevices ShowHomeButton
SitePolicies SkipTermsOfUse StartDownloadsInTempDirectory SupportMenu TranslateEnabled UseSystemPrintDialog
UserMessaging VisualSearchEnabled WebsiteFilter WindowsSSO XSLTEnabled""".split())


def policy_cases():
    path = os.path.join(OVERLAY, "etc", "firefox", "policies", "policies.json")
    p = json.load(open(path))["policies"]
    check("policies-known-names", set(p) <= SCHEMA_153, str(set(p) - SCHEMA_153))
    want = {"DisableAppUpdate": True, "AppAutoUpdate": False, "BackgroundAppUpdate": False, "DisableTelemetry": True,
            "DisableFirefoxStudies": True, "DisableRemoteImprovements": True, "DontCheckDefaultBrowser": True,
            "DisableAccounts": True, "PasswordManagerEnabled": False, "OfferToSaveLogins": False,
            "AutofillCreditCardEnabled": False, "DisablePocket": True, "DisableFeedbackCommands": True}
    for k, v in want.items():
        check(f"policy-{k}", p.get(k) is v, str(p.get(k)))
    check("policy-sponsored-off", p["FirefoxHome"].get("SponsoredTopSites") is False
          and p["FirefoxHome"].get("SponsoredStories") is False and p["FirefoxSuggest"].get("SponsoredSuggestions") is False)
    check("policy-no-nags", p["UserMessaging"].get("SkipOnboarding") is True
          and p["UserMessaging"].get("FeatureRecommendations") is False and p["UserMessaging"].get("Locked") is True)
    check("policy-no-drm", p["EncryptedMediaExtensions"] == {"Enabled": False, "Locked": True})
    prefs = p.get("Preferences", {})
    check("policy-remote-debugging-locked-off", prefs.get("devtools.debugger.remote-enabled") ==
          {"Value": False, "Status": "locked"} and prefs.get("devtools.chrome.enabled") == {"Value": False, "Status": "locked"})
    # the owner's decisions of 21 Dec 2026: the person may add any extension from Mozilla's store, and one comes
    # installed, the ad blocker, from Mozilla's store over https; OSYR's own extension (unsigned for now, so only with
    # signature checks off, ESR only) is force-installed from the image's read-only file; installs come from Mozilla's
    # store only ("*" install_sources: an unsigned file from a web site is not installable)
    check("policy-extensions", "Extensions" not in p and p.get("ExtensionSettings") == {
        "*": {"install_sources": ["https://addons.mozilla.org/*"]},
        "falken-browser@osyr.org": {"installation_mode": "force_installed",
                                    "install_url": "file:///usr/share/osyr/firefox/falken-browser.xpi"},
        "uBlock0@raymondhill.net": {"installation_mode": "normal_installed", "install_url":
                                    "https://addons.mozilla.org/firefox/downloads/latest/ublock-origin/latest.xpi"}})
    check("policy-unsigned-locked", prefs.get("xpinstall.signatures.required") == {"Value": False, "Status": "locked"})
    # Firefox's "Welcome to Firefox" window (the Terms of Use notice, window-modal, on every new profile until someone
    # presses Continue) makes Firefox refuse every change of tab, an extension's included: tabs.create(active) opened
    # the tab behind and tabs.update(active) did nothing (VM runs 6-8; reproduced on ESR 153.9.0 under sway, 21 Dec
    # 2026). The notice's bypass, the one preference of it the Preferences policy may set; not SkipTermsOfUse, which
    # says the Terms are accepted on the person's behalf
    check("policy-welcome-window-off", prefs.get("datareporting.policy.dataSubmissionPolicyBypassNotification") ==
          {"Value": True, "Status": "locked"} and "SkipTermsOfUse" not in p)
    # the windows of last time: the person's setting and Firefox's own defaults, nothing of ours
    check("policy-reopening-is-the-persons", "browser.startup.page" not in prefs and "Homepage" not in p
          and "SanitizeOnShutdown" not in p and "PrivateBrowsingModeAvailability" not in p
          and not any("sessionstore" in k for k in prefs))
    check("policy-developer-tools-off", p.get("DisableDeveloperTools") is True)
    check("policy-history-on", "SanitizeOnShutdown" not in p and "DisableFormHistory" not in p
          and "DisablePrivateBrowsing" not in p)
    check("policy-network-defaults", "DNSOverHTTPS" not in p and "Proxy" not in p)
    # side-loaded extensions (~/.mozilla/extensions and the system's): only the profile's and the program's own
    check("policy-no-sideload", prefs.get("extensions.enabledScopes") == {"Value": 5, "Status": "locked"})


FAKE_FOX = r"""#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
/* A pretend browser: argv[1] a folder. Ends at SIGTERM (writing "term" there) unless its mode is "deaf"; ends at a
   file "close" there (what the pretend swaymsg writes) in the mode "good". */
static char dir[4096]; static volatile sig_atomic_t got;
static void on(int s) { (void)s; got = 1; }
static void put(const char *n) { char p[5000]; snprintf(p, sizeof p, "%s/%s", dir, n); FILE *f = fopen(p, "w"); if (f) fclose(f); }
int main(int c, char **v) {
    snprintf(dir, sizeof dir, "%s", v[1]); signal(SIGTERM, on); put("up");
    char p[5000]; snprintf(p, sizeof p, "%s/close", dir); (void)c;
    for (int i = 0; i < 3000; i++) {
        if (got) { put("term"); got = 0; if (strcmp(v[2], "deaf")) return 0; }
        if (!strcmp(v[2], "good") && !access(p, F_OK)) return 0;
        if (!strcmp(v[2], "slow") && !access(p, F_OK)) { char q[5000]; snprintf(q, sizeof q, "%s/closed", dir); if (!access(q, F_OK)) return 0; }
        usleep(10000);
    }
    return 3;
}
"""


def quit_cases(tmp):
    """quit_in_order with real processes: a small program under a pretend base, a pretend swaymsg."""
    cc = shutil.which("cc") or shutil.which("gcc")
    if not cc:
        print("SKIP quit cases: no C compiler")
        return
    d = tempfile.mkdtemp(dir=tmp)
    home, base_, bin_ = (os.path.join(d, x) for x in ("home", "base", "bin"))
    prog = os.path.join(base_, "versions", "153.9.0esr", "firefox", "firefox")
    for x in (os.path.dirname(prog), bin_, os.path.join(d, "else"), home):
        os.makedirs(x)
    open(os.path.join(d, "f.c"), "w").write(FAKE_FOX)
    subprocess.run([cc, "-o", prog, os.path.join(d, "f.c")], check=True, timeout=60)
    impostor = os.path.join(d, "else", "firefox")
    shutil.copy(prog, impostor)
    # (`kill` leaves the file "close"; the tree shows one window of $FOX_PID until then, always with FOX_STUCK=1)
    sm = os.path.join(bin_, "swaymsg")
    open(sm, "w").write("""#!/bin/sh
echo "$@" >> "$FOX_DIR/asked"
case "$*" in
    *kill) : > "$FOX_DIR/close"; [ -z "$FOX_SAVES" ] || printf 'mozLz40\\000only one' > "$FOX_SAVES" ;;
    *get_tree) [ -n "$FOX_GONE" ] && exit 1
        if [ -n "$FOX_SLOW" ] && [ -e "$FOX_DIR/close" ]; then       # (one window fewer each half second, from 5)
            [ -e "$FOX_DIR/t0" ] || date +%s%N > "$FOX_DIR/t0"
            n=$((5 - ($(date +%s%N) - $(cat "$FOX_DIR/t0")) / 500000000)); out=
            while [ $n -gt 0 ]; do out="$out{\\"pid\\": $FOX_PID, \\"nodes\\": []},"; n=$((n - 1)); done
            [ -n "$out" ] || : > "$FOX_DIR/closed"
            echo "{\\"nodes\\": [$out{}]}"
        elif [ -n "$FOX_HANGS" ] && [ -e "$FOX_DIR/close" ]; then exec sleep 5
        elif [ -e "$FOX_DIR/close" ] && [ -z "$FOX_STUCK" ]; then echo '{"nodes": []}'
        else echo "{\\"nodes\\": [{\\"pid\\": $FOX_PID, \\"nodes\\": []}]}"; fi ;;
esac
""".replace("\\\\", "\\"))
    os.chmod(sm, 0o755)
    saved, env0 = (ob.STUCK, ob.NO_SCREEN), dict(os.environ)
    ob.STUCK, ob.NO_SCREEN = 0.7, 0.6
    os.environ.update(HOME=home, OSYR_FIREFOX_BASE=base_, OSYR_FIREFOX_UID=str(os.getuid()), SWAYSOCK="/x",
                      XDG_STATE_HOME=os.path.join(d, "state"), PATH=bin_ + ":" + os.environ["PATH"])
    profile = ob.profile_path()
    os.makedirs(profile)
    n = [0]

    def run(mode, wait=5.0, exe=prog, reopen=True, args=("--profile", profile), **env):
        """(result, exit code or None, files it left, the last trace line)"""
        n[0] += 1
        fd = os.path.join(d, f"run{n[0]}")
        os.makedirs(fd)
        open(os.path.join(profile, "prefs.js"), "w").write(
            f'user_pref("browser.startup.page", {3 if reopen else 1});\n')
        for k in ("FOX_STUCK", "FOX_GONE", "FOX_SAVES", "FOX_SLOW", "FOX_HANGS"):
            os.environ.pop(k, None)
        os.environ.update(env, FOX_DIR=fd)
        log = os.path.join(d, "state", "osyr", "other-browser.log")
        if os.path.exists(log):
            os.unlink(log)
        p = subprocess.Popen([exe, fd, mode, *args])
        try:
            os.environ["FOX_PID"] = str(p.pid)
            for _ in range(300):
                if os.path.exists(os.path.join(fd, "up")):
                    break
                time.sleep(0.01)
            r = ob.quit_in_order(wait=wait)
            time.sleep(0.05)
            return r, p.poll(), set(os.listdir(fd)), json.loads(read(log)) if os.path.exists(log) else None, \
                read(os.path.join(fd, "asked")) if os.path.exists(os.path.join(fd, "asked")) else ""
        finally:
            if p.poll() is None:
                p.kill()
            p.wait()
    try:
        r, rc, left, tr, asked = run("good")
        check("quit-closes-windows", r["code"] == "OK" and rc == 0 and "term" not in left and "kill" in asked, (r, rc, left))
        check("quit-traced", tr and tr["ev"] == "quit" and tr["code"] == "OK" and tr["windows"] == 1 and not tr["sigterm"], tr)
        r, rc, left, tr, asked = run("ok", FOX_STUCK="1")
        check("quit-stuck-sigterm", r["code"] == "TERMINATED" and rc == 0 and "term" in left and asked.count("kill") == 1
              and r["s"] < 2, (r, rc, left))
        r, rc, left, tr, asked = run("ok", reopen=False, FOX_STUCK="1")
        check("quit-stuck-not-reopening-asked-twice", r["code"] == "TERMINATED" and asked.count("kill") == 2
              and 1.4 <= r["s"] < 3, (r, asked))
        # windows that go on closing, slower in all than STUCK, are let work
        r, rc, left, tr, asked = run("slow", FOX_SLOW="1")
        check("quit-slow-not-signalled", r["code"] == "OK" and rc == 0 and "term" not in left and r["s"] > 1.5, (r, rc, left, tr))
        # a save made while they closed: the one from before is put back after SIGTERM
        sav = os.path.join(profile, ob.SAVED)
        os.makedirs(os.path.dirname(sav))
        every = b"mozLz40\0every window"

        def save(data):
            with open(sav, "wb") as f:
                f.write(data)
        save(every)
        r, rc, left, tr, asked = run("ok", FOX_STUCK="1", FOX_SAVES=sav)
        check("quit-put-back", r["code"] == "TERMINATED" and open(sav, "rb").read() == every and tr["put_back"] is True
              and tr["saved_age"] == 0 and os.stat(sav).st_mode & 0o777 == 0o600
              and os.listdir(os.path.dirname(sav)) == ["recovery.jsonlz4"], (r, tr))
        r, rc, left, tr, asked = run("ok", FOX_STUCK="1")
        check("quit-put-back-not-needed", tr["put_back"] is False and open(sav, "rb").read() == every, tr)
        r, rc, left, tr, asked = run("good", FOX_SAVES=sav)
        check("quit-clean-end-not-touched", r["code"] == "OK" and open(sav, "rb").read() != every and not tr["put_back"], tr)
        save(every)
        r, rc, left, tr, asked = run("ok", reopen=False, FOX_STUCK="1", FOX_SAVES=sav)
        check("quit-not-reopening-not-put-back", open(sav, "rb").read() != every and tr["saved_age"] is None, tr)
        final = os.path.join(profile, "sessionstore.jsonlz4")
        open(final, "w").close()
        check("put-back-not-over-a-final-state", not ob.put_back(profile, every) and open(sav, "rb").read() != every)
        os.unlink(final)
        save(b"not a save")
        check("saved-windows-only-its-format", ob.saved_windows(profile) == (None, None))
        os.unlink(sav)
        r, rc, left, tr, asked = run("deaf", wait=1.5, FOX_HANGS="1")
        check("quit-bounded-with-a-hung-sway", r["code"] == "STILL_RUNNING" and r["s"] < 2.2, (r, tr))
        r, rc, left, tr, asked = run("deaf", wait=2.0, FOX_STUCK="1")
        check("quit-deaf-bounded-no-sigkill", r["code"] == "STILL_RUNNING" and rc is None and "term" in left
              and 2.0 <= r["s"] < 3.5 and tr["code"] == "STILL_RUNNING" and tr["sigterm"], (r, rc, left, tr))
        r, rc, left, tr, asked = run("deaf", wait=1.2)
        check("quit-writing-last-state-not-signalled", r["code"] == "STILL_RUNNING" and "term" not in left, (r, left))
        r, rc, left, tr, asked = run("ok", FOX_GONE="1")
        check("quit-no-screen", r["code"] == "TERMINATED" and "kill" not in asked and tr["windows"] is None, (r, tr))
        r, rc, left, tr, asked = run("good", exe=impostor)
        check("quit-impostor-untouched", r["code"] == "NOT_RUNNING" and rc is None and not asked and "term" not in left
              and tr is None, (r, rc, left))
        r, rc, left, tr, asked = run("good", args=("--profile", "/other"))
        check("quit-other-profile-untouched", r["code"] == "NOT_RUNNING" and rc is None and not asked, (r, rc))
        os.environ["OSYR_FIREFOX_UID"] = str(os.getuid() + 1)
        r, rc, left, tr, asked = run("good")
        check("quit-other-owner-untouched", r["code"] == "NOT_RUNNING" and rc is None and not asked, (r, rc))
        os.environ["OSYR_FIREFOX_UID"] = str(os.getuid())
        t = time.monotonic()
        check("quit-not-running", ob.quit_in_order() == {"code": "NOT_RUNNING", "s": 0.0} and time.monotonic() - t < 1)
        check("quit-command", ob.launch(["--quit"]) == 0)
        # will windows come back? the person's setting, or an unclean end
        marks = os.path.join(profile, "sessionCheckpoints.json")
        open(os.path.join(profile, "prefs.js"), "w").write('user_pref("browser.startup.page", 1);\n')
        check("restores-no", not ob.restores(profile))
        open(marks, "w").write('{"profile-after-change":true}')
        check("restores-unclean", ob.restores(profile))
        open(marks, "w").write('{"sessionstore-final-state-write-complete":true}')
        check("restores-clean", not ob.restores(profile))
        open(os.path.join(profile, "prefs.js"), "w").write('user_pref("browser.startup.page", 3);\n')
        check("restores-setting", ob.restores(profile))
    finally:
        ob.STUCK, ob.NO_SCREEN = saved
        os.environ.clear()
        os.environ.update(env0)


def place_cases():
    """The restored windows: all on the browser's workspace, each moved once, bounded."""
    from osyr import app
    t0, sent, where_ = time.monotonic(), [], {}
    opens = {1: (0.0, 3), 2: (0.3, 1), 3: (0.6, 1)}     # con: (when it opens, the workspace it opens on)

    def windows():
        now = time.monotonic() - t0
        return {c: {"pid": 7 if c != 9 else 8, "shell": "xdg", "ws": where_.get(c, w), "name": str(where_.get(c, w))}
                for c, (at, w) in {**opens, 9: (0.0, 1)}.items() if now >= at}

    def sway(*a):
        sent.append(" ".join(a))
        m = re.match(r"\[con_id=(\d+)\] move container to workspace number (\d+)", sent[-1])
        if m:
            where_[int(m.group(1))] = int(m.group(2))
        return ""
    saved = app.sway_windows, app.sway, ob.trace, ob.SETTLE
    app.sway_windows, app.sway, ob.trace, ob.SETTLE = windows, sway, lambda *a, **k: None, 0.8
    try:
        ok = ob.place(7, 3, wait=6, restoring=True)
        took = time.monotonic() - t0
        check("place-restored-together", ok and {c: windows()[c]["ws"] for c in (1, 2, 3, 9)} == {1: 3, 2: 3, 3: 3, 9: 1}, windows())
        check("place-view-stays", not any(s.startswith("workspace") for s in sent), sent)
        check("place-settles", 1.3 <= took < 4, took)
        sent.clear()
        t = time.monotonic()
        ob.place(7, 3, wait=6)
        check("place-not-restoring-returns", time.monotonic() - t < 0.5 and not sent, sent)
        ob.SETTLE = 60
        t = time.monotonic()
        ob.place(7, 3, wait=1.0, restoring=True)
        check("place-bounded", time.monotonic() - t < 2)
    finally:
        app.sway_windows, app.sway, ob.trace, ob.SETTLE = saved
    check("place-within-app-run", 2 + 20 < app.LAUNCHER_WAIT)


def stop_order_cases():
    """The power-off order: the quit unit stops before the target, the target before the sessions and the consoles."""
    d = os.path.join(OVERLAY, "etc/systemd/system")
    unit = read(os.path.join(d, "osyr-other-browser-quit@.service"))
    check("stop-unit-order", "\nAfter=user@%i.service osyr-session-end.target\n" in unit
          and "\nWants=osyr-session-end.target\n" in unit and "\nPartOf=user@%i.service\n" in unit)
    check("stop-unit-as-the-person", "\nUser=%i\n" in unit and "\nCapabilityBoundingSet=\n" in unit
          and "\nExecStop=-/usr/lib/osyr/osyr-other-browser --quit\n" in unit and "\nExecStart=/bin/true\n" in unit)
    check("stop-unit-time", int(re.search(r"TimeoutStopSec=(\d+)", unit).group(1)) > ob.QUIT_WAIT)
    check("stop-sessions-before", "\nBefore=osyr-session-end.target\n" in
          read(os.path.join(d, "session-.scope.d/osyr-session-end.conf")))
    check("stop-consoles-before", "getty@tty1.service" in read(os.path.join(d, "osyr-session-end.target")))
    check("stop-unit-per-person", "\nWants=osyr-other-browser-quit@%i.service\n" in
          read(os.path.join(d, "user@.service.d/osyr-other-browser.conf")))
    ses = read(os.path.join(OVERLAY, "usr/bin/osyr-session"))
    check("session-waits-for-browser", ses.count("\n    browser_quit\n") == 1
          and ses.index("\n    browser_quit\n") > ses.index("\nran=$(("))
    # (after osyr-logout, which did it already, never a second wait)
    check("session-no-second-wait", ses.count('\n    [ "$logged_out" = asked ] || browser_quit\n') == 1)


def restore_words_cases():
    text = " ".join(read(os.path.join(OVERLAY, "usr/share/osyr/help.md")).split())
    check("help-restore-no-overclaim", "normally keeps them all, though what you did in the last seconds may be missing" in text)


def image_cases():
    unit = read(os.path.join(OVERLAY, "etc/systemd/system/osyr-firefox-update@.service"))
    timer = read(os.path.join(OVERLAY, "etc/systemd/system/osyr-firefox-update.timer"))
    check("timer-unit", "Unit=osyr-firefox-update@timer.service" in timer and "OnCalendar=daily" in timer
          and "Persistent=true" in timer)
    check("unit-runs-by-instance", "ExecStart=/usr/lib/osyr/osyr-firefox-update run --by %i" in unit)
    preset = read(os.path.join(OVERLAY, "etc/systemd/system-preset/10-osyr.preset"))
    check("preset-timer", "enable osyr-firefox-update.timer" in preset)
    users = read(os.path.join(ROOT, "board/osyr/users.txt"))
    line = [l for l in users.splitlines() if l.startswith("osyr-firefox ")]
    check("account-fixed-uid", line == ["osyr-firefox 971 osyr-firefox 971 ! - /bin/false - OSYR other browser installer"],
          str(line))
    uids = [l.split()[1] for l in users.splitlines() if l and not l.startswith("#") and l.split()[1] != "-1"]
    check("account-uid-unique", uids.count("971") == 1, str(uids))
    tmpf = read(os.path.join(OVERLAY, "etc/tmpfiles.d/osyr-firefox.conf"))
    check("tmpfiles-folder", "d /home/.osyr/firefox 0755 osyr-firefox osyr-firefox -" in tmpf
          and "d /home/.osyr 0755 root root -" in tmpf)
    sudo = [l for l in read(os.path.join(OVERLAY, "etc/sudoers.d/zz-osyr-firefox")).splitlines()
            if l.strip() and not l.startswith("#")]
    check("sudo-one-exact-rule", sudo == ["%osyr-people ALL=(root) NOPASSWD: /usr/bin/systemctl start --no-block "
                                          "osyr-firefox-update@person.service"], str(sudo))
    check("sudo-matches-launcher", ob.START[:2] == ["/usr/bin/sudo", "-n"]
          and " ".join(ob.START[2:]) == sudo[0].split("NOPASSWD: ", 1)[1], str(ob.START))
    for f in ("usr/lib/osyr/osyr-firefox-update", "usr/lib/osyr/osyr-other-browser"):
        check(f"executable-{os.path.basename(f)}", os.access(os.path.join(OVERLAY, f), os.X_OK))
    entry = read(os.path.join(OVERLAY, "usr/share/applications/osyr-other-browser.desktop"))
    check("desktop-entry", "Name=Other browser" in entry and "Exec=/usr/lib/osyr/osyr-other-browser %u" in entry)
    check("app-id-not-cog-rule", "cog" not in ob.APP_ID.lower() and not ob.APP_ID.startswith("falken-browser"))
    sway = read(os.path.join(OVERLAY, "etc/sway/config"))
    check("sway-key", "bindsym $mod+Shift+b exec /usr/lib/osyr/osyr-other-browser" in sway)
    check("sway-key-once", len(re.findall(r"(?im)^bindsym\s+\$mod\+Shift\+b\b", sway)) == 1)
    check("sway-notice", "osyr update other-browser notice" in sway)
    diag = read(os.path.join(OVERLAY, "usr/bin/osyr-diag"))
    check("report-has-state", "osyr update other-browser status" in diag and "osyr-firefox-update@" in diag)
    defconfig = read(os.path.join(ROOT, "configs/osyr_x86_64_defconfig"))
    for sym in ("BR2_PACKAGE_LIBGTK3=y", "BR2_PACKAGE_LIBGTK3_WAYLAND=y", "BR2_PACKAGE_LIBGTK3_X11=y",
                "# BR2_PACKAGE_LIBGTK3_BROADWAY is not set", "BR2_PACKAGE_XLIB_LIBXCOMPOSITE=y",
                "BR2_PACKAGE_XLIB_LIBXCURSOR=y", "BR2_PACKAGE_XLIB_LIBXI=y", "BR2_PACKAGE_GNUPG2=y"):
        check(f"defconfig-{sym}", sym in defconfig.splitlines())
    check("cog-stays", "BR2_PACKAGE_COG=y" in defconfig.splitlines() and "BR2_PACKAGE_WPEWEBKIT=y" in defconfig.splitlines())


def doc_cases():
    help_md = read(os.path.join(OVERLAY, "usr/share/osyr/help.md"))
    sect = help_md.split("## The other browser", 1)[1].split("\n## ", 1)[0] if "## The other browser" in help_md else ""
    check("help-section", bool(sect))
    # (a folder path may name it, and so may the person's own command that names the engine; and the ONE sentence of 21 Dec
    # 2026 that tells the assistant and the person that "Firefox" means this browser: people and models ask for it by that
    # name, and nothing else in OSYR said so)
    said = ("It is Mozilla's Firefox: \"open Firefox\" to the\nassistant, or `osyr app run Firefox`, opens this one "
            "(it is not installed with apt, so `which firefox` finds nothing).")
    check("help-says-firefox-once", sect.count(said) == 1, "")
    check("help-no-marks", not re.search(r"firefox|(?<![./])mozilla", re.sub(
        r"`osyr browser engine firefox (on|off)`", "", sect.replace(said, "")), re.I), "")
    check("help-key", "| Super+Shift+B |" in help_md)
    check("help-says-assistant-does-not-drive", "does not read it" in sect)
    check("help-says-certificates-stay", "certificate" in sect)
    check("help-says-eight-weeks", "eight weeks" in sect and fu.STALE_DAYS == 8 * 7)
    sec_md = read(os.path.join(ROOT, "docs/SECURITY.md"))
    check("security-says-56-days", "**56 days**" in sec_md and "FLOOR_MISSING" in sec_md and "keyboxd" in sec_md)
    entry = read(os.path.join(OVERLAY, "usr/share/applications/osyr-other-browser.desktop"))
    check("desktop-no-marks", not re.search(r"firefox|mozilla", entry, re.I))
    # every text the launcher and the CLI show the person: the module's string constants outside its docstrings
    src = read(os.path.join(OVERLAY, "usr/lib/osyr/osyr/other_browser.py"))
    shown = re.findall(r'(?:say|Refused|text=|fail)\([^)]*?f?"([^"]+)"', src)
    check("launcher-texts-no-marks", shown and not any(re.search(r"firefox|mozilla", s, re.I) for s in shown),
          str([s for s in shown if re.search(r"firefox|mozilla", s, re.I)]))
    sec = read(os.path.join(ROOT, "docs/SECURITY.md"))
    check("security-section", "### 17. The other browser" in sec)
    check("security-trust-chain", "SHA512SUMS" in sec and fu.PINNED in sec)
    arch = read(os.path.join(ROOT, "docs/ARCHITECTURE.md"))
    check("architecture-mentions", "osyr-firefox-update" in arch)
    study = read(os.path.join(ROOT, "docs/BROWSER-ENGINE-STUDY.md"))
    check("study-status", "Phase A" in study.split("\n## 1.", 1)[0], "")


def browser_cases(tmp):
    """"The browser" is Firefox once installed (25 Dec 2026): the one decision and what the launcher does with it."""
    from osyr import app
    check("ascii-url", ob.ascii_url("HTTPS://es.wikipedia.org/wiki/Espa\u00f1a?a=b%20c#\u00e9")
          == "https://es.wikipedia.org/wiki/Espa%C3%B1a?a=b%20c#%C3%A9"
          and ob.SITE.fullmatch(ob.ascii_url("https://b\u00fccher.example:8443/x y")), ob.ascii_url("https://b\u00fccher.example/x"))
    state = tempfile.mkdtemp(dir=tmp)
    world = {"browser": "cog", "on": False, "running": 0}
    said, handed, started, sent, asked, copied = [], [], [], [], [], []
    from osyr import falkencli
    saved = (ob.the_browser, ob.installed, ob.profile_dir, ob.cache_dir, ob.foreign_files, ob.say, ob.running,
             ob.firefox_setting_on, ob.subprocess.run, ob.subprocess.Popen, ob.start_install, app.sway, dict(os.environ))
    kept_module = falkencli.browser_module

    class NoLink:   # (a link that does not serve it: nothing is started by these cases)
        def ensure_link(self):
            pass

        def control(self, req, timeout=None):
            return {"ok": False, "error": "NOT_THE_LAUNCHER"}

    def run(cmd, **kw):
        copied.append((cmd, kw.get("input")))
        return subprocess.CompletedProcess(cmd, 0)
    try:
        ob.the_browser = lambda: world["browser"]
        ob.installed = lambda: ("153.9.0esr", "/bin/false")
        ob.profile_dir = lambda home=None: os.path.join(state, "profile")
        ob.cache_dir = lambda home, make=True: os.path.join(state, "cache")
        ob.foreign_files = lambda env=None: []
        ob.say = lambda title, text, urgent=False: said.append(text)
        ob.running = lambda program, profile, proc="/proc": world["running"]
        ob.firefox_setting_on = lambda: world["on"]
        falkencli.browser_module = lambda name: NoLink()
        ob.subprocess.run = run
        ob.subprocess.Popen = lambda *a, **k: started.append(a)
        ob.start_install = lambda url: asked.append(url) or 75
        app.sway = lambda *a: sent.append(" ".join(a)) or ""
        os.environ.update(WAYLAND_DISPLAY="wayland-x", XDG_STATE_HOME=state)
        os.environ.pop("OSYR_CHAT_SESSION", None)

        rc = ob.launch(["--link", "https://example.org/"])
        check("link-not-installed-nothing", rc == 1 and not said and not started and not asked, (rc, said))
        world.update(browser="firefox", running=4242)
        rc = ob.launch(["--open", "https://example.org/"])
        check("open-running-not-served", rc == ob.NOT_HANDED and not started and sent == ["[pid=4242] focus"]
              and not copied and said[-1].endswith("type the address in its window."), (rc, sent, copied, said))
        rc = ob.launch(["--link", "https://example.org/b"])
        check("link-running", rc == 0 and not started and not copied, (rc, copied))
        for bad in ("file:///etc/passwd", "javascript:alert(1)", "data:text/html,x"):
            for mode in ("--open", "--link"):
                n = len(copied)
                check(f"refused-{mode}-{bad}", ob.launch([mode, bad]) == 1 and len(copied) == n and not started)
        os.environ["OSYR_CHAT_SESSION"] = "x"
        check("refused-open-from-assistant", ob.launch(["--open", "https://example.org/"]) == 1 and not started)
        os.environ.pop("OSYR_CHAT_SESSION")

        def tree(nodes):
            return json.dumps({"type": "root", "nodes": [{"type": "workspace", "num": 2, "nodes": nodes}]})
        app_free, app.free_workspace = app.free_workspace, lambda: 3
        try:
            app.sway = lambda *a: tree([{"app_id": "foot"}])
            empty = ob.browser_desktop(app)
            app.sway = lambda *a: tree([{"app_id": "falken-browser.t1"}])
            taken = ob.browser_desktop(app)
        finally:
            app.free_workspace = app_free
        check("browser-desktop", (empty, taken) == (2, 3), (empty, taken))
    finally:
        (ob.the_browser, ob.installed, ob.profile_dir, ob.cache_dir, ob.foreign_files, ob.say, ob.running,
         ob.firefox_setting_on, ob.subprocess.run, ob.subprocess.Popen, ob.start_install, app.sway) = saved[:12]
        falkencli.browser_module = kept_module
        os.environ.clear()
        os.environ.update(saved[12])

    saved = ob.looks_installed
    try:
        for there, want in ((True, "firefox"), (False, "cog")):
            ob.looks_installed = lambda: there
            check(f"the-browser-{want}", ob.the_browser() == want and app.firefox_is_browser() is there)
        ob.looks_installed = lambda: True
        from osyr import desks, front
        classify, order = front.classify, desks.focus_order
        try:
            front.classify = lambda n: (n["kind"], {})
            desks.focus_order = lambda tree: [n["id"] for n in tree]

            class View:
                def __init__(self, *kinds):
                    self.windows = self.tree = [{"id": i, "ws": "2", "kind": k} for i, k in enumerate(kinds)]
            for label, view in (("no-browser-window", View("terminal")), ("cog-window", View("browser")),
                                ("no-sway", None)):
                check(f"browser-meant-installed-{label}", app.browser_meant(view) == "other")
                ob.looks_installed = lambda: False
                check(f"browser-meant-not-installed-{label}", app.browser_meant(view) == "own")
                ob.looks_installed = lambda: True
        finally:
            front.classify, desks.focus_order = classify, order
    finally:
        ob.looks_installed = saved
    entry = read(os.path.join(OVERLAY, "usr/share/applications/osyr-link.desktop"))
    check("link-handler", "Exec=/usr/lib/osyr/osyr-other-browser --link %u\n" in entry and "NoDisplay=true" in entry
          and "x-scheme-handler/https=osyr-link.desktop" in read(os.path.join(OVERLAY, "etc/xdg/mimeapps.list")))


def launcher_path_cases(tmp):
    """The launcher as browser_app and other programs run it: hand-over, start, lock, quiet mode, refusals."""
    import threading
    from osyr import app, falkencli
    state = tempfile.mkdtemp(dir=tmp)
    world = {"pid": None, "refuse": None, "windows": {}}
    said, started, sway, ran, made = [], [], [], [], []
    names = ("the_browser", "installed", "profile_dir", "cache_dir", "foreign_files", "say", "running", "place",
             "browser_desktop", "firefox_setting_on", "trace", "log_path", "remind_at_launch", "HAND_WAIT")
    kept = [getattr(ob, n) for n in names]
    others = ob.subprocess.run, ob.subprocess.Popen, app.sway, app.sway_windows, falkencli.browser_module, dict(os.environ)

    class Child:
        pid, returncode = 4242, 0

        def wait(self, timeout=None):
            raise subprocess.TimeoutExpired("x", timeout)

    def popen(cmd, **kw):
        time.sleep(0.3)
        started.append(cmd)
        world["pid"] = 4242
        return Child()

    def installed():
        if world["refuse"]:
            raise ob.Refused(world["refuse"], "refused for a reason")
        return "153.9.0esr", "/bin/false"

    class Link:
        """browser_app as hand_over uses it: the link's answers, one for each "person-open" (the last one again)."""

        def __init__(self, *answers):
            self.answers, self.asked, self.tabs, self.started = list(answers), [], [], 0

        def ensure_link(self):
            self.started += 1

        def control(self, req, timeout=None):
            self.asked.append(req)
            a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
            if a == "OSError":
                raise OSError("no link")
            if a == "ok":
                self.tabs.append(req["url"])
                return {"ok": True}
            return {"ok": False, "error": a}
    try:
        ob.the_browser = lambda: "firefox"
        ob.installed = installed
        ob.profile_dir = lambda home=None: os.path.join(state, "profile")
        ob.cache_dir = lambda home, make=True: os.path.join(state, "cache")
        ob.foreign_files = lambda env=None: []
        ob.say = lambda title, text, urgent=False: said.append(text)
        ob.running = lambda program, profile, proc="/proc": world["pid"]
        ob.browser_desktop = lambda a: 2
        ob.trace = lambda *a, **k: None
        ob.log_path = lambda: os.path.join(state, "log")
        ob.remind_at_launch = lambda: False
        ob.firefox_setting_on = lambda: True
        ob.subprocess.Popen = popen
        ob.subprocess.run = lambda cmd, **kw: ran.append((cmd, kw.get("env", {}).get("OSYR_BROWSER_KEEP"))) \
            or subprocess.CompletedProcess(cmd, 0)
        app.sway = lambda *a: sway.append(" ".join(a)) or ""
        os.environ.update(WAYLAND_DISPLAY="wayland-x", XDG_STATE_HOME=state, XDG_RUNTIME_DIR=state)
        for v in ("OSYR_CHAT_SESSION", ob.STAY_ENV, ob.DESKTOP_ENV):
            os.environ.pop(v, None)

        # the running copy: the same one way with the setting on and off
        world["pid"] = 4242
        for on in (True, False):
            ob.firefox_setting_on = lambda on=on: on
            for label, link, wait, want, looks in (
                    ("third-try", Link("HOST_GONE", "HOST_GONE", "ok"), 5.0, 0, 3),
                    ("never", Link("HOST_GONE"), 0.7, ob.NOT_HANDED, None),
                    ("not-the-launcher", Link("NOT_THE_LAUNCHER"), 5.0, ob.NOT_HANDED, 1),
                    ("too-many", Link("TOO_MANY"), 5.0, ob.NOT_HANDED, 1),
                    ("no-link", Link("OSError"), 5.0, ob.NOT_HANDED, 1)):
                falkencli.browser_module = lambda name, link=link: link
                ob.HAND_WAIT = wait
                said.clear()
                rc = ob.launch(["--open", "https://example.org/"])
                name = f"hand-over-{label}-{'on' if on else 'off'}"
                check(name, rc == want and link.tabs == (["https://example.org/"] if want == 0 else [])
                      and link.started == 1 and link.asked[0] == {"op": "firefox", "tabs": "person-open",
                                                                 "url": "https://example.org/"}
                      and [t.endswith("type the address in its window.") for t in said].count(True) == (want != 0),
                      (rc, link.asked, link.tabs, said))
                check(f"{name}-tries", len(link.asked) == looks if looks else len(link.asked) >= 2, len(link.asked))
        link = Link("ok")
        falkencli.browser_module = lambda name: link
        ob.launch(["--link", "https://es.wikipedia.org/wiki/Espa\u00f1a"])
        check("link-ascii", link.tabs == ["https://es.wikipedia.org/wiki/Espa%C3%B1a"], link.tabs)
        link = Link("ok")
        falkencli.browser_module = lambda name: link
        rc = ob.launch(["https://es.wikipedia.org/wiki/Espa\u00f1a"])
        check("bare-address-handed-over-ascii", rc == 0 and link.tabs == ["https://es.wikipedia.org/wiki/Espa%C3%B1a"],
              (rc, link.tabs))
        # an @ after the host's end and a _ in a name are plain addresses (26 Dec 2026: they were refused, and the
        # built-in browser opened them)
        for url in ("https://a.example?m=x@y.z", "http://my_nas/"):
            for mode in ("--open", "--link"):
                link.tabs.clear()
                check(f"plain-address-{mode}-{url}", ob.launch([mode, url]) == 0 and link.tabs == [url], link.tabs)
        # and what is not one stays refused: a name before the host, another program's scheme, an option
        link.tabs.clear()
        for url in ("https://user@a.example/", "https://a.example@evil.example/", "https://a.example:pw@evil.example",
                    "javascript:alert(1)", "file:///etc/passwd", "data:text/html,x", "about:config", "-private-window",
                    "https://a.example\\@evil.example/", "http://[::1]@evil.example/"):
            for mode in ("--open", "--link"):
                check(f"still-refused-{mode}-{url}", ob.launch([mode, url]) != 0 and not link.tabs, link.tabs)
        check("no-wl-copy", not ran, ran)

        # quiet mode, running: the person is not moved
        os.environ[ob.STAY_ENV] = "1"
        sway.clear()
        ob.launch([])
        check("stay-running-no-focus", not sway, sway)
        os.environ.pop(ob.STAY_ENV)

        # started through --open and --link, with the address
        ob.place = lambda pid, ws, **k: made.append((ws, k.get("stay"))) or True
        for mode in ("--open", "--link"):
            world["pid"] = None
            started.clear()
            rc = ob.launch([mode, "https://example.org/x"])
            check(f"started-{mode}", rc == 0 and len(started) == 1 and started[0][-1] == "https://example.org/x",
                  (rc, started))
        os.environ[ob.STAY_ENV], world["pid"] = "1", None
        ob.launch([])
        check("stay-start-place", made[-1] == (2, True) and ob.STAY_ENV not in ob.clean_env(os.environ), made)
        os.environ.pop(ob.STAY_ENV)

        # two links at once: one copy
        world["pid"] = None
        started.clear()
        falkencli.browser_module = lambda name: Link("ok")
        ts = [threading.Thread(target=ob.launch, args=(["--link", f"https://example.org/{i}"],)) for i in (1, 2)]
        for t in ts:
            t.start()
        for t in ts:
            t.join(20)
        check("lock-one-start", len(started) == 1, started)

        # a copy the launcher refuses
        world["pid"] = None
        started.clear()
        for code in ("UNSAFE_INSTALL", "OTHER_BROWSER_FOREIGN_FILES", "NOT_INSTALLED"):
            world["refuse"] = code
            said.clear()
            ran.clear()
            rc = ob.launch(["--open", "https://example.org/"])
            check(f"unusable-open-{code}", rc == ob.UNUSABLE and len(said) == 1 and not ran and not started, (rc, said))
            rc = ob.launch(["--link", "https://example.org/"])
            check(f"unusable-link-{code}", rc == 0 and ran == [(["osyr", "browser", "open",
                  "--target=https://example.org/", "--new-tab"], "cog")] and not started, (rc, ran))
    finally:
        for n, v in zip(names, kept):
            setattr(ob, n, v)
        ob.subprocess.run, ob.subprocess.Popen, app.sway, app.sway_windows, falkencli.browser_module = others[:5]
        os.environ.clear()
        os.environ.update(others[5])

    # place(): the quiet mode moves the window and shows nothing
    sent, where_ = [], {1: 3}
    saved = app.sway_windows, app.sway, ob.trace
    app.sway_windows = lambda: {1: {"pid": 7, "shell": "xdg", "ws": where_[1], "name": str(where_[1])}}
    app.sway, ob.trace = lambda *a: sent.append(" ".join(a)) or "", lambda *a, **k: None
    try:
        ob.place(7, 2, wait=2, stay=True)
        check("stay-place-no-view-change", any("move" in c for c in sent)
              and not any(c.startswith("workspace") for c in sent), sent)
    finally:
        app.sway_windows, app.sway, ob.trace = saved


def main():
    if not GPG or not shutil.which("gpgconf"):
        print("gpg is not on this machine: the signature cases need it")
        return 77
    tmp = tempfile.mkdtemp(prefix="osyr-otherbrowser-")
    os.environ["GNUPGHOME"] = os.path.join(tmp, "no-such-home")    # (never the user's own keyring)
    moz_key = Signer(tmp, "mozilla")
    attacker = Signer(tmp, "attacker")
    try:
        fetch_cases()
        image_key_cases(tmp)
        gpg_cases(tmp, moz_key)
        updater_cases(tmp, moz_key, attacker)
        network_cases(tmp, moz_key)
        notice_cases(tmp, moz_key)
        launcher_cases(tmp, moz_key)
        browser_cases(tmp)
        launcher_path_cases(tmp)
        vault_reminder_cases(tmp)
        zones_cases()
        policy_cases()
        quit_cases(tmp)
        place_cases()
        stop_order_cases()
        restore_words_cases()
        image_cases()
        doc_cases()
    finally:
        moz_key.close()
        attacker.close()
    total = COUNT[0]
    print(f"{total - len(FAILED)}/{total} cases pass")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
