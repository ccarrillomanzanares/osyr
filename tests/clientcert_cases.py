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
- the browser's helper end to end (a stand-in engine that starts the real osyr-vault-cert, the real vault process,
  a stand-in for the vault's window): the person's yes sends the PEM to that engine only, Esc sends none, a locked
  vault opens its window first, a process that is not a tab's engine gets nothing, an expired certificate is told;
- the engine's patch (package/falken-browser-ext/cog/0002) and the browser passing it the helper;
- leaks: no key, no file password and no certificate name in any log or state file, nor in a problem report.

The engine itself (cog and WPE WebKit with this patch, a TLS server that requires a certificate) is checked by
tests/clientcert_engine.py on the build machine and by the vm check [browser-clientcert].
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
HELPER = os.path.join(LIB, "osyr-vault-cert")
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
                  OSYR_TEST_PASSWORDS_NO_SCREEN_CHECK="1",
                  OSYR_TEST_PASSWORDS_COG=os.path.realpath(sys.executable),
                  OSYR_TEST_PASSWORDS_CERT_HELPER=HELPER)
sys.dont_write_bytecode = True
sys.path.insert(0, LIB)

from osyr.passwords import cli as pcli, daemon, ossl, pkcs12, prompt, vault  # noqa: E402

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
    # Servers for the probe: one the test root vouches for, one for another name, one self-signed
    from cryptography.x509 import DNSName, IPAddress, SubjectAlternativeName
    import ipaddress
    for tag, san, signer in (("good", IPAddress(ipaddress.ip_address("127.0.0.1")), "root"),
                             ("wrongname", DNSName("wrong.example"), "root"),
                             ("selfsigned", IPAddress(ipaddress.ip_address("127.0.0.1")), "self")):
        k = ec.generate_private_key(ec.SECP256R1())
        subj = name("127.0.0.1")
        b = (x509.CertificateBuilder().subject_name(subj).issuer_name(root.subject if signer == "root" else subj)
             .public_key(k.public_key()).serial_number(x509.random_serial_number())
             .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=5))
             .add_extension(SubjectAlternativeName([san]), critical=False))
        crt = b.sign(root_key if signer == "root" else k, hashes.SHA256())
        for ext, data in (("pem", crt.public_bytes(serialization.Encoding.PEM)),
                          ("key", k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                  serialization.NoEncryption()))):
            with open(os.path.join(TMP, f"srv-{tag}.{ext}"), "wb") as fh:
                fh.write(data)
    with open(os.path.join(TMP, "trust.pem"), "w") as fh:
        fh.write(FILES["root_pem"])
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
    check("the certificate op refuses a caller that is not the browser's helper (no peer)",
          v.answer({"op": "certificate", "host": "sede.example", "port": 443}).get("code") == "NOT_BROWSER")
    check("... nor this test's own process",
          v.answer({"op": "certificate", "host": "sede.example", "port": 443}, peer=os.getpid()).get("code")
          == "NOT_BROWSER")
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


# --- The browser's helper, end to end -----------------------------------------------------------------------------

ENGINE = r'''
import json, os, subprocess, sys
# A stand-in for the tab's engine (cog with OSYR's patch): it starts the helper as cog does and keeps what it said
helper, out_path, stdin_text = sys.argv[1], sys.argv[2], sys.argv[3]
go = sys.stdin.readline()          # (the test writes tabs.json first, then says go)
p = subprocess.run([helper], input=stdin_text.encode(), capture_output=True, timeout=120)
open(out_path, "wb").write(p.stdout)
'''

