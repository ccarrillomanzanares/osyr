#!/usr/bin/env python3
"""OSYR — the password vault (osyr passwords; docs/PASSWORDS-PLAN.md).

Usage: tests/passwords_cases.py     prints the cases that fail; exit code 1 if any.

- the primitives against their RFC vectors, and the vault's file against an age reader and writer made
  apart with the `cryptography` package (skipped where it is not installed: the image does not have it);
- the vault file: 0600 in a 0700 folder, what a changed or cut file does, exact origins;
- the vault's process: its answers never hold a password, its memory is not readable by the user's other
  programs, it locks by itself (time, screen lock, signal);
- the commands: what shows or takes a password needs the person's terminal (none for the assistant's
  commands), and the master password; copy is marked as a password and cleared;
- autofill: the vault served from this suite, a stand-in for the browser behind its link and one for the vault's
  window: only on the exact origin, only after the key, only in OSYR Browser, never to anyone but the page (with the
  link and the extension: tests/otherbrowser_engine_cases.py, vault B6);
- leaks: after all of it, no test secret in any log a problem report collects (osyr-diag --local), nor in any
  file of the state folder.
"""
import ast
import base64
import hashlib
import hmac
import io
import json
import os
import pty
import re
import select
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr")
LIB = os.path.join(OVERLAY, "lib", "osyr")
FALKEN = os.path.join(OVERLAY, "lib", "falken")
TMP = os.path.realpath(tempfile.mkdtemp(prefix="osyr-passwords-"))
HOME = os.path.join(TMP, "home")
RUN = os.path.join(TMP, "run")
os.makedirs(HOME)
os.makedirs(RUN, mode=0o700)
for var in ("XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_DATA_HOME", "FALKEN_VAULT_SOCKET", "SWAYSOCK",
            "OSYR_TEST_PASSWORDS_PROMPT", "OSYR_TEST_WL_COPY", "FALKEN_CALLER"):
    os.environ.pop(var, None)
os.environ.update(HOME=HOME, XDG_RUNTIME_DIR=RUN, XDG_DATA_HOME=os.path.join(HOME, ".local", "share"),
                  XDG_STATE_HOME=os.path.join(HOME, ".local", "state"),
                  XDG_CONFIG_HOME=os.path.join(HOME, ".config"), LC_ALL="C.UTF-8",
                  OSYR_TEST_PASSWORDS_NO_SCREEN_CHECK="1",
                  OSYR_TEST_PASSWORDS_LINK=os.path.join(ROOT, "tests", "doubles", "link_ungated.py"),
                  FALKEN_APPS=os.path.join(FALKEN, "apps"), FALKEN_AUDIT=os.path.join(HOME, "audit.jsonl"),
                  FALKEN_STATE=os.path.join(HOME, ".local", "state", "falken"), FALKEN_RUNTIME=os.path.join(RUN, "fr"),
                  FALKEN_VIEW_CMD="none", WAYLAND_DISPLAY="wayland-test")
sys.dont_write_bytecode = True
sys.path.insert(0, LIB)

from osyr.passwords import agefile, cli as pcli, daemon, importcsv, ossl, secure, vault  # noqa: E402

MASTER = "correct horse battery staple 7"
SECRETS = ["Sesame-PW-41c9e7", "Bank-PW-77ad02", "Mail-PW-2b5f11", "Imported-PW-9e0c3a", "Typed-PW-5d81ce"]
bad = []
TOTAL = 0


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        bad.append(name)
        print(f"FAIL {name}: {str(detail)[:500]}")


def pw(text=MASTER):
    return bytearray(text.encode())


def osyr_env(extra=None):
    env = dict(os.environ, PYTHONPATH=LIB)
    env.update(extra or {})
    return env


def osyr(*args, extra=None, timeout=120):
    """The osyr command of this tree as the assistant runs it: a session of its own, no terminal."""
    p = subprocess.run([sys.executable, "-B", "-m", "osyr.cli", *args, "--json"], capture_output=True, text=True,
                       timeout=timeout, env=osyr_env(extra), stdin=subprocess.DEVNULL, start_new_session=True)
    try:
        return json.loads(p.stdout.strip().splitlines()[-1]), p.stdout + p.stderr
    except (ValueError, IndexError):
        return {"ok": False, "code": "NO_JSON"}, p.stdout + p.stderr


TERMINAL_PID = [None]


def on_terminal(args, answers, extra=None, timeout=60):
    """The osyr command in a terminal (a pty) the 'person' types in: each (prompt text, answer) is typed when the
    prompt shows. Returns (exit code, everything the terminal showed)."""
    pid, fd = pty.fork()
    if pid == 0:
        os.execve(sys.executable, [sys.executable, "-B", "-m", "osyr.cli", *args], osyr_env(extra))
    TERMINAL_PID[0] = pid
    reaped = None
    out = b""
    todo = list(answers)
    end = time.time() + timeout
    try:
        while time.time() < end:
            r, _, _ = select.select([fd], [], [], 0.2)
            if r:
                try:
                    chunk = os.read(fd, 65536)
                except OSError:
                    chunk = b""
                if not chunk:
                    if reaped is None:
                        _, reaped = os.waitpid(pid, 0)
                    return os.waitstatus_to_exitcode(reaped), out.decode("utf-8", "replace")
                out += chunk
            while todo and todo[0][0].encode() in out.split(b"\n")[-1] + out[-200:]:
                prompt, answer = todo.pop(0)
                if callable(answer):
                    answer = answer()
                out += b"<<" + prompt.encode() + b">>"  # (so that the same prompt twice is answered twice)
                time.sleep(0.05)
                if answer is not None:
                    os.write(fd, answer.encode() + b"\n")
            if reaped is None:
                done, status = os.waitpid(pid, os.WNOHANG)
                if done:
                    reaped = status   # (what it wrote last may still be read: kept, not reaped twice)
            if reaped is not None and not r:
                return os.waitstatus_to_exitcode(reaped), out.decode("utf-8", "replace")
    finally:
        try:
            os.close(fd)
        except OSError:
            pass
    if reaped is None:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
        os.waitpid(pid, 0)
    return -1, out.decode("utf-8", "replace")


def ask(req, timeout=120):
    return pcli.call(req, timeout=timeout)


def daemon_pid():
    try:
        with open(os.path.join(RUN, "osyr", "passwords", "vault.pid")) as fh:
            return int(fh.read())
    except (OSError, ValueError):
        return None


def wait_locked(seconds=10):
    end = time.time() + seconds
    while time.time() < end:
        if ask({"op": "status"}, timeout=2) is None and not os.path.exists(
                os.path.join(RUN, "osyr", "passwords", "vault.sock")):
            return True
        time.sleep(0.2)
    return False


def unlock_here(session=None):
    s = session or vault.open_with(pw())
    try:
        return pcli.start_daemon(s)
    finally:
        s.close()


# --- primitives -------------------------------------------------------------------------------------------------

def primitive_cases():
    check("HKDF and the cipher give bytearrays, which can be zeroed",
          isinstance(agefile.hkdf(b"k" * 16, b"", b"header"), bytearray)
          and isinstance(ossl.chacha20(bytes(32), bytes(12), b"abc"), bytearray))
    check("no bytes copy of OpenSSL's output (.raw) is made", ".raw[" not in open(ossl.__file__).read())
    check("libcrypto loads", ossl.available())
    pt = (b"Ladies and Gentlemen of the class of '99: If I could offer you only one tip for the future, sunscreen "
          b"would be it.")
    key, nonce, aad = bytes(range(0x80, 0xa0)), bytes.fromhex("070000004041424344454647"), \
        bytes.fromhex("50515253c0c1c2c3c4c5c6c7")
    ct = ossl.chacha20_poly1305_seal(key, nonce, pt, aad)
    check("ChaCha20-Poly1305: RFC 8439 2.8.2 tag", ct[-16:].hex() == "1ae10b594f09e26a7e902ecbd0600691")
    check("ChaCha20-Poly1305 opens", bytes(ossl.chacha20_poly1305_open(key, nonce, ct, aad)) == pt)
    try:
        ossl.chacha20_poly1305_open(key, nonce, ct[:-1] + bytes([ct[-1] ^ 1]), aad)
        check("a changed tag does not open", False)
    except ossl.BadData:
        pass
    check("Argon2id: RFC 9106 vector", ossl.argon2("ARGON2ID", bytearray(b"\x01" * 32), b"\x02" * 16, 3, 32, 4, 32,
                                                   secret=b"\x03" * 8, ad=b"\x04" * 12).hex()
          == "0d640df58d78766c08c037a34a8b53c9d01ef0452d75b65eb52520e96b01e659")
    b = bytearray(b"secret")
    ossl.zero(b)
    check("zero writes zeros in place", b == bytearray(6))


# --- the file format: age ----------------------------------------------------------------------------------------

def ref_age_decrypt(passphrase, data):
    """An age reader of its own, with `cryptography` (not ossl.py): one scrypt stanza only."""
    from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    from cryptography.hazmat.primitives import hashes
    head_end = data.index(b"\n---") + 4
    line_end = data.index(b"\n", head_end)
    lines = data[:head_end].split(b"\n")
    assert lines[0] == b"age-encryption.org/v1"
    _, kind, salt64, log_n = lines[1].split(b" ")
    assert kind == b"scrypt"
    salt = base64.b64decode(salt64 + b"=" * (-len(salt64) % 4))
    body = base64.b64decode(lines[2] + b"=" * (-len(lines[2]) % 4))
    wrap = Scrypt(salt=b"age-encryption.org/v1/scrypt" + salt, length=32, n=1 << int(log_n), r=8, p=1).derive(
        passphrase)
    file_key = ChaCha20Poly1305(wrap).decrypt(bytes(12), body, None)
    mac_key = HKDF(hashes.SHA256(), 32, b"", b"header").derive(file_key)
    mac64 = data[head_end + 1:line_end]
    assert hmac.compare_digest(hmac.new(mac_key, data[:head_end], hashlib.sha256).digest(),
                               base64.b64decode(mac64 + b"=" * (-len(mac64) % 4)))
    payload = data[line_end + 1:]
    nonce, rest = payload[:16], payload[16:]
    k = HKDF(hashes.SHA256(), 32, nonce, b"payload").derive(file_key)
    out, i = b"", 0
    while rest:
        piece, rest = rest[:65536 + 16], rest[65536 + 16:]
        out += ChaCha20Poly1305(k).decrypt(i.to_bytes(11, "big") + (b"\x01" if not rest else b"\x00"), piece, None)
        i += 1
    return out


def ref_age_encrypt(passphrase, plaintext, log_n=10):
    from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    from cryptography.hazmat.primitives import hashes
    b64 = lambda b: base64.b64encode(b).rstrip(b"=")  # noqa: E731
    file_key, salt = os.urandom(16), os.urandom(16)
    wrap = Scrypt(salt=b"age-encryption.org/v1/scrypt" + salt, length=32, n=1 << log_n, r=8, p=1).derive(passphrase)
    body = ChaCha20Poly1305(wrap).encrypt(bytes(12), file_key, None)
    head = b"age-encryption.org/v1\n-> scrypt " + b64(salt) + b" %d\n" % log_n + b64(body) + b"\n---"
    mac = hmac.new(HKDF(hashes.SHA256(), 32, b"", b"header").derive(file_key), head, hashlib.sha256).digest()
    nonce = os.urandom(16)
    k = HKDF(hashes.SHA256(), 32, nonce, b"payload").derive(file_key)
    chunks = [plaintext[i:i + 65536] for i in range(0, len(plaintext), 65536)] or [b""]
    out = b"".join(ChaCha20Poly1305(k).encrypt(i.to_bytes(11, "big") + (b"\x01" if i == len(chunks) - 1 else b"\x00"),
                                               c, None) for i, c in enumerate(chunks))
    return head + b" " + b64(mac) + b"\n" + nonce + out


