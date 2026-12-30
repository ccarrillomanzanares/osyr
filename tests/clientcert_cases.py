#!/usr/bin/env python3
"""OSYR — personal digital certificates for sites that ask for one (TLS client authentication; the vault keeps them:
docs/PASSWORDS-PLAN.md section 6, docs/SECURITY.md 13b).

Usage: tests/clientcert_cases.py     prints the cases that fail; exit code 1 if any.

Every certificate here is made by this test (a test authority, a test person): never a real one.

- reading a .p12: its facts, the chain in order, the key as PKCS#8, a wrong password, an expired certificate, a file
  without a key, a file that is not one, an old Windows export (RC2-40, OpenSSL's legacy provider);
- the vault: the certificate is kept inside the encrypted file (never in clear on disk), the marker follows it, what
  the vault answers about it never holds the key, and what the assistant can ask the vault (list, status) answers
  byte for byte as before;
- the commands: import, list and remove need the person's terminal; the file's password is typed there, once; the
  assistant gets USER_ONLY with the same words as before;
- leaks: no key, no file password and no certificate name in any log or state file, nor in a problem report.

The browser's side (the vault's PKCS#11 module: the key never leaves the vault) is tests/certbridge_cases.py and the
vm check of the certificate bridge.
"""
import json
import os
import pty
import select
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr")
LIB = os.path.join(OVERLAY, "lib", "osyr")
TMP = os.path.realpath(tempfile.mkdtemp(prefix="osyr-clientcert-"))
HOME = os.path.join(TMP, "home")
RUN = os.path.join(TMP, "run")
os.makedirs(HOME)
os.makedirs(RUN, mode=0o700)
for var in ("XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "SWAYSOCK", "WAYLAND_DISPLAY",
            "OSYR_TEST_PASSWORDS_PROMPT", "OSYR_TEST_PASSWORDS_UNLOCK", "FALKEN_CALLER"):
    os.environ.pop(var, None)
os.environ.update(HOME=HOME, XDG_RUNTIME_DIR=RUN, XDG_DATA_HOME=os.path.join(HOME, ".local", "share"),
                  XDG_STATE_HOME=os.path.join(HOME, ".local", "state"),
                  XDG_CONFIG_HOME=os.path.join(HOME, ".config"), LC_ALL="C.UTF-8",
                  OSYR_TEST_PASSWORDS_NO_SCREEN_CHECK="1")
sys.dont_write_bytecode = True
sys.path.insert(0, LIB)

from osyr.passwords import cli as pcli, daemon, ossl, pkcs12, vault  # noqa: E402

MASTER = "correct horse battery staple 7"
P12_PW = "Test-P12-pw-6f1e0a"
PERSON = "TEST PERSON - 99999999R"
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


# --- Test certificates (made here, never real) ----------------------------------------------------------------------

FILES = {}
KEY_MARK = []   # a piece of the test person's key in base64, to look for where it must not be