PROMPT_FAKE = r'''
import json, os, socket, sys
path, record, answer = sys.argv[1], sys.argv[2], sys.argv[3]
token = os.environ["OSYR_VAULT_PROMPT_TOKEN"]
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.connect(path)
f = s.makefile("rwb")
f.write(json.dumps({"token": token}).encode() + b"\n"); f.flush()
q = json.loads(f.readline())
helpers = []   # (while the person is asked: the helper, whose cmdline starts with its path, must already be not
for pid in filter(str.isdigit, os.listdir("/proc")):   # dumpable: its /proc/PID/exe and environ then refused)
    try:
        if not open(f"/proc/{pid}/cmdline", "rb").read().split(b"\0")[0].endswith(b"/osyr-vault-cert"):
            continue
    except OSError:
        continue
    try:
        open(f"/proc/{pid}/environ", "rb").read()
        helpers.append("dumpable")
    except PermissionError:
        helpers.append("not dumpable")
    except OSError:
        pass
q["_helpers_proc_owner"] = helpers
with open(record, "a") as fh:
    fh.write(json.dumps(q) + "\n")
answer = open(answer).read().strip()
if answer == "silent":
    sys.exit(0)   # (the window closed without a key)
if answer == "wait":
    import time
    time.sleep(30)   # (the person does nothing: the vault locks meanwhile)
key = q["choices"][0]["key"] if answer == "first" and q["choices"] else None
f.write(json.dumps({"key": key}).encode() + b"\n"); f.flush()
'''

UNLOCK_FAKE = r'''
import os, sys
sys.path.insert(0, sys.argv[1])
from osyr.passwords import cli, vault
s = vault.open_with(bytearray(os.environ["TEST_MASTER"].encode()))
try:
    cli.start_daemon(s)
finally:
    s.close()
'''


def run_engine(stdin_text, tab_listed=True):
    """The stand-in engine starts the helper; returns what the helper wrote to the engine."""
    out_path = os.path.join(TMP, f"engine-{time.time_ns()}.out")
    eng = os.path.join(TMP, "engine.py")
    with open(eng, "w") as fh:
        fh.write(ENGINE)
    p = subprocess.Popen([sys.executable, "-I", eng, HELPER, out_path, stdin_text], stdin=subprocess.PIPE,
                         env=dict(os.environ, XDG_DATA_HOME=os.path.join(TMP, "profile-data"),
                                  FALKEN_BROWSER_HOME_XDG_DATA_HOME=os.environ["XDG_DATA_HOME"],
                                  FALKEN_BROWSER_HOME_XDG_CACHE_HOME=""))
    tabs = os.path.join(RUN, "falken", "browser", "tabs.json")
    os.makedirs(os.path.dirname(tabs), mode=0o700, exist_ok=True)
    os.chmod(os.path.dirname(tabs), 0o700)
    os.chmod(os.path.dirname(os.path.dirname(tabs)), 0o700)
    with open(tabs, "w") as fh:
        json.dump({"next": 2, "current": "t1", "tabs": [{"id": "t1", "pid": p.pid if tab_listed else 1,
                                                          "start": daemon.start_time(p.pid)}]}, fh)
    p.stdin.write(b"go\n")
    p.stdin.close()
    p.wait(timeout=150)
    try:
        return open(out_path, "rb").read()
    except OSError:
        return b""


class tls_server:
    """A local TLS server with one of the test servers' certificates, that requires a client certificate."""
    def __init__(self, tag, tls12=False):
        import socket
        import ssl
        import threading
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(os.path.join(TMP, f"srv-{tag}.pem"), os.path.join(TMP, f"srv-{tag}.key"))
        if tls12:
            ctx.maximum_version = ssl.TLSVersion.TLSv1_2
        ctx.verify_mode = ssl.CERT_REQUIRED
        ctx.load_verify_locations(os.path.join(TMP, "trust.pem"))
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(8)
        self.sock.settimeout(0.5)
        self.port = self.sock.getsockname()[1]
        self.done = False
        self.accepted = 0

        def serve():
            while not self.done:
                try:
                    c, _ = self.sock.accept()
                except OSError:
                    continue
                self.accepted += 1
                try:
                    c.settimeout(3)
                    with ctx.wrap_socket(c, server_side=True) as t:
                        t.recv(1)
                except (OSError, ssl.SSLError):
                    pass
                finally:
                    c.close()
        threading.Thread(target=serve, daemon=True).start()

    def stop(self):
        self.done = True
        self.sock.close()