def age_cases():
    for size in (0, 5, 65536, 65537, 200000):
        data = os.urandom(size)
        f = agefile.encrypt(pw(), data, log_n=10)
        check(f"age round trip of {size} bytes", bytes(agefile.decrypt(pw(), f)) == data)
    f = agefile.encrypt(pw(), b"hello", log_n=10)
    head = f.split(b"\n")
    check("age header: intro, one scrypt stanza, unpadded base64",
          head[0] == b"age-encryption.org/v1" and head[1].startswith(b"-> scrypt ") and head[1].endswith(b" 10")
          and b"=" not in f[:f.index(b"\n---")] and head[3].startswith(b"--- "), head[:4])
    for name, mangled, code in (
            ("wrong password", None, "WRONG_PASSWORD"),
            ("a changed payload", f[:-1] + bytes([f[-1] ^ 1]), "DAMAGED"),
            ("a cut payload", f[:-3], "DAMAGED"),
            ("a changed header", f.replace(b" 10\n", b" 11\n", 1), "WRONG_PASSWORD"),
            ("not age", b"hello world", "NOT_AGE"),
            ("two stanzas", f.replace(b"\n---", b"\n-> X25519 abc\nAAAA\n---", 1), "NOT_AGE")):
        try:
            agefile.decrypt(pw("wrong password!!") if mangled is None else pw(), f if mangled is None else mangled)
            check(f"age: {name} refused", False)
        except agefile.AgeError as e:
            check(f"age: {name} refused as {code}", e.code == code, e.code)
    big = f.replace(b" 10\n", b" 30\n", 1)
    try:
        agefile.decrypt(pw(), big)
        check("age: a work factor of 2^30 is refused before scrypt runs", False)
    except agefile.AgeError as e:
        check("age: a work factor of 2^30 is refused before scrypt runs", e.code == "TOO_HARD", e.code)
    # a long file: an extra empty last chunk is refused
    long = agefile.encrypt(pw(), b"x" * 65536 * 2, log_n=10)
    check("age: two full chunks open", len(agefile.decrypt(pw(), long)) == 131072)
    # the same file key written again: a new payload nonce every time
    fk, header = agefile.new_header(pw(), 10)
    a, b = agefile.seal_payload(fk, b"same"), agefile.seal_payload(fk, b"same")
    check("writing again draws a new payload nonce", a[:16] != b[:16] and a != b)
    try:
        import cryptography  # noqa: F401
    except ImportError:
        print("note: the cryptography package is not here: the age file is not checked against a second reader")
        return
    data = os.urandom(70000)
    check("an age reader made apart opens what the vault writes",
          ref_age_decrypt(MASTER.encode(), agefile.encrypt(pw(), data, log_n=10)) == data)
    check("the vault opens what an age writer made apart writes",
          bytes(agefile.decrypt(pw(), ref_age_encrypt(MASTER.encode(), data))) == data)
    check("... and an empty one", bytes(agefile.decrypt(pw(), ref_age_encrypt(MASTER.encode(), b""))) == b"")


# --- the vault file ----------------------------------------------------------------------------------------------

def vault_cases():
    check("an ASCII or a plain international host gets its punycode origin",
          vault.origin("Bücher.example") == "https://xn--bcher-kva.example" and vault.origin("FASS.de") ==
          "https://fass.de" and vault.origin("xn--fa-hia.de") == "https://xn--fa-hia.de")
    check("a host IDNA 2003 would change (ß, final sigma) gets no origin: never filled on the wrong site",
          vault.origin("faß.de") == "" and vault.origin("https://ςa.gr/login") == "")
    cont = {"entries": [vault.new_entry("shop.example", "ana-user", "pw1", url="https://shop.example/x"),
                        vault.new_entry("old.shop.example", "bob-user", "pw2", url="http://old.shop.example:8080/"),
                        vault.new_entry("other.example", "cy-user", "pw3", url="https://other.example/"),
                        vault.new_entry("shop.co.uk", "dee-user", "pw4", url="https://www.shop.co.uk/"),
                        vault.new_entry("myshop.example", "eve-user", "pw5", url="https://myshop.example/")]}
    names, count = vault.near_sites(cont, "https://www.shop.example")
    check("near sites: the same host (www., scheme, port) is named, other hosts of the domain only counted",
          names == ["shop.example"] and count == 2 and "user" not in json.dumps(names) and "pw" not in json.dumps(names),
          (names, count))
    check("near sites: not another domain, a longer name or the exact origin",
          vault.near_sites(cont, "https://shop.example") == ([], 1)
          and vault.near_sites(cont, "https://nothing.example") == ([], 0)
          and vault.near_sites(cont, "https://shop.co.uk") == (["www.shop.co.uk"], 1),
          vault.near_sites(cont, "https://shop.co.uk"))
    shared = {"entries": [vault.new_entry("victim.github.io", "ana-user", "pw1", url="https://victim.github.io/"),
                          vault.new_entry("x.pages.dev", "bob-user", "pw2", url="https://x.pages.dev/")]}
    check("near sites: a shared-hosting neighbour is never named on another's page (phishing)",
          vault.near_sites(shared, "https://evil.github.io") == ([], 1)
          and vault.near_sites(shared, "https://y.pages.dev") == ([], 1), vault.near_sites(shared, "https://evil.github.io"))
    check("near sites: a name is cleaned of control characters and markup, and capped",
          vault.clean_site("a<b>\n\x1b[0m" + "x" * 200).startswith("ab0mxxx") and len(vault.clean_site("a<b>\n\x1b[0m" + "x" * 200)) == 80
          and len(vault.clean_site("x" * 200)) == 80 and not any(c in vault.clean_site("<b>&\n\x07a") for c in "<>&\n\x07"),
          vault.clean_site("<b>&\n\x07a"))
    w = pcli.near_words(["shop.example"], 1, True, "www.shop.example")
    check("near words: the person is told it is another address and to be careful, never to add it for this page",
          "Saved for another address: shop.example." in w and "This page is www.shop.example: a different address." in w
          and "Only if you are sure it is the same service" in w and "do not type your password" in w
          and "add the password for the site you are on" not in w and "ana" not in w, w)
    check("near words: only a count for the assistant, and when nothing can be named",
          pcli.near_words(["shop.example"], 2, False) == " 2 entries are saved for other addresses: see osyr passwords "
          "list in a terminal." and "shop.example" not in pcli.near_words(["shop.example"], 1, False)
          and pcli.near_words([], 1, True, "evil.github.io") == " 1 entry is saved for other addresses: see osyr passwords "
          "list in a terminal." and pcli.near_words([], 0) == "", pcli.near_words([], 1, True, "evil.github.io"))
    # the gate in `osyr passwords fill`: the vault is asked for names only for the person (no OSYR_CHAT_SESSION), never
    # for the assistant's side, whatever the terminal says
    def fill_gate(chat, tty, window=False):
        sent = []

        def fake_call(req, *a, **k):
            sent.append(req)
            near = ["shop.example"] if req.get("names") else []
            return {"ok": False, "code": "NO_ENTRY_FOR_SITE", "message": "No entry for this page.",
                    "data": {"site": "www.shop.example", "near": near, "near_count": 1}}
        real = (pcli.call, pcli.secure.on_terminal, os.environ.get("OSYR_CHAT_SESSION"))
        pcli.call, pcli.secure.on_terminal = fake_call, lambda: tty
        if chat:
            os.environ["OSYR_CHAT_SESSION"] = "test-session"
        else:
            os.environ.pop("OSYR_CHAT_SESSION", None)
        try:
            res = pcli.fill(types.SimpleNamespace(tab=None, window=window, fill=False))
        finally:
            pcli.call, pcli.secure.on_terminal = real[0], real[1]
            if real[2] is None:
                os.environ.pop("OSYR_CHAT_SESSION", None)
            else:
                os.environ["OSYR_CHAT_SESSION"] = real[2]
        return sent, json.dumps(res.as_dict() if hasattr(res, "as_dict") else getattr(res, "__dict__", str(res)), default=str)
    sent, d = fill_gate(chat=True, tty=True)
    check("fill gate: the assistant's side asks for no names, even with a terminal, and gets the count only",
          sent and all(not r.get("names") for r in sent) and "1 entry is saved for other addresses" in d
          and "shop.example," not in d and "Saved for another address" not in d and "shop.example." not in d, (sent, d))
    sent, d = fill_gate(chat=True, tty=True, window=True)
    check("fill gate: the assistant's side asks for no names, even with the key's flag",
          sent and all(not r.get("names") for r in sent) and "Saved for another address" not in d, (sent, d))
    sent, d = fill_gate(chat=False, tty=True)
    check("fill gate: the person on a terminal asks for names and gets them",
          sent and sent[0].get("names") is True and "Saved for another address: shop.example." in d, (sent, d))
    sent, d = fill_gate(chat=False, tty=False)
    check("fill gate: no terminal and no key flag, no names",
          sent and not sent[0].get("names") and "Saved for another address" not in d, (sent, d))
    e = vault.new_entry("bank.example", "u", "p", origin_from_site=False)
    check("an import takes the origin from its address column only, never from the title", e["origin"] == "", e)
    e = vault.new_entry("My bank", "u", "p", url="https://bank.example/in", origin_from_site=False)
    check("... and from the address when there is one", e["origin"] == "https://bank.example", e)
    src = open(pcli.__file__).read()
    check("every passwords command starts hardened (not dumpable)",
          src.count("set_defaults(func=hardened(") >= 10 and "set_defaults(func=" not in
          src.replace("set_defaults(func=hardened(", ""))
    s = vault.create(pw(), log_n=10)
    st = os.stat(vault.path())
    check("the vault file is 0600", stat.S_IMODE(st.st_mode) == 0o600, oct(st.st_mode))
    check("its folder is 0700", stat.S_IMODE(os.stat(vault.folder()).st_mode) == 0o700)
    try:
        vault.create(pw(), log_n=10)
        check("a second vault is not made over the first", False)
    except vault.VaultError as e:
        check("a second vault is not made over the first", e.code == "VAULT_EXISTS")
    e1 = vault.new_entry("sesame.example", "ana", SECRETS[0], url="https://login.sesame.example/signin")
    e2 = vault.new_entry("Bank", "ana@example.org", SECRETS[1], url="bank.example:8443")
    s.change(lambda c: [vault.add(c, e1), vault.add(c, e2)])
    s.close()
    check("the vault file holds no password in clear",
          all(x.encode() not in open(vault.path(), "rb").read() for x in SECRETS))
    check("the version before is kept", os.path.exists(os.path.join(vault.folder(), "vault.age.old")))
    check("the vault is an age file of the master password",
          len(vault.parse(agefile.decrypt(pw(), open(vault.path(), "rb").read()))["entries"]) == 2)
    try:
        vault.open_with(pw("not the master password"))
        check("a wrong master password does not open it", False)
    except vault.VaultError as e:
        check("a wrong master password does not open it", e.code == "WRONG_PASSWORD", e.code)
    s = vault.open_with(pw())
    c = s.load()
    s.close()
    check("origins: exact, lower case, default port dropped",
          [e["origin"] for e in c["entries"]] == ["https://login.sesame.example", "https://bank.example:8443"],
          [e["origin"] for e in c["entries"]])
    o = vault.origin
    check("origin of a bare name is https", o("Example.ORG") == "https://example.org")
    check("origin keeps http as http", o("http://router.local/admin") == "http://router.local")
    check("origin of a non-web address is none", o("ftp://x.example") == "" and o("javascript:alert(1)") == "")
    check("origin of an IDN host is its punycode", o("https://bücher.example") == "https://xn--bcher-kva.example")
    for page, n in (("https://login.sesame.example", 1), ("http://login.sesame.example", 0),
                    ("https://sesame.example", 0), ("https://evil.login.sesame.example", 0),
                    ("https://login.sesame.example.evil.example", 0), ("https://login.sesame.example:444", 0),
                    ("https://bank.example:8443", 1), ("https://bank.example", 0)):
        check(f"filled only on the exact origin: {page}", len(vault.for_origin(c, page)) == n)
    g = [vault.generate() for _ in range(50)]
    check("generated passwords: 20 characters, all four kinds, all different",
          all(len(p) == 20 and any(ch.isupper() for ch in p) and any(ch.islower() for ch in p)
              and any(ch.isdigit() for ch in p) and any(not ch.isalnum() for ch in p) for p in g) and len(set(g)) == 50)
    check("--no-symbols has none", all(p.isalnum() for p in (vault.generate(16, False) for _ in range(20))))
    # a damaged vault: told, and the copy before named
    good = open(vault.path(), "rb").read()
    with open(vault.path(), "r+b") as fh:
        fh.seek(-5, 2)
        fh.write(b"XXXXX")
    try:
        vault.open_with(pw())
        check("a damaged vault is told as such", False)
    except vault.VaultError as e:
        check("a damaged vault is told as such", e.code == "DAMAGED" and "vault.age.old" in e.hint)
    with open(vault.path(), "wb") as fh:
        fh.write(good)
    os.chmod(vault.path(), 0o644)
    vault.read_file()
    check("a vault made readable to others is narrowed to 0600", stat.S_IMODE(os.stat(vault.path()).st_mode) == 0o600)
    check("a master password of 9 characters is refused", vault.check_master(pw("123456789")) is not None)
    # CSV
    rows = importcsv.read(b"name,url,username,password,note\nShop,https://shop.example/login,ana,"
                          + SECRETS[3].encode() + b",n\nEmpty,https://x.example,bob,,\n")
    check("a Chrome CSV is read (rows without a password left out)",
          len(rows) == 1 and rows[0]["url"] == "https://shop.example/login" and rows[0]["user"] == "ana", rows)
    rows = importcsv.read(b'"url","username","password","httpRealm"\n"https://f.example","u","p",""\n')
    check("a Firefox CSV is read", rows and rows[0]["password"] == "p")
    rows = importcsv.read(b"folder,favorite,type,name,notes,fields,reprompt,login_uri,login_username,login_password,"
                          b"login_totp\nWork,,login,Git,,,0,https://git.example,ana,pw1,otpauth://x\n")
    check("a Bitwarden CSV is read", rows and rows[0]["otp"] == "otpauth://x" and rows[0]["group"] == "Work")