def make_certificates():
    """A test authority with an intermediate, a test person (valid, expired, not yet valid), as .p12 files."""
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec, rsa
        from cryptography.hazmat.primitives.serialization import pkcs12 as cpk
        from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
    except ImportError:
        return False
    import datetime
    now = datetime.datetime.now(datetime.timezone.utc)

    def name(cn, extra=()):
        return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)] + list(extra))

    def cert(subject, key, issuer, issuer_key, start, end, ca=False, client=True):
        b = (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer).public_key(key.public_key())
             .serial_number(x509.random_serial_number()).not_valid_before(start).not_valid_after(end)
             .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True))
        if client and not ca:
            b = b.add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False)
        return b.sign(issuer_key, hashes.SHA256())

    root_key = ec.generate_private_key(ec.SECP256R1())
    root = cert(name("OSYR Test Root"), root_key, name("OSYR Test Root"), root_key, now - datetime.timedelta(days=1),
                now + datetime.timedelta(days=30), ca=True)
    mid_key = ec.generate_private_key(ec.SECP256R1())
    mid = cert(name("OSYR Test Citizen CA", [x509.NameAttribute(NameOID.ORGANIZATION_NAME, "OSYR Test Authority")]),
               mid_key, root.subject, root_key, now - datetime.timedelta(days=1), now + datetime.timedelta(days=30),
               ca=True)
    me_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    me_name = name(PERSON, [x509.NameAttribute(NameOID.SERIAL_NUMBER, "IDCES-99999999R"),
                            x509.NameAttribute(NameOID.COUNTRY_NAME, "ES")])
    me = cert(me_name, me_key, mid.subject, mid_key, now - datetime.timedelta(days=1), now + datetime.timedelta(days=20))
    old = cert(name("TEST OLD - 88888888Y"), me_key, mid.subject, mid_key, now - datetime.timedelta(days=400),
               now - datetime.timedelta(days=35))
    later = cert(name("TEST LATER"), me_key, mid.subject, mid_key, now + datetime.timedelta(days=5),
                 now + datetime.timedelta(days=50))
    enc = serialization.BestAvailableEncryption(P12_PW.encode())
    FILES["me"] = cpk.serialize_key_and_certificates(b"me", me_key, me, [root, mid], enc)   # (the chain in no order)
    FILES["old"] = cpk.serialize_key_and_certificates(b"old", me_key, old, [mid], enc)
    FILES["later"] = cpk.serialize_key_and_certificates(b"later", me_key, later, [mid], enc)
    FILES["nokey"] = cpk.serialize_key_and_certificates(b"nokey", None, None, [me], enc)
    tdes = serialization.PrivateFormat.PKCS12.encryption_builder().key_cert_algorithm(
        cpk.PBES.PBESv1SHA1And3KeyTripleDESCBC).hmac_hash(hashes.SHA1()).build(P12_PW.encode())
    FILES["windows"] = cpk.serialize_key_and_certificates(b"win", me_key, me, [mid], tdes)
    key_pem = me_key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                   serialization.NoEncryption()).decode()
    KEY_MARK.append(key_pem.splitlines()[5])
    FILES["me_pem"] = me.public_bytes(serialization.Encoding.PEM).decode()
    FILES["mid_pem"] = mid.public_bytes(serialization.Encoding.PEM).decode()
    FILES["root_pem"] = root.public_bytes(serialization.Encoding.PEM).decode()
    other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    FILES["other_key_pem"] = other_key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                     serialization.NoEncryption()).decode()
    FILES["key_pem"] = key_pem
    # Files with no password: no encryption at all, and OpenSSL's tool with an empty one
    FILES["nopw"] = cpk.serialize_key_and_certificates(b"nopw", me_key, me, [mid], serialization.NoEncryption())
    # An old Windows export (RC2-40 for the certificates): OpenSSL's own tool, with its legacy provider
    d = os.path.join(TMP, "legacy")
    os.makedirs(d)
    for n, v in (("me.pem", FILES["me_pem"] + FILES["mid_pem"]), ("me.key", key_pem)):
        with open(os.path.join(d, n), "w") as fh:
            fh.write(v)
    p = subprocess.run(["openssl", "pkcs12", "-export", "-legacy", "-in", os.path.join(d, "me.pem"), "-inkey",
                        os.path.join(d, "me.key"), "-out", os.path.join(d, "me.p12"), "-passout", "env:P12PW"],
                       env=dict(os.environ, P12PW=P12_PW), capture_output=True)
    if p.returncode == 0:
        FILES["legacy"] = open(os.path.join(d, "me.p12"), "rb").read()
    p = subprocess.run(["openssl", "pkcs12", "-export", "-in", os.path.join(d, "me.pem"), "-inkey",
                        os.path.join(d, "me.key"), "-out", os.path.join(d, "empty.p12"), "-passout", "pass:"],
                       capture_output=True)
    if p.returncode == 0:
        FILES["emptypw"] = open(os.path.join(d, "empty.p12"), "rb").read()
    shutil.rmtree(d)
    for k in ("me", "old", "later", "nokey", "windows", "legacy"):
        if k in FILES:
            path = os.path.join(TMP, f"{k}.p12")
            with open(path, "wb") as fh:
                fh.write(FILES[k])
            FILES[k + "_path"] = path
    return True


# --- Reading a .p12 ---------------------------------------------------------------------------------------------