def probe_cases():
    from osyr.passwords import certhelper
    os.environ["OSYR_TEST_PASSWORDS_TRUST"] = os.path.join(TMP, "trust.pem")
    os.environ.pop("OSYR_TEST_PASSWORDS_PROBE", None)
    for tag, tls12, host, want, what in (
            ("good", False, "127.0.0.1", True, "a trusted server that requires a certificate (TLS 1.3): go on"),
            ("good", True, "127.0.0.1", True, "... in TLS 1.2: go on"),
            ("selfsigned", False, "127.0.0.1", False, "a self-signed server (TLS 1.3): refused before any window"),
            ("selfsigned", True, "127.0.0.1", False, "... in TLS 1.2: refused"),
            ("wrongname", False, "127.0.0.1", False, "a server whose certificate is for another name: refused")):
        srv = tls_server(tag, tls12)
        try:
            check(f"probe: {what}", certhelper.probe_server(host, srv.port) is want)
        finally:
            srv.stop()
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    check("probe: nothing listening (the engine will fail by itself): go on, not refused",
          certhelper.probe_server("127.0.0.1", port) is True)
    # A name lookup that hangs: the whole probe gives up after 8 s (and goes on)
    real = socket.getaddrinfo
    socket.getaddrinfo = lambda *a, **k: (time.sleep(30), real(*a, **k))[1]
    t0 = time.monotonic()
    try:
        out = certhelper.probe_server("slow.example", 443)
    finally:
        socket.getaddrinfo = real
    took = time.monotonic() - t0
    check("probe: a name lookup that hangs: given up after 8 s in all (go on)", out is True and 7 < took < 10, took)
    # A proxy carries the engine's connections: the probe (which would go direct) is skipped
    srv = tls_server("selfsigned")
    try:
        os.environ["https_proxy"] = "http://127.0.0.1:9"
        check("probe: with the session's https_proxy the probe is skipped (no connection)",
              certhelper.probe_server("127.0.0.1", srv.port) is True and srv.accepted == 0, srv.accepted)
        os.environ["no_proxy"] = "127.0.0.1"
        check("... unless the host is in no_proxy (then it checks, and refuses this self-signed one)",
              certhelper.probe_server("127.0.0.1", srv.port) is False)
    finally:
        os.environ.pop("https_proxy", None)
        os.environ.pop("no_proxy", None)
        srv.stop()
    # IPv6 sites are shown [addr] and [addr]:port
    check("an IPv6 site: [addr] for 443, [addr]:port otherwise; what is not an address is refused",
          daemon.cert_site("::1", 443) == "[::1]" and daemon.cert_site("::1", 8443) == "[::1]:8443"
          and daemon.cert_site("[::1]", 8443) == "[::1]:8443" and daemon.cert_site("1:2:zz", 443) is None
          and daemon.page_site("https://[::1]:8443/x") == "[::1]",
          (daemon.cert_site("::1", 443), daemon.cert_site("::1", 8443), daemon.page_site("https://[::1]:8443/x")))


def unlock_vault():
    s = vault.open_with(pw())
    pcli.start_daemon(s)
    s.close()