# --- the vault's process -----------------------------------------------------------------------------------------

def daemon_cases():
    check("locked: no answer", ask({"op": "status"}, timeout=2) is None)
    check("the vault's process starts with the key on its stdin", unlock_here())
    st = ask({"op": "status"})
    check("status: open, 2 entries", st and st.get("unlocked") and st.get("entries") == 2, st)
    pid = daemon_pid()
    check("its name is osyr-vault", open(f"/proc/{pid}/comm").read().strip() == "osyr-vault")
    def denied(path):
        try:
            with open(path, "rb") as fh:
                fh.read(1)
            return False
        except PermissionError:
            return True
        except OSError:
            return False
    probe = subprocess.Popen(["sleep", "30"])
    try:
        check("(control) a dumpable program of the same user: its memory map can be read",
              not denied(f"/proc/{probe.pid}/maps"))
    finally:
        probe.kill()
        probe.wait()
    check("its memory map cannot be read by the user's other programs (not dumpable)", denied(f"/proc/{pid}/maps"))
    check("its environment cannot be read either", denied(f"/proc/{pid}/environ"))
    check("nor its memory", denied(f"/proc/{pid}/mem"))
    ls = ask({"op": "list"})
    check("list: sites and users, never a password",
          ls and len(ls["entries"]) == 2 and not any(x in json.dumps(ls) for x in SECRETS)
          and set(ls["entries"][0]) == {"id", "site", "origin", "user"}, ls)
    g = ask({"op": "generate", "site": "new.example", "user": "ana", "length": 24})
    check("generate: a new entry, the password not in the answer",
          g and g["ok"] and g["length"] == 24 and "password" not in json.dumps(g), g)
    s = vault.open_with(pw())
    made = [e for e in s.load()["entries"] if e["site"] == "new.example"]
    s.close()
    check("the generated password is in the vault", made and len(made[0]["password"]) == 24)
    a = ask({"op": "add", "site": "typed.example", "user": "bo", "password": SECRETS[4]})
    check("add: the password is not answered back", a and a["ok"] and SECRETS[4] not in json.dumps(a), a)
    i = ask({"op": "import", "entries": [{"site": "imp", "url": "https://imp.example", "user": "x",
                                          "password": SECRETS[3]}, {"site": "imp", "url": "https://imp.example",
                                                                    "user": "x", "password": SECRETS[3]}]})
    check("import adds once what comes twice", i and i["added"] == 1 and i["skipped"] == 1, i)
    d = ask({"op": "delete", "id": made[0]["id"]})
    check("delete", d and d["ok"] and ask({"op": "status"})["entries"] == 4, d)
    for req in ({"op": "show"}, {"op": "get", "id": made[0]["id"]}, {"op": "export"}, "x", None):
        out = ask(req) if isinstance(req, dict) else None
        if isinstance(req, dict):
            check(f"no request gives a password ({req['op']})", out and not out.get("ok") and out["code"] ==
                  "BAD_REQUEST", out)
    lk = ask({"op": "lock"})
    check("lock: the process ends", lk and wait_locked())
    check("... and its socket is gone", not os.path.exists(os.path.join(RUN, "osyr", "passwords", "vault.sock")))
    # by itself: time
    os.environ["OSYR_TEST_PASSWORDS_LOCK_SECONDS"] = "2"
    unlock_here()
    check("it locks by itself after the minutes without use", ask({"op": "status"}) is not None and wait_locked(8))
    os.environ.pop("OSYR_TEST_PASSWORDS_LOCK_SECONDS")
    # by itself: a swaylock of this user's (a program named so)
    os.environ.pop("OSYR_TEST_PASSWORDS_NO_SCREEN_CHECK")
    unlock_here()
    fake_lock = os.path.join(TMP, "swaylock")
    # (a script, which has its file's name and lives until its input closes: a copy of sleep does not run where
    # sleep is one program for all of coreutils)
    with open(fake_lock, "w") as fh:
        fh.write("#!/bin/sh\nread x\n")
    os.chmod(fake_lock, 0o755)
    sl = subprocess.Popen([fake_lock], stdin=subprocess.PIPE)
    try:
        check("it locks when the screen locks", wait_locked(8) and sl.poll() is None)
    finally:
        sl.kill()
        sl.wait()
        sl.stdin.close()
        os.environ["OSYR_TEST_PASSWORDS_NO_SCREEN_CHECK"] = "1"
    # by itself: the signal the laptop's sleep sends (osyr-idle sleep-lock: pkill -x osyr-vault)
    unlock_here()
    # (what that pkill would match is asked of pgrep, and only this suite's vault is signalled: other suites have
    # vaults of the same name)
    pid = daemon_pid()
    named = subprocess.run(["pgrep", "-x", "-u", str(os.getuid()), "osyr-vault"], capture_output=True, text=True)
    check("its name is what that pkill looks for", str(pid) in named.stdout.split(), (pid, named.stdout))
    os.kill(pid, signal.SIGTERM)
    check("it locks on SIGTERM by its name (before sleeping)", wait_locked(5))
    idle = open(os.path.join(OVERLAY, "bin", "osyr-idle")).read()
    hook = open(os.path.join(OVERLAY, "lib", "osyr", "osyr-sleep-lock")).read()
    check("osyr-idle locks the vault before sleeping", "sleep-lock)" in idle and "osyr-idle sleep-lock" in hook
          and "pkill -TERM -x -u" in idle and "osyr-vault" in idle)


# --- the commands ------------------------------------------------------------------------------------------------

