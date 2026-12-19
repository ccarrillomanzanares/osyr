"""osyr-vault-cert: the browser's certificate helper (docs/PASSWORDS-PLAN.md, section 6; SECURITY.md 13b).

A site asked the Falken browser for a client certificate (TLS client authentication). The tab's engine (cog, with
OSYR's patch `--client-certificate-helper`) starts this program, writes three lines on its standard input:

    host            the server that asks, as the engine connected to it (a page cannot choose what it says here)
    port
    page address    the page the tab shows (only its host is shown to the person)

and reads one answer on its standard output:

    OK\\n<PEM>      the person chose a certificate: the certificate, its authorities and its key
    NO\\n           the person sent nothing, or has no certificate: the tab sends none to this site again
    SKIP\\n         nothing decided (the vault stayed locked, the window failed): none this time, asked again later

What it does: nothing at all when the vault holds no certificate (the marker certificates.on). Otherwise it asks
the vault's process (`{"op": "certificate"}`), which checks that this program's parent is a tab's engine and asks
the person in the vault's own window. When the vault is locked it first opens the vault's window that asks for the
master password (`osyr passwords unlock --for-certificate`), one at a time for all the tabs.

The key passes through this process's memory on its way to the engine: once the vault has answered, the process is
not dumpable (no core, no ptrace, no /proc/PID/mem). Nothing is written anywhere; nothing is logged here (the vault
logs fixed words in passwords.log).
"""
import fcntl
import os
import subprocess
import sys
import time

from . import daemon, ossl, secure, vault

IN_MAX = 8192
UNLOCK_WAIT = 120      # seconds the person has to type the master password
# (the vault may wait for another question in its window, up to 70 s, then this one, 60 s: the engine gives the
# whole run 300 s, UNLOCK_WAIT and ASK_WAIT included)
ASK_WAIT = 150


def answer(word, pem=None):
    """The one answer, on standard output (fd 1, the engine's pipe)."""
    out = bytearray(word.encode("ascii") + b"\n")
    if pem is not None:
        out += pem
    try:
        view = memoryview(out)
        while view:
            n = os.write(1, view)
            view = view[n:]
        view.release()
    except OSError:
        pass
    finally:
        ossl.zero(out)
    return 0


def restore_home():
    """The engine runs with the browser's own XDG_DATA_HOME and XDG_CACHE_HOME (its profile): the person's are in
    FALKEN_BROWSER_HOME_* (browser_app.start_tab), and the vault and its window need those."""
    for var in ("XDG_DATA_HOME", "XDG_CACHE_HOME"):
        saved = os.environ.pop("FALKEN_BROWSER_HOME_" + var, None)
        if saved is None:
            continue
        if saved:
            os.environ[var] = saved
        else:
            os.environ.pop(var, None)


def read_request():
    raw = b""
    while len(raw) <= IN_MAX:
        b = os.read(0, IN_MAX + 1 - len(raw))
        if not b:
            break
        raw += b
    lines = raw.decode("utf-8", "replace").split("\n")
    if len(raw) > IN_MAX or len(lines) < 2:
        return None
    try:
        port = int(lines[1])
    except ValueError:
        return None
    if daemon.cert_site(lines[0], port) is None:
        return None
    return {"op": "certificate", "host": lines[0].strip().lower(), "port": port,
            "page": lines[2] if len(lines) > 2 else ""}


def unlock_window():
    """The vault's window that asks for the master password; True when the vault is open afterwards. One window at
    a time for every tab (a lock in the vault's runtime folder): the others wait, then find it open."""
    from . import cli
    if not os.environ.get("WAYLAND_DISPLAY") and not os.environ.get("OSYR_TEST_PASSWORDS_UNLOCK"):
        return False
    lockfd = os.open(os.path.join(daemon.runtime(), "cert-unlock.lock"),
                     os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    deadline = time.monotonic() + UNLOCK_WAIT
    try:
        while True:
            try:
                fcntl.flock(lockfd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() > deadline:
                    return False
                time.sleep(0.3)
        if cli.call({"op": "status"}, timeout=5) is not None:
            return True   # (another tab's window opened it meanwhile)
        test = os.environ.get("OSYR_TEST_PASSWORDS_UNLOCK")   # (tests only: a stand-in for the window)
        if test:
            import json
            words = json.loads(test)
        else:
            from .. import a11y
            words = a11y.terminal("--log-level=error", "--app-id=falken-passwords", "--title", "OSYR passwords",
                                  "--window-size-chars=80x10", "osyr", "passwords", "unlock", "--for-certificate")
        try:
            p = subprocess.Popen(words, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)
        except OSError:
            return False
        try:
            p.wait(timeout=max(1, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            try:
                os.killpg(p.pid, 15)
            except OSError:
                pass
            return False
        return cli.call({"op": "status"}, timeout=5) is not None
    finally:
        os.close(lockfd)


def main():
    restore_home()
    req = read_request()
    if req is None:
        return answer("NO")
    try:
        if not vault.has_certificates():
            return answer("NO")   # (no certificate: no window, nothing asked)
        from . import cli
        out = cli.call(req, timeout=ASK_WAIT)
        if out is None:
            if not unlock_window():
                return answer("SKIP")
            out = cli.call(req, timeout=ASK_WAIT)
            if out is None:
                return answer("SKIP")
    except (vault.VaultError, OSError):
        return answer("SKIP")
    # From here this process holds the key: not dumpable, no core (the vault has checked who its parent is)
    secure.harden(lock_memory=False)
    if out.get("ok") and isinstance(out.get("pem"), str):
        pem = bytearray(out.pop("pem").encode("ascii"))
        out = None
        try:
            return answer("OK", pem)
        finally:
            ossl.zero(pem)
    if out.get("code") in ("DECLINED", "NO_CERTIFICATE"):
        return answer("NO")
    return answer("SKIP")


if __name__ == "__main__":
    sys.exit(main())