def pkcs12_cases():
    c = pkcs12.read(FILES["me"], pw(P12_PW))
    f = c.facts
    check("a .p12 is read: the person's name, ID number and the issuer", f["name"] == PERSON
          and f["serial_number"] == "IDCES-99999999R" and f["issuer"] == "OSYR Test Citizen CA", f)
    check("its dates (UTC) and that it is meant for client authentication", f["not_after"].endswith("Z")
          and pkcs12.state(f) == "valid" and f["client_auth"] is True, f)
    check("the chain in order: the intermediate, then the root (whatever the file's order)",
          c.chain_pem == [FILES["mid_pem"], FILES["root_pem"]], [p[:40] for p in c.chain_pem])
    check("the key is unencrypted PKCS#8 PEM, in a bytearray", isinstance(c.key_pem, bytearray)
          and bytes(c.key_pem).startswith(b"-----BEGIN PRIVATE KEY-----") and KEY_MARK[0].encode() in c.key_pem)
    c.close()
    check("close() zeroes the key", not any(c.key_pem))
    try:
        pkcs12.read(FILES["me"], pw("not the password"))
        check("a wrong password is refused", False)
    except pkcs12.Pkcs12Error as e:
        check("a wrong password is told plainly", e.code == "WRONG_PASSWORD" and "password" in e.hint, e.hint)
    for k, code in (("nokey", "NO_KEY"),):   # (a key that is not the certificate's: no tool here writes such a file)
        try:
            pkcs12.read(FILES[k], pw(P12_PW))
            check(f"{k}: refused", False)
        except pkcs12.Pkcs12Error as e:
            check(f"{k}: {code}, in plain words", e.code == code and e.hint, (e.code, e.hint))
    try:
        pkcs12.read(b"\x30\x82 not a certificate at all", pw(P12_PW))
        check("a file that is not a .p12 is refused", False)
    except pkcs12.Pkcs12Error as e:
        check("a file that is not a .p12: NOT_PKCS12", e.code == "NOT_PKCS12", e.code)
    old = pkcs12.read(FILES["old"], pw(P12_PW))
    check("an expired certificate reads as expired", pkcs12.state(old.facts) == "expired", old.facts)
    old.close()
    later = pkcs12.read(FILES["later"], pw(P12_PW))
    check("a certificate not valid yet reads as such", pkcs12.state(later.facts) == "not_yet", later.facts)
    later.close()
    w = pkcs12.read(FILES["windows"], pw(P12_PW))
    check("a Windows export (TripleDES and SHA-1) is read", w.facts["name"] == PERSON)
    w.close()
    if "legacy" in FILES:
        lg = pkcs12.read(FILES["legacy"], pw(P12_PW))
        check("an old Windows export (RC2-40: OpenSSL's legacy provider) is read", lg.facts["name"] == PERSON)
        lg.close()
    else:
        print("SKIP the RC2-40 export: this openssl cannot write one")
    check("info() gives the same facts from the PEM", pkcs12.info(FILES["me_pem"])["sha256"] == f["sha256"])
    for k in ("nopw", "emptypw"):
        if k not in FILES:
            print(f"SKIP the file {k}: this machine cannot write one")
            continue
        try:
            c = pkcs12.read(FILES[k], bytearray())
            check(f"a file with no password ({k}) is read with an empty one", c.facts["name"] == PERSON)
            c.close()
        except pkcs12.Pkcs12Error as e:
            check(f"a file with no password ({k}) is read with an empty one", False, e.code)
    # What the vault keeps is checked again from the PEMs (check_entry)
    cert, chain = pkcs12.check_entry(FILES["me_pem"] + FILES["mid_pem"], [FILES["root_pem"]], FILES["key_pem"])
    check("check_entry: only the first certificate is the person's; the authorities after it, in order",
          cert == FILES["me_pem"] and chain == [FILES["mid_pem"], FILES["root_pem"]], (cert[:40], len(chain)))
    for what, args, code in (
            ("a key that is not the certificate's", (FILES["me_pem"], [], FILES["other_key_pem"]), "KEY_MISMATCH"),
            ("a certificate that did not issue the one before it", (FILES["me_pem"] + FILES["root_pem"], [],
                                                                    FILES["key_pem"]), "BAD_CHAIN"),
            ("authorities out of order", (FILES["me_pem"], [FILES["root_pem"], FILES["mid_pem"]], FILES["key_pem"]),
             "BAD_CHAIN"),
            ("no key", (FILES["me_pem"], [], "-----BEGIN PRIVATE KEY-----\nAAAA\n-----END PRIVATE KEY-----\n"),
             "NO_KEY")):
        try:
            pkcs12.check_entry(*args)
            check(f"check_entry refuses {what}", False)
        except pkcs12.Pkcs12Error as e:
            check(f"check_entry refuses {what}: {code}", e.code == code, e.code)


# --- The vault ----------------------------------------------------------------------------------------------------

def add_request(name="me"):
    c = pkcs12.read(FILES[name], pw(P12_PW))
    try:
        return {"op": "certificate-add", "certificate": c.cert_pem, "chain": c.chain_pem,
                "key": bytes(c.key_pem).decode()}
    finally:
        c.close()