def command_cases():
    for args in (["show", "sesame"], ["copy", "sesame"], ["add", "x.example"], ["import", "/dev/null"],
                 ["export", os.path.join(TMP, "out.kdbx")], ["unlock"], ["change-master"]):
        r, out = osyr("passwords", *args)
        check(f"without a terminal (the assistant's commands): {args[0]} is refused", r.get("code") == "USER_ONLY",
              (r, out))
    r, _ = osyr("passwords", "list")
    check("locked, list says how the person unlocks", r.get("code") == "LOCKED" and "osyr passwords unlock" in
          r.get("hint", ""), r)
    r, _ = osyr("passwords", "generate", "gen.example")
    check("locked, generate says so too (it never asks for the master password without a terminal)",
          r.get("code") == "LOCKED", r)
    # the person, in a terminal
    code, out = on_terminal(["passwords", "unlock"], [("Master password:", MASTER)])
    check("unlock in a terminal", code == 0 and "open" in out and ask({"op": "status"}) is not None, out)
    check("the master password is not echoed", MASTER not in out, out)
    r, _ = osyr("passwords", "list", "sesame")
    check("unlocked: the assistant's list gives sites and users only",
          r.get("ok") and r["data"]["entries"][0]["user"] == "ana" and not any(x in json.dumps(r) for x in SECRETS), r)
    r, _ = osyr("passwords", "generate", "gen.example", "--user", "ana")
    check("unlocked: the assistant's generate goes straight into the vault, not shown",
          r.get("ok") and "password" not in json.dumps(r["data"]), r)
    r, _ = osyr("passwords", "show", "sesame")
    check("unlocked or not, show is the person's only", r.get("code") == "USER_ONLY", r)
    seen = []

    def while_shown():
        from osyr.passwords import onscreen
        seen.append(onscreen.reason())
        return ""
    code, out = on_terminal(["passwords", "show", "sesame"], [("Master password:", MASTER),
                                                             ("Enter hides", while_shown)])
    check("while show shows it, nothing looks at the screen for the assistant (marker shown.PID)",
          seen == ["show"], seen)
    def wiped(out):
        after = out.split(SECRETS[0])[-1]
        return SECRETS[0] in out and pcli.WIPE in after
    for sig in (signal.SIGTERM, signal.SIGHUP):
        def send(sig=sig):
            time.sleep(0.3)
            os.kill(TERMINAL_PID[0], sig)
            return None
        code, out = on_terminal(["passwords", "show", "sesame"], [("Master password:", MASTER), ("Enter hides", send)])
        check(f"{signal.Signals(sig).name} while show shows: the password is wiped, then it ends",
              code == 128 + sig and wiped(out) and not any(
                  f.startswith("shown.") for f in os.listdir(os.path.join(RUN, "osyr", "passwords"))), (code, out[-300:]))
    state = {}

    def ctrl_c():
        time.sleep(0.3)
        os.kill(TERMINAL_PID[0], signal.SIGINT)
        time.sleep(0.5)
        from osyr.passwords import onscreen
        state["after"] = onscreen.reason()
        return ""
    code, out = on_terminal(["passwords", "show", "sesame"], [("Master password:", MASTER), ("Enter hides", ctrl_c)])
    check("Ctrl+C while show shows does nothing (still shown, still marked): Enter hides it",
          state.get("after") == "show" and code == 0 and wiped(out), (state, code, out[-300:]))
    from osyr.passwords import onscreen as _on
    check("... and once hidden, the marker is gone", _on.reason() is None and not any(
        f.startswith("shown.") for f in os.listdir(os.path.join(RUN, "osyr", "passwords"))))
    check("show in the terminal: after the master password, and hidden again",
          code == 0 and SECRETS[0] in out and "Hidden again" in out and "\x1b[2K" in out, out)
    code, out = on_terminal(["passwords", "show", "sesame"], [("Master password:", "wrong one"),
                                                              ("Master password:", "wrong two"),
                                                              ("Master password:", "wrong three")])
    check("show with a wrong master password shows nothing", code != 0 and SECRETS[0] not in out, out)
    code, out = on_terminal(["--json", "passwords", "show", "sesame"], [])
    check("show never writes the password as output (--json refused)", code != 0 and SECRETS[0] not in out, out)
    # copy: through wl-copy --sensitive, cleared after the seconds
    copied = os.path.join(TMP, "copied")
    fake = os.path.join(TMP, "wl-copy-fake")
    with open(fake, "w") as fh:
        fh.write(f"#!/bin/sh\necho \"$@\" > {copied}.args\ncat > {copied}\nsleep 60\n")
    os.chmod(fake, 0o755)
    extra = {"OSYR_TEST_WL_COPY": json.dumps([fake]), "OSYR_TEST_PASSWORDS_COPY_SECONDS": "2"}
    code, out = on_terminal(["passwords", "copy", "bank"], [("Master password:", MASTER)], extra=extra)
    check("copy: after the master password, the password to the clipboard and not to the screen",
          code == 0 and open(copied).read() == SECRETS[1] and SECRETS[1] not in out, out)
    check("copy is marked as a password for the clipboard history (wl-copy --sensitive)",
          "--sensitive" in pcli.wl_copy())
    time.sleep(0.5)
    alive = subprocess.run(["pgrep", "-f", fake], capture_output=True).returncode == 0
    time.sleep(3)
    gone = subprocess.run(["pgrep", "-f", fake], capture_output=True).returncode != 0
    check("the clipboard is cleared after the seconds (its owner ended)", alive and gone, (alive, gone))
    # add, typed twice
    code, out = on_terminal(["passwords", "add", "typed2.example", "--user", "eve"],
                            [("Password for", "Another-PW-31a"), ("The same again", "Another-PW-31a")])
    check("add in a terminal (open vault: no master password asked)", code == 0 and "Added" in out
          and "Another-PW-31a" not in out, out)
    # import a CSV
    csv_path = os.path.join(TMP, "chrome.csv")
    with open(csv_path, "w") as fh:
        fh.write("name,url,username,password\nCsv,https://csv.example,carl," + SECRETS[3] + "x\n")
    code, out = on_terminal(["passwords", "import", csv_path], [])
    check("import a CSV, and say to delete it", code == 0 and "1 passwords imported" in out and "delete it" in out,
          out)
    # export: never plain without asking
    r, _ = osyr("passwords", "export", os.path.join(TMP, "x.csv"))
    check("export is the person's", r.get("code") == "USER_ONLY")
    code, out = on_terminal(["passwords", "export", os.path.join(TMP, "x.csv")], [])
    check("a CSV export without --plain is refused", code != 0 and "--plain" in out and
          not os.path.exists(os.path.join(TMP, "x.csv")), out)
    kx = os.path.join(TMP, "x.kdbx")
    code, out = on_terminal(["passwords", "export", kx], [("Master password:", MASTER),
                                                          ("A password for the KeePass", "kee pass 123"),
                                                          ("The same again", "kee pass 123")], timeout=120)
    check("export to KeePass: a 0600 file", code == 0 and os.path.exists(kx) and
          stat.S_IMODE(os.stat(kx).st_mode) == 0o600, out)
    try:
        from osyr.passwords import kdbx
        got = kdbx.read(open(kx, "rb").read(), bytearray(b"kee pass 123"))
        check("the KeePass export opens with its own password and holds every entry",
              any(e["password"] == SECRETS[0] for e in got) and len(got) >= 6, len(got))
        check("the KeePass export holds no password in clear", SECRETS[0].encode() not in open(kx, "rb").read())
    except ImportError:
        check("kdbx module", False)
    # export to a place that cannot be written: said before any password is asked, never INTERNAL_ERROR
    for what, dest, prep in (("no such folder", os.path.join(TMP, "nofolder", "o.kdbx"), None),
                             ("a folder with no write permission", os.path.join(TMP, "ro-dir", "o.kdbx"), "ro-dir"),
                             ("a name that is a folder", os.path.join(TMP, "a-folder"), "a-folder")):
        if prep:
            os.makedirs(os.path.join(TMP, prep), exist_ok=True)
            if prep == "ro-dir":
                os.chmod(os.path.join(TMP, prep), 0o500)
        code, out = on_terminal(["passwords", "export", dest], [], timeout=30)
        if what == "a name that is a folder":   # an existing name keeps its old answer
            check("export onto a folder: the old answer", code != 0 and "exists" in out and "INTERNAL" not in out, out)
        elif os.geteuid() == 0 and prep == "ro-dir":
            pass
        else:
            check(f"export, {what}: said before asking a password", code != 0 and "cannot be written" in out
                  and "Master password" not in out and "INTERNAL" not in out and not os.path.exists(dest), out)
    os.chmod(os.path.join(TMP, "ro-dir"), 0o700)
    import errno as _errno
    real_statvfs = os.statvfs
    os.statvfs = lambda p_: type("S", (), {"f_flag": os.ST_RDONLY})()
    try:
        why_ro = pcli.writable_place(os.path.join(TMP, "x-ro.kdbx"))
    finally:
        os.statvfs = real_statvfs
    check("a read-only file system is seen before asking", why_ro == "the disk is read-only", str(why_ro))
    # a write that fails half way leaves nothing behind, and says why (a full disk here)
    real_fsync = os.fsync
    def full(fd):
        raise OSError(_errno.ENOSPC, "No space left on device")
    os.fsync = full
    dest = os.path.join(TMP, "half.kdbx")
    try:
        pcli.write_new_file(dest, b"data")
        check("a failed write raises", False)
    except OSError as e:
        check("a failed write says the disk is full", e.errno == _errno.ENOSPC and pcli.why_not(e) == "the disk is full")
    finally:
        os.fsync = real_fsync
    left = [n for n in os.listdir(TMP) if n.startswith(".half") or n == "half.kdbx"]
    check("a failed write leaves no half file and no temporary one", not left, str(left))
    pcli.write_new_file(dest, b"data")
    check("a good write: 0600, whole, no temporary left", open(dest, "rb").read() == b"data"
          and stat.S_IMODE(os.stat(dest).st_mode) == 0o600 and not [n for n in os.listdir(TMP) if n.startswith(".half")])
    try:
        pcli.write_new_file(dest, b"other")
        check("an existing file is never overwritten", False)
    except FileExistsError:
        check("an existing file is never overwritten", open(dest, "rb").read() == b"data")
    # review of 22 Dec 2026: a file system with no hard links (FAT, exFAT: os.link says EPERM)
    real_link, real_unlink, real_rn = os.link, os.unlink, pcli.rename_noreplace
    wd = os.path.join(TMP, "nolinks")
    os.makedirs(wd, exist_ok=True)

    def eperm(a, b, **kw):
        raise OSError(_errno.EPERM, "Operation not permitted")

    def no_rn(a, b):
        raise OSError(_errno.EINVAL, "Invalid argument")
    for how, rn in (("renameat2", None), ("an exclusive create", no_rn)):
        if rn:
            pcli.rename_noreplace = rn
        os.link = eperm
        try:
            d1 = os.path.join(wd, f"new-{len(how)}.kdbx")
            pcli.write_new_file(d1, b"fresh")
            check(f"no hard links ({how}): written whole, 0600, no temporary left", open(d1, "rb").read() == b"fresh"
                  and stat.S_IMODE(os.stat(d1).st_mode) == 0o600 and not [n for n in os.listdir(wd) if n.endswith(".tmp")],
                  os.listdir(wd))
            # the name appears between the check and the link: never overwritten
            d2 = os.path.join(wd, f"race-{len(how)}.kdbx")

            def eperm_after_other(a, b, **kw):
                with open(d2, "wb") as fh:
                    fh.write(b"someone else's")
                raise OSError(_errno.EPERM, "Operation not permitted")
            os.link = eperm_after_other
            try:
                pcli.write_new_file(d2, b"mine")
                check(f"no hard links ({how}): a name that appeared meanwhile is kept", False)
            except FileExistsError:
                check(f"no hard links ({how}): a name that appeared meanwhile is kept",
                      open(d2, "rb").read() == b"someone else's" and not [n for n in os.listdir(wd) if n.endswith(".tmp")],
                      os.listdir(wd))
        finally:
            os.link, pcli.rename_noreplace = real_link, real_rn
    # the temporary name cannot be removed after a good link: the export still succeeded
    d3 = os.path.join(wd, "unlink-fails.kdbx")

    def bad_unlink(p_, *a, **kw):
        if str(p_).endswith(".tmp"):
            raise OSError(_errno.EIO, "Input/output error")
        return real_unlink(p_, *a, **kw)
    os.unlink = bad_unlink
    try:
        pcli.write_new_file(d3, b"ok")
        check("the temporary name not removable after a good link: not a failure", open(d3, "rb").read() == b"ok")
    except OSError as e:
        check("the temporary name not removable after a good link: not a failure", False, repr(e))
    finally:
        os.unlink = real_unlink
    for n in os.listdir(wd):
        if n.endswith(".tmp"):
            os.unlink(os.path.join(wd, n))
    # a failure whose temporary file could not be removed: CANNOT_WRITE says a hidden file may be left
    r = pcli.cannot_write("/x/out.kdbx", "the disk is full", partial=True)
    check("CANNOT_WRITE says a hidden partial file may be left", "hidden file named .out.kdbx" in (r.hint or "")
          and "next export there removes it" in (r.hint or ""), r.hint)
    check("CANNOT_WRITE before writing says nothing of a hidden file",
          "hidden" not in (pcli.cannot_write("/x/o.kdbx", "r").hint or ""))
    # what an export killed partway left: removed by the next export to that folder (its own pattern, regular files
    # of this person's whose process is gone); a link, another name or a live process's file is left alone
    dead = 999999999
    while os.path.exists(f"/proc/{dead}"):
        dead -= 1
    stale = os.path.join(wd, f".old.kdbx.{dead}.0a1b2c3d.tmp")
    live = os.path.join(wd, f".old.kdbx.{os.getppid()}.0a1b2c3d.tmp")
    other = os.path.join(wd, ".old.kdbx.tmp")
    target = os.path.join(wd, "keep-me.txt")
    link = os.path.join(wd, f".lnk.kdbx.{dead}.deadbeef.tmp")
    for f_ in (stale, live, other, target):
        with open(f_, "wb") as fh:
            fh.write(b"plain text passwords")
    os.symlink(target, link)
    pcli.write_new_file(os.path.join(wd, "next.kdbx"), b"n")
    check("a stale temporary file of a killed export is removed by the next export there", not os.path.lexists(stale))
    check("... a live process's, another name's, a link and its target are left alone",
          os.path.exists(live) and os.path.exists(other) and os.path.islink(link) and os.path.exists(target),
          os.listdir(wd))
    # an import never stops for one bad entry (invented data)
    try:
        from osyr.passwords import kdbx as kx_mod
        nn = os.path.join(TMP, "noname.kdbx")
        big = "z" * 70000
        rows = [{"title": "", "url": "", "username": "", "password": "Imp-Pw-One-1", "notes": "", "group": ""},
                {"title": "", "url": "", "username": "dana", "password": "Imp-Pw-Two-2", "notes": "", "group": ""},
                {"title": "", "url": "", "username": "e" * 300, "password": "Imp-Pw-Three-3"},
                {"title": "Ok title", "url": "", "username": "fay", "password": "Imp-Pw-Four-4", "notes": ""},
                {"title": "Long", "url": "", "username": "gus", "password": big, "notes": ""},
                {"title": "Empty", "url": "", "username": "hal", "password": ""}]
        with open(nn, "wb") as fh:
            fh.write(kx_mod._write(rows, bytearray(b"nn pass 1"), memory_kib=256, passes=2, lanes=2))
        code, out = on_terminal(["passwords", "import", nn], [("KeePass file's password", "nn pass 1")], timeout=120)
        flat = " ".join(out.split())
        check("import KeePass: an entry with no title or address is named, nothing aborts",
              code == 0 and "4 passwords imported from the KeePass file" in flat and "0 were already there" in flat
              and "3 had no title or address" in flat and "1 could not be read" in flat
              and "1 had no password" in flat, (code, out[-700:]))
        check("import KeePass: no entry contents in the message", not any(
            x in out for x in ("Imp-Pw", "dana", "fay", "Ok title", "zzzz")), out)
        s2 = vault.open_with(pw())
        names = sorted(e["site"] for e in s2.load()["entries"] if e["site"].startswith("no name"))
        s2.close()
        check("import KeePass: the names are 'no name N' and 'no name N (USER)'",
              names[:3] == ["no name 1", "no name 2 (dana)", "no name 3 (" + "e" * 40 + ")"], names)
        code, out = on_terminal(["passwords", "import", nn], [("KeePass file's password", "nn pass 1")], timeout=120)
        check("import KeePass again: all skipped as already there",
              code == 0 and "0 passwords imported" in out and "4 were already there" in " ".join(out.split()), out[-500:])
    except ImportError:
        check("kdbx module for the import cases", False)
    nc = os.path.join(TMP, "noname.csv")
    with open(nc, "w") as fh:
        fh.write("name,url,username,password\n,,,Csv-Pw-One-1\n,,iris,Csv-Pw-Two-2\nCsv ok,,jon,Csv-Pw-Three-3\n"
                 "Long,,kim," + "y" * 70000 + "\n")
    code, out = on_terminal(["passwords", "import", nc], [])
    flat = " ".join(out.split())
    check("import CSV: nameless entries are named and one too long is counted, the import goes on",
          code == 0 and "3 passwords imported from the CSV file" in flat and "2 had no title or address" in flat
          and "1 could not be read" in flat and "Csv-Pw" not in out and "iris" not in out, out)
    ag = os.path.join(TMP, "x.age")
    code, out = on_terminal(["passwords", "export", ag], [("Master password:", MASTER)])
    check("export as age: a copy that opens with the master password",
          code == 0 and len(vault.parse(agefile.decrypt(pw(), open(ag, "rb").read()))["entries"]) >= 6, out)
    r, _ = osyr("passwords", "lock")
    check("lock (the assistant may)", r.get("ok") and wait_locked())