def helper_cases():
    asked = os.path.join(TMP, "asked.jsonl")
    answer = os.path.join(TMP, "prompt-answer")
    pf = os.path.join(TMP, "prompt_fake.py")
    with open(pf, "w") as fh:
        fh.write(PROMPT_FAKE)
    os.environ["OSYR_TEST_PASSWORDS_PROMPT"] = json.dumps([sys.executable, pf, "{sock}", asked, answer])
    os.environ["OSYR_TEST_PASSWORDS_PROBE"] = "off"   # (the made-up sites below: probe_cases checks the probe)
    uf = os.path.join(TMP, "unlock_fake.py")
    with open(uf, "w") as fh:
        fh.write(UNLOCK_FAKE)

    def says(a):
        with open(answer, "w") as fh:
            fh.write(a)
    request = "sede.example.gob.es\n443\nhttps://www.example.cat/tramits?x=1\n"
    # The vault locked, and the person does not unlock it: nothing sent, asked again later
    os.environ["OSYR_TEST_PASSWORDS_UNLOCK"] = json.dumps(["true"])
    out = run_engine(request)
    check("locked and not unlocked: SKIP (none this time, asked again)", out == b"SKIP\n", out)
    # The vault locked; its window (a stand-in) unlocks it; the person presses the letter
    os.environ["OSYR_TEST_PASSWORDS_UNLOCK"] = json.dumps([sys.executable, "-I", uf, LIB])
    os.environ["TEST_MASTER"] = MASTER
    says("first")
    out = run_engine(request)
    first, _, pem_out = out.partition(b"\n")
    check("... the first line names the vault's socket, so that the engine forgets the yes when the vault locks",
          first == b"OK " + daemon.socket_path().encode(), first)
    check("locked: the vault's window unlocks it, the person says yes: OK and the PEM", out.startswith(b"OK /")
          and out.count(b"BEGIN CERTIFICATE") == 3 and b"BEGIN PRIVATE KEY" in out and KEY_MARK[0].encode() in out,
          out[:200])
    check("the PEM starts with the person's certificate (GLib takes the first one with the key)",
          pem_out.decode().startswith(FILES["me_pem"]), pem_out[:80])
    q = [json.loads(line) for line in open(asked)]
    check("the window names the site that asks, and the page's site", q and q[-1]["action"] == "certificate"
          and q[-1]["site"] == "sede.example.gob.es" and q[-1]["page"] == "www.example.cat", q[-1:])
    check("... with the certificate's name, issuer and date, never its key", PERSON in q[-1]["choices"][0]["user"]
          and "valid until" in q[-1]["choices"][0]["user"] and "BEGIN" not in json.dumps(q), q[-1:])
    check("... and a letter to press", len(q[-1]["choices"][0]["key"]) == 1)
    check("while the person is asked, before any key is sent, the helper is already not dumpable",
          q[-1]["_helpers_proc_owner"] == ["not dumpable"], q[-1]["_helpers_proc_owner"])
    says("cancel")
    out = run_engine("sede.example.gob.es\n8443\nhttps://sede.example.gob.es/\n")
    check("Esc (or nothing pressed): NO, and the site's port is shown", out == b"NO\n"
          and json.loads(open(asked).read().splitlines()[-1])["site"] == "sede.example.gob.es:8443", out)
    says("first")
    n = len(open(asked).read().splitlines())
    out = run_engine(request, tab_listed=False)
    check("a process that is not a tab's engine gets nothing, and the person is not asked",
          out == b"NONE\n" and len(open(asked).read().splitlines()) == n, out)
    out = run_engine("bad host name\n443\n\n")
    check("what is not a host: NONE, nothing asked", out == b"NONE\n" and len(open(asked).read().splitlines()) == n,
          out)
    out = run_engine("a" * 90 + ".example.org\n443\n\n")
    check("a host over 100 letters: NONE, no window (never shown cut)", out == b"NONE\n"
          and len(open(asked).read().splitlines()) == n, out)
    out = run_engine("sede.example.gob.es\n443\nhttps://" + "p" * 120 + ".example/\n")
    q = json.loads(open(asked).read().splitlines()[-1])
    check("a page whose site is over 100 letters: the window says 'a page of another site' (\"-\"), not the name cut",
          out.startswith(b"OK /") and q["page"] == "-", (out[:20], q.get("page")))
    # The window closed without an answer: not the person's no (SKIP: asked again later)
    says("silent")
    out = run_engine(request)
    check("the window closed without a key: SKIP, not NO", out == b"SKIP\n", out)
    # The vault locks while the question is up: the question ends, nothing is sent
    says("wait")
    import threading
    t0 = time.monotonic()
    threading.Timer(2.5, lambda: pcli.call({"op": "lock"}, timeout=5)).start()
    out = run_engine(request)
    check("the vault locked while the person was asked: the question ends at once, nothing sent (SKIP)",
          out == b"SKIP\n" and time.monotonic() - t0 < 20, (out, time.monotonic() - t0))
    unlock_vault()
    # The marker gone (a vault restored from a backup): the vault is asked anyway when it is open...
    says("first")
    os.unlink(vault.certificates_marker())
    out = run_engine(request)
    check("no marker but an open vault with a certificate: asked as usual (OK)", out.startswith(b"OK /"), out[:20])
    # ... and opening the vault puts the marker back
    pcli.call({"op": "lock"}, timeout=5)
    time.sleep(0.5)
    check("(asking an unlocked vault without the marker put the marker back)", vault.has_certificates())
    os.unlink(vault.certificates_marker())
    os.environ["OSYR_TEST_PASSWORDS_UNLOCK"] = json.dumps(["true"])
    n = len(open(asked).read().splitlines())
    out = run_engine(request)
    check("no marker and the vault locked: NONE, no window of any kind", out == b"NONE\n"
          and len(open(asked).read().splitlines()) == n, out)
    os.environ["OSYR_TEST_PASSWORDS_UNLOCK"] = json.dumps([sys.executable, "-I", uf, LIB])
    unlock_vault()
    check("unlocking the vault puts the marker back (it follows the vault opened)", vault.has_certificates())
    # The server that asks is not trusted: no window, nothing sent, the vault's log says why
    srv = tls_server("selfsigned")
    try:
        os.environ["OSYR_TEST_PASSWORDS_PROBE"] = "on"
        os.environ["OSYR_TEST_PASSWORDS_TRUST"] = os.path.join(TMP, "trust.pem")
        n = len(open(asked).read().splitlines())
        out = run_engine(f"127.0.0.1\n{srv.port}\nhttps://127.0.0.1:{srv.port}/\n")
        check("a server whose own certificate is not trusted asks for one: NONE, no window",
              out == b"NONE\n" and len(open(asked).read().splitlines()) == n, out)
        log = open(os.path.join(os.environ["XDG_STATE_HOME"], "osyr", "passwords.log")).read()
        check("... and the vault's log says certificate_refused UNTRUSTED_SERVER",
              '"certificate_refused", "why": "UNTRUSTED_SERVER"' in log, log[-300:])
    finally:
        os.environ["OSYR_TEST_PASSWORDS_PROBE"] = "off"
        srv.stop()
    # The engine's time is up while the helper waits for the master password: SIGTERM closes that window
    pcli.call({"op": "lock"}, timeout=5)
    time.sleep(0.5)
    pidfile = os.path.join(TMP, "unlock-window.pid")
    os.environ["OSYR_TEST_PASSWORDS_UNLOCK"] = json.dumps(
        [sys.executable, "-c", f"import os, time; open({pidfile!r}, 'w').write(str(os.getpid())); time.sleep(60)"])
    h = subprocess.Popen([sys.executable, "-I", HELPER], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    h.stdin.write(request.encode())
    h.stdin.close()
    end = time.monotonic() + 20
    while not os.path.exists(pidfile) and time.monotonic() < end:
        time.sleep(0.1)
    time.sleep(0.3)
    wpid = int(open(pidfile).read()) if os.path.exists(pidfile) else 0
    h.send_signal(signal.SIGTERM)
    try:
        h.wait(timeout=5)
    except subprocess.TimeoutExpired:
        h.kill()
        h.wait()
    time.sleep(0.3)
    alive = os.path.exists(f"/proc/{wpid}") and b"zombie" not in open(f"/proc/{wpid}/status", "rb").read() \
        if wpid else True
    check("SIGTERM to the helper (the engine's time is up): it ends and closes the unlock window it opened",
          wpid and h.returncode is not None and not alive, (wpid, h.returncode, alive))
    if alive and wpid:
        os.kill(wpid, signal.SIGKILL)
    os.environ["OSYR_TEST_PASSWORDS_UNLOCK"] = json.dumps([sys.executable, "-I", uf, LIB])
    unlock_vault()
    # Only expired certificates: the window says so, nothing is sent
    s = vault.open_with(pw())
    old = pkcs12.read(FILES["old"], pw(P12_PW))

    def only_old(content):
        content["certificates"] = [vault.new_certificate(old.cert_pem, old.chain_pem, bytes(old.key_pem).decode(),
                                                         old.facts)]
    s.change(only_old)
    old.close()
    s.close()
    out = run_engine(request)
    last = json.loads(open(asked).read().splitlines()[-1])
    check("only an expired certificate: the window tells it, with no letter, and nothing is sent", out == b"SKIP\n"
          and not last["choices"] and "EXPIRED" in last["expired"][0], (out, last))
    # No certificate at all: no window, no vault
    s = vault.open_with(pw())
    s.change(lambda c: (c.pop("certificates", None), vault.note_certificates(c)))
    s.close()
    n = len(open(asked).read().splitlines())
    srv = tls_server("selfsigned")
    os.environ["OSYR_TEST_PASSWORDS_PROBE"] = "on"
    try:
        out0 = run_engine(f"127.0.0.1\n{srv.port}\n\n")
        check("no certificate in the vault: no probe either (the server saw no connection)",
              out0 == b"NONE\n" and srv.accepted == 0, (out0, srv.accepted))
    finally:
        os.environ["OSYR_TEST_PASSWORDS_PROBE"] = "off"
        srv.stop()
    out = run_engine(request)
    check("no certificate in the vault: NONE at once, the person is not asked", out == b"NONE\n"
          and len(open(asked).read().splitlines()) == n and not vault.has_certificates(), out)
    pcli.call({"op": "lock"}, timeout=5)
    log = open(os.path.join(os.environ["XDG_STATE_HOME"], "osyr", "passwords.log")).read()
    check("the vault's log says what happened, in fixed words", '"certificate"' in log
          and '"certificate_refused", "why": "DECLINED"' in log and '"why": "NOT_BROWSER"' in log, log[-600:])
    check("... and never a site nor a name", "sede.example" not in log and PERSON not in log)


def prompt_cases():
    import io
    real = sys.stdout
    sys.stdout = io.StringIO()
    try:
        prompt.show({"action": "certificate", "site": "sede.example\x1b[2J", "page": "www.example.cat",
                     "choices": [{"user": "NAME \x1b]0;x\x07 (issued by CA)", "key": "K"}], "expired": []})
        shown = sys.stdout.getvalue()
    finally:
        sys.stdout = real
    body = shown.split("\x1b[2J\x1b[H", 1)[1]
    check("the certificate window: the site, the letter, Esc, and what sending means", "sede.example" in body
          and "press  K   to send" in body and "Esc" in body and "who you are" in body, body)
    check("... with no control characters from the request or the certificate", "\x1b" not in body
          and "\x07" not in body, repr(body))

    def shown_for(q):
        sys.stdout = io.StringIO()
        try:
            prompt.show(dict({"action": "certificate", "choices": [{"user": "NAME", "key": "K"}], "expired": []}, **q))
            return sys.stdout.getvalue().split("\x1b[2J\x1b[H", 1)[1]
        finally:
            sys.stdout = real
    long_host = "a" * 60 + "." + "b" * 60 + "." + "c" * 60 + ".example"
    body = shown_for({"site": long_host + ":8443", "page": "www.example.cat"})
    flat = "".join(line.strip() for line in body.split("\n"))
    check("the window: the site that asks first, whole (a 190-letter name broken over lines, not cut), with its port",
          (long_host + ":8443") in flat and all(len(line) <= 104 for line in body.split("\n")), body)
    check("... then the page's site when it is another, then a warning",
          flat.index(long_host) < flat.index("asked by a page of") < flat.index("www.example.cat") < flat.index("Careful"),
          body)
    body = shown_for({"site": "sede.example.cat:8443", "page": "sede.example.cat"})
    check("... no page line nor warning when the page is the same site (another port)", "asked by a page" not in body
          and "Careful" not in body, body)
    body = shown_for({"site": "[2001:db8::1]:8443", "page": "[2001:db8::1]"})
    check("... an IPv6 site shown [addr]:port, and its own page is not 'another site'", "[2001:db8::1]:8443" in body
          and "asked by a page" not in body, body)
    body = shown_for({"site": "sede.example\u0430.cat", "page": "p\u00e1gina.cat"})
    check("... names in ASCII only (no look-alike letters)", all(ord(c) < 128 for c in body.replace("—", "")), repr(body))


def chat_cases():
    import importlib.machinery
    import importlib.util
    loader = importlib.machinery.SourceFileLoader("osyr_chat_cc", os.path.join(OVERLAY, "bin", "osyr-chat"))
    chat = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat_cc", loader))
    loader.exec_module(chat)
    check("the assistant's passwords commands are the same six", chat.PASSWORDS_AGENT ==
          ("list", "status", "lock", "generate", "fill", "delete"), chat.PASSWORDS_AGENT)
    src = open(os.path.join(OVERLAY, "bin", "osyr-chat")).read()
    check("osyr-chat does not name certificates (nothing the model reads changed)", "certificate import" not in src
          and "osyr-vault-cert" not in src)


def patch_cases():
    p = open(os.path.join(ROOT, "package", "falken-browser-ext", "cog", "0004-launcher-client-certificate.patch")).read()
    check("the engine's patch: the option, the signal, the helper's answers", '"client-certificate-helper"' in p
          and '"authenticate"' in p and "WEBKIT_AUTHENTICATION_SCHEME_CLIENT_CERTIFICATE_REQUESTED" in p
          and 'memcmp(bytes, "OK /", 4)' in p and 'memcmp(bytes, "NO\\n", 3)' in p)
    check("... a yes forgotten when the vault locks; never with --ignore-tls-errors; popups too (emission hook)",
          "g_hash_table_remove_all(s_certs.allowed)" in p and "cert_vault_open(allowed)" in p
          and "s_options.ignore_tls_errors ||" in p and "g_signal_add_emission_hook" in p)
    check("... the helper's time limit: the source forgotten once it ran, SIGTERM first (the helper closes its window)",
          "run->timeout_id = 0;" in p and "if (run->timeout_id)" in p and "g_subprocess_send_signal(run->proc, SIGTERM)" in p)
    check("... any answer but a yes (a no too) is kept 10 minutes, at most 5 windows per tab whatever the host or port",
          "#define CERT_SKIP_SECONDS   600" in p and "#define CERT_WINDOWS_MAX    5" in p and "s_certs.windows++" in p
          and "s_certs.refused" not in p and "s_certs.hosts" not in p)
    check("... the 10-minute table bounded: expired entries dropped on insert, at most 64, the oldest out",
          "#define CERT_SKIP_MAX       64" in p and "g_hash_table_foreach_remove(s_certs.skipped, cert_skip_expired" in p
          and "g_hash_table_size(s_certs.skipped) >= CERT_SKIP_MAX" in p)
    check("... the answer buffer wiped, the credential for this process only, none means NULL (handshake goes on)",
          "cert_wipe(bytes, len)" in p and "WEBKIT_CREDENTIAL_PERSISTENCE_NONE" in p
          and "webkit_authentication_request_authenticate(request, NULL)" in p)
    check("... HTTP authentication is left as it was", "return FALSE; /* (anything else as before) */" in p)
    mk = open(os.path.join(ROOT, "external.mk")).read()
    check("every patch of the folder is applied to cog", "package/falken-browser-ext/cog \\*.patch" in mk)
    app = open(os.path.join(OVERLAY, "lib", "falken", "apps", "browser", "browser_app.py")).read()
    check("the browser gives each tab's engine the helper", 'f"--client-certificate-helper={CERT_HELPER}"' in app
          and 'CERT_HELPER = "/usr/lib/osyr/osyr-vault-cert"' in app and "FALKEN_BROWSER_HOME_XDG_DATA_HOME" in app)
    check("the helper is executable and starts with the system's Python, isolated",
          os.access(HELPER, os.X_OK) and open(HELPER).readline().strip() == "#!/usr/bin/python3 -I")


def leak_cases():
    every = [P12_PW, KEY_MARK[0], PERSON, "99999999R", MASTER]
    found = []
    for base in (os.environ["XDG_STATE_HOME"], RUN, os.path.join(TMP, "profile-data")):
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
        for cases in (pkcs12_cases, vault_cases, command_cases, helper_cases, probe_cases, prompt_cases, chat_cases,
                      patch_cases, leak_cases):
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
