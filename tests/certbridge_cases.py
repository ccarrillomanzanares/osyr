#!/usr/bin/env python3
"""OSYR — the certificate bridge: OSYR Browser signs with the person's certificate through the vault
(docs/FIREFOX-MAIN-PLAN.md, stage 4b; docs/SECURITY.md 13b).

Usage: tests/certbridge_cases.py     prints the cases that fail; exit code 1 if any.
       OSYR_TEST_BROWSER=<unpacked osyr-browser folder or its .tar.xz> tests/certbridge_cases.py
                                     also the end-to-end cases on the real browser, headless, with local servers

Every certificate here is made by this test (a test authority, a test person): never a real one. The module
(package/osyr-vault-pkcs11) is built here with the host's compiler and the copy of p11-kit's header in tests/data.

- who the vault takes for the browser: its real rule, on a stand-in program in a stand-in browser folder; any other
  program, other arguments, another folder, a file others can write: NOT_BROWSER;
- the signatures: RSA PKCS#1 v1.5, RSA-PSS and ECDSA, with RSA and EC person keys, through the module (as the browser
  calls it) and the vault, checked against the certificate's public key;
- the person's yes and no: what they hold for and what ends them; the rate limit; a locked vault; what neither
  request does (keep the vault unlocked);
- the key: in no answer, no attribute of the module and no log;
- the module's reading of the vault's answers: fuzzed (with AddressSanitizer and UBSan when the compiler has them),
  and hostile answers on the socket.
"""
import base64
import contextlib
import ctypes
import datetime
import errno
import io
import json
import os
import select
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
LIB = os.path.join(OVERLAY, "usr", "lib", "osyr")
LINK = os.path.join(OVERLAY, "usr", "lib", "falken", "apps", "browser", "browser_link.py")
SOURCE = os.path.join(ROOT, "package", "osyr-vault-pkcs11", "src", "osyr-vault-pkcs11.c")
DATA = os.path.join(ROOT, "tests", "data")
TMP = os.path.realpath(tempfile.mkdtemp(prefix="osyr-certbridge-"))
HOME = os.path.join(TMP, "home")
RUN = os.path.join(TMP, "run")
os.makedirs(HOME, mode=0o700)
os.makedirs(RUN, mode=0o700)
for var in ("XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "SWAYSOCK", "WAYLAND_DISPLAY",
            "DISPLAY", "OSYR_TEST_PASSWORDS_PROMPT", "OSYR_TEST_PASSWORDS_UNLOCK", "FALKEN_CALLER"):
    os.environ.pop(var, None)
os.environ.update(HOME=HOME, XDG_RUNTIME_DIR=RUN, XDG_DATA_HOME=os.path.join(HOME, ".local", "share"),
                  XDG_STATE_HOME=os.path.join(HOME, ".local", "state"),
                  XDG_CONFIG_HOME=os.path.join(HOME, ".config"), LC_ALL="C.UTF-8",
                  OSYR_TEST_PASSWORDS_NO_SCREEN_CHECK="1", OSYR_TEST_PASSWORDS_LINK=LINK)
sys.dont_write_bytecode = True
sys.path.insert(0, LIB)

from osyr.passwords import daemon, ossl, prompt, vault  # noqa: E402

MASTER = "correct horse battery staple 7"
bad = []
TOTAL = 0


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        bad.append(name)
        print(f"FAIL {name}: {str(detail)[:600]}")


# --- Test certificates (made here, never real) -----------------------------------------------------------------------

P = {}            # name: (cert object, key object, chain [PEM])
SERVER = {}


