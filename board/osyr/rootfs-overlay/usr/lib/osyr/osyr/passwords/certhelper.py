"""osyr-vault-cert: the browser's certificate helper (docs/PASSWORDS-PLAN.md, section 6; SECURITY.md 13b).

A site asked the Falken browser for a client certificate (TLS client authentication). The tab's engine (cog, with
OSYR's patch `--client-certificate-helper`) starts this program, writes three lines on its standard input:

    host            the server that asks, as the engine connected to it (a page cannot choose what it says here)
    port
    page address    the page the tab shows (only its host is shown to the person)

and reads one answer on its standard output:

    OK <vault socket>\\n<PEM>
                    the person chose a certificate: the certificate, its authorities and its key. The engine keeps
                    the yes for that site while this vault socket is the same and answers (until the vault locks)
    NO\\n           the person was asked and sent nothing (Esc)
    SKIP\\n         a window was shown (the vault's question or its master password) but nothing was chosen
    NONE\\n         no window was shown: no certificate, the server not trusted, the vault locked with no marker...

(NO, SKIP and NONE: none this time; the engine waits 10 minutes before it asks for that host and port again, and
counts OK, NO and SKIP as windows shown: 5 at most per tab.)

What it does, in order:
1. The request is checked (a host of at most 100 letters, a port): else NONE.
2. Nothing at all when the vault holds no certificate: NONE. The marker certificates.on says it without opening the
   vault; when the marker is missing but a vault exists (a restored one), the vault's process is asked if it is
   unlocked (no window), else NONE.
3. Best effort: the server that asks is checked first, with a connection of its own (probe_server, at most 8 s in
   all, name lookup included; skipped when the session's proxy would carry the engine's): in TLS 1.3 the engine is
   asked for a certificate before it has checked the server's certificate (it checks it before it sends anything).
   A server whose certificate the system does not trust (unknown authority, another name, expired) gets NONE, with
   no window, and the vault's log says certificate_refused UNTRUSTED_SERVER.
4. The vault's process (`{"op": "certificate"}`) checks that this program's parent is a tab's engine and asks the
   person in the vault's own window. When the vault is locked this first opens the vault's window that asks for
   the master password (`osyr passwords unlock --for-certificate`), one at a time for all the tabs.

The key passes through this process's memory on its way to the engine: the process makes itself not dumpable (no
core, no ptrace, no /proc/PID/mem) as soon as the vault has checked who it is ({"asking": true}), before the answer
that may hold the key; the unlock window, when needed, is started before that. Nothing is written anywhere. A
SIGTERM (the engine's time is up) closes the unlock window this started, and answers nothing.
"""
import fcntl
import os
import signal
import socket
import ssl
import subprocess
import sys
import time

from . import daemon, ossl, secure, vault

IN_MAX = 8192
UNLOCK_WAIT = 120      # seconds the person has to type the master password
# (the vault may wait for another question in its window, up to 70 s, then this one, 60 s: the engine gives the
# whole run 300 s, UNLOCK_WAIT and ASK_WAIT included)
ASK_WAIT = 150
PROBE_WAIT = 8
TRUST = "/etc/ssl/certs/ca-certificates.crt"   # (the bundle WebKit's TLS trusts: p11-kit's trust path)
_window = [None]   # the unlock window this started, closed on SIGTERM


def proxied(host):
    """Whether the engine reaches this host through a proxy (the session's https_proxy / all_proxy, as WebKit reads
    them, and not in no_proxy): then the probe, which would connect directly, is skipped."""
    import urllib.request
    env = {k.lower(): v for k, v in os.environ.items() if k.lower() in ("https_proxy", "all_proxy") and v}
    if not env:
        return False
    try:
        return not urllib.request.proxy_bypass_environment(host.strip("[]"))
    except Exception:  # noqa: BLE001
        return True


def probe_server(host, port):
    """probe_once in a thread of its own, at most PROBE_WAIT seconds in all (name lookup included): False only
    when the server's certificate is not trusted. Best effort: see probe_once."""
    import threading
    if os.environ.get("OSYR_TEST_PASSWORDS_PROBE") == "off":   # (tests only: no connection to made-up sites)
        return True
    if proxied(host):
        return True
    out = [True]
    t = threading.Thread(target=lambda: out.__setitem__(0, probe_once(host, port)), daemon=True)
    t.start()
    t.join(PROBE_WAIT)
    return out[0] if not t.is_alive() else True