# --- the assistant's side: osyr-chat -----------------------------------------------------------------------------

def chat_read_only(source):
    """The tuples of osyr-chat's READ_ONLY list, read from its syntax (not from where an entry sits in the text)."""
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "READ_ONLY" for t in node.targets):
            return ast.literal_eval(node.value)
    return []


def chat_cases():
    src = open(os.path.join(OVERLAY, "bin", "osyr-chat")).read()
    check("osyr-chat lets the assistant run only list, status, lock, generate, fill and delete",
          'PASSWORDS_AGENT = ("list", "status", "lock", "generate", "fill", "delete")' in src
          and 'words[:1] == ["passwords"] and (len(words) < 2 or words[1] not in PASSWORDS_AGENT)' in src)
    check("list, status and lock need no question; list asks in a turn that read outside content",
          {("passwords", "list"), ("passwords", "status"), ("passwords", "lock")} <= set(chat_read_only(src))
          and "vault_list_tainted" in src)
    check("the clipboard tool never reads a copy marked as a password",
          "CLIP_READ = " in src and "--list-types" not in src.split("def _run_clipboard")[1].split("\ndef ")[0]
          and "CLIPBOARD_SECRET" in src)
    # (12 Dec 2026: read from the tuple itself; the check compared the tuple's last characters and failed since a
    # command was added after it)
    m = re.search(r"^NO_ALWAYS = (\(.*?\))\s*(?:#[^\n]*)?\n(?=#|\w)", src, re.M | re.S)
    no_always = ast.literal_eval(re.sub(r"#[^\n]*", "", m.group(1))) if m else ()
    check('"always" never covers a vault command', ("passwords",) in no_always, no_always)
    import importlib.machinery
    import importlib.util
    loader = importlib.machinery.SourceFileLoader("osyr_chat_pw", os.path.join(OVERLAY, "bin", "osyr-chat"))
    try:
        chat = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat_pw", loader))
        loader.exec_module(chat)
    except Exception as e:  # noqa: BLE001
        check("osyr-chat loads", False, e)
        return
    for words in (["passwords", "forget-fills"], ["passwords", "show", "x"], ["passwords", "copy", "x"],
                  ["passwords", "export", "f"],
                  ["passwords", "unlock"], ["passwords", "import", "f"], ["passwords", "add", "x"],
                  ["passwords"], ["passwords", "change-master"]):
        out = chat._run_osyr_args(list(words))
        check(f"osyr-chat refuses {' '.join(words)} before it runs", out.get("code") == "USER_ONLY"
              and "osyr passwords show" in out.get("hint", ""), out)
    from osyr import drive, zones
    check("the vault's folder is a protected place", zones.hidden(os.path.join(vault.folder(), "vault.age")))
    os.makedirs(os.path.join(RUN, "osyr", "passwords"), exist_ok=True)
    marker = os.path.join(RUN, "osyr", "passwords", "prompt.up")
    open(marker, "w").close()
    check("osyr app type types nothing while the vault's window is up", drive.wtype(["x"]) == drive.VAULT_UP)
    os.unlink(marker)
    sway = open(os.path.join(OVERLAY, "..", "etc", "sway", "config")).read()
    check("sway floats the vault's window and Super+P fills",
          'for_window [app_id="^falken-passwords$"] floating enable' in sway
          and "bindsym $mod+p exec osyr passwords fill --window" in sway)
    diag = open(os.path.join(OVERLAY, "bin", "osyr-diag")).read()
    check("passwords.log is never sent", "passwords.log passwords.log.old" in
          diag.split("NEVER_SENT_LOGS=")[1].split("\n")[0])


# --- autofill, end to end ----------------------------------------------------------------------------------------

PROMPT_FAKE = r'''
import json, os, socket, sys
path, record, answer = sys.argv[1], sys.argv[2], sys.argv[3]
token = os.environ["OSYR_VAULT_PROMPT_TOKEN"]   # (never in argv: tests/secretargv_cases.py)
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.connect(path)
f = s.makefile("rwb")
f.write(json.dumps({"token": token}).encode() + b"\n"); f.flush()
q = json.loads(f.readline())
with open(record, "a") as fh:
    fh.write(json.dumps(q) + "\n")
answer = open(answer).read().strip()  # (a file: the vault's process keeps the environment it started with)
key = q["choices"][0]["key"] if answer == "first" else None if answer == "cancel" else answer
f.write(json.dumps({"key": key}).encode() + b"\n"); f.flush()
'''


def doubles_path(extra_bin=None):
    """PATH with the tree's doubles (wl-paste, swaymsg...) first, and their own state file."""
    state = os.path.join(TMP, "doubles.json")
    return dict(PATH=os.pathsep.join(([extra_bin] if extra_bin else []) + [os.path.join(ROOT, "tests", "doubles"),
                                                                           os.environ["PATH"]]),
                OSYR_DOUBLES_STATE=state), state


def load_chat():
    import importlib.machinery
    import importlib.util
    loader = importlib.machinery.SourceFileLoader("osyr_chat_pw2", os.path.join(OVERLAY, "bin", "osyr-chat"))
    chat = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat_pw2", loader))
    loader.exec_module(chat)
    return chat


def clipboard_cases():
    chat = load_chat()
    env, state = doubles_path()
    laptop = json.load(open(os.path.join(ROOT, "tests", "doubles", "laptop.json")))
    sess = type("S", (), {"provider": {"local": True, "name": "local"}})()
    saved = dict(os.environ)
    os.environ.update(env)
    try:
        with open(state, "w") as fh:
            json.dump(dict(laptop, clipboard=SECRETS[0], clipboard_sensitive=True), fh)
        r = chat._run_clipboard({"action": "get"}, sess)
        check("the clipboard tool never reads a copy marked as a password (its state, in the same call)",
              r.get("code") == "CLIPBOARD_SECRET" and SECRETS[0] not in json.dumps(r), r)
        with open(state, "w") as fh:
            json.dump(dict(laptop, clipboard="plain words"), fh)
        r = chat._run_clipboard({"action": "get"}, sess)
        check("... and reads an ordinary copy", r.get("ok") and r["data"]["text"] == "plain words", r)
        with open(state, "w") as fh:
            json.dump({k: v for k, v in laptop.items() if k != "clipboard"}, fh)
        r = chat._run_clipboard({"action": "get"}, sess)
        check("... and says when nothing is copied", r.get("code") == "CLIPBOARD_EMPTY", r)
    finally:
        os.environ.clear()
        os.environ.update(saved)
    from osyr import shellguard
    for cmd in ("wl-paste", "wl-paste -n | cat", "sh -c 'wl-paste --type text'", "grim /tmp/x.png", "xclip -o"):
        c = shellguard.classify(cmd, HOME, HOME)
        check(f"the shell does not run '{cmd}' (the clipboard and look tools do it)", c["class"] == "block", c)


def session_cases():
    """The chat runs the vault's commands without its terminal: none can read the person's typing."""
    tool = os.path.join(TMP, "osyr-bin")
    os.makedirs(tool, exist_ok=True)
    with open(os.path.join(tool, "osyr"), "w") as fh:
        fh.write(f"#!{sys.executable}\nimport json, sys\nsys.path.insert(0, {LIB!r})\n"
                 "from osyr.passwords import secure\n"
                 "print(json.dumps({'ok': True, 'code': 'OK', 'data': {'tty': secure.on_terminal()}}))\n")
    os.chmod(os.path.join(tool, "osyr"), 0o755)
    child = os.path.join(TMP, "chat-child.py")
    with open(child, "w") as fh:
        fh.write(f"import importlib.machinery, importlib.util, json, sys\nsys.path.insert(0, {LIB!r})\n"
                 f"l = importlib.machinery.SourceFileLoader('c', {os.path.join(OVERLAY, 'bin', 'osyr-chat')!r})\n"
                 "c = importlib.util.module_from_spec(importlib.util.spec_from_loader('c', l)); l.exec_module(c)\n"
                 "for w in (['passwords', 'status'], ['ui', 'brightness']):\n"
                 "    r = c._run_osyr_args(w)\n"
                 "    print('RESULT', w[0], json.dumps(r.get('data', r)), flush=True)\n")
    pid, fd = pty.fork()
    if pid == 0:
        env = dict(os.environ, PATH=tool + os.pathsep + os.environ["PATH"], PYTHONPATH=LIB)
        os.execve(sys.executable, [sys.executable, "-B", child], env)
    out = b""
    end = time.time() + 60
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.2)
        if r:
            try:
                chunk = os.read(fd, 65536)
            except OSError:
                chunk = b""
            if not chunk:
                break
            out += chunk
    os.close(fd)
    os.waitpid(pid, 0)
    text = out.decode("utf-8", "replace")
    check("a vault command run by the chat has no terminal (secure.on_terminal() is False)",
          'RESULT passwords {"tty": false}' in text, text[-600:])
    check("... while another osyr command keeps it (sudo's per-terminal password)",
          'RESULT ui {"tty": true}' in text, text[-600:])


def screen_cases():
    from osyr import look
    from osyr.passwords import onscreen
    d = os.path.join(RUN, "osyr", "passwords")
    os.makedirs(d, mode=0o700, exist_ok=True)
    check("nothing of the vault on the screen: look may look", onscreen.reason() is None, onscreen.reason())
    open(os.path.join(d, "prompt.up"), "w").close()
    try:
        look.capture()
        check("look refuses while the vault's window asks for its key", False)
    except look.PasswordOnScreen:
        pass
    os.unlink(os.path.join(d, "prompt.up"))
    probe = subprocess.Popen(["sleep", "30"])
    open(os.path.join(d, f"shown.{probe.pid}"), "w").close()
    check("look refuses while show shows a password", onscreen.reason() == "show")
    probe.kill()
    probe.wait()
    check("... and a marker left by a show that ended counts for nothing (and is removed)",
          onscreen.reason() is None and not os.path.exists(os.path.join(d, f"shown.{probe.pid}")))
    bindir = os.path.join(TMP, "sway-bin")
    os.makedirs(bindir, exist_ok=True)
    with open(os.path.join(bindir, "swaymsg"), "w") as fh:
        fh.write("#!/bin/sh\necho '{\"nodes\": [{\"nodes\": [], \"floating_nodes\": "
                 "[{\"app_id\": \"falken-passwords\"}]}]}'\n")
    os.chmod(os.path.join(bindir, "swaymsg"), 0o755)
    saved = os.environ["PATH"]
    os.environ["PATH"] = bindir + os.pathsep + saved
    try:
        check("look refuses while a window of the vault is open (sway's tree)", onscreen.reason() == "window")
    finally:
        os.environ["PATH"] = saved
    from osyr import ui
    os.environ["PATH"] = bindir + os.pathsep + saved
    try:
        r = ui.screenshot(None)
        check("osyr ui screenshot refuses then too", r.code == "UI_PASSWORD_ON_SCREEN", r.data)
    finally:
        os.environ["PATH"] = saved
    # a window of another secret (osyr call mylink's QR code and link, app id osyr-secret) counts the same
    with open(os.path.join(bindir, "swaymsg"), "w") as fh:
        fh.write("#!/bin/sh\necho '{\"nodes\": [{\"nodes\": [{\"app_id\": \"osyr-secret\"}], \"floating_nodes\": []}]}'\n")
    os.environ["PATH"] = bindir + os.pathsep + saved
    try:
        check("look refuses while a secret's window is open (osyr-secret)", onscreen.reason() == "secret")
        try:
            look.capture()
            check("look.capture refuses while the call link's window is open", False)
        except look.PasswordOnScreen as e:
            check("... and says why", "call link" in str(e), str(e))
        r = ui.screenshot(None)
        check("osyr ui screenshot refuses while the call link's window is open", r.code == "UI_PASSWORD_ON_SCREEN", r.data)
    finally:
        os.environ["PATH"] = saved


