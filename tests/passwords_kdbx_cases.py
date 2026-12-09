#!/usr/bin/env python3
"""OSYR — the password vault's KDBX 4 reader and writer (osyr/passwords/kdbx.py).

Usage: tests/passwords_kdbx_cases.py     prints the cases that fail; exit code 1 if any.
Round trips, the failure codes (wrong password, a flipped byte, a cut file, DOCTYPE, KDBX 3, over-cap settings), key
files, and an independent encoder and decoder written with the `cryptography` package (skipped, with a note, where it
is missing: the image has none) that checks kdbx.read opens other programs' files and that kdbx.write makes files
others can open. Argon2d is checked against RFC 9106's vector through ossl.
"""
import base64
import gzip
import hashlib
import os
import struct
import sys
import time
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr")
sys.path.insert(0, LIB)
from osyr.passwords import kdbx, ossl  # noqa: E402

bad = []
FAST = dict(memory_kib=256, passes=2, lanes=2)  # a cheap Argon2 for the many small cases


def check(name, ok, detail=""):
    if not ok:
        bad.append(name)
        print(f"FAIL {name}: {detail}")


def code_of(fn, *a, **k):
    try:
        fn(*a, **k)
    except kdbx.KdbxError as e:
        return e.code
    except Exception as e:  # noqa: BLE001
        return "EXC " + type(e).__name__
    return None


def pw(s="correct horse"):
    return bytearray(s.encode())


def norm(entries):
    keys = ("title", "url", "username", "password", "notes", "group", "otp")
    return sorted(tuple(e.get(k, "") for k in keys) for e in entries)


def full(e, group="OSYR"):
    d = {k: "" for k in ("title", "url", "username", "password", "notes", "otp")}
    d.update(e)
    d.setdefault("group", group)
    return d


SAMPLE = [
    {"title": "Bank", "url": "https://bank.example", "username": "ana", "password": "p@ss<&>\"w",
     "notes": "line1\r\nline2\n\ttab",
     "group": "OSYR/Money", "otp": "otpauth://totp/x?secret=ABC"},
    {"title": "Mail éñ中\U0001f511", "username": "üser", "password": "çàñ\U0001f600", "group": "OSYR"},
    {"title": "", "password": "", "group": "OSYR/Money/Cards"},
    {"title": "Deep", "password": "x", "notes": "  spaces  ", "group": "OSYR/A/B/C"},
]


def roundtrip_cases():
    want = norm([full(e, e.get("group", "OSYR")) for e in SAMPLE])
    data = kdbx.write(SAMPLE, pw())
    check("rt-signature", data[:8] == bytes.fromhex("03d9a29a67fb4bb5"), data[:8])
    check("rt-public-write", norm(kdbx.read(data, pw())) == want, norm(kdbx.read(data, pw())))
    d2 = kdbx._write(SAMPLE, pw(), **FAST)
    check("rt-fast", norm(kdbx.read(d2, pw())) == want)
    check("rt-fresh-randomness", d2 != kdbx._write(SAMPLE, pw(), **FAST))
    check("rt-no-plaintext", b"p@ss" not in d2 and b"Bank" not in d2)
    # a group without the root's name goes below the root
    got = kdbx.read(kdbx._write([{"title": "t", "group": "Web/News"}], pw(), **FAST), pw())
    check("rt-group-default-root", got[0]["group"] == "OSYR/Web/News", got)
    got = kdbx.read(kdbx._write([{"title": "t"}], pw(), **FAST), pw())
    check("rt-group-none", got[0]["group"] == "OSYR", got)
    check("rt-empty", kdbx.read(kdbx._write([], pw(), **FAST), pw()) == [])
    many = [{"title": f"e{i}", "password": f"pw{i}", "username": f"u{i}", "group": f"OSYR/g{i % 7}"}
            for i in range(400)]
    got = norm(kdbx.read(kdbx._write(many, pw(), **FAST), pw()))
    check("rt-many", got == norm([full(e, e["group"]) for e in many]))
    big = os.urandom(1_500_000).hex() + "\r\né"  # over 1 MiB in the XML, and and still over it after gzip
    noisy = [{"title": "big", "notes": big, "password": "k"}]
    d3 = kdbx._write(noisy, pw(), **FAST)
    check("rt-long-notes", kdbx.read(d3, pw())[0]["notes"] == big)
    check("rt-long-blocks", len(d3) > kdbx.BLOCK + 4096, len(d3))
    check("rt-password-bytes", kdbx.read(d2, bytearray(b"correct horse")) == kdbx.read(d2, pw()))
    # characters XML cannot hold are refused, not changed
    check("rt-control-char", code_of(kdbx.write, [{"title": "t", "password": "a\x01b"}], pw()) == "EXC ValueError")
    check("rt-lone-surrogate", code_of(kdbx.write, [{"title": "\ud800"}], pw()) == "EXC ValueError")
    try:
        kdbx.write([{"password": "a\x01b"}], pw())
    except ValueError as e:
        check("rt-error-no-content", "a\x01b" not in str(e), str(e))