def probe_once(host, port):
    """False only when the server's certificate is not trusted by the system (the check the engine makes before it
    sends a certificate): a connection of its own, with the system's authorities and the host's name. Anything
    else (the server ends the handshake because no certificate came, a timeout, a reset) is True: the check could
    not say no, and the engine still checks the server itself before anything is sent."""
    trust = os.environ.get("OSYR_TEST_PASSWORDS_TRUST") or TRUST   # (tests only: their own authority)
    try:
        ctx = ssl.create_default_context(cafile=trust if os.path.exists(trust) else None)
    except (OSError, ssl.SSLError):
        ctx = ssl.create_default_context()
    # (only what WebKit's TLS also refuses: not Python's stricter checks of how a certificate is written)
    ctx.verify_flags &= ~getattr(ssl, "VERIFY_X509_STRICT", 0)
    try:
        with socket.create_connection((host.strip("[]"), port), timeout=PROBE_WAIT) as raw:
            with ctx.wrap_socket(raw, server_hostname=host.strip("[]")) as tls:
                tls.settimeout(1)
                try:
                    tls.recv(1)   # (TLS 1.3: a server that wants a certificate says so after the handshake)
                except (OSError, ssl.SSLError):
                    pass
    except ssl.SSLCertVerificationError:
        return False
    except (OSError, ssl.SSLError, ValueError):
        return True
    return True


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


def cli_call(req):
    from . import cli
    return cli.call(req, timeout=5)


def ask_vault(req):
    """The vault's answer to the certificate request (a dict), or None when it is locked or failed. The vault
    first checks who asks (this program, started by a tab's engine: it reads /proc/PID/exe, which a process that is
    not dumpable hides), then says {"asking": true}; only then does this process make itself not dumpable, before
    the answer that may hold the key arrives."""
    import json
    import socket
    try:
        path = daemon.socket_path()
    except vault.VaultError:
        return None
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(ASK_WAIT)
    buf = bytearray()
    try:
        s.connect(path)
        _, uid = daemon.peer(s)
        if uid != os.getuid():
            return None
        s.sendall(json.dumps(dict(req, early=True)).encode("utf-8") + b"\n")
        while True:
            chunk = s.recv(65536)
            if not chunk:
                return None
            buf += chunk
            while b"\n" in buf:
                i = buf.index(b"\n")
                line = bytes(buf[:i])
                del buf[:i + 1]
                try:
                    out = json.loads(line.decode("utf-8"))
                except (UnicodeDecodeError, ValueError):
                    return None
                finally:
                    line = None
                if not isinstance(out, dict):
                    return None
                if out.get("asking") is True and len(out) == 1:
                    secure.harden(lock_memory=False)   # (before the key can come)
                    continue
                if out.get("code") == "LOCKED":
                    return None
                return out
    except OSError:
        return None
    finally:
        s.close()
        ossl.zero(buf)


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
        _window[0] = p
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
        _window[0] = None
        os.close(lockfd)


def on_term(signum, frame):
    """The engine's time is up: close the window this opened, and answer nothing."""
    p = _window[0]
    if p is not None:
        try:
            os.killpg(p.pid, signal.SIGTERM)
        except OSError:
            pass
    os._exit(0)


def main():
    signal.signal(signal.SIGTERM, on_term)
    restore_home()
    req = read_request()
    if req is None:
        return answer("NONE")
    try:
        marked = vault.has_certificates()
        if not marked:
            # No marker (a vault restored from a backup, say): an unlocked vault is asked whether it holds one, with
            # no window; a locked one is left alone
            have = cli_call({"op": "certificates"}) if vault.exists() else None
            if not (have and have.get("ok") and have.get("certificates")):
                return answer("NONE")   # (no certificate: no probe, no window, nothing asked)
        if not probe_server(req["host"], req["port"]):
            daemon.note("certificate_refused", "UNTRUSTED_SERVER")
            return answer("NONE")
        out = ask_vault(req)
        if out is None:
            if not marked:
                return answer("NONE")   # (no marker and the vault locked: no window for a vault with none)
            if not unlock_window():   # (a program started from a process that is still dumpable: before harden)
                return answer("SKIP")
            out = ask_vault(req)
            if out is None:
                return answer("SKIP")
    except (vault.VaultError, OSError):
        return answer("NONE")
    secure.harden(lock_memory=False)   # (already, when the vault said "asking"; again for any other answer)
    if out.get("ok") and isinstance(out.get("pem"), str):
        pem = bytearray(out.pop("pem").encode("ascii"))
        out = None
        try:
            sock = daemon.socket_path()
            word = "OK " + sock if sock.startswith("/") and sock.isprintable() and sock.isascii() else "OK"
        except vault.VaultError:
            word = "OK"
        try:
            return answer(word, pem)
        finally:
            ossl.zero(pem)
    code = out.get("code")
    if code == "DECLINED":
        return answer("NO")
    if code in ("CERTIFICATE_EXPIRED", "CANCELLED", "UNANSWERED"):
        return answer("SKIP")   # (the window was shown)
    return answer("NONE")   # (NO_CERTIFICATE, BUSY, NOT_BROWSER, BAD_REQUEST...: no window)


if __name__ == "__main__":
    sys.exit(main())