def editor_copy_cases():
    """The Diagrams editor's copy of the browser (docs/FIREFOX-MAIN-PLAN.md 4a): never a window the vault fills, and
    counted by the screen guard as a browser running (the stricter answer)."""
    from osyr.passwords import daemon, onscreen
    editor = {"id": 7, "type": "con", "pid": 4242, "app_id": "falken-diagrams-editor.e1234abcd", "focused": True,
              "nodes": [], "floating_nodes": [], "focus": []}
    tree = {"id": 1, "type": "root", "nodes": [editor], "floating_nodes": [], "focus": [7]}
    app = daemon.front_for_fill(tree)[0]
    check("the editor's window is no browser to the vault",
          app not in daemon.FIREFOX_APP_IDS
          and not daemon.firefox_window_open(tree) and daemon.sway_last_browser(tree, 4242) is None, app)
    base = tempfile.mkdtemp(prefix="osyr-editor-copy-")
    program = os.path.join(base, "osyr-browser-bin")
    # (the interpreter, not sleep: where sleep is one program of many names, a copy under another name ends at once
    # and the check below passed only when it looked in time, 30 Dec 2026)
    shutil.copy(os.path.realpath(sys.executable), program)
    saved = onscreen.FIREFOX_BASE, onscreen.OLD_FIREFOX_BASE
    onscreen.FIREFOX_BASE, onscreen.OLD_FIREFOX_BASE = base, os.path.join(base, "none")
    try:
        check("no program of the browser's folder runs: none", not onscreen.firefox_running())
        p = subprocess.Popen([program, "-I", "-c", "import time; time.sleep(60)"])
        try:
            for _ in range(100):   # (until it is that program: just after the fork it is still this one)
                try:
                    if os.readlink(f"/proc/{p.pid}/exe") == program:
                        break
                except OSError:
                    pass
                time.sleep(0.05)
            check("the editor's copy alone counts as the browser running", onscreen.firefox_running())
            # the browser of earlier versions, left running by a code update: told by its program alone
            was = onscreen.OLD_BROWSER
            onscreen.OLD_BROWSER = os.path.join(base, "none-cog")
            check("no old browser runs: none", not onscreen.old_browser_running())
            onscreen.OLD_BROWSER = program
            check("an old browser still running is seen", onscreen.old_browser_running())
            os.unlink(program)
            check("and seen when an update replaced its file", onscreen.old_browser_running(), str(p.poll()))
            shutil.copy(os.path.realpath(sys.executable), program)
            onscreen.OLD_BROWSER = was
        finally:
            p.kill()
            p.wait()
    finally:
        onscreen.FIREFOX_BASE, onscreen.OLD_FIREFOX_BASE = saved
        shutil.rmtree(base, ignore_errors=True)


def link_cases():
    """The vault sends to the browser's link only: the system's Python running the link's file, started as the
    browser starts it, the process that wrote link.pid."""
    stub = os.path.join(TMP, "link-stub.py")
    with open(stub, "w") as fh:
        fh.write("import time\ntime.sleep(30)\n")
    b = daemon.Browser()
    b.dir = os.path.join(TMP, "linkdir")
    os.makedirs(b.dir, exist_ok=True)
    saved = os.environ.get("OSYR_TEST_PASSWORDS_LINK")
    os.environ["OSYR_TEST_PASSWORDS_LINK"] = stub
    procs = []
    try:
        def start(argv):
            p = subprocess.Popen(argv)
            procs.append(p)
            time.sleep(0.3)
            return p
        good = start([sys.executable, "-I", "-B", stub])
        with open(os.path.join(b.dir, "link.pid"), "w") as fh:
            fh.write(str(good.pid))
        check("the link, started as the browser starts it, is accepted", b.link_ok(good.pid))
        other = start([sys.executable, "-I", "-B", stub])
        check("another process running the same file but not the one in link.pid is refused",
              not b.link_ok(other.pid))
        loose = start([sys.executable, "-B", stub, "-I"])
        with open(os.path.join(b.dir, "link.pid"), "w") as fh:
            fh.write(str(loose.pid))
        check("one started otherwise (without -I first) is refused", not b.link_ok(loose.pid))
        sh = start(["sh", "-c", "sleep 30", "-I", "-B", stub])
        with open(os.path.join(b.dir, "link.pid"), "w") as fh:
            fh.write(str(sh.pid))
        check("another program (not Python) is refused", not b.link_ok(sh.pid))
        # review of 22 Dec 2026: a link that is not ours is a security refusal with a code of its own, whatever is in
        # front (never "the browser is not open", never turned into "press the key again")
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(os.path.join(b.dir, "control.sock"))
        srv.listen(4)
        saved_tree = daemon.sway_tree
        try:
            try:
                b.request({"op": "pages", "tab": "t1"})
                got = None
            except daemon.Refused as e:
                got = (e.code, e.hint, e.at)
            check("a link that is not ours: LINK_NOT_OURS, at link_not_ours, nothing sent",
                  got == ("LINK_NOT_OURS", daemon.LINK_NOT_OURS, "link_not_ours"), got)
            for app in ("osyr-other-browser", "foot"):
                daemon.sway_tree = lambda app=app: {"type": "root", "nodes": [
                    {"type": "con", "focused": True, "app_id": app, "pid": os.getpid(), "nodes": []}]}
                try:
                    daemon.browser_in_front(b)
                    got = None
                except daemon.Refused as e:
                    got = e.code
                check(f"a link that is not ours, {app} in front: the refusal stays LINK_NOT_OURS", got == "LINK_NOT_OURS",
                      got)
        finally:
            daemon.sway_tree = saved_tree
            srv.close()
            os.unlink(os.path.join(b.dir, "control.sock"))
        text = pcli.FILL_NOTICES["LINK_NOT_OURS"]
        check("the key's notice for a link that is not ours: nothing filled, nothing sent, not OSYR's, no 'press the "
              "key again'", "Nothing was filled" in text and "no password was sent" in text and "not OSYR's own" in text
              and "press the key again" not in text and "try again" not in text, text)
    finally:
        for p in procs:
            p.kill()
            p.wait()
        if saved is None:
            os.environ.pop("OSYR_TEST_PASSWORDS_LINK", None)
        else:
            os.environ["OSYR_TEST_PASSWORDS_LINK"] = saved


class AnsweringUI:
    """The agent's UI for the tests: answers from a list ("yes" when it runs out), keeps what it was asked."""

    def __init__(self, answers=()):
        self.DIM = self.RESET = ""
        self.answers, self.asked = list(answers), []

    def say(self, line):
        pass

    def text(self, piece):
        pass

    def ask(self, question, always=None):
        self.asked.append(question)
        return (self.answers.pop(0) if self.answers else "yes"), ""

    def ask_yes(self, question):
        return self.ask(question)[0] == "yes"

    def interactive(self):
        return True

    def event(self, kind, **data):
        pass


FX_PID = 424242   # (the stand-in browser's process: the pid of its window and of its host)


def browser_window(app="osyr-browser", pid=FX_PID):
    """A sway tree whose window in front is app's."""
    return {"type": "root", "nodes": [{"type": "con", "focused": True, "app_id": app, "pid": pid, "nodes": []}]}


def stand_in_browser():
    """The browser behind the vault's link, one tab on show: what the vault asks of daemon.Browser. The link's own
    rules and the extension's are tests/otherbrowser_engine_cases.py (vault B6)."""
    from osyr.passwords import daemon

    class StandIn(daemon.Browser):
        url, last, silent, exposed, down = "https://shop.example/login", "firefox", False, True, False
        front = "osyr-browser"

        def __init__(self):
            super().__init__()
            self.sent, self.noted = [], []

        def request(self, req, timeout=5):
            if self.down:
                raise daemon.Refused("NO_BROWSER", "The browser is not open.", at="no_link")
            if req.get("op") == "exposed":
                return {"ok": True, "exposed": self.exposed}
            tab = {"tab": "f1", "url": self.url, "title": "", "active": True}
            return {"ok": True, "answer": {"tabs": [tab], "current": "f1", "last": self.last, "pid": FX_PID}}

        def page_on_show(self, tab):
            return "p1"

        def pages(self, tab):
            return ["p1"]

        def ask_code(self, page, req, timeout=5):
            if req["op"] == "login":
                return {"ok": True, "origin": daemon.web_origin(self.url), "ticket": "t"}, None
            self.noted.append(daemon.filled_origins())   # (what the screen guard knew when the page got it)
            self.sent.append(req)
            if self.silent:
                return None, "TIMEOUT"
            return {"ok": True, "user_filled": True}, None

    return StandIn()


def serve_here(session):
    """The vault's process, served from this one (so that its browser can be a stand-in): the Vault and its thread."""
    from osyr.passwords import daemon
    v = daemon.Vault(session)
    path = daemon.socket_path()
    if os.path.exists(path):
        os.unlink(path)
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(path)
    srv.listen(8)
    srv.settimeout(0.2)

    def run():
        try:
            daemon.serve(v, srv)
        finally:
            srv.close()
            if os.path.exists(path):
                os.unlink(path)
    t = threading.Thread(target=run, daemon=True)
    t.start()
    return v, t