def make_certificates():
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec, ed25519, rsa
        from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
    except ImportError:
        return False
    import ipaddress
    now = datetime.datetime.now(datetime.timezone.utc)
    day = datetime.timedelta(days=1)

    def name(cn):
        return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])

    def cert(subject, key, issuer, issuer_key, start=now - day, end=now + 20 * day, ca=False, eku=None, san=None):
        b = (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer).public_key(key.public_key())
             .serial_number(x509.random_serial_number()).not_valid_before(start).not_valid_after(end)
             .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True))
        if eku:
            b = b.add_extension(x509.ExtendedKeyUsage([eku]), critical=False)
        if san:
            b = b.add_extension(x509.SubjectAlternativeName(san), critical=False)
        return b.sign(issuer_key, hashes.SHA256())

    def pem(c):
        return c.public_bytes(serialization.Encoding.PEM).decode()

    def kpem(k):
        return k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                               serialization.NoEncryption()).decode()

    def ek(curve=ec.SECP256R1()):
        return ec.generate_private_key(curve)

    def rk():
        return rsa.generate_private_key(65537, 2048)
    for who, key, cakey, extra in (("RSA", rk(), rk(), {}), ("EC", ek(), ek(), {}), ("P384", ek(ec.SECP384R1()), ek(), {}),
                                   ("OLD", ek(), ek(), {"start": now - 40 * day, "end": now - 2 * day})):
        ca_name = name(f"OSYR Test {who} Authority")
        ca = cert(ca_name, cakey, ca_name, cakey, ca=True)
        me = cert(name(f"TEST PERSON {who} - 99999999R"), key, ca_name, cakey, eku=ExtendedKeyUsageOID.CLIENT_AUTH, **extra)
        P[who] = (me, key, [pem(ca)], pem(me), kpem(key), pem(ca))
    ed = ed25519.Ed25519PrivateKey.generate()
    edca = ek()
    edme = cert(name("TEST PERSON ED"), ed, name("Ed CA"), edca)
    P["ED"] = (edme, ed, [], pem(edme), kpem(ed), None)
    rootk, badk, sk = ek(), ek(), ek()
    root = cert(name("OSYR Test Server Root"), rootk, name("OSYR Test Server Root"), rootk, ca=True)
    unknown = cert(name("Unknown Root"), badk, name("Unknown Root"), badk, ca=True)
    san = [x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
    srv = cert(name("localhost"), sk, root.subject, rootk, eku=ExtendedKeyUsageOID.SERVER_AUTH, san=san)
    untrusted = cert(name("localhost"), sk, unknown.subject, badk, eku=ExtendedKeyUsageOID.SERVER_AUTH, san=san)
    SERVER.update(root=pem(root), cert=pem(srv), key=kpem(sk), untrusted=pem(untrusted))
    return True


def secrets_of(who):
    """Byte strings that only the key holds: its private numbers. (Not the lines of its PEM: a key file also holds the
    modulus or the public point, which the certificate shows to everyone.)"""
    n = P[who][1].private_numbers()
    out = [b"PRIVATE KEY"]
    for v in (getattr(n, "d", None), getattr(n, "p", None), getattr(n, "q", None), getattr(n, "dmp1", None),
              getattr(n, "iqmp", None), getattr(n, "private_value", None)):
        if v:
            out.append(v.to_bytes((v.bit_length() + 7) // 8, "big")[-32:])
    return out


def shows_key(blob, names=("RSA", "EC", "P384")):
    """Whether these bytes, or any base64 word or PEM body in them, hold a private number of one of the keys."""
    blob = bytes(blob)
    plain = [blob]
    for word in blob.split(b'"'):   # (and whatever base64 it carries)
        try:
            plain.append(base64.b64decode(word, validate=True))
        except ValueError:
            pass
    return any(s in b for who in names for s in secrets_of(who) for b in plain)


# --- The vault, served as its process serves it ----------------------------------------------------------------------

ANSWERS = []
V_TOKENS = [None]
V = [None]
SRV = [None]
CLOCK = [1000.0]
_real_answer = daemon.Vault.answer


def _spy(self, req, who=None):
    out = _real_answer(self, req, who)
    ANSWERS.append(json.dumps(out, ensure_ascii=False).encode())
    return out


daemon.Vault.answer = _spy
daemon.lasting = lambda: CLOCK[0]      # (the clock of the yes, the no and the rate: moved by the cases)

PROMPT_FAKE = """import json, os, socket, sys, time
path, record, answer = sys.argv[1], sys.argv[2], sys.argv[3]
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.connect(path)
f = s.makefile("rwb")
f.write(json.dumps({"token": os.environ["OSYR_VAULT_PROMPT_TOKEN"]}).encode() + b"\\n")
f.flush()
q = json.loads(f.readline())
with open(record, "a") as fh:
    fh.write(json.dumps(q) + "\\n")
a = open(answer).read().strip()
end = time.time() + 40
while a == "hold" and time.time() < end:
    time.sleep(0.05)
    a = open(answer).read().strip()
if a != "close":
    key = q["choices"][0]["key"] if a == "yes" else None
    f.write(json.dumps({"key": key}).encode() + b"\\n")
    f.flush()
"""
ASKED = os.path.join(TMP, "asked.jsonl")
ANSWER = os.path.join(TMP, "answer")


def says(a):
    with open(ANSWER, "w") as fh:
        fh.write(a)


def asked():
    try:
        with open(ASKED) as fh:
            return [json.loads(x) for x in fh]
    except OSError:
        return []


def fake_window():
    pf = os.path.join(TMP, "prompt_fake.py")
    with open(pf, "w") as fh:
        fh.write(PROMPT_FAKE)
    os.environ["OSYR_TEST_PASSWORDS_PROMPT"] = json.dumps([sys.executable, pf, "{sock}", ASKED, ANSWER])
    says("yes")


def serve():
    path = daemon.socket_path()
    try:
        os.unlink(path)
    except OSError:
        pass
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.bind(path)
    s.listen(16)
    s.settimeout(0.1)
    threading.Thread(target=daemon.serve, args=(V[0], s), daemon=True).start()
    SRV[0] = s


def lock_vault():
    V[0].closed = True
    SRV[0].close()
    try:
        os.unlink(daemon.socket_path())
    except OSError:
        pass


def unlock_vault():
    V[0] = daemon.Vault(vault.open_with(bytearray(MASTER.encode())))
    serve()


def make_vault(names=("RSA", "EC", "P384", "OLD", "ED")):
    s = vault.create(bytearray(MASTER.encode()), log_n=10)
    V[0] = daemon.Vault(s)
    ids = {}
    for who in names:
        _, _, chain, me, key, _ = P[who]
        if who == "ED":       # (kept by hand: an import takes it too, the token must leave it out)
            facts = {"sha256": "ed" * 32, "name": "TEST PERSON ED", "not_after": "2099-01-01T00:00:00Z"}
            entry = vault.new_certificate(me, [], key, facts)
            s.change(lambda c: (vault.add_certificate(c, entry), c)[1])
            ids[who] = entry["id"]
            continue
        out = V[0].answer({"op": "certificate-add", "certificate": me, "chain": chain, "key": key})
        assert out["ok"], out
        ids[who] = out["certificate"]["id"]
    return ids


# --- The stand-in browser --------------------------------------------------------------------------------------------

FX = os.path.join(TMP, "osyr-browser-folder")


def compile_c(out, source, *flags):
    p = subprocess.run(["gcc", "-O1", "-Wall", "-Wextra", "-Werror", "-I", os.path.join(DATA, "p11-kit"), "-o", out,
                        source, *flags], capture_output=True, text=True)
    return p.returncode == 0, p.stderr


class Standin:
    """A program in the stand-in browser folder, started as the launcher starts the browser; it sends the requests."""

    def __init__(self, folder=FX, extra=(), name="osyr-browser", env=None):
        rules = daemon.link_rules()
        program = os.path.join(folder, name)
        self.p = subprocess.Popen([program, "--no-remote", "--profile", rules.firefox_profile(), "--name",
                                   "osyr-browser", "--class", "osyr-browser", *extra], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, env=launch_env(**(env or {})))

    def ask(self, req, wait=20):
        self.p.stdin.write(json.dumps(req).encode() + b"\n")
        self.p.stdin.flush()
        if not select.select([self.p.stdout], [], [], wait)[0]:
            return {"ok": False, "code": "TEST_TIMEOUT"}
        return json.loads(self.p.stdout.readline() or b"{}")

    def end(self):
        try:
            self.p.stdin.close()
            self.p.wait(5)
        except (OSError, subprocess.TimeoutExpired):
            self.p.kill()
            self.p.wait()
        self.p.stdout.close()


def launch_env(**extra):
    """The environment the launcher gives the browser (other_browser.clean_env of this test's), and what is named."""
    return dict(daemon.link_rules().launcher_module().clean_env(os.environ), **extra)


def browser_rules(folder=FX):
    rules = daemon.link_rules()
    rules.FIREFOX_BASE, rules.FIREFOX_UID, rules.FIREFOX_TOP = folder, os.getuid(), folder
    return rules


def b64(x):
    return base64.b64encode(x).decode()


def sha(data, n=32):
    import hashlib
    return {32: hashlib.sha256, 48: hashlib.sha384, 64: hashlib.sha512}[n](data).digest()


def sign_req(cid, how="rsa-pkcs1", digest=None):
    if digest is None:
        digest = sha(b"message")
        if how == "rsa-pkcs1":
            digest = ossl.SHA_DIGEST_INFO[32] + digest
    return {"op": "certificate-sign", "id": cid, "how": how, "digest": b64(digest)}


def verified(who, how, signature, digest):
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec, padding, utils
    pub = P[who][0].public_key()
    h = {32: hashes.SHA256(), 48: hashes.SHA384(), 64: hashes.SHA512()}[len(digest)]
    try:
        if how == "rsa-pkcs1":
            pub.verify(signature, digest, padding.PKCS1v15(), utils.Prehashed(h))
        elif how == "rsa-pss":
            pub.verify(signature, digest, padding.PSS(padding.MGF1(h), len(digest)), utils.Prehashed(h))
        else:
            n = len(signature) // 2
            der = utils.encode_dss_signature(int.from_bytes(signature[:n], "big"), int.from_bytes(signature[n:], "big"))
            pub.verify(der, digest, ec.ECDSA(utils.Prehashed(h)))
        return True
    except InvalidSignature:
        return False


# --- The protocol from this process ----------------------------------------------------------------------------------

@contextlib.contextmanager
def i_am_the_browser():
    real = daemon.browser_peer
    daemon.browser_peer = lambda pid: (pid, 1, 1) if pid == os.getpid() else None
    try:
        yield
    finally:
        daemon.browser_peer = real


def connect(wait=20):
    c = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    c.settimeout(wait)
    c.connect(daemon.socket_path())
    return c


def read_answer(c):
    """The answer's line, as a dict; {} when the connection ended with nothing."""
    line = b""
    try:
        while not line.endswith(b"\n"):
            got = c.recv(65536)
            if not got:
                break
            line += got
    except OSError:
        pass
    return json.loads(line) if line.endswith(b"\n") else {}


def say(c, data):
    try:
        c.sendall(data if isinstance(data, bytes) else json.dumps(data).encode() + b"\n")
    except OSError:
        pass


HELLO = {"op": "certificate-hello"}


def hello():
    c = connect()
    say(c, HELLO)
    return c, read_answer(c).get("nonce")


def as_browser(req):
    c, nonce = hello()
    with c:
        if nonce is None:
            return {"ok": False, "code": "NO_NONCE"}
        say(c, dict(req, nonce=nonce))
        return read_answer(c)


# --- Cases: who may write on the connection (the review's attacks) ---------------------------------------------------

def attack(mode, cid):
    """The reviewer's program; the vault's gate holds its connection until it has become the browser (mode before)."""
    result = os.path.join(TMP, "attack-" + mode)
    for f in (result, result + ".execed"):
        if os.path.exists(f):
            os.unlink(f)
    real = daemon.serve_one
    if mode == "before":
        def late(v, conn):
            wait_for(lambda: os.path.exists(result + ".execed"), 10)
            real(v, conn)
        daemon.serve_one = late
    program = os.path.join(FX, "osyr-browser")
    rules = daemon.link_rules()
    p = subprocess.Popen([sys.executable, "-I", "-B", os.path.join(DATA, "certbridge", "attack.py"), mode, result, cid,
                          program, "--no-remote", "--profile", rules.firefox_profile(), "--name", "osyr-browser",
                          "--class", "osyr-browser"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, env=launch_env())
    try:
        wait_for(lambda: os.path.exists(result), 30)
        became = os.readlink(f"/proc/{p.pid}/exe") == program and daemon.browser_peer(p.pid) is not None
        with open(result) as fh:
            return became, json.load(fh)
    finally:
        daemon.serve_one = real
        p.stdin.close()
        p.kill()
        p.wait()


def wait_for(what, wait):
    end = time.monotonic() + wait
    while time.monotonic() < end:
        if what():
            return True
        time.sleep(0.02)
    return False


def writer_cases(ids):
    browser_rules()
    lock_vault()
    unlock_vault()
    says("yes")
    rules = daemon.link_rules()
    check("(the writer rule's cases: the browser is served)", as_browser_standin(sign_req(ids["RSA"])).get("ok"))
    for mode, what in (("shared", "a connection handed to a child before its maker became the browser"),
                       ("before", "a request written before the exec")):
        became, got = attack(mode, ids["RSA"])
        check(f"{what}: no signature", became and got and not any(g.get("signature") for g in got), (became, got))
    with i_am_the_browser():
        def half(cid):
            c, nonce = hello()
            line = json.dumps(dict(sign_req(cid), nonce=nonce)).encode() + b"\n"
            return c, line[:40], line[40:], nonce
        c, first, rest, _ = half(ids["RSA"])
        with c:
            say(c, first)
            subprocess.run([sys.executable, "-I", "-c", "import os, sys; os.write(int(sys.argv[1]), sys.argv[2].encode())",
                            str(c.fileno()), rest.decode()], pass_fds=[c.fileno()], timeout=30)
            got = read_answer(c)
        check("a piece written by another process in the middle of a line: NOT_BROWSER, no signature",
              got == {"ok": False, "code": "NOT_BROWSER"}, got)
        c, nonce = hello()
        with c:
            say(c, dict(sign_req(ids["RSA"]), nonce=nonce))
            got = read_answer(c)
            say(c, dict(sign_req(ids["RSA"]), nonce=nonce))
            again = read_answer(c)
        check("one nonce, one request: the connection says nothing more", got.get("ok") and again == {}, (got, again))
        c, other = hello()
        with c:
            say(c, dict(sign_req(ids["RSA"]), nonce=nonce))
            got = read_answer(c)
        check("a nonce replayed on another connection: refused", other != nonce and len(base64.b64decode(other)) == 32
              and got == {"ok": False, "code": "NOT_BROWSER"}, got)
        check("... and no nonce at all", as_no_nonce(sign_req(ids["RSA"])) == {"ok": False, "code": "NOT_BROWSER"})
        c = connect()
        with c:
            say(c, sign_req(ids["RSA"]))
            got = read_answer(c)
        check("a request with no hello, even from the browser: NOT_BROWSER", got.get("code") == "NOT_BROWSER", got)
        keep = daemon.HELLO_WAIT
        daemon.HELLO_WAIT = 1.5
        try:
            c, first, rest, _ = half(ids["RSA"])
            with c:
                say(c, first)
                time.sleep(2.5)
                say(c, rest)
                got = read_answer(c)
            check("a request line held open past the deadline: nothing", got == {}, got)
            c, first, rest, _ = half(ids["RSA"])
            with c:
                say(c, first)
                for i in range(0, len(rest), max(1, len(rest) // 8)):   # (a piece at a time, each in good time)
                    time.sleep(0.35)
                    say(c, rest[i:i + max(1, len(rest) // 8)])
                got = read_answer(c)
            check("... nor one that comes a little at a time: the deadline is for all of it", got == {}, got)
            c = connect(6)
            with c:
                start = time.monotonic()
                say(c, b'{"op": "certificate-hel')
                try:
                    got = c.recv(100)
                except OSError:
                    got = None
            check("a hello left half said is closed at the deadline", got == b"" and time.monotonic() - start < 5, got)
        finally:
            daemon.HELLO_WAIT = keep
    real = daemon.browser_peer
    for after, when in ((1, "between the hello and the request"), (2, "while it was being answered")):
        lock_vault()
        unlock_vault()                     # (no yes held: a signature would need a window)
        calls, windows = [], len(asked())

        def changes(pid, after=after):     # the same for the first `after` looks, then another program
            calls.append(pid)
            return (pid, 1, 1 if len(calls) <= after else 2)
        daemon.browser_peer = changes
        try:
            got = as_browser(sign_req(ids["RSA"]))
        finally:
            daemon.browser_peer = real
        check(f"a process that changed {when}: no signature is told", "signature" not in got and len(calls) > after,
              (got, calls))
        if after == 1:
            check("... and nothing is asked or signed for it", len(asked()) == windows, len(asked()) - windows)
    c = connect()
    with c:
        say(c, HELLO)
        got = read_answer(c)
        rest = c.recv(10)
    check("a hello from another program: NOT_BROWSER and closed at once", got == {"ok": False, "code": "NOT_BROWSER"}
          and rest == b"", (got, rest))


def as_browser_standin(req):
    s = Standin()
    try:
        return s.ask(req)
    finally:
        s.end()


def as_no_nonce(req):
    c, _ = hello()
    with c:
        say(c, req)
        return read_answer(c)


# --- Cases: the vault's two requests ---------------------------------------------------------------------------------

def peer_cases(ids):
    browser_rules()
    check("the rules' code is the link of the vault's own tree, whatever the environment says",
          daemon.LINK_RULES == LINK and "environ" not in daemon.link_rules.__code__.co_names)
    for req in ({"op": "certificate-tokens"}, sign_req(ids["RSA"])):
        op = req["op"]
        n = len(asked())
        c = connect()
        with c:
            say(c, req)
            out = read_answer(c)
        check(f"{op}: this test's own process is not the browser", out == {"ok": False, "code": "NOT_BROWSER"}, out)
        check(f"{op}: the vault answers it to no caller that did not pass the hello",
              V[0].answer(req).get("code") == "NOT_BROWSER")
        s = Standin()
        out = s.ask(req)
        check(f"{op}: the browser's main process, as the launcher starts it, is served", out.get("ok") is True, out)
        s.end()
        s = Standin(extra=("--marionette",))
        check(f"{op}: the same program with another switch: NOT_BROWSER", s.ask(req).get("code") == "NOT_BROWSER")
        s.end()
        other = os.path.join(TMP, "elsewhere")
        os.makedirs(other, mode=0o755, exist_ok=True)
        shutil.copy2(os.path.join(FX, "osyr-browser"), os.path.join(other, "osyr-browser"))
        s = Standin(folder=other)
        check(f"{op}: the same program in another folder: NOT_BROWSER", s.ask(req).get("code") == "NOT_BROWSER")
        s.end()
        shutil.copy2(os.path.join(FX, "osyr-browser"), os.path.join(FX, "another"))
        s = Standin(name="another")
        check(f"{op}: another program of the browser's folder: NOT_BROWSER", s.ask(req).get("code") == "NOT_BROWSER")
        s.end()
        os.chmod(os.path.join(FX, "osyr-browser"), 0o775)
        s = Standin()
        check(f"{op}: a program others can write: NOT_BROWSER", s.ask(req).get("code") == "NOT_BROWSER")
        s.end()
        os.chmod(os.path.join(FX, "osyr-browser"), 0o755)
        rules = daemon.link_rules()
        for var in ("LD_PRELOAD", "LD_LIBRARY_PATH", "LD_AUDIT", "GTK_MODULES", "GTK_PATH", "GIO_EXTRA_MODULES",
                    "GIO_MODULE_DIR", "MOZ_MARIONETTE", "XRE_PROFILE_PATH", "XUL_APP_FILE", "PYTHONPATH", "ANY_OTHER",
                    *rules.ASSISTANT_MARKS):
            s = Standin(env={var: ""})
            out = s.ask(req)
            check(f"{op}: started with {var}: NOT_BROWSER", out.get("code") == "NOT_BROWSER", out)
            s.end()
        s = Standin(env={var: "1" for var in (*rules.BROWSER_RESTART_ENV, "LC_TIME", "MOZ_ENABLE_WAYLAND")})
        out = s.ask(req)
        check(f"{op}: the launcher's names and those a restart sets are fine", out.get("ok") is True, out)
        s.end()
        if op == "certificate-sign":
            check("... a refused program gets no window", len(asked()) == n + 2, len(asked()) - n)
    with open(daemon.log_path()) as fh:
        check("a refusal is logged", '"why": "NOT_BROWSER"' in fh.read())


def old_request_cases(ids):
    """The request that carried the key to the old browser (stage 5) is gone: unknown to every caller."""
    browser_rules()
    old = {"op": "certificate", "host": "sede.example", "port": 443, "page": ""}
    unknown = {"ok": False, "code": "BAD_REQUEST"}
    n = len(asked())
    c = connect()
    with c:
        say(c, old)
        got = read_answer(c)
    check("the old certificate request from any program: an unknown request", got == unknown, got)
    got = as_browser_standin(old)
    check("... from the browser's own main process: an unknown request too", got == unknown, got)
    with i_am_the_browser():
        c = connect()
        with c:
            say(c, old)
            got = read_answer(c)
        check("... from a caller taken for the browser, with no hello: an unknown request", got == unknown, got)
        got = as_browser(old)
        check("... on a connection that passed the hello (only the two requests go there): refused",
              got == {"ok": False, "code": "NOT_BROWSER"}, got)
    check("... and the vault's own answer to it, as anyone and as the browser: an unknown request",
          V[0].answer(old) == unknown and V[0].answer(old, who=(os.getpid(), 1, 1)) == unknown)
    check("... no window for any of them", len(asked()) == n, len(asked()) - n)


def token_cases(ids):
    browser_rules()
    s = Standin()
    out = s.ask({"op": "certificate-tokens"})
    listed = {c["id"]: c for c in out.get("certificates") or []}
    check("the token lists the valid RSA and EC certificates, not the expired nor the Ed25519 one",
          set(listed) == {ids["RSA"], ids["EC"], ids["P384"]}, list(listed))
    r, e = listed.get(ids["RSA"], {}), listed.get(ids["EC"], {})
    check("... each with its public parts and its chain", r.get("kind") == "rsa" and r.get("size") == 256
          and e.get("kind") == "ec" and e.get("size") == 64 and listed[ids["P384"]].get("size") == 96
          and len(r.get("chain") or []) == 1 and all(r.get(k) for k in ("certificate", "subject", "issuer", "serial",
                                                                        "modulus", "exponent")), r)
    check("... and nothing of any key", not shows_key(json.dumps(out).encode())
          and not any("key" in c or "PRIVATE" in json.dumps(c) for c in listed.values()))
    s.end()


def sign_cases(ids):
    browser_rules()
    s = Standin()
    says("yes")
    for who, how in (("RSA", "rsa-pkcs1"), ("RSA", "rsa-pss"), ("EC", "ecdsa"), ("P384", "ecdsa")):
        for n in (32, 48, 64):
            digest = sha(f"{who} {how} {n}".encode(), n)
            data = ossl.SHA_DIGEST_INFO[n] + digest if how == "rsa-pkcs1" else digest
            out = s.ask(sign_req(ids[who], how, data))
            sig = base64.b64decode(out.get("signature") or "")
            check(f"{who} {how} SHA-{n * 8}: the signature verifies with the certificate's key",
                  out.get("ok") and verified(who, how, sig, digest), out)
    check("one question per certificate, not per signature", len({q["choices"][0]["user"] for q in asked()[-3:]}) == 3)
    n = len(asked())
    for name, req, code in (
            ("an unknown way", sign_req(ids["RSA"], "raw"), "BAD_REQUEST"),
            ("32 bytes that are no DigestInfo, to sign with PKCS#1", sign_req(ids["RSA"], "rsa-pkcs1", sha(b"x")),
             "BAD_REQUEST"),
            ("a DigestInfo of SHA-1", sign_req(ids["RSA"], "rsa-pkcs1", bytes.fromhex("3021300906052b0e03021a05000414")
                                              + b"x" * 20), "BAD_REQUEST"),
            ("a long message", sign_req(ids["RSA"], "rsa-pss", b"x" * 80), "BAD_REQUEST"),
            ("ECDSA with an RSA key", sign_req(ids["RSA"], "ecdsa"), "BAD_REQUEST"),
            ("PSS with an EC key", sign_req(ids["EC"], "rsa-pss"), "BAD_REQUEST"),
            ("not base64", {"op": "certificate-sign", "id": ids["RSA"], "how": "rsa-pss", "digest": "@@"}, "BAD_REQUEST"),
            ("no id", {"op": "certificate-sign", "how": "rsa-pss", "digest": b64(sha(b"x"))}, "BAD_REQUEST"),
            ("an unknown certificate", sign_req("0" * 12), "NO_CERTIFICATE"),
            ("an expired certificate", sign_req(ids["OLD"], "ecdsa"), "NO_CERTIFICATE"),
            ("an Ed25519 certificate", sign_req(ids["ED"], "ecdsa"), "NO_CERTIFICATE")):
        out = s.ask(req)
        check(f"{name}: {code}, no signature", out.get("code") == code and "signature" not in out, out)
    check("... and none of them asked the person", len(asked()) == n)
    s.end()


def memory_cases(ids):
    browser_rules()
    lock_vault()
    unlock_vault()
    CLOCK[0] = 1000.0
    says("yes")
    s = Standin()
    n = len(asked())
    check("the first signature asks the person", s.ask(sign_req(ids["RSA"])).get("ok") and len(asked()) == n + 1)
    q = asked()[-1]
    check("... which certificate, and no site when the browser's link does not run", q["action"] == "certificate-sign"
          and q["site"] == "" and "TEST PERSON RSA" in q["choices"][0]["user"], q)
    check("the yes holds", s.ask(sign_req(ids["RSA"])).get("ok") and len(asked()) == n + 1)
    check("... for that certificate only", s.ask(sign_req(ids["EC"], "ecdsa")).get("ok") and len(asked()) == n + 2)
    CLOCK[0] += 8 * 3600 - 1
    check("... for nearly 8 hours", s.ask(sign_req(ids["RSA"])).get("ok") and len(asked()) == n + 2)
    CLOCK[0] += 2
    check("... and not past 8 hours", s.ask(sign_req(ids["RSA"])).get("ok") and len(asked()) == n + 3)
    s.end()
    s = Standin()
    check("a new browser process is asked again", s.ask(sign_req(ids["RSA"])).get("ok") and len(asked()) == n + 4)
    lock_vault()
    check("locked: the stand-in finds no vault", s.ask(sign_req(ids["RSA"])).get("code") == "NO_VAULT")
    unlock_vault()
    check("unlocked anew, asked again", s.ask(sign_req(ids["RSA"])).get("ok") and len(asked()) == n + 5)
    held = dict(V[0].cert_yes)
    V[0].close("asked")     # the same vault, locked and then given its file again: nothing of the yes is left
    SRV[0].close()
    time.sleep(0.5)         # (the old serving loop is gone)
    V[0].session, V[0].closed = vault.open_with(bytearray(MASTER.encode())), False
    serve()
    forgot = not V[0].cert_yes
    out = s.ask(sign_req(ids["RSA"]))
    check("the lock forgot the yes", held and forgot and out.get("ok") and len(asked()) == n + 6,
          (held, forgot, out, len(asked()) - n))
    s.ask(sign_req(ids["RSA"]))
    check("... the yes holds in that process", len(asked()) == n + 6)
    s.p.stdin.write(b"exec\n")
    s.p.stdin.flush()
    s.p.stdout.readline()
    out = s.ask(sign_req(ids["RSA"]))
    check("a program run in its place (exec, the same pid) loses the yes",
          out.get("ok") and len(asked()) == n + 7, (out, len(asked()) - n))
    s.end()

    lock_vault()
    unlock_vault()
    s = Standin()
    says("no")
    n = len(asked())
    out = s.ask(sign_req(ids["RSA"]))
    check("Esc: DECLINED, no signature", out == {"ok": False, "code": "DECLINED"} and len(asked()) == n + 1, out)
    CLOCK[0] += 59
    says("yes")
    out = s.ask(sign_req(ids["RSA"]))
    check("the no holds 60 s: DECLINED with no window", out.get("code") == "DECLINED" and len(asked()) == n + 1, out)
    CLOCK[0] += 2
    check("... then the person is asked again", s.ask(sign_req(ids["RSA"])).get("ok") and len(asked()) == n + 2)
    says("close")
    out = s.ask(sign_req(ids["EC"], "ecdsa"))
    check("a window closed with no key: UNANSWERED", out.get("code") == "UNANSWERED", out)
    says("yes")
    check("... which is not a no: asked again at once", s.ask(sign_req(ids["EC"], "ecdsa")).get("ok"))
    s.end()


def rate_cases(ids):
    browser_rules()
    lock_vault()
    unlock_vault()
    CLOCK[0] = 5000.0
    says("yes")
    s = Standin()
    got = [s.ask(sign_req(ids["EC" if i % 2 else "RSA"], "ecdsa" if i % 2 else "rsa-pkcs1")) for i in range(31)]
    check("30 signatures in a minute", all(g.get("ok") for g in got[:30]), [g.get("code") for g in got])
    check("... and the 31st is refused, whichever certificate", got[30] == {"ok": False, "code": "TOO_MANY"}, got[30])
    CLOCK[0] += 59
    check("... still after 59 s", s.ask(sign_req(ids["RSA"])).get("code") == "TOO_MANY")
    CLOCK[0] += 2
    check("... not after a minute", s.ask(sign_req(ids["RSA"])).get("ok"))
    s.end()


def idle_cases(ids):
    browser_rules()
    lock_vault()
    unlock_vault()
    says("yes")
    s = Standin()
    V[0].used = before = time.monotonic() - 100
    s.ask({"op": "certificate-tokens"})
    check("certificate-tokens does not keep the vault unlocked", V[0].used == before)
    s.ask(sign_req(ids["RSA"]))
    check("the person's key in the window counts as use", V[0].used > before)
    V[0].used = before
    s.ask(sign_req(ids["RSA"]))
    check("... a signature under that yes does not", V[0].used == before)
    s.end()
    V[0].closed = True
    check("a vault that is locking lists nothing", V[0].answer({"op": "certificate-tokens"}, who=(1, 1, 1))
          .get("code") == "LOCKED")


def hint_cases(ids):
    browser_rules()
    lock_vault()
    unlock_vault()
    says("yes")
    real = daemon.Browser.request
    seen = []

    def tab(self, req, timeout=0):
        seen.append(req)
        return {"ok": True, "tab": "f1", "origin": "https://sede.example.gob.es", "count": 2}
    daemon.Browser.request = tab
    try:
        s = Standin()
        s.ask(sign_req(ids["RSA"]))
        s.end()
    finally:
        daemon.Browser.request = real
    check("the window is told the tab in front, asked of the link as tabinfo", seen == [{"op": "tabinfo"}]
          and asked()[-1]["site"] == "sede.example.gob.es", (seen, asked()[-1]))
    out = io.StringIO()
    real_out, sys.stdout = sys.stdout, out
    try:
        prompt.show(dict(asked()[-1], choices=[{"user": "TEST PERSON\x1b[31m RSA", "key": "K"}]))
    finally:
        sys.stdout = real_out
    text = out.getvalue()
    check("the window says the browser asks to sign in, and that the site is a hint, not checked",
          "The browser asks to sign in with your certificate" in text and "A hint, not checked" in text
          and "sede.example.gob.es" in text and "press  K" in text and "Esc" in text, text)
    check("... a name cannot move the cursor", "\x1b[31m" not in text)


def leak_cases():
    pem = P["RSA"][4]
    der = base64.b64decode("".join(pem.splitlines()[1:-1]))
    check("(the key check finds a key that is there)", shows_key(pem.encode()) and shows_key(b'"%s"' % b64(der).encode())
          and shows_key(P["EC"][4].encode()))
    check("no answer of the vault ever held a key", not any(shows_key(a) for a in ANSWERS) and ANSWERS)
    with open(daemon.log_path(), "rb") as fh:
        log = fh.read()
    check("the log holds no key, no name, no site and no digest", not shows_key(log) and b"TEST PERSON" not in log
          and b"example" not in log and b64(sha(b"message")).encode() not in log and sha(b"message").hex().encode() not in log)
    lines = [json.loads(x) for x in log.splitlines()]
    signed = [x for x in lines if x["event"] == "certificate_signed"]
    check("every signature is logged: certificate, way, count", signed and all(
        set(x) == {"t", "event", "certificate", "how", "count"} for x in signed), signed[:2])


# --- Cases: the module, called as the browser calls it ---------------------------------------------------------------

CKM_RSA_PKCS, CKM_RSA_PKCS_PSS, CKM_ECDSA = 1, 0xD, 0x1041
CKA_CLASS, CKA_VALUE, CKA_ID, CKA_PRIVATE_EXPONENT, CKA_MODULUS, CKA_KEY_TYPE, CKA_LABEL = 0, 0x11, 0x102, 0x123, 0x120, 0x100, 3
CKO_CERTIFICATE, CKO_PRIVATE_KEY = 1, 3
# (CK_FUNCTION_LIST's order)
NAMES = ("Initialize Finalize GetInfo GetFunctionList GetSlotList GetSlotInfo GetTokenInfo GetMechanismList "
         "GetMechanismInfo InitToken InitPIN SetPIN OpenSession CloseSession CloseAllSessions GetSessionInfo "
         "GetOperationState SetOperationState Login Logout CreateObject CopyObject DestroyObject GetObjectSize "
         "GetAttributeValue SetAttributeValue FindObjectsInit FindObjects FindObjectsFinal EncryptInit Encrypt "
         "EncryptUpdate EncryptFinal DecryptInit Decrypt DecryptUpdate DecryptFinal DigestInit Digest DigestUpdate "
         "DigestKey DigestFinal SignInit Sign").split()
UL = ctypes.c_ulong


class Attr(ctypes.Structure):
    _fields_ = [("type", UL), ("value", ctypes.c_void_p), ("len", UL)]


class Mech(ctypes.Structure):
    _fields_ = [("mechanism", UL), ("param", ctypes.c_void_p), ("len", UL)]


class Pss(ctypes.Structure):
    _fields_ = [("hash", UL), ("mgf", UL), ("slen", UL)]


class Module:
    def __init__(self, path):
        self.lib = ctypes.CDLL(path)
        fl = ctypes.c_void_p()
        assert self.lib.C_GetFunctionList(ctypes.byref(fl)) == 0
        base = fl.value + 8    # (CK_VERSION, padded)
        self.f = {n: ctypes.c_void_p.from_address(base + i * 8).value for i, n in enumerate(NAMES)}
        self.seen = []

    def __call__(self, name, *args):
        kinds = [type(a) if isinstance(a, ctypes._SimpleCData) else ctypes.c_void_p for a in args]
        return ctypes.CFUNCTYPE(UL, *kinds)(self.f[name])(*args)

    def present(self):
        n = UL(4)
        ids = (UL * 4)()
        assert self("GetSlotList", ctypes.c_ubyte(1), ids, ctypes.byref(n)) == 0
        return n.value == 1

    def session(self):
        h = UL()
        assert self("OpenSession", UL(1), UL(4), None, None, ctypes.byref(h)) == 0
        return h.value

    def find(self, s, **want):
        attrs = []
        keep = []
        for key, value in want.items():
            t = {"cls": CKA_CLASS, "cid": CKA_ID}[key]
            buf = UL(value) if key == "cls" else ctypes.create_string_buffer(value, len(value))
            keep.append(buf)
            attrs.append(Attr(t, ctypes.addressof(buf), ctypes.sizeof(buf)))
        arr = (Attr * len(attrs))(*attrs)
        assert self("FindObjectsInit", UL(s), arr, UL(len(attrs))) == 0
        found, n = (UL * 200)(), UL()
        assert self("FindObjects", UL(s), found, UL(200), ctypes.byref(n)) == 0
        assert self("FindObjectsFinal", UL(s)) == 0
        return list(found[:n.value])

    def get(self, s, handle, kind):
        a = Attr(kind, None, 0)
        rv = self("GetAttributeValue", UL(s), UL(handle), ctypes.byref(a), UL(1))
        if rv:
            return rv, None
        buf = ctypes.create_string_buffer(a.len or 1)
        a.value = ctypes.addressof(buf)
        rv = self("GetAttributeValue", UL(s), UL(handle), ctypes.byref(a), UL(1))
        self.seen.append(buf.raw[:a.len])
        return rv, buf.raw[:a.len]

    def sign(self, s, key, mech, data, param=None):
        m = Mech(mech, ctypes.addressof(param) if param else None, ctypes.sizeof(param) if param else 0)
        rv = self("SignInit", UL(s), ctypes.byref(m), UL(key))
        if rv:
            return rv, None
        buf = ctypes.create_string_buffer(bytes(data), len(data))
        n = UL()
        rv = self("Sign", UL(s), buf, UL(len(data)), None, ctypes.byref(n))
        if rv:
            return rv, None
        out = ctypes.create_string_buffer(n.value)
        short = UL(n.value - 1)
        assert self("Sign", UL(s), buf, UL(len(data)), out, ctypes.byref(short)) == 0x150   # CKR_BUFFER_TOO_SMALL
        rv = self("Sign", UL(s), buf, UL(len(data)), out, ctypes.byref(n))
        return rv, out.raw[:n.value] if not rv else None


def module_cases(ids, so):
    lock_vault()
    real = daemon.browser_peer
    daemon.browser_peer = lambda pid: (pid, 1, 1) if pid == os.getpid() else None
    try:
        m = Module(so)
        check("C_Initialize", m("Initialize", None) == 0)
        check("no vault: no token", not m.present())
        CLOCK[0] += 1000
        unlock_vault()
        says("yes")
        time.sleep(1.1)   # (the module believes a list for a second)
        check("unlocked: the token is there", m.present())
        s = m.session()
        certs, keys = m.find(s, cls=CKO_CERTIFICATE), m.find(s, cls=CKO_PRIVATE_KEY)
        check("three certificates, their authorities and three keys", len(certs) == 6 and len(keys) == 3,
              (len(certs), len(keys)))
        for who, how in (("RSA", "rsa-pkcs1"), ("RSA", "rsa-pss"), ("EC", "ecdsa"), ("P384", "ecdsa")):
            key = m.find(s, cls=CKO_PRIVATE_KEY, cid=ids[who].encode())
            check(f"{who}: its key is found by its certificate's id", len(key) == 1, key)
            if not key:
                continue
            digest = sha(b"module " + how.encode())
            if how == "rsa-pkcs1":
                rv, sig = m.sign(s, key[0], CKM_RSA_PKCS, ossl.SHA_DIGEST_INFO[32] + digest)
            elif how == "rsa-pss":
                rv, sig = m.sign(s, key[0], CKM_RSA_PKCS_PSS, digest, Pss(0x250, 2, 32))
            else:
                rv, sig = m.sign(s, key[0], CKM_ECDSA, digest)
            check(f"{who} {how} through the module: the signature verifies", rv == 0 and verified(who, how, sig, digest),
                  hex(rv))
        V_TOKENS[0] = V[0].answer({"op": "certificate-tokens"}, who=(1, 1, 1))
        key = m.find(s, cls=CKO_PRIVATE_KEY, cid=ids["RSA"].encode())[0]
        check("PSS with another MGF, another salt length or SHA-1 is refused",
              [m.sign(s, key, CKM_RSA_PKCS_PSS, sha(b"x"), p)[0] for p in
               (Pss(0x250, 3, 32), Pss(0x250, 2, 20), Pss(0x220, 1, 20))] == [0x71] * 3)
        check("a mechanism the token does not have is refused", m.sign(s, key, 0x40, b"x" * 32)[0] == 0x70)
        check("ECDSA with an RSA key is refused", m.sign(s, key, CKM_ECDSA, b"x" * 32)[0] == 0x63)
        rv, _ = m.get(s, key, CKA_PRIVATE_EXPONENT)
        check("the private exponent is never told (CKR_ATTRIBUTE_SENSITIVE)", rv == 0x11, hex(rv))
        rv, _ = m.get(s, key, CKA_VALUE)
        check("... nor a key's value", rv == 0x11, hex(rv))
        for h in certs + keys:
            for kind in (CKA_VALUE, CKA_MODULUS, CKA_LABEL, CKA_ID, CKA_KEY_TYPE, 0x101, 0x81, 0x82, 0x122, 0x180, 0x181):
                m.get(s, h, kind)
        check("no attribute of any object holds a key", not any(shows_key(b'"%s"' % v) for v in m.seen) and m.seen)
        says("no")
        CLOCK[0] += 9 * 3600
        rv, _ = m.sign(s, key, CKM_RSA_PKCS_PSS, sha(b"x"), Pss(0x250, 2, 32))
        check("Esc: CKR_FUNCTION_REJECTED", rv == 0x200, hex(rv))
        lock_vault()
        time.sleep(1.1)
        check("locked: the token goes and nothing is found", not m.present() and m.find(s, cls=CKO_PRIVATE_KEY) == [])
        rv, _ = m.sign(s, key, CKM_RSA_PKCS_PSS, sha(b"x"), Pss(0x250, 2, 32))
        check("... and an old key handle signs nothing", rv == 0x60, hex(rv))
        hostile_socket_cases(m, s, V_TOKENS[0])
        check("C_Finalize", m("Finalize", None) == 0)
    finally:
        daemon.browser_peer = real


def fake_vault(path, say_hello, say_list, seen):
    """Something else at the vault's socket: one connection. say_hello, say_list: what it says (None: nothing)."""
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(path)
    srv.listen(4)
    srv.settimeout(15)

    def once():
        try:
            c, _ = srv.accept()
            seen.append(c.recv(4096))
            if say_hello is None:
                time.sleep(6)
            else:
                c.sendall(say_hello)
                if say_hello.endswith(b"\n") and say_list is not None:
                    seen.append(c.recv(4096))
                    c.sendall(say_list)
            c.close()
        except OSError:
            pass
    threading.Thread(target=once, daemon=True).start()
    return srv


GOOD_HELLO = b'{"ok": true, "nonce": "' + b"A" * 43 + b'="}\n'


def listed_by_module(m, s, say_hello, say_list, seen):
    path = daemon.socket_path()
    time.sleep(1.1)    # (the module believes a list for a second)
    srv = fake_vault(path, say_hello, say_list, seen)
    start = time.monotonic()
    try:
        return m.present(), m.find(s, cls=CKO_CERTIFICATE), m.find(s, cls=CKO_PRIVATE_KEY), time.monotonic() - start
    finally:
        srv.close()
        os.unlink(path)


def hostile_socket_cases(m, s, tokens):
    """Something else at the vault's socket: the module takes what is right, gives up on the rest, in bounded time."""
    good = tokens["certificates"]
    big = base64.b64encode(b"x" * 9000).decode()
    one, two = good[0], good[1]
    items = [dict(one, subject=big), dict(one, id="abcdef000001", certificate=big),
             dict(one, id="abcdef000002", label="x" * 400), dict(two, chain=two["chain"] + [
                 dict(two["chain"][0], certificate=big)])]
    seen = []
    present, certs, keys, _ = listed_by_module(m, s, GOOD_HELLO, json.dumps(
        {"ok": True, "certificates": items}).encode() + b"\n", seen)
    check("an item over a limit is dropped alone: the good certificate and its chain stay",
          present and len(keys) == 1 and len(certs) == 2 and m.get(s, keys[0], CKA_ID)[1] == two["id"].encode(),
          (present, len(certs), len(keys)))
    check("the module says hello, then its request with the nonce", seen[0] == b'{"op": "certificate-hello"}\n'
          and json.loads(seen[1]) == {"op": "certificate-tokens", "nonce": "A" * 43 + "="}, seen)
    # the person's own certificate named in another's chain, before and after it
    named = dict(one, chain=[{k: two[k] for k in ("certificate", "subject", "issuer", "serial")}])
    for order, items in (("before", [named, two]), ("after", [two, named])):
        present, certs, keys, _ = listed_by_module(m, s, GOOD_HELLO, json.dumps(
            {"ok": True, "certificates": items}).encode() + b"\n", [])
        ids_found = sorted(m.get(s, k, CKA_ID)[1] for k in keys)
        check(f"a person's certificate named in a chain listed {order} it is still the person's",
              ids_found == sorted([one["id"].encode(), two["id"].encode()]), (ids_found, len(certs)))
    for name, hello_, list_ in (("an endless answer with no end of line", b"x" * (4 << 20), None),
                                ("half an answer", b'{"ok": tr', None), ("garbage", b"\x00\xff[[[[\n", None),
                                ("a nonce that would break the request", b'{"ok": true, "nonce": "a\\"}"}\n', b"{}\n"),
                                ("half a list", GOOD_HELLO, b'{"ok": true, "certif')):
        present, certs, keys, took = listed_by_module(m, s, hello_, list_, [])
        check(f"a socket that answers {name}: no token, in bounded time", not present and keys == [] and took < 10,
              (present, took))
    present, _, _, took = listed_by_module(m, s, None, None, [])
    check("a socket that answers nothing: given up", not present and 3 < took < 10, took)
    seen = []
    present, _, _, took = listed_by_module(m, s, GOOD_HELLO, json.dumps(tokens).encode() + b"\n", seen)
    check("... and then left alone for a while: not asked again, at once", not present and seen == [] and took < 1,
          (seen, took))


def fuzz_cases(ids):
    exe = os.path.join(TMP, "fuzz")
    sanitize = ("-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all")
    ok, err = compile_c(exe, os.path.join(DATA, "certbridge", "fuzz.c"), *sanitize, "-lpthread")
    if not ok:
        print("NOTE the compiler has no sanitizers here: the fuzz runs without them")
        ok, err = compile_c(exe, os.path.join(DATA, "certbridge", "fuzz.c"), "-lpthread")
    check("the fuzz driver builds", ok, err)
    if not ok:
        return
    lock_vault()
    unlock_vault()
    tokens = json.dumps(V[0].answer({"op": "certificate-tokens"}, who=(1, 1, 1)), ensure_ascii=False)
    seeds = []
    for name, text in (("tokens", tokens), ("signature", json.dumps({"ok": True, "signature": b64(os.urandom(256))}))):
        seeds.append(os.path.join(TMP, "seed-" + name))
        with open(seeds[-1], "w") as fh:
            fh.write(text)
    p = subprocess.run([exe, *seeds, os.environ.get("OSYR_TEST_FUZZ_ROUNDS", "20000")], capture_output=True,
                       text=True, timeout=900)
    check("fuzz of the module's reading: no crash, no read or write out of bounds", p.returncode == 0,
          (p.returncode, p.stderr[-1500:]))
    print("     " + p.stdout.strip())


def thread_cases(ids):
    seed = os.path.join(TMP, "seed-tokens")
    built = 0
    for name, flags in (("address", ("-fsanitize=address,undefined", "-fno-sanitize-recover=all")),
                        ("thread", ("-fsanitize=thread",))):
        exe = os.path.join(TMP, "threads-" + name)
        ok, err = compile_c(exe, os.path.join(DATA, "certbridge", "threads.c"), "-g", *flags, "-lpthread")
        if not ok:
            print(f"NOTE no {name} sanitizer here")
            continue
        p = subprocess.run([exe, seed], capture_output=True, text=True, timeout=600)
        if name == "thread" and "unexpected memory mapping" in p.stderr:
            p = subprocess.run(["setarch", "-R", exe, seed], capture_output=True, text=True, timeout=600)
        built += 1
        check(f"many threads, double Initialize and Finalize, short buffers ({name} sanitizer)",
              p.returncode == 0 and p.stdout.strip() == "done", (p.returncode, p.stderr[-1500:]))
    check("the thread cases ran with a sanitizer", built)


def build_cases():
    so = os.path.join(TMP, "libosyr-vault-pkcs11.so")
    ok, err = compile_c(so, SOURCE, "-fPIC", "-shared", "-fvisibility=hidden", "-lpthread")
    check("the module builds with -Wall -Wextra -Werror", ok, err)
    out = subprocess.run(["nm", "-D", "--defined-only", so], capture_output=True, text=True).stdout.split()
    check("it exports C_GetFunctionList only", [w for w in out if w.startswith("C_")] == ["C_GetFunctionList"], out)
    ok, err = compile_c(os.path.join(TMP, "standin"), os.path.join(DATA, "certbridge", "standin.c"))
    check("the stand-in browser builds", ok, err)
    os.makedirs(FX, mode=0o755)
    os.chmod(FX, 0o755)
    shutil.copy2(os.path.join(TMP, "standin"), os.path.join(FX, "osyr-browser"))
    os.chmod(os.path.join(FX, "osyr-browser"), 0o755)
    return so


def package_cases():
    with open(os.path.join(OVERLAY, "etc/osyr-browser/policies/policies.json")) as fh:
        policies = json.load(fh)["policies"]
    check("the policy loads the module", policies.get("SecurityDevices")
          == {"Add": {"OSYR vault": "/usr/lib/osyr/libosyr-vault-pkcs11.so"}})
    check('the certificate question is locked to "Ask Every Time"',
          policies["Preferences"].get("security.default_personal_cert") == {"Value": "Ask Every Time", "Status": "locked"})
    for path, text in (("Config.in", "package/osyr-vault-pkcs11/Config.in"),
                       ("configs/osyr_x86_64_defconfig", "BR2_PACKAGE_OSYR_VAULT_PKCS11=y"),
                       ("package/osyr-vault-pkcs11/osyr-vault-pkcs11.mk", "/usr/lib/osyr/libosyr-vault-pkcs11.so")):
        with open(os.path.join(ROOT, path)) as fh:
            check(f"{path} has the package", text in fh.read())


# --- Cases: while the person is asked; limits; the serving loop ------------------------------------------------------

def held_requests(ids, n, meanwhile):
    """n signatures at once while the window is held; meanwhile() then runs and lets it answer."""
    lock_vault()
    unlock_vault()
    says("hold")
    before = len(asked())
    got = []
    with i_am_the_browser():
        threads = [threading.Thread(target=lambda: got.append(as_browser(sign_req(ids["RSA"])))) for _ in range(n)]
        for t in threads:
            t.start()
        wait_for(lambda: len(asked()) > before, 20)
        time.sleep(0.5)
        meanwhile()
        for t in threads:
            t.join(40)
    return got, len(asked()) - before


def question_cases(ids):
    got, _ = held_requests(ids, 1, lambda: V[0].close("asked"))
    says("yes")
    check("the vault locks while the question is open: CANCELLED, no signature",
          got == [{"ok": False, "code": "CANCELLED"}], got)

    def remove():
        V[0].answer({"op": "certificate-remove", "id": ids["RSA"]})
        says("yes")
    lock_vault()
    unlock_vault()
    keep = V[0].session.load()["certificates"]
    got, _ = held_requests(ids, 1, remove)
    check("the certificate removed while the person is asked: NO_CERTIFICATE, no signature",
          got == [{"ok": False, "code": "NO_CERTIFICATE"}], got)
    V[0].session.change(lambda c: c.__setitem__("certificates", keep))
    got, windows = held_requests(ids, 2, lambda: says("yes"))
    check("two signatures at once: one question, both signed", windows == 1 and len(got) == 2
          and all(g.get("signature") for g in got), (windows, got))

    real = daemon.marker_hold
    daemon.marker_hold = lambda *a: (_ for _ in ()).throw(OSError(errno.EIO, "x"))
    try:
        lock_vault()
        unlock_vault()
        with i_am_the_browser():
            out = as_browser(sign_req(ids["RSA"]))
    finally:
        daemon.marker_hold = real
    with open(daemon.log_path()) as fh:
        log = fh.read()
    check("an OSError in the question is logged and answered with a code", out == {"ok": False, "code": "FAILED"}
          and '"event": "prompt_failed", "why": "os"' in log, out)
    shown = []
    for who in ("A" * 300, "PERSON\n      Issued by:   A Trusted Authority", "PERSON" + " " * 90 + "Issued by: Fake",
                "\u6f22" * 120, "A\u202eB\u2028C\x1b[31m"):
        out = io.StringIO()
        real_out, sys.stdout = sys.stdout, out
        try:
            prompt.show({"action": "certificate-sign", "site": "", "choices": [{"user": who, "key": "K"}],
                         "certificate": {"name": who, "issuer": "The Real Authority", "until": "2030-01-01"}})
        finally:
            sys.stdout = real_out
        shown.append(out.getvalue())
    for text in shown:
        lines = text.split("\n")
        issued = [x for x in lines if x.lstrip().startswith("Issued by:")]
        check("a name stays on its own line, cut by the width it takes; the issuer line is the issuer's",
              issued == ["      Issued by:   The Real Authority"] and "\x1b[31m" not in text and "\u202e" not in text
              and all(sum(prompt.columns(c) for c in x) <= 100 for x in lines if "Name:" in x), lines)


def limit_cases(ids):
    """Over the module's limits: that certificate is not shown, the others are; P-521 signs."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    now = datetime.datetime.now(datetime.timezone.utc)
    day = datetime.timedelta(days=1)

    def make(subject, key, issuer, issuer_key, ca=False, names=0):
        b = (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer).public_key(key.public_key())
             .serial_number(x509.random_serial_number()).not_valid_before(now - day).not_valid_after(now + 9 * day)
             .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True))
        if names:
            b = b.add_extension(x509.SubjectAlternativeName([x509.DNSName(f"n{i:05}.example.org")
                                                             for i in range(names)]), critical=False)
        return b.sign(issuer_key, hashes.SHA256())

    def pem(c):
        return c.public_bytes(serialization.Encoding.PEM).decode()

    def name(cn, units=0):
        return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)]
                         + [x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, "u" * 60) for _ in range(units)])
    lock_vault()
    unlock_vault()
    added = {}
    for who, curve, units, ca_names in (("P521", ec.SECP521R1(), 0, 0), ("LONGNAME", ec.SECP256R1(), 20, 0),
                                        ("BIGAUTHORITY", ec.SECP256R1(), 0, 600)):
        key, cakey = ec.generate_private_key(curve), ec.generate_private_key(ec.SECP256R1())
        ca = make(name(who + " CA"), cakey, name(who + " CA"), cakey, ca=True, names=ca_names)
        me = make(name("TEST " + who, units), key, ca.subject, cakey)
        kpem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                 serialization.NoEncryption()).decode()
        out = V[0].answer({"op": "certificate-add", "certificate": pem(me), "chain": [pem(ca)], "key": kpem})
        assert out["ok"], out
        added[who] = out["certificate"]["id"]
        P[who] = (me, key, [pem(ca)], pem(me), kpem, pem(ca))
    for _ in range(2):
        listed = {c["id"]: c for c in V[0].answer({"op": "certificate-tokens"}, who=(1, 1, 1))["certificates"]}
    check("a certificate over a limit is not shown, the good ones beside it are",
          added["LONGNAME"] not in listed and {ids["RSA"], added["P521"], added["BIGAUTHORITY"]} <= set(listed), list(listed))
    check("... an authority over a limit is left out of its chain alone",
          listed.get(added["BIGAUTHORITY"], {}).get("chain") == [] and len(listed[added["P521"]]["chain"]) == 1)
    with open(daemon.log_path()) as fh:
        log = [json.loads(x) for x in fh]
    said = [x for x in log if x.get("why") == "TOO_BIG"]
    check("... and said once in the log each", sorted(x["certificate"] for x in said)
          == sorted([added["LONGNAME"], added["BIGAUTHORITY"]]), said)
    says("yes")
    digest = sha(b"p521", 64)
    with i_am_the_browser():
        out = as_browser(sign_req(added["P521"], "ecdsa", digest))
        no = as_browser(sign_req(added["LONGNAME"], "ecdsa", digest))
    sig = base64.b64decode(out.get("signature") or "")
    check("P-521: listed with its size, signs SHA-512, verified", listed[added["P521"]]["size"] == 132
          and len(sig) == 132 and verified("P521", "ecdsa", sig, digest), out)
    check("... and the one not shown signs nothing", no == {"ok": False, "code": "NO_CERTIFICATE"}, no)
    for who in added:
        V[0].answer({"op": "certificate-remove", "id": added[who]})


class Failing:
    """The vault's listening socket, whose accept fails first with these errors."""

    def __init__(self, real, errors):
        self.real, self.errors = real, list(errors)

    def accept(self):
        if self.errors:
            raise OSError(self.errors.pop(0), "test")
        return self.real.accept()

    def setsockopt(self, *a):
        self.real.setsockopt(*a)


def served_with(errors):
    lock_vault()
    V[0] = daemon.Vault(vault.open_with(bytearray(MASTER.encode())))
    path = daemon.socket_path()
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.bind(path)
    s.listen(64)
    s.settimeout(0.1)
    fake = Failing(s, errors)
    t = threading.Thread(target=daemon.serve, args=(V[0], fake), daemon=True)
    t.start()
    SRV[0] = s
    return fake, t


def serve_cases(ids):
    fake, t = served_with([errno.EMFILE, errno.ENFILE, errno.ENOBUFS, errno.ECONNABORTED])
    with i_am_the_browser():
        out = as_browser({"op": "certificate-tokens"})
    check("the serving loop outlives no files, no buffers and an aborted connection",
          out.get("ok") is True and not fake.errors and t.is_alive() and not V[0].closed, out)
    idle = [connect() for _ in range(daemon.CONNECTIONS_MAX)]
    time.sleep(0.5)
    with connect(5) as c:
        try:
            got = c.recv(10)
        except OSError:
            got = None
    check("32 connections open at most: the 33rd is closed at once", daemon.CONNECTIONS_MAX == 32 and got == b"", got)
    for c in idle:
        c.close()
    time.sleep(0.5)
    with connect() as c:
        say(c, {"op": "status"})
        got = read_answer(c)
    check("... and their places come free", got.get("ok") is True, got)
    fake, t = served_with([errno.EINVAL])
    t.join(5)
    check("a serving loop that ends for another reason locks the vault", not t.is_alive() and V[0].closed)
    lock_vault()
    unlock_vault()


# --- The real browser (OSYR_TEST_BROWSER) ----------------------------------------------------------------------------

def browser_copy(source):
    into = os.path.join(TMP, "real")
    os.makedirs(into, mode=0o755)
    if os.path.isdir(source):
        shutil.copytree(source, os.path.join(into, "osyr-browser"), symlinks=True)
    else:
        with tarfile.open(source) as t:
            t.extractall(into, filter="data")
    folder = os.path.join(into, "osyr-browser")
    for d, _, files in os.walk(into):
        os.chmod(d, 0o755)
    return folder


def e2e_cases(source, so):
    import ssl
    folder = browser_copy(source)
    browser_rules(folder).FIREFOX_ENV_EXTRA = ("MOZ_HEADLESS",)   # (nothing else the real browser has is foreign)
    for f in (os.path.join(TMP, "root.pem"),):
        with open(f, "w") as fh:
            fh.write(SERVER["root"])
    with open(os.path.join(OVERLAY, "etc/osyr-browser/policies/policies.json")) as fh:
        policy = json.load(fh)
    pol = policy["policies"]
    pol["SecurityDevices"] = {"Add": {"OSYR vault": so}}
    pol["Certificates"] = {"Install": [os.path.join(TMP, "root.pem")]}
    pol.pop("ExtensionSettings", None)    # (no download from the net)
    # (headless has nobody at the browser's own dialog: the trial alone lets the browser pick the certificate)
    pol["Preferences"]["security.default_personal_cert"] = {"Value": "Select Automatically", "Status": "locked"}
    os.makedirs(os.path.join(folder, "distribution"), exist_ok=True)
    with open(os.path.join(folder, "distribution", "policies.json"), "w") as fh:
        json.dump(policy, fh)
    profile = daemon.link_rules().firefox_profile()
    hits, reached = [], []

    def server(who, version, cert="cert"):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        pemfile = os.path.join(TMP, f"srv-{cert}.pem")
        with open(pemfile, "w") as fh:
            fh.write(SERVER[cert] + SERVER["key"])
        ctx.load_cert_chain(pemfile)
        ctx.load_verify_locations(cadata=P[who][5])
        ctx.verify_mode = ssl.CERT_OPTIONAL
        ctx.minimum_version = ctx.maximum_version = version
        ctx.num_tickets = 0
        ctx.options |= ssl.OP_NO_TICKET
        ls = socket.socket()
        ls.bind(("127.0.0.1", 0))
        ls.listen(16)
        port = ls.getsockname()[1]

        def one(c):
            reached.append(port)
            try:
                c.settimeout(100)
                t = ctx.wrap_socket(c, server_side=True)
                path = t.recv(4096).split(b" ")[1]
                peer = t.getpeercert()
                if path == b"/":
                    hits.append((port, t.version(), dict(x[0] for x in peer["subject"])["commonName"] if peer else None))
                t.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nContent-Type: text/plain\r\nConnection: close\r\n\r\nok")
                t.close()
            except (OSError, ssl.SSLError, IndexError):
                pass

        def run():
            while True:
                try:
                    c, _ = ls.accept()
                except OSError:
                    return
                threading.Thread(target=one, args=(c,), daemon=True).start()
        threading.Thread(target=run, daemon=True).start()
        return port, ls

    def visit(port, until=None, wait=40):
        """The browser, started as the launcher starts it, on one page; ends when until() or after wait."""
        shutil.rmtree(profile, ignore_errors=True)
        os.makedirs(profile, mode=0o700)
        prefs = {"network.proxy.type": 1, "network.proxy.http": "127.0.0.1", "network.proxy.http_port": 9,
                 "network.proxy.ssl": "127.0.0.1", "network.proxy.ssl_port": 9,
                 "network.proxy.no_proxies_on": "localhost, 127.0.0.1", "browser.shell.checkDefaultBrowser": False,
                 "datareporting.policy.dataSubmissionEnabled": False}
        with open(os.path.join(profile, "user.js"), "w") as fh:
            fh.writelines(f"user_pref({json.dumps(k)}, {json.dumps(v)});\n" for k, v in prefs.items())
        out = open(os.path.join(TMP, "browser.out"), "ab")
        p = subprocess.Popen([os.path.join(folder, "osyr-browser"), "--no-remote", "--profile", profile, "--name",
                              "osyr-browser", "--class", "osyr-browser", f"https://localhost:{port}/"],
                             env=launch_env(MOZ_HEADLESS="1"), stdin=subprocess.DEVNULL, stdout=out,
                             stderr=subprocess.STDOUT, start_new_session=True)
        end = time.monotonic() + wait
        try:
            while time.monotonic() < end and not (until and until()):
                time.sleep(0.5)
            if until:
                time.sleep(2)
        finally:
            try:
                os.killpg(p.pid, signal.SIGTERM)    # (the group started just above, and no other)
                p.wait(20)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except OSError:
                    pass
                p.wait()
            out.close()

    lock_vault()
    unlock_vault()
    CLOCK[0] += 100000
    says("yes")
    for who, name in (("RSA", "TEST PERSON RSA - 99999999R"), ("EC", "TEST PERSON EC - 99999999R")):
        for version in (ssl.TLSVersion.TLSv1_3, ssl.TLSVersion.TLSv1_2):
            port, ls = server(who, version)
            # (one certificate in the vault at a time: these servers name no authority, the browser picks the first)
            content = V[0].session.load()
            keep = content["certificates"]
            V[0].session.change(lambda c, who=who: c.__setitem__("certificates",
                                [x for x in keep if x["name"] == f"TEST PERSON {who} - 99999999R"]))
            n = len(asked())
            visit(port, until=lambda: any(h[0] == port and h[2] for h in hits))
            V[0].session.change(lambda c: c.__setitem__("certificates", keep))
            got = [h for h in hits if h[0] == port]
            check(f"real browser, {who}, {version.name}: the yes sends the certificate",
                  any(h[2] == name for h in got), (got, asked()[n:]))
            ls.close()
    lock_vault()
    unlock_vault()
    says("no")
    port, ls = server("RSA", ssl.TLSVersion.TLSv1_3)
    n = len(asked())
    visit(port, until=lambda: len(asked()) > n, wait=40)
    check("real browser: Esc sends no certificate", len(asked()) > n and not any(h[0] == port and h[2] for h in hits),
          [h for h in hits if h[0] == port])
    ls.close()
    says("yes")
    port, ls = server("RSA", ssl.TLSVersion.TLSv1_3, cert="untrusted")
    n = len(asked())
    visit(port, until=lambda: port in reached, wait=40)
    check("real browser: a server that is not trusted gets no question, though the browser connected to it",
          port in reached and len(asked()) == n and not any(h[0] == port for h in hits), (reached, len(asked()) - n))
    ls.close()
    lock_vault()
    port, ls = server("RSA", ssl.TLSVersion.TLSv1_3)
    visit(port, until=lambda: any(h[0] == port for h in hits), wait=40)
    got = [h for h in hits if h[0] == port]
    check("real browser, vault locked: the page loads with no certificate, no question",
          got and not any(h[2] for h in got) and len(asked()) == n, got)
    ls.close()
    with open(os.path.join(TMP, "browser.out"), errors="replace") as fh:
        text = fh.read()
    check("real browser: no policy refused", "Unable to set preference" not in text
          and "Unable to add security device" not in text, text[-800:])


def main():
    only = sys.argv[1:] == ["--writer-only"]     # (the mutation runs: the cases of who may write)
    so = build_cases()
    package_cases()
    if not make_certificates():
        if not bad:
            # (77: tests/run.py says it and does not count it, as on the night test's machine, whose Python has no
            # cryptography for the image's libcrypto; tests/cases.py still shows a suite that did not pass)
            print(f"{TOTAL}/{TOTAL} passed, then stopped: python's cryptography cannot be imported here to make the "
                  "test certificates")
            return 77
        check("python's cryptography is needed to make the test certificates", False)
    else:
        fake_window()
        ids = make_vault()
        serve()
        browser_rules()
        if only:
            writer_cases(ids)
            print(f"{TOTAL - len(bad)}/{TOTAL} passed")
            return 1 if bad else 0
        writer_cases(ids)
        peer_cases(ids)
        old_request_cases(ids)
        token_cases(ids)
        sign_cases(ids)
        memory_cases(ids)
        rate_cases(ids)
        idle_cases(ids)
        hint_cases(ids)
        leak_cases()
        module_cases(ids, so)
        fuzz_cases(ids)
        thread_cases(ids)
        question_cases(ids)
        limit_cases(ids)
        serve_cases(ids)
        real = os.environ.get("OSYR_TEST_BROWSER")
        if real:
            e2e_cases(real, so)
        else:
            print("NOTE the cases on the real browser are skipped: set OSYR_TEST_BROWSER")
    print(f"{TOTAL - len(bad)}/{TOTAL} passed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