def vault_cases():
    s = vault.create(pw())
    s.change(lambda c: vault.add(c, vault.new_entry("shop.example", "ana@example.org", "Shop-PW-1",
                                                    url="https://shop.example")))
    v = daemon.Vault(s)
    before = [json.dumps(v.answer({"op": op})) for op in ("status", "list")]
    check("no marker before any certificate", not vault.has_certificates())
    real_save = s.save

    def failing_save(content):
        raise vault.VaultError("WRITE_FAILED", "test")
    s.save = failing_save
    out = v.answer(add_request())
    s.save = real_save
    check("a write that fails: refused, and the marker is not made (never before the vault is written)",
          not out.get("ok") and not vault.has_certificates(), out)
    out = v.answer(add_request())
    check("certificate-add answers its public facts", out.get("ok") and out["certificate"]["name"] == PERSON, out)
    said = json.dumps(out)
    check("... and never the key nor a PEM", "PRIVATE" not in said and "BEGIN" not in said and KEY_MARK[0] not in said)
    m = vault.certificates_marker()
    check("the marker certificates.on is there, 0600, empty", vault.has_certificates()
          and oct(os.stat(m).st_mode & 0o777) == "0o600" and os.path.getsize(m) == 0)
    after = [json.dumps(v.answer({"op": op})) for op in ("status", "list")]
    check("status and list (what the assistant may ask) answer exactly as before", before == after, (before, after))
    raw = open(vault.path(), "rb").read()
    check("the vault file holds the key encrypted only", KEY_MARK[0].encode() not in raw and b"PRIVATE" not in raw
          and PERSON.encode() not in raw)
    check("the vault file stays 0600", oct(os.stat(vault.path()).st_mode & 0o777) == "0o600")
    dup = v.answer(add_request())
    check("the same certificate twice: CERTIFICATE_EXISTS", dup.get("code") == "CERTIFICATE_EXISTS", dup)
    forged = dict(add_request(), certificate=FILES["mid_pem"], chain=[])
    out = v.answer(forged)
    check("the vault checks the key is the certificate's itself (a forged request: KEY_MISMATCH)",
          out.get("code") == "KEY_MISMATCH", out)
    out = v.answer(dict(add_request(), certificate=FILES["me_pem"] + FILES["root_pem"]))
    check("... and that any other certificate given with it is its issuer (else BAD_CHAIN)",
          out.get("code") == "BAD_CHAIN", out)
    lst = v.answer({"op": "certificates"})
    check("certificates lists the public facts only", lst.get("ok") and len(lst["certificates"]) == 1
          and "key" not in lst["certificates"][0] and "BEGIN" not in json.dumps(lst), lst)
    old_op = {"op": "certificate", "host": "sede.example", "port": 443}
    check("the old certificate request (the one answer that carried the key) is an unknown request",
          v.answer(old_op) == {"ok": False, "code": "BAD_REQUEST"}
          and v.answer(old_op, who=(os.getpid(), 1, 1)) == {"ok": False, "code": "BAD_REQUEST"}, v.answer(old_op))
    content = s.load()
    check("the vault's content keeps its version and entries", content["version"] == 1 and len(content["entries"]) == 1)
    cid = lst["certificates"][0]["id"]
    gone = v.answer({"op": "certificate-remove", "id": cid})
    check("certificate-remove removes it, and the marker goes", gone.get("ok") and not vault.has_certificates()
          and not vault.certificates(s.load()), gone)
    check("an unknown id: NOT_FOUND", v.answer({"op": "certificate-remove", "id": "nope"}).get("code") == "NOT_FOUND")
    for k, f in (("pem", "x"), ("key", "-----BEGIN ENCRYPTED PRIVATE KEY-----\nx")):
        r = add_request()
        r["key" if k == "key" else "certificate"] = f
        check(f"a broken {k} is refused", not v.answer(r).get("ok"))
    s.close()


# --- The commands, in the person's terminal ------------------------------------------------------------------------

def osyr_env(extra=None):
    env = dict(os.environ, PYTHONPATH=LIB)
    env.update(extra or {})
    return env


def osyr(*args, extra=None, timeout=120):
    """The osyr command as the assistant runs it: no terminal."""
    p = subprocess.run([sys.executable, "-B", "-m", "osyr.cli", *args, "--json"], capture_output=True, text=True,
                       timeout=timeout, env=osyr_env(extra), stdin=subprocess.DEVNULL, start_new_session=True)
    try:
        return json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"ok": False, "code": "NO_JSON", "out": p.stdout + p.stderr}