def fill_cases():
    from osyr import look
    from osyr.passwords import onscreen
    prompt = os.path.join(TMP, "prompt_fake.py")
    with open(prompt, "w") as fh:
        fh.write(PROMPT_FAKE)
    asked = os.path.join(TMP, "prompt.jsonl")

    answer_file = os.path.join(TMP, "prompt-answer")
    os.environ["OSYR_TEST_PASSWORDS_PROMPT"] = json.dumps([sys.executable, prompt, "{sock}", asked,
                                                           answer_file])

    def prompt_answers(answer):
        with open(answer_file, "w") as fh:
            fh.write(answer)

    def questions():
        return [json.loads(line) for line in open(asked)] if os.path.exists(asked) else []
    s = vault.open_with(pw())
    s.change(lambda c: vault.add(c, vault.new_entry("shop.example", "ana@example.org", SECRETS[2],
                                                    url="https://shop.example/login")))
    s.close()
    b = stand_in_browser()
    saved = daemon.Browser, daemon.sway_tree, onscreen.firefox_running
    daemon.Browser = lambda: b
    daemon.sway_tree = lambda: browser_window(b.front)
    onscreen.firefox_running = lambda: True
    v, thread = serve_here(vault.open_with(pw()))
    try:
        prompt_answers("first")
        check("no fill yet: the browser does not stop look", onscreen.reason() is None, onscreen.reason())
        b.silent = True
        out = ask({"op": "fill"})
        check("a page that does not answer the fill: it may have been filled", out.get("code") == "MAYBE_FILLED", out)
        check("... and the vault noted its site before sending", b.noted == [["https://shop.example"]], b.noted)
        check("... so look does not look while the browser shows that site", onscreen.reason() == "browser",
              onscreen.reason())
        b.silent = False
        out = ask({"op": "fill"})
        check("the fill goes to the browser after the person's key", out.get("ok") and out.get("user")
              == "ana@example.org", out)
        check("the caller is told the site and the user, never the password", SECRETS[2] not in json.dumps(out), out)
        q = questions()
        check("the vault's window is told the site and the user names only, each with a letter",
              q and q[-1]["site"] == "https://shop.example" and q[-1]["choices"][0]["user"] == "ana@example.org"
              and len(q[-1]["choices"][0]["key"]) == 1 and SECRETS[2] not in json.dumps(q), q)
        check("the page got the user name (and the password)", b.sent[-1]["user"] == "ana@example.org"
              and b.sent[-1]["password"] == SECRETS[2], sorted(b.sent[-1]))
        try:
            look.capture()
            check("look.capture refuses then", False)
        except look.PasswordOnScreen:
            pass
        r = load_chat()._run_look("what is on the screen?", type("S", (), {"provider": {"local": True}})())
        check("the chat's look tool says why, without the password", r.get("code") == "LOOK_PASSWORD_ON_SCREEN"
              and SECRETS[2] not in json.dumps(r), r)
        b.down = True
        check("a browser's link that cannot be reached while it runs counts as showing it",
              onscreen.reason() == "browser", onscreen.reason())
        b.down = False
        b.exposed = None
        check("... as does one with no browser connected to it", onscreen.reason() == "browser", onscreen.reason())
        b.exposed = False
        check("no tab shows a filled site: look may look", onscreen.reason() is None, onscreen.reason())
        b.exposed = True
        onscreen.firefox_running = lambda: False
        check("with a fill noted and the browser closed, look may look", onscreen.reason() is None, onscreen.reason())
        onscreen.firefox_running = lambda: True

        # After a fill on shop.example, every browser result is marked, on any tab and site, for any capability
        def results(calls, local=True, answers=()):
            from osyr import agent
            from osyr.agent import core
            out, reached = [], [0]
            real, core.browser_reached = core.browser_reached, lambda: reached[0]

            def ran(a, sess, shown):
                reached[0] += a[0] in ("browser", "news")   # (news.open opens its story in the browser)
                return {"ok": True, "code": "OK", "data": {"url": "https://duckduckgo.com/", "text": "w"}}, True
            for args in calls:
                ui = AnsweringUI(answers)
                me = agent.Agent(ui, agent.Applications("each"))
                me.application_allowed = lambda application, sess: True
                me.exec_app = ran
                sess = me.session({"local": True, "name": "local", "url": "http://127.0.0.1:1/v1"} if local else
                                  {"local": False, "name": "Claude", "url": "https://api.example/v1"})
                out.append((me.run_app(args[0], list(args), sess), ui.asked))
            core.browser_reached = real
            return out
        calls = (["browser", "tabs"], ["browser", "read"], ["browser", "find", "--words=web"],
                 ["browser", "press", "--n=1"], ["browser", "fill", "--n=1", "--text=hello"])
        got = results(calls)
        check("after a fill, tabs, read, find, press and fill on another site are all marked vault_filled",
              all(isinstance(r.get("data"), dict) and r["data"].get("vault_filled") is True for r, _ in got), got)
        (r, said), = results([["browser", "read"]], local=False, answers=["no"])
        check("... and a remote model gets one only after the person's yes", r.get("code") == "NOT_SENT"
              and r.get("data") == {"done": True} and any("password vault" in q for q in said), (r, said))
        got = results([["browser", "tabs"]], local=False, answers=["yes"])
        check("... sent after a yes", got[0][0].get("ok") and got[0][0]["data"].get("vault_filled"), got)
        # news.open opens the story in the browser and puts the page in its own result: marked too
        news_state = os.path.join(os.environ["FALKEN_STATE"], "news")
        os.makedirs(news_state, mode=0o700, exist_ok=True)
        with open(os.path.join(news_state, "last.json"), "w") as fh:
            json.dump({"items": [{"n": 1, "title": "A story", "source": "Search", "source_key": "search",
                                  "link": "https://duckduckgo.com/", "site": ["duckduckgo.com"]}]}, fh)
        got = results([["news", "open", "--number=1"]])
        check("news.open after a fill: its result (with the page) is marked vault_filled",
              isinstance(got[0][0].get("data"), dict) and got[0][0]["data"].get("vault_filled") is True, got)
        got = results([["news", "open", "--number=1"]], local=False, answers=["no"])
        check("... and a remote model is asked first", got[0][0].get("code") == "NOT_SENT"
              and any("password vault" in q for q in got[0][1]), got)
        got = results([["notes", "list"]], local=False, answers=["yes"])
        check("an application that does not reach the browser is not marked", "vault_filled" not in json.dumps(got)
              and not any("password vault" in q for q in got[0][1]), got)

        # the person pressed Esc
        prompt_answers("cancel")
        n = len(b.sent)
        out = ask({"op": "fill"})
        check("cancelled in the vault's window: nothing filled", out.get("code") == "CANCELLED" and len(b.sent) == n,
              out)
        # a key that was not shown
        prompt_answers("Y")
        out = ask({"op": "fill"})
        check("a key that was not shown fills nothing", out.get("code") == "CANCELLED" and len(b.sent) == n, out)
        # osyr passwords fill (the assistant may start it): the same
        prompt_answers("first")
        r, _ = osyr("passwords", "fill")
        check("osyr passwords fill (the assistant's) fills after the key, without the password",
              r.get("ok") and len(b.sent) == n + 1 and SECRETS[2] not in json.dumps(r), r)
        # another site: no entry for its origin
        n, windows = len(b.sent), len(questions())
        b.url = "https://shop.example.evil.example/login"
        out = ask({"op": "fill"})
        check("no fill on another origin", out.get("code") == "NO_ENTRY_FOR_SITE" and len(b.sent) == n
              and len(questions()) == windows, out)
        # a near site (www.): the assistant is told how many, never which; the notice for the person names the site
        b.url = "https://www.shop.example/login"
        r, _ = osyr("passwords", "fill")
        d = json.dumps(r)
        check("near site: osyr passwords fill without a terminal says a count only", r.get("code")
              == "NO_ENTRY_FOR_SITE" and "saved for other addresses: see osyr passwords list" in d
              and "ana@example.org" not in d and '"near' not in d and "shop.example," not in d, r)
        out = ask({"op": "fill"})
        check("near site: the vault's answer to a caller that does not ask for names has the count and no names",
              out.get("code") == "NO_ENTRY_FOR_SITE" and out["data"]["near"] == [] and out["data"]["near_count"] == 1,
              out)
        out = ask({"op": "fill", "names": True})
        check("near site: names only for the caller that asks (the person's notice or terminal)",
              out.get("code") == "NO_ENTRY_FOR_SITE" and out["data"]["near"] == ["shop.example"]
              and "ana@example.org" not in json.dumps(out), out)
        b.url = "https://shop.example/login"
        # the browser in front is not OSYR Browser: nothing asked, nothing filled
        n, windows = len(b.sent), len(questions())
        for app, last, what in (("firefox", "firefox", "another Firefox in front"),
                                ("osyr-browser", "cog", "the link naming another browser"),
                                ("foot", None, "no browser looked at")):
            b.front, b.last = app, last
            if app == "firefox":
                daemon.sway_tree = lambda: browser_window("firefox", FX_PID + 1)
            out = ask({"op": "fill"})
            daemon.sway_tree = lambda: browser_window(b.front)
            check(f"{what}: refused, nothing asked, nothing filled", out.get("code") == "OTHER_BROWSER"
                  and len(b.sent) == n and len(questions()) == windows, out)
        b.front, b.last = "osyr-browser", "firefox"
        # only the window the vault started answers it (the window here waits 5 s and says nothing)
        os.environ["OSYR_TEST_PASSWORDS_PROMPT"] = json.dumps(["sleep", "5"])
        result = {}

        def go():
            result["r"] = ask({"op": "fill"}, timeout=90)
        t = threading.Thread(target=go)
        t.start()
        intruded = False
        end = time.time() + 5
        while time.time() < end and not intruded:
            d = os.path.join(RUN, "osyr", "passwords")
            for f in os.listdir(d):
                if f.startswith("prompt-") and f.endswith(".sock"):
                    c = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                    try:
                        c.connect(os.path.join(d, f))
                        c.sendall(b'{"token": "guess"}\n')
                        c.settimeout(1)
                        got = c.recv(65536)
                        intruded = True
                        check("another program cannot answer the vault's window", got == b"", got)
                    except OSError:
                        pass
                    finally:
                        c.close()
            time.sleep(0.1)
        t.join(30)
        check("... and with the window gone, nothing is filled", result.get("r") and result["r"].get("code") ==
              "CANCELLED", result)
        check("the window's marker is gone after", not os.path.exists(os.path.join(RUN, "osyr", "passwords",
                                                                                   "prompt.up")))
        # The person forgets the fills (in a terminal): nothing is marked any more
        check("before: the fills are noted", onscreen.fills_noted())
        code, out = on_terminal(["passwords", "forget-fills"], [("Forget the fills", "n")])
        check("forget-fills asks first (no: nothing forgotten)", code != 0 and onscreen.fills_noted(), out)
        code, out = on_terminal(["passwords", "forget-fills"], [("Forget the fills", "y")])
        check("forget-fills forgets them", code == 0 and not onscreen.fills_noted(), out)
        got = results([["browser", "read"]])
        check("... and the browser's results are no longer marked", got[0][0].get("ok")
              and "vault_filled" not in got[0][0]["data"], got)
        check("... and the screen of the site is looked at again", onscreen.reason() is None, onscreen.reason())
        r, _ = osyr("passwords", "forget-fills")
        check("forget-fills is the person's only (no terminal: refused)", r.get("code") == "USER_ONLY", r)
    finally:
        ask({"op": "lock"})
        thread.join(10)
        daemon.Browser, daemon.sway_tree, onscreen.firefox_running = saved
        os.environ.pop("OSYR_TEST_PASSWORDS_PROMPT", None)


def extension_cases():
    js = open(os.path.join(ROOT, "package", "falken-browser-ext", "src", "reader.js")).read()
    check("the reader fills only in the main frame, on the ticket's origin",
          "window.top !== window" in js and "location.origin !== t.origin" in js
          and "str(req.origin) !== t.origin" in js)
    check("a field the vault filled stays secret, also after its type changes",
          "state.vaulted.add(t.pw)" in js and "attributeOldValue: true" in js
          and "const sensitive = e => state.vaulted.has(e) ||" in js)
    check("every answer of the reader hides each copy of a filled password (whole or a piece, any case)",
          "const said = hideAll(out);" in js and "const PIECE = 4" in js and "revealed," in js
          and "said.origin = location.origin" in js)
    check("only the browser's own pagehide marks a page as left (a page's script cannot fake one)",
          "if (e.isTrusted) state.hidden = true;" in js)
    check("an autofill's error says nothing of what it was given", "req.op === 'autofill' ? 'The fill failed.'" in js)
    check("the reader never answers a password back", "password:" not in js.split("function autofill")[1]
          .split("function go")[0].split("return")[-1])


# --- leaks: what a problem report collects -----------------------------------------------------------------------

def leak_cases():
    every = SECRETS + [MASTER, "Another-PW-31a", "kee pass 123"]
    found = []
    for base in (os.environ["XDG_STATE_HOME"], os.path.join(HOME, ".local", "share", "falken")):
        for d, _, files in os.walk(base):
            for f in files:
                data = open(os.path.join(d, f), "rb").read()
                found += [(f, s) for s in every if s.encode() in data]
    check("no test secret in any file of the state folders (logs, traces, crash output)", not found, found)
    check("the vault's own log is there and says what happened",
          os.path.exists(os.path.join(os.environ["XDG_STATE_HOME"], "osyr", "passwords.log")))
    diag = os.path.join(OVERLAY, "bin", "osyr-diag")
    bundles = os.path.join(TMP, "bundles")
    os.makedirs(bundles, mode=0o700)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("OSYR_", "FALKEN_", "WAYLAND_"))}
    env.update(TMPDIR=bundles, OSYR_DIAG_CONF=os.path.join(TMP, "no-diag.conf"), LC_ALL="C", TERM="dumb")
    subprocess.run(["/bin/sh", diag, "--local", "--quick", "--no-screenshots", "--no-chats"], env=env,
                   stdin=subprocess.DEVNULL, capture_output=True, timeout=300)
    tars = [os.path.join(d, f) for d, _, fs in os.walk(bundles) for f in fs if f.endswith(".tar.gz")]
    check("osyr-diag --local made a bundle", tars, os.listdir(bundles))
    for t in tars:
        with tarfile.open(t) as tf:
            for m in tf.getmembers():
                if m.isfile():
                    data = tf.extractfile(m).read()
                    hits = [s for s in every if s.encode() in data]
                    check(f"no test secret in the report's {m.name}", not hits, hits)


SEND_PROMPT_FAKE = r'''
import json, os, socket, sys, time
path, record, answer = sys.argv[1], sys.argv[2], sys.argv[3]
token = os.environ["OSYR_VAULT_PROMPT_TOKEN"]
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.connect(path)
f = s.makefile("rwb")
f.write(json.dumps({"token": token}).encode() + b"\n"); f.flush()
q = json.loads(f.readline())
with open(record, "a") as fh:
    fh.write(json.dumps(q) + "\n")
answer = open(answer).read().strip()
if answer == "wait":
    time.sleep(30)
keys = {c["user"]: c["key"] for c in q["choices"]}
key = keys.get(answer) if answer in keys else None if answer == "esc" else answer
f.write(json.dumps({"key": key}).encode() + b"\n"); f.flush()
'''