def failure_cases():
    data = kdbx._write(SAMPLE, pw(), **FAST)
    check("bad-password", code_of(kdbx.read, data, pw("wrong")) == "WRONG_PASSWORD")
    check("bad-password-empty", code_of(kdbx.read, data, bytearray()) == "WRONG_PASSWORD")
    check("keyfile-missing-or-extra", code_of(kdbx.read, data, pw(), b"x" * 40) == "WRONG_PASSWORD")
    try:
        kdbx.read(data, pw("Secret-Marker-9"))
    except kdbx.KdbxError as e:
        check("msg-no-password", "Secret-Marker-9" not in str(e))
    # a flipped byte in each region
    end = kdbx._parse_header(data)[1]
    for name, off, want in (("header", 40, "DAMAGED"), ("header-hash", end + 3, "DAMAGED"),
                            ("header-hmac", end + 40, "WRONG_PASSWORD"), ("block-hmac", end + 64 + 3, "DAMAGED"),
                            ("block-data", end + 64 + 36 + 5, "DAMAGED"), ("last-block", len(data) - 5, "DAMAGED"),
                            ("block-len", end + 64 + 32, "DAMAGED")):
        b = bytearray(data)
        b[off] ^= 1
        got = code_of(kdbx.read, bytes(b), pw())
        check("flip-" + name, got in (want,) or (name == "header" and got in ("DAMAGED", "UNSUPPORTED")), got)
    # cut files
    check("cut-empty", code_of(kdbx.read, b"", pw()) == "NOT_KDBX")
    check("cut-not-kdbx", code_of(kdbx.read, b"hello world, this is not a database", pw()) == "NOT_KDBX")
    check("cut-sig-only", code_of(kdbx.read, data[:9], pw()) == "DAMAGED")
    for n in (13, 60, end - 1, end + 10, end + 64, end + 64 + 20, len(data) // 2, len(data) - 36, len(data) - 1):
        got = code_of(kdbx.read, data[:n], pw())
        check(f"cut-{n}", got in ("NOT_KDBX", "DAMAGED"), got)
    check("extra-bytes-ignored", kdbx.read(data + b"junk", pw()) == kdbx.read(data, pw()))
    # KDBX 3 and older
    v3 = bytes.fromhex("03d9a29a67fb4bb5") + struct.pack("<HH", 1, 3) + os.urandom(100)
    check("kdbx3", code_of(kdbx.read, v3, pw()) == "UNSUPPORTED")
    check("kdbx1", code_of(kdbx.read, bytes.fromhex("03d9a29a65fb4bb5") + bytes(50), pw()) == "UNSUPPORTED")
    check("kdbx5", code_of(kdbx.read, bytes.fromhex("03d9a29a67fb4bb5") + struct.pack("<HH", 0, 5) + bytes(50), pw())
          == "UNSUPPORTED")
    check("bad-password-type", code_of(kdbx.read, data, "text") == "EXC TypeError")


# ---------------------------------------------------------------- the independent encoder (cryptography)

def have_crypto():
    try:
        import cryptography  # noqa: F401
        from cryptography.hazmat.primitives.kdf.argon2 import Argon2id  # noqa: F401
        return True
    except ImportError:
        return False


def ind_variant(items):
    out = struct.pack("<H", 0x0100)
    for kind, name, value in items:
        n = name.encode()
        out += bytes([kind]) + struct.pack("<I", len(n)) + n + struct.pack("<I", len(value)) + value
    return out + b"\x00"


def ind_xml(entries, stream, recycle=True, history=True):
    """The XML, protected values sealed one by one with the continuous stream `stream` (a cryptography encryptor)."""
    def prot(text):
        return base64.b64encode(stream.update(text.encode())).decode()

    def esc(s):
        return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    def entry(e, hist=False):
        o = "<Entry><UUID>AAAAAAAAAAAAAAAAAAAAAA==</UUID>"
        for key, name in (("title", "Title"), ("username", "UserName"), ("url", "URL"), ("notes", "Notes")):
            o += f"<String><Key>{name}</Key><Value>{esc(e.get(key, ''))}</Value></String>"
        o += f'<String><Key>Password</Key><Value Protected="True">{prot(e.get("password", ""))}</Value></String>'
        if e.get("otp"):
            o += f'<String><Key>otp</Key><Value Protected="True">{prot(e["otp"])}</Value></String>'
        if history and not hist:
            old = dict(e, password="OLD-" + e.get("password", ""))
            o += "<History>" + entry(old, True) + "</History>"
        return o + "</Entry>"

    groups = {}
    for e in entries:
        groups.setdefault(e.get("group", "Root"), []).append(e)
    body = ""
    for path, es in groups.items():
        parts = path.split("/")[1:]  # drop the root's name
        inner = "".join(entry(e) for e in es)
        for name in reversed(parts):
            inner = f"<Group><UUID>AAAAAAAAAAAAAAAAAAAAAQ==</UUID><Name>{esc(name)}</Name>{inner}</Group>"
        body += inner
    bin_uuid = "AAAAAAAAAAAAAAAAAAAAAg=="
    bin_group = ""
    if recycle:
        bin_group = (f'<Group><UUID>{bin_uuid}</UUID><Name>Recycle Bin</Name>'
                     + entry({"title": "TRASHED", "password": "trash-pw"}) + "</Group>")
    meta = f"<Meta><RecycleBinUUID>{bin_uuid if recycle else 'AAAAAAAAAAAAAAAAAAAAAA=='}</RecycleBinUUID></Meta>"
    return ('<?xml version="1.0" encoding="utf-8" standalone="yes"?>\n<KeePassFile>' + meta
            + "<Root><Group><UUID>AAAAAAAAAAAAAAAAAAAAAw==</UUID><Name>Root</Name>" + body + bin_group
            + "</Group></Root></KeePassFile>").encode()


def ind_file(entries, password, kdf="argon2id", cipher="aes", keyfile_key=None, compress=True, recycle=True,
             history=True, memory_kib=256, fake_kdf=False, xml_override=None, rounds=500):
    from cryptography.hazmat.primitives import hashes, hmac as chmac, padding
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    from cryptography.hazmat.primitives.kdf.argon2 import Argon2id

    def mac(key, data):
        h = chmac.HMAC(key, hashes.SHA256())
        h.update(data)
        return h.finalize()

    comp = hashlib.sha256(hashlib.sha256(bytes(password)).digest() + (keyfile_key or b"")).digest()
    seed, salt = os.urandom(32), os.urandom(32)
    iv = os.urandom(16 if cipher == "aes" else 12)
    if kdf == "argon2id":
        uid = bytes.fromhex("9e298b1956db4773b23dfc3ec6f0a1e6")
        items = [(0x42, "$UUID", uid), (0x42, "S", salt), (0x04, "P", struct.pack("<I", 2)),
                 (0x05, "M", struct.pack("<Q", memory_kib * 1024)), (0x05, "I", struct.pack("<Q", 2)),
                 (0x04, "V", struct.pack("<I", 0x13))]
        transformed = (os.urandom(32) if fake_kdf else
                       Argon2id(salt=salt, length=32, iterations=2, lanes=2, memory_cost=memory_kib).derive(comp))
    else:
        uid = bytes.fromhex("c9d9f39a628a4460bf740d08c18a4fea")
        items = [(0x42, "$UUID", uid), (0x42, "S", salt), (0x05, "R", struct.pack("<Q", rounds))]
        block = comp
        enc = Cipher(algorithms.AES(salt), modes.ECB()).encryptor()
        for _ in range(rounds):
            block = enc.update(block[:16]) + enc.update(block[16:])
        transformed = hashlib.sha256(block).digest()
    header = bytes.fromhex("03d9a29a67fb4bb5") + struct.pack("<HH", 0, 4)
    cid = (bytes.fromhex("31c1f2e6bf714350be5805216afc5aff") if cipher == "aes"
           else bytes.fromhex("d6038a2b8b6f4cb5a524339a31dbb59a"))
    for fid, val in ((2, cid), (3, struct.pack("<I", 1 if compress else 0)), (4, seed), (7, iv),
                     (11, ind_variant(items)), (0, b"\r\n\r\n")):
        header += bytes([fid]) + struct.pack("<I", len(val)) + val
    inner_key = os.urandom(64)
    m = hashlib.sha512(inner_key).digest()
    stream = Cipher(algorithms.ChaCha20(m[:32], b"\x00" * 4 + m[32:44]), mode=None).encryptor()
    xml = xml_override if xml_override is not None else ind_xml(entries, stream, recycle, history)
    inner = struct.pack("<BII", 1, 4, 3) + struct.pack("<BI", 2, 64) + inner_key + struct.pack("<BI", 3, 6) \
        + b"\x01" + b"junk!" + struct.pack("<BI", 0, 0)
    payload = inner + xml
    if compress:
        payload = gzip.compress(payload)
    ckey = hashlib.sha256(seed + transformed).digest()
    if cipher == "aes":
        p = padding.PKCS7(128).padder()
        e = Cipher(algorithms.AES(ckey), modes.CBC(iv)).encryptor()
        body = e.update(p.update(payload) + p.finalize()) + e.finalize()
    else:
        body = Cipher(algorithms.ChaCha20(ckey, b"\x00" * 4 + iv), mode=None).encryptor().update(payload)
    base = hashlib.sha512(seed + transformed + b"\x01").digest()
    hk = hashlib.sha512(b"\xff" * 8 + base).digest()
    out = header + hashlib.sha256(header).digest() + mac(hk, header)
    chunks = [body[i:i + 4096] for i in range(0, len(body), 4096)] + [b""]  # small blocks, on purpose
    for i, ch in enumerate(chunks):
        bk = hashlib.sha512(struct.pack("<Q", i) + base).digest()
        out += mac(bk, struct.pack("<QI", i, len(ch)) + ch) + struct.pack("<I", len(ch)) + ch
    return out


def ind_read(data, password):
    """An independent reader of kdbx.write's files: cryptography for every primitive, Argon2id only."""
    from cryptography.hazmat.primitives import hashes, hmac as chmac, padding
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
    pos, f = 12, {}
    while True:
        fid, n = data[pos], struct.unpack_from("<I", data, pos + 1)[0]
        f[fid] = data[pos + 5:pos + 5 + n]
        pos += 5 + n
        if fid == 0:
            break
    header = data[:pos]
    assert hashlib.sha256(header).digest() == data[pos:pos + 32]
    kd, p = f[11], 2
    d = {}
    while kd[p] != 0:
        t, kl = kd[p], struct.unpack_from("<I", kd, p + 1)[0]
        name = kd[p + 5:p + 5 + kl].decode()
        vl = struct.unpack_from("<I", kd, p + 5 + kl)[0]
        d[name] = kd[p + 9 + kl:p + 9 + kl + vl]
        p += 9 + kl + vl
    assert d["$UUID"] == bytes.fromhex("9e298b1956db4773b23dfc3ec6f0a1e6")
    comp = hashlib.sha256(hashlib.sha256(bytes(password)).digest()).digest()
    transformed = Argon2id(salt=d["S"], length=32, iterations=struct.unpack("<Q", d["I"])[0],
                           lanes=struct.unpack("<I", d["P"])[0],
                           memory_cost=struct.unpack("<Q", d["M"])[0] // 1024).derive(comp)
    seed, iv = f[4], f[7]
    base = hashlib.sha512(seed + transformed + b"\x01").digest()

    def mac(key, msg):
        h = chmac.HMAC(key, hashes.SHA256())
        h.update(msg)
        return h.finalize()

    assert mac(hashlib.sha512(b"\xff" * 8 + base).digest(), header) == data[pos + 32:pos + 64]
    pos += 64
    body, i = b"", 0
    while True:
        m, n = data[pos:pos + 32], struct.unpack_from("<I", data, pos + 32)[0]
        ch = data[pos + 36:pos + 36 + n]
        assert mac(hashlib.sha512(struct.pack("<Q", i) + base).digest(), struct.pack("<QI", i, n) + ch) == m
        pos += 36 + n
        i += 1
        if n == 0:
            break
        body += ch
    ckey = hashlib.sha256(seed + transformed).digest()
    dec = Cipher(algorithms.AES(ckey), modes.CBC(iv)).decryptor()
    un = padding.PKCS7(128).unpadder()
    payload = gzip.decompress(un.update(dec.update(body) + dec.finalize()) + un.finalize())
    q, ikey = 0, None
    while True:
        fid, n = payload[q], struct.unpack_from("<I", payload, q + 1)[0]
        if fid == 2:
            ikey = payload[q + 5:q + 5 + n]
        q += 5 + n
        if fid == 0:
            break
    m = hashlib.sha512(ikey).digest()
    stream = Cipher(algorithms.ChaCha20(m[:32], b"\x00" * 4 + m[32:44]), mode=None).decryptor()
    root = ET.fromstring(payload[q:])
    for v in root.iter("Value"):
        if v.get("Protected") == "True":
            v.text = stream.update(base64.b64decode(v.text or "")).decode()
    out = []

    def walk(g, path):
        path = path + [g.findtext("Name")]
        for c in g:
            if c.tag == "Entry":
                s = {x.findtext("Key"): x.findtext("Value") or "" for x in c.findall("String")}
                out.append(("/".join(path), s.get("Title", ""), s.get("UserName", ""), s.get("Password", ""),
                            s.get("URL", ""), s.get("Notes", ""), s.get("otp", "")))
            elif c.tag == "Group":
                walk(c, path)
    walk(root.find("Root/Group"), [])
    return sorted(out)


def cross_cases():
    if not have_crypto():
        print("note: the `cryptography` package is missing, so the independent cross-check cases are skipped")
        return
    ents = [{"title": "Bank", "username": "ana", "password": "s3cr&t<>", "url": "https://b.example", "notes": "n\nm",
             "group": "Root/Money", "otp": "otpauth://x"},
            {"title": "é中", "password": "ç\U0001f511", "group": "Root"},
            {"title": "Deep", "password": "dd", "group": "Root/A/B"}]
    want = norm([full(e, e["group"]) for e in ents])
    for kdf in ("argon2id", "aes"):
        for cipher in ("aes", "chacha"):
            f = ind_file(ents, pw(), kdf=kdf, cipher=cipher)
            try:
                got = norm(kdbx.read(f, pw()))
            except kdbx.KdbxError as e:
                got = f"error {e}"
            check(f"cross-read-{kdf}-{cipher}", got == want, got)
            check(f"cross-read-{kdf}-{cipher}-wrong", code_of(kdbx.read, f, pw("nope")) == "WRONG_PASSWORD")
    # no history / no gzip / no recycle bin variants, and the trash and old versions never come back
    f = ind_file(ents, pw(), compress=False, history=False, recycle=False)
    check("cross-read-plain", norm(kdbx.read(f, pw())) == want)
    f = ind_file(ents, pw())
    check("cross-no-trash", all(e["title"] != "TRASHED" and not e["password"].startswith("OLD-")
                                for e in kdbx.read(f, pw())))
    # a key file as 32 raw bytes: composite = sha256(sha256(pw) + key)
    kf = os.urandom(32)
    f = ind_file(ents, pw(), keyfile_key=kf)
    check("cross-keyfile-raw", norm(kdbx.read(f, pw(), kf)) == want)
    check("cross-keyfile-missing", code_of(kdbx.read, f, pw()) == "WRONG_PASSWORD")
    # what kdbx.write makes, read by the independent decoder
    sample = [full(e, e["group"]) for e in ents]
    d = kdbx._write([dict(e, group=e["group"].replace("Root", "OSYR", 1)) for e in sample], pw(), **FAST)
    got = ind_read(d, pw())
    exp = sorted((e["group"].replace("Root", "OSYR", 1), e["title"], e["username"], e["password"], e["url"],
                  e["notes"], e["otp"]) for e in sample)
    check("cross-write-read", got == exp, got)
    d = kdbx.write(sample[:1], pw())  # the real defaults: Argon2id 64 MiB, 3 passes, 2 lanes
    check("cross-write-defaults", ind_read(d, pw())[0][3] == "s3cr&t<>")
    # the cap check runs before any work: a 2 GiB Argon2 (too much) is refused at once
    t0 = time.time()
    f = ind_file(ents, pw(), memory_kib=2 * 1024 * 1024, fake_kdf=True)
    check("cap-memory", code_of(kdbx.read, f, pw()) == "UNSUPPORTED")
    check("cap-memory-fast", time.time() - t0 < 5, time.time() - t0)
    # inner-document refusals
    for name, xml in (("doctype", b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><KeePassFile/>'),
                      ("entity", b'<KeePassFile><!ENTITY a "b"></KeePassFile>'),
                      ("not-xml", b"<KeePassFile><Root>"), ("wrong-root", b"<Other/>"),
                      ("not-utf8", b"<KeePassFile>\xff\xfe</KeePassFile>")):
        check("xml-" + name, code_of(kdbx.read, ind_file([], pw(), xml_override=xml), pw()) == "DAMAGED",
              code_of(kdbx.read, ind_file([], pw(), xml_override=xml), pw()))


def make_variant_file(mutate):
    """A kdbx.write file whose KDF settings were changed by mutate(dict), with the header checksum fixed up."""
    data = kdbx._write([{"title": "t"}], pw(), **FAST)
    fields, end = kdbx._parse_header(data)
    p = kdbx._variant_dict(fields[11])
    mutate(p)
    kinds = {"$UUID": 0x42, "S": 0x42, "P": 0x04, "M": 0x05, "I": 0x05, "V": 0x04, "R": 0x05}
    items = []
    for k, v in p.items():
        val = v if isinstance(v, bytes) else struct.pack("<I" if kinds[k] == 4 else "<Q", v)
        items.append((kinds[k], k, val))
    new = ind_variant(items)
    old = fields[11]
    header = data[:end].replace(old, new)
    # the length prefix of the field changes with it
    i = header.index(new)
    header = header[:i - 4] + struct.pack("<I", len(new)) + header[i:]
    return header + hashlib.sha256(header).digest() + data[end + 32:]


def cap_cases():
    t0 = time.time()
    cases = {
        "argon-memory": lambda p: p.__setitem__("M", (1 << 20) * 1024 + 1024),
        "argon-passes": lambda p: p.__setitem__("I", 101),
        "argon-lanes": lambda p: p.__setitem__("P", 65),
        "argon-zero-passes": lambda p: p.__setitem__("I", 0),
        "argon-version": lambda p: p.__setitem__("V", 0x12),
        "unknown-kdf": lambda p: p.__setitem__("$UUID", os.urandom(16)),
    }
    for name, fn in cases.items():
        check("cap-" + name, code_of(kdbx.read, make_variant_file(fn), pw()) == "UNSUPPORTED")

    def to_aes(p):
        p["$UUID"] = bytes.fromhex("c9d9f39a628a4460bf740d08c18a4fea")
        p["S"] = bytes(32)
        p["R"] = 50_000_001
        for k in ("P", "M", "I", "V"):
            del p[k]
    check("cap-aes-rounds", code_of(kdbx.read, make_variant_file(to_aes), pw()) == "UNSUPPORTED")
    check("cap-all-fast", time.time() - t0 < 5, time.time() - t0)
    # an unknown cipher (Twofish) and an unknown compression
    data = kdbx._write([{"title": "t"}], pw(), **FAST)
    fields, end = kdbx._parse_header(data)
    twofish = bytes.fromhex("ad68f29f576f4bb9a36ad47af965346c")
    h = data[:end].replace(fields[2], twofish)
    check("cipher-twofish", code_of(kdbx.read, h + hashlib.sha256(h).digest() + data[end + 32:], pw()) == "UNSUPPORTED")
    h = data[:end].replace(fields[3], struct.pack("<I", 7))
    check("compression-unknown", code_of(kdbx.read, h + hashlib.sha256(h).digest() + data[end + 32:], pw())
          == "UNSUPPORTED")


def keyfile_cases():
    raw = os.urandom(32)
    hexkey = os.urandom(32)
    other = os.urandom(100)
    v1 = (b'<?xml version="1.0" encoding="UTF-8"?><KeyFile><Meta><Version>1.00</Version></Meta><Key><Data>'
          + base64.b64encode(raw) + b"</Data></Key></KeyFile>")
    v2hash = hashlib.sha256(raw).digest()[:4].hex().upper().encode()
    v2 = (b'<?xml version="1.0" encoding="UTF-8"?><KeyFile><Meta><Version>2.0</Version></Meta><Key><Data Hash="'
          + v2hash + b'">\n  ' + raw.hex().upper().encode() + b"\n</Data></Key></KeyFile>")
    v2bad = v2.replace(v2hash, b"00000000")
    expect = {"raw32": (raw, raw), "xml1": (v1, raw), "xml2": (v2, raw), "hex64": (hexkey.hex().encode(), hexkey),
              "other": (other, hashlib.sha256(other).digest())}
    for name, (kf, key) in expect.items():
        check("keyfile-key-" + name, bytes(kdbx._keyfile_key(kf)) == key)
    check("keyfile-v2-bad-hash", code_of(kdbx._keyfile_key, v2bad) == "DAMAGED")
    check("keyfile-doctype-hashed", bytes(kdbx._keyfile_key(b'<!DOCTYPE a [<!ENTITY b "c">]><KeyFile/>'))
          == hashlib.sha256(b'<!DOCTYPE a [<!ENTITY b "c">]><KeyFile/>').digest())
    for name, kf in (("xml1", v1), ("xml2", v2), ("other", other)):
        d = kdbx._write(SAMPLE[:2], pw(), keyfile=kf, **FAST)
        check("keyfile-rt-" + name, len(kdbx.read(d, pw(), kf)) == 2)
        check("keyfile-needed-" + name, code_of(kdbx.read, d, pw()) == "WRONG_PASSWORD")
        check("keyfile-wrong-" + name, code_of(kdbx.read, d, pw(), os.urandom(77)) == "WRONG_PASSWORD")
    d = kdbx._write(SAMPLE[:2], bytearray(), keyfile=other, **FAST)  # key file alone
    check("keyfile-only", len(kdbx.read(d, bytearray(), other)) == 2)
    # the same key through different file formats opens the same database
    d = kdbx._write(SAMPLE[:2], pw(), keyfile=v1, **FAST)
    check("keyfile-same-key-raw", len(kdbx.read(d, pw(), raw)) == 2)
    check("keyfile-same-key-xml2", len(kdbx.read(d, pw(), v2)) == 2)


def argon_cases():
    # RFC 9106 section 5 vectors: password 32x01, salt 16x02, secret 8x03, ad 12x04, t=3, m=32 KiB, p=4, 32 bytes
    p, s, k, a = b"\x01" * 32, b"\x02" * 16, b"\x03" * 8, b"\x04" * 12
    want = {"ARGON2D": "512b391b6f1162975371d30919734294f868e3be3984f3c1a13a4db9fabe4acb",
            "ARGON2ID": "0d640df58d78766c08c037a34a8b53c9d01ef0452d75b65eb52520e96b01e659"}
    for kind, hexv in want.items():
        got = ossl.argon2(kind, p, s, 3, 32, 4, 32, 0x13, k, a).hex()
        check("rfc9106-" + kind.lower(), got == hexv, got)
    # Argon2d through kdbx.read: a file whose transformed key came from Argon2d
    pwd = pw()
    comp = hashlib.sha256(hashlib.sha256(bytes(pwd)).digest()).digest()
    salt, seed = os.urandom(32), os.urandom(32)
    items = [(0x42, "$UUID", bytes.fromhex("ef636ddf8c29444b91f7a9a403e30a0c")), (0x42, "S", salt),
             (0x04, "P", struct.pack("<I", 2)), (0x05, "M", struct.pack("<Q", 256 * 1024)),
             (0x05, "I", struct.pack("<Q", 2)), (0x04, "V", struct.pack("<I", 0x13))]
    transformed = ossl.argon2("ARGON2D", comp, salt, 2, 256, 2, 32, 0x13)
    d = kdbx._write([{"title": "t", "password": "ARGON2D-OK"}], pwd, **FAST)
    fields, end = kdbx._parse_header(d)
    # rebuild the whole file around the Argon2d key, with the writer's own inner pieces
    parts = kdbx._parse_header(d)
    old = fields[11]
    new = ind_variant(items)
    iv = fields[7]
    header = d[:end].replace(old, new)
    i = header.index(new)
    header = header[:i - 4] + struct.pack("<I", len(new)) + header[i:]
    ck, base = kdbx._derive(seed, bytearray(transformed))
    header = header.replace(fields[4], seed)
    # decrypt the writer's body with the writer's keys is not possible here: seal a fresh payload instead
    entries_xml = (b'<KeePassFile><Root><Group><Name>R</Name><Entry><String><Key>Title</Key><Value>t</Value></String>'
                   b"</Entry></Group></Root></KeePassFile>")
    payload = gzip.compress(struct.pack("<BII", 1, 4, 3) + struct.pack("<BI", 2, 64) + bytes(64)
                            + struct.pack("<BI", 0, 0) + entries_xml)
    body = ossl.aes256_cbc(ck, iv, payload, True)
    hk = kdbx._block_key(0xFFFFFFFFFFFFFFFF, base)
    out = header + hashlib.sha256(header).digest() + kdbx._mac(hk, header)
    out += kdbx._block_mac(0, base, body) + struct.pack("<I", len(body)) + body
    out += kdbx._block_mac(1, base, b"") + struct.pack("<I", 0)
    del parts
    got = code_of(kdbx.read, out, pwd)
    check("argon2d-file", got is None, got)
    got = kdbx.read(out, pwd)
    check("argon2d-file-content", [e["title"] for e in got] == ["t"] and got[0]["group"] == "R", got)


def zero_cases():
    b = bytearray(b"secret")
    kdbx._zero(b)
    check("zero-helper", b == bytearray(6))
    p = pw()
    kdbx.read(kdbx._write([{"title": "t"}], p, **FAST), p)
    check("password-not-changed", p == pw())


def main():
    for fn in (roundtrip_cases, failure_cases, cross_cases, cap_cases, keyfile_cases, argon_cases, zero_cases):
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            check(fn.__name__, False, f"{type(e).__name__}: {e}")
    if bad:
        print(f"kdbx cases: {len(bad)} failed")
        sys.exit(1)
    print("kdbx cases: all passed")


if __name__ == "__main__":
    main()