def on_terminal(args, answers, timeout=60):
    """The osyr command in a terminal the 'person' types in; (exit code, what the terminal showed)."""
    pid, fd = pty.fork()
    if pid == 0:
        os.execve(sys.executable, [sys.executable, "-B", "-m", "osyr.cli", *args], osyr_env())
    out, todo, end, status = b"", list(answers), time.time() + timeout, None
    try:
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
            while todo and todo[0][0].encode() in out[-300:]:
                prompt_text, answer = todo.pop(0)
                out += b"<<" + prompt_text.encode() + b">>"
                time.sleep(0.05)
                os.write(fd, answer.encode() + b"\n")
            done, st = os.waitpid(pid, os.WNOHANG)
            if done:
                status = st
                try:
                    while True:
                        more = os.read(fd, 65536)
                        if not more:
                            break
                        out += more
                except OSError:
                    pass
                break
    finally:
        os.close(fd)
    if status is None:
        os.kill(pid, signal.SIGKILL)
        _, status = os.waitpid(pid, 0)
    return os.waitstatus_to_exitcode(status), out.decode("utf-8", "replace")


def command_cases():
    r = osyr("passwords", "certificate", "import", FILES["me_path"])
    check("import without a terminal (the assistant's commands): USER_ONLY", r.get("code") == "USER_ONLY", r)
    r = osyr("passwords", "certificate", "list")
    check("list without a terminal: USER_ONLY", r.get("code") == "USER_ONLY", r)
    rc, out = on_terminal(["passwords", "certificate", "import", FILES["me_path"]],
                          [("certificate file's password", "wrong one")])
    check("a wrong file password is told plainly, nothing asked after it", rc != 0
          and "not the certificate file's password" in out and "Master password" not in out, out[-400:])
    rc, out = on_terminal(["passwords", "certificate", "import", FILES["old_path"]],
                          [("certificate file's password", P12_PW)])
    check("an expired certificate is told with its date and refused", rc != 0 and "expired on 20" in out
          and "new one" in out, out[-400:])
    rc, out = on_terminal(["passwords", "certificate", "import", FILES["me_path"]],
                          [("certificate file's password", P12_PW), ("Master password", MASTER)])
    check("import in a terminal: the file's password, then the master password; done", rc == 0
          and f"Imported: {PERSON}" in out and "expires in" in out, out[-600:])
    check("the file's password is never echoed", P12_PW not in out.replace(f"<<certificate file's password>>", ""))
    rc, out = on_terminal(["passwords", "certificate", "list"], [("Master password", MASTER)])
    check("list in a terminal shows the name, issuer and date", rc == 0 and PERSON in out
          and "OSYR Test Citizen CA" in out and "BEGIN" not in out, out[-400:])
    check("the vault now has the marker", vault.has_certificates())
    rc, out = on_terminal(["passwords", "status"], [])
    check("status is as before (locked: no daemon)", "locked" in out, out[-200:])


def chat_cases():
    import importlib.machinery
    import importlib.util
    loader = importlib.machinery.SourceFileLoader("osyr_chat_cc", os.path.join(OVERLAY, "bin", "osyr-chat"))
    chat = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat_cc", loader))
    loader.exec_module(chat)
    check("the assistant's passwords commands are the same six", chat.PASSWORDS_AGENT ==
          ("list", "status", "lock", "generate", "fill", "delete"), chat.PASSWORDS_AGENT)
    src = open(os.path.join(OVERLAY, "bin", "osyr-chat")).read()
    check("osyr-chat does not name certificates (nothing the model reads changed)", "certificate import" not in src)


def leak_cases():
    every = [P12_PW, KEY_MARK[0], PERSON, "99999999R", MASTER]
    found = []
    for base in (os.environ["XDG_STATE_HOME"], RUN):
        for d, _, files in os.walk(base):
            for f in files:
                try:
                    data = open(os.path.join(d, f), "rb").read()
                except OSError:
                    continue
                found += [(os.path.join(d, f), s) for s in every if s.encode() in data]
    check("no file password, key, name or ID number in the state and runtime folders", not found, found)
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
                    check(f"nothing of the certificate in the report's {m.name}", not hits, hits)


def main():
    if not ossl.available():
        print("clientcert cases: SKIP (no libcrypto)")
        return 0
    if not make_certificates():
        print("clientcert cases: SKIP (no cryptography package to make the test certificates)")
        return 0
    try:
        for cases in (pkcs12_cases, vault_cases, command_cases, chat_cases, leak_cases):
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
        shutil.rmtree(TMP, ignore_errors=True) if not os.environ.get("KEEP") else print(TMP)
    print(f"clientcert cases: {len(bad)} failed of {TOTAL}" if bad else f"clientcert cases: all {TOTAL} passed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