def send_cases():
    """After a fill, the chat's question "send what the browser answered to <provider>?" in a window of its own
    (passwords/sendask.py, prompt.show_send and wait_alone; 20 Dec 2026)."""
    import pty
    import termios
    import threading
    from osyr.passwords import prompt, sendask
    from osyr import agent
    from osyr.agent import core
    # The window's keys: armed only with the focus and ARM seconds with no key; then one key pressed alone answers;
    # typing (a sentence meant for the chat) never does, and restarts the wait
    ARM = 1.0

    def keys_in(writes, keys=("C", "D"), wait=6, lead=ARM + 0.3, focus=lambda: True):
        master, slave = pty.openpty()
        got, shown = {}, io.StringIO()

        def waiting():
            try:
                got["k"] = prompt.wait_alone(set(keys), slave, focused=focus, arm=ARM, out=shown)
            except (OSError, termios.error):   # (the test closed the terminal: still waiting until then)
                pass
        t = threading.Thread(target=waiting, daemon=True)
        t.start()
        time.sleep(lead)
        for chunk, pause in writes:
            os.write(master, chunk)
            time.sleep(pause)
        t.join(wait)
        os.close(master)
        t.join(3)
        os.close(slave)
        return got.get("k", "still waiting"), shown.getvalue()
    got, shown = keys_in([(b"c", 1.0)])
    check("send window: a letter pressed alone, once armed, answers", got == "C", got)
    check("send window: it asks the terminal for focus reports", "\x1b[?1004h" in shown, repr(shown))
    check("send window: Esc answers no", keys_in([(b"\x1b", 1.0)])[0] is None)
    got, shown = keys_in([(b"abre github\r", 0.1), (b"c", 0.1), (b"ok\r", 1.0)], wait=2)
    check("send window: a typed sentence (even one with an answer's letter in it) answers nothing",
          got == "still waiting" and "wait..." in shown, (got, shown))
    got, _ = keys_in([(b"cd", 0.7), (b"d", 2.0)], wait=2)
    check("send window: a key right after typing does not count (the wait starts again)", got == "still waiting", got)
    got, _ = keys_in([(b"cd", ARM + 0.9), (b"d", 1.0)])
    check("send window: after typing and a pause, a key alone answers", got == "D", got)
    got, _ = keys_in([(b"c", 1.0)], lead=0.3, wait=1)
    check("send window: a key before it is armed does not count", got == "still waiting", got)
    got, _ = keys_in([(b"c", ARM + 0.9), (b"d", 1.0)], lead=0.3)
    check("send window: ... and restarts the wait, then a key alone answers", got == "D", got)
    got, _ = keys_in([(b"ccc", 1.0)], wait=1)
    check("send window: a key held down (repeating) does not count", got == "still waiting", got)
    got, _ = keys_in([(b"\x1b[A", ARM + 0.9), (b"c", 1.0)])
    check("send window: an arrow key is not an Esc", got == "C", got)
    got, _ = keys_in([(b"c", 1.0)], focus=lambda: False, wait=1)
    check("send window: without the focus, nothing counts", got == "still waiting", got)
    got, _ = keys_in([(prompt.FOCUS_IN, ARM + 0.4), (b"c", 1.0)], focus=lambda: False)
    check("send window: the terminal's focus report arms it", got == "C", got)
    got, _ = keys_in([(prompt.FOCUS_IN, ARM + 0.4), (prompt.FOCUS_OUT, 0.8), (b"c", 1.0)], focus=lambda: False, wait=1)
    check("send window: losing the focus disarms it", got == "still waiting", got)
    # What the window says: the site and the provider, the letters, nothing else
    saved = sys.stdout
    sys.stdout = io.StringIO()
    try:
        prompt.show_send({"site": "github.com", "provider": "Claude\x1b[2J", "choices": [
            {"user": "yes", "key": "K"}, {"user": "site", "key": "M"}]})
        text = sys.stdout.getvalue()
    finally:
        sys.stdout = saved
    check("send window text: site, provider, both letters and Esc", all(w in text for w in (
        "github.com", "Claude", "press  K", "press  M   to send pages of github.com until the vault locks", "Esc",
        "typing does not answer")) and "\x1b[2J" not in text.split("\x1b[H", 1)[1], text)
    # The question in the window: the site and the provider, a letter for each answer, nothing of the page
    script = os.path.join(TMP, "send_prompt_fake.py")
    with open(script, "w") as fh:
        fh.write(SEND_PROMPT_FAKE)
    asked, answer_file = os.path.join(TMP, "send.jsonl"), os.path.join(TMP, "send-answer")
    os.environ["OSYR_TEST_PASSWORDS_PROMPT"] = json.dumps([sys.executable, script, "{sock}", asked, answer_file])

    def answers(a):
        with open(answer_file, "w") as fh:
            fh.write(a)
    try:
        answers("yes")
        check("send window: yes", sendask.ask("Claude", "github.com", None, True) == "yes")
        q = [json.loads(line) for line in open(asked)][-1]
        check("send window: told the action, the site, the provider and the letters only",
              q["action"] == "send" and q["site"] == "github.com" and q["provider"] == "Claude"
              and [c["user"] for c in q["choices"]] == ["yes", "site"]
              and all(len(c["key"]) == 1 and c["key"] in daemon.KEYS for c in q["choices"]), q)
        answers("site")
        check("send window: yes for this site", sendask.ask("Claude", "github.com", None, True) == "site")
        answers("site")
        check("send window: no third answer unless offered", sendask.ask("Claude", "github.com", None, False) == "no")
        q = [json.loads(line) for line in open(asked)][-1]
        check("... nor shown", [c["user"] for c in q["choices"]] == ["yes"], q)
        answers("esc")
        check("send window: Esc is no", sendask.ask("Claude", "github.com") == "no")
        answers("Y")
        check("send window: a key not shown is no", sendask.ask("Claude", "github.com") == "no")
        answers("wait")
        saved, daemon.PROMPT_WAIT = daemon.PROMPT_WAIT, 2
        try:
            t0 = time.time()
            got = sendask.ask("Claude", "github.com")
            check("send window: unanswered (time up) is no answer (none)", got == "none" and time.time() - t0 < 10, got)
        finally:
            daemon.PROMPT_WAIT = saved
        check("send window: its marker is gone after (osyr app type types again)",
              not os.path.exists(os.path.join(RUN, "osyr", "passwords", "prompt.up")))
        os.environ["OSYR_TEST_PASSWORDS_PROMPT"] = json.dumps(["true"])
        check("send window: a window that closes is no answer (none)", sendask.ask("Claude", "github.com") == "none")
        check("send window: a site name with other characters is not shown", sendask.plain_site("ev il\x1b.example") == "")
        # Two windows of the vault's kind at once: the marker stays until the last one closes (review, finding 6)
        marker = os.path.join(RUN, "osyr", "passwords", "prompt.up")
        one = daemon.marker_hold(True)
        two = daemon.marker_hold(True)
        daemon.marker_hold(False, one)
        check("marker: kept while another window is up", os.path.exists(marker))
        daemon.marker_hold(False, two)
        check("marker: gone when the last window closes", not os.path.exists(marker))
        stale = os.path.join(RUN, "osyr", "passwords", "prompt.up.dead")
        with open(stale, "w") as fh:
            fh.write("999999999")
        daemon.marker_hold(False, daemon.marker_hold(True))
        check("marker: a holder whose process is gone does not keep it", not os.path.exists(marker)
              and not os.path.exists(stale))
        # The chat's side (Terminal.ask_send): the window, a line in the chat, the voice; the terminal without a screen
        chat = load_chat()
        said = []

        class Voice:
            class speaker:
                @staticmethod
                def say(text, lang=None):
                    said.append(text)

                @staticmethod
                def cut():
                    said.append("<cut>")

            def window_aloud(self):
                from osyr import talk
                said.append(talk.words("en", "window"))

            def resume(self):
                said.append("<resume>")
        chat.interactive = lambda: True
        chat.talking = lambda: Voice()
        os.environ["OSYR_TEST_PASSWORDS_PROMPT"] = json.dumps([sys.executable, script, "{sock}", asked, answer_file])
        answers("yes")
        q = {"provider": "Claude", "site": "github.com", "via": None, "offer_site": False, "text": "Send it to Claude?"}
        printed = io.StringIO()
        saved = sys.stdout
        sys.stdout = printed
        try:
            got = chat.Terminal().ask_send(q)
        finally:
            sys.stdout = saved
        check("chat: the question goes to the window, and the chat says one waits there", got == "yes"
              and "a question waits in a window on your screen" in printed.getvalue(), (got, printed.getvalue()))
        check("chat: in conversation mode, said aloud in fixed words (no site), listening back after",
              said == ["A question is waiting in a window on the screen.", "<cut>", "<resume>"], said)
        chat.interactive = lambda: False
        check("chat: with nobody to ask, no window and no answer (none)", chat.Terminal().ask_send(q) == "none")
        chat.interactive = lambda: True
        os.environ.pop("OSYR_TEST_PASSWORDS_PROMPT")
        display = os.environ.pop("WAYLAND_DISPLAY")
        try:
            terminal_asked = []
            chat.ask_yes = lambda text: terminal_asked.append(text) or False
            got = chat.Terminal().ask_send(q)
            check("chat: without a screen, asked in the terminal as before", got == "no"
                  and terminal_asked == ["Send it to Claude?"], (got, terminal_asked))
        finally:
            os.environ["WAYLAND_DISPLAY"] = display
    finally:
        os.environ.pop("OSYR_TEST_PASSWORDS_PROMPT", None)
    # "Yes for this site" lasts until the vault locks: bound to the vault's process
    check("vault locked: no identity", sendask.vault_id() is None, sendask.vault_id())
    unlock_here()
    vid = sendask.vault_id()
    check("vault unlocked: its process's identity", vid and vid[0] == daemon_pid(), (vid, daemon_pid()))

    class SendUI(AnsweringUI):
        def __init__(self, answers=()):
            super().__init__(answers)
            self.sent_asked = []

        def ask_send(self, question):
            self.sent_asked.append(question)
            return self.answers.pop(0) if self.answers else "no"
    remote = {"local": False, "name": "Claude", "url": "https://api.example/v1"}
    with open(os.path.join(RUN, "osyr", "passwords", "filled"), "a") as fh:
        fh.write('"https://shop.example"\n')
    me = agent.Agent(SendUI(), agent.Applications("each"))

    def read_on(site, answers_):
        me.ui = SendUI(answers_)

        def run(args, sess, shown):
            if args[:2] == ["browser", "tabs"]:
                return {"ok": True, "code": "OK", "data": {"tabs": [{"tab": 1, "site": site, "url": f"https://{site}/",
                                                                     "current": True}]}}, True
            return {"ok": True, "code": "OK", "data": {"site": site, "url": f"https://{site}/", "text": "words"}}, True
        me.exec_app, me.application_allowed = run, (lambda application, sess: True)
        return me.run_app("browser", ["browser", "read"], me.session(remote)), me.ui.sent_asked
    res, q = read_on("github.com", ["site"])
    check("per-site yes: offered with the vault unlocked, and sent", q and q[0]["offer_site"] is True and res.get("ok")
          and res["data"].get("text") == "words", (res, q))
    res, q = read_on("github.com", [])
    check("per-site yes: the next page of that site goes without asking", not q and res["data"].get("text") == "words",
          (res, q))
    ask({"op": "lock"})
    wait_locked()
    res, q = read_on("github.com", [])
    check("per-site yes: ends when the vault locks (asked again, and no is not sent)", len(q) == 1
          and q[0]["offer_site"] is False and res.get("code") == "NOT_SENT", (res, q))
    os.unlink(os.path.join(RUN, "osyr", "passwords", "filled"))


def main():
    try:
        for cases in (primitive_cases, age_cases, vault_cases, daemon_cases, command_cases, chat_cases,
                      clipboard_cases, session_cases, screen_cases, editor_copy_cases, link_cases, extension_cases, fill_cases,
                      send_cases, leak_cases):
            try:
                cases()
            except Exception as e:  # noqa: BLE001
                import traceback
                traceback.print_exc()
                check(f"{cases.__name__} ran", False, f"{type(e).__name__}: {e}")
    finally:
        try:
            pcli.call({"op": "lock"}, timeout=3)
        except Exception:  # noqa: BLE001
            pass
        subprocess.run(["pkill", "-f", os.path.join(TMP, "wl-copy-fake")], capture_output=True)
        shutil.rmtree(TMP, ignore_errors=True)
    print(f"passwords cases: {len(bad)} failed of {TOTAL}" if bad else f"passwords cases: all {TOTAL} passed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
